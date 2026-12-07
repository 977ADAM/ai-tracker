"""Single-process polling scheduler; the database is the durable source of truth."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.core.errors import (
    ConfigurationError,
    RunConflict,
    RunNotFound,
    ValidationError,
)
from app.domain.schedule_policy import missed
from app.service.async_database import run_db

if TYPE_CHECKING:
    from app.db.schedules import ScheduleRepository
    from app.service.prompt_preparation import PromptPreparation
    from tests.legacy.measurements import MeasurementService

log = logging.getLogger(__name__)


class Scheduler:
    def __init__(self, repository: ScheduleRepository, measurements: MeasurementService | PromptPreparation,
                 *, enabled: bool = False, clock=lambda: datetime.now(UTC),
                 poll_seconds: float = 5, prompt_runtime=None) -> None:
        self.repository = repository
        self.measurements = measurements
        self.enabled = enabled
        self.clock = clock
        self.poll_seconds = poll_seconds
        self.prompt_runtime = prompt_runtime
        self.started_at = None
        self._stop = asyncio.Event()
        self._task: asyncio.Task | None = None

    async def startup(self) -> None:
        if not self.enabled:
            return
        if self._task is not None:
            raise RuntimeError("Scheduler already started")
        self.started_at = self.clock()
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self._loop())

    async def close(self) -> None:
        self._stop.set()
        if self._task is not None:
            # Do not cancel a transaction that may have just committed a queued job.
            await self._task
            self._task = None

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.tick()
            except Exception:  # noqa: BLE001 - retry transient failures next tick
                log.warning("Не удалось проверить расписания")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.poll_seconds)
            except TimeoutError:
                pass

    def _runtime_ready(self):
        if self.prompt_runtime is None:
            return True
        try:
            self.prompt_runtime.require_running()
        except RunConflict:
            return False
        return True

    async def tick(self) -> None:
        if not self.enabled or self.started_at is None or self._stop.is_set() or not self._runtime_ready():
            return
        for candidate in await run_db(self.repository.due, self.clock()):
            if self._stop.is_set():
                break
            try:
                await self._process(candidate)
            except Exception:  # noqa: BLE001 - one bad schedule must not stop others
                log.warning("Не удалось обработать расписание: project_id=%s", candidate["project_id"])

    async def _process(self, candidate) -> None:
        revision = None
        prepared = None
        if not missed(candidate["next_run_at"], self.started_at, self.clock()):
            project = await run_db(self.measurements.projects.get, candidate["project_id"])
            revision = project["revision"]
            try:
                prepared = self.measurements.prepare_start(project)
            except (ConfigurationError, RunNotFound, ValidationError):
                pass  # Persist a failed decision, without secrets or provider calls.
        if self._stop.is_set() or not self._runtime_ready():
            return
        decide = self.repository.decide if self.prompt_runtime is None else self.repository.decide_prompt
        outcome = await run_db(decide, candidate, self.started_at, revision, prepared)
        if outcome == "enqueued" and self.prompt_runtime is None:
            self.measurements.wake_queue()
