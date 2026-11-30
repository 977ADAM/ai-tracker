"""Process-local concurrency and rolling-minute admission budgets."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from time import monotonic
from typing import Literal

from app.core.measurement_rate_config import MeasurementRateConfig, RatePolicy
from app.core.retry_policy import cooldown_seconds

Kind = Literal["model", "sentiment", "search"]
WINDOW_SECONDS = 60.0


class RateWindow:
    """Count dispatches and uncommitted reservations in one sliding window."""

    def __init__(self, policy: RatePolicy, clock: Callable[[], float]) -> None:
        self.policy, self.clock = policy, clock
        self.events: deque[tuple[float, int]] = deque()
        self.tokens = 0
        self.pending = 0
        self.pending_tokens = 0

    def available(self, cost: int) -> bool:
        cutoff = self.clock() - WINDOW_SECONDS
        while self.events and self.events[0][0] <= cutoff:
            _, expired = self.events.popleft()
            self.tokens -= expired
        return (
            (not self.policy.rpm or len(self.events) + self.pending < self.policy.rpm)
            and (not self.policy.tpm or self.tokens + self.pending_tokens + cost <= self.policy.tpm)
        )

    def reserve(self, cost: int) -> None:
        self.pending += 1
        self.pending_tokens += cost

    def unreserve(self, cost: int) -> None:
        self.pending -= 1
        self.pending_tokens -= cost

    def dispatch(self, cost: int) -> None:
        self.unreserve(cost)
        self.events.append((self.clock(), cost))
        self.tokens += cost


class Lease:
    def __init__(self, release: Callable[[], None], dispatch: Callable[[], None]) -> None:
        self._release = release
        self._dispatch = dispatch
        self._deferred = False
        self._released = False
        self._dispatched = False

    def dispatch(self) -> None:
        """Commit the reservation just before scheduling the external call."""
        if self._released or self._dispatched:
            raise RuntimeError("Invalid measurement lease dispatch")
        self._dispatch()
        self._dispatched = True

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._release()

    def hold_until(self, task: asyncio.Task) -> None:
        """Keep capacity occupied by a shielded external call after timeout."""
        self._deferred = True
        task.add_done_callback(lambda _: self.release())


class MeasurementLimits:
    """One instance shared by all workers of one application event loop.

    Reserve concurrency and rate budgets atomically. A waiting connection
    cannot consume global slots. Rate reservations survive slow mark_sent
    transactions, and dispatches are never refunded after an external attempt.
    """

    def __init__(self, *, models: int = 5, per_connection: int = 2,
                 sentiment: int = 3, search: int = 2,
                 rates: MeasurementRateConfig | None = None,
                 clock: Callable[[], float] = monotonic) -> None:
        if min(models, per_connection, sentiment, search) < 1:
            raise ValueError("measurement limits must be positive")
        self.capacity: dict[Kind, int] = {
            "model": models, "sentiment": sentiment, "search": search,
        }
        self.per_connection = per_connection
        self.rates = rates if rates is not None else MeasurementRateConfig()
        self._clock = clock
        self._windows: dict[tuple[Kind, str | None], RateWindow] = {}
        self._cooldowns: dict[tuple[Kind, str | None], float] = {}
        self._active: dict[Kind, int] = dict.fromkeys(self.capacity, 0)
        self._connections: dict[str, int] = {}
        self._changed = asyncio.Event()

    def cooldown_remaining(self, kind: Kind, connection_id: str | None = None) -> float:
        key = (kind, connection_id if kind == "model" else None)
        remaining = self._cooldowns.get(key, 0.0) - self._clock()
        if remaining <= 0:
            self._cooldowns.pop(key, None)
            return 0.0
        return remaining

    def note_failure(self, kind: Kind, error: Exception,
                     connection_id: str | None = None) -> None:
        delay = cooldown_seconds(error)
        if delay > 0:
            key = (kind, connection_id if kind == "model" else None)
            self._cooldowns[key] = max(self._cooldowns.get(key, 0.0), self._clock() + delay)

    def policy(self, kind: Kind, connection_id: str | None = None) -> RatePolicy:
        if kind == "model":
            return self.rates.connections.get(connection_id or "", self.rates.model)
        if kind == "sentiment":
            return self.rates.sentiment
        return RatePolicy()

    def fits(self, kind: Kind, connection_id: str | None, cost: int) -> bool:
        policy = self.policy(kind, connection_id)
        return not policy.tpm or cost <= policy.tpm

    @asynccontextmanager
    async def reserve(self, kind: Kind, stopped: Callable[[], bool],
                      connection_id: str | None = None, *,
                      token_cost: int = 0) -> AsyncIterator[Lease | None]:
        if kind == "model" and connection_id is None:
            raise ValueError("model admission requires a connection ID")
        if token_cost < 0 or not self.fits(kind, connection_id, token_cost):
            raise ValueError("Token estimate exceeds admission budget")
        policy = self.policy(kind, connection_id)
        window = None
        if policy.rpm or policy.tpm:
            key = (kind, connection_id if kind == "model" else None)
            if key not in self._windows:
                self._windows[key] = RateWindow(policy, self._clock)
            window = self._windows[key]
        while not stopped():
            available = (self._active[kind] < self.capacity[kind]
                         and not self.cooldown_remaining(kind, connection_id))
            if connection_id is not None:
                available = available and self._connections.get(connection_id, 0) < self.per_connection
            if available and (window is None or window.available(token_cost)):
                self._active[kind] += 1
                if connection_id is not None:
                    self._connections[connection_id] = self._connections.get(connection_id, 0) + 1
                pending = window is not None
                if window is not None:
                    window.reserve(token_cost)

                def dispatch() -> None:
                    nonlocal pending
                    if window is not None:
                        window.dispatch(token_cost)
                        pending = False

                def release() -> None:
                    nonlocal pending
                    if pending and window is not None:
                        window.unreserve(token_cost)
                        pending = False
                    self._active[kind] -= 1
                    if connection_id is not None:
                        count = self._connections[connection_id] - 1
                        if count:
                            self._connections[connection_id] = count
                        else:
                            del self._connections[connection_id]
                    changed, self._changed = self._changed, asyncio.Event()
                    changed.set()

                lease = Lease(release, dispatch)
                try:
                    yield lease
                finally:
                    if not lease._deferred:
                        lease.release()
                return
            # Time expiry or cooperative cancellation might not signal the
            # event. Recheck periodically, without holding any capacity.
            try:
                await asyncio.wait_for(self._changed.wait(), 0.1)
            except TimeoutError:
                pass
        yield None
