"""Process-local admission for measurement calls (not provider RPM/TPM)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Literal

Kind = Literal["model", "sentiment", "search"]


class Lease:
    def __init__(self, release: Callable[[], None]) -> None:
        self._release = release
        self._deferred = False
        self._released = False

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

    Reserve both the global model slot and connection slot atomically, so a
    waiting connection cannot consume all global slots. No network or DB work
    happens while checking capacity. Cancellation while waiting consumes nothing.
    """

    def __init__(self, *, models: int = 5, per_connection: int = 2,
                 sentiment: int = 3, search: int = 2) -> None:
        if min(models, per_connection, sentiment, search) < 1:
            raise ValueError("measurement limits must be positive")
        self.capacity: dict[Kind, int] = {
            "model": models, "sentiment": sentiment, "search": search,
        }
        self.per_connection = per_connection
        self._active: dict[Kind, int] = dict.fromkeys(self.capacity, 0)
        self._connections: dict[str, int] = {}
        self._changed = asyncio.Event()

    @asynccontextmanager
    async def reserve(self, kind: Kind, stopped: Callable[[], bool],
                      connection_id: str | None = None) -> AsyncIterator[Lease | None]:
        if kind == "model" and connection_id is None:
            raise ValueError("model admission requires a connection ID")
        while not stopped():
            available = self._active[kind] < self.capacity[kind]
            if connection_id is not None:
                available = available and self._connections.get(connection_id, 0) < self.per_connection
            if available:
                self._active[kind] += 1
                if connection_id is not None:
                    self._connections[connection_id] = self._connections.get(connection_id, 0) + 1

                def release() -> None:
                    self._active[kind] -= 1
                    if connection_id is not None:
                        count = self._connections[connection_id] - 1
                        if count:
                            self._connections[connection_id] = count
                        else:
                            del self._connections[connection_id]
                    # Wake all waiters to recheck both limits. Replace the event
                    # so new waiters never spin on an already signalled event.
                    changed, self._changed = self._changed, asyncio.Event()
                    changed.set()

                lease = Lease(release)
                try:
                    yield lease
                finally:
                    if not lease._deferred:
                        lease.release()
                return
            # A cooperative cancellation may not cause a slot to be released
            # (e.g. a provider thread is still running). Recheck it promptly.
            try:
                await asyncio.wait_for(self._changed.wait(), 0.1)
            except TimeoutError:
                pass
        yield None
