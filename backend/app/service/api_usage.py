"""Record an attempt before dispatch; preserve unknowns on errors and crashes."""

import asyncio
import logging
from time import perf_counter
from uuid import uuid4

from app.domain.api_usage import UsageObservation, observation
from app.service.async_database import run_db

log = logging.getLogger(__name__)


class UsageAttempt:
    def __init__(self, repository, id, operation):
        self.repository, self.id, self.operation = repository, id, operation

    def _finish(self, outcome, started, target):
        if self.repository is not None:
            try:
                self.repository.finish(self.id, self.operation, outcome,
                                       round((perf_counter() - started) * 1000), target.stats)
            except Exception:  # noqa: BLE001 - never retry a potentially paid call
                # The durable started row still represents a possibly paid call.
                # Never turn a successful provider call into a retryable failure.
                log.error("api_usage_finalize_failed attempt_id=%s", self.id)

    def call_sync(self, method, *args):
        if self.repository is None:
            return method(*args)
        target = UsageObservation()
        token = observation.set(target)
        started = perf_counter()
        outcome = "error"
        try:
            result = method(*args)
            outcome = "success"
            return result
        finally:
            observation.reset(token)
            self._finish(outcome, started, target)

    async def call_async(self, method, *args):
        if self.repository is None:
            return await method(*args)
        target = UsageObservation()
        token = observation.set(target)
        started = perf_counter()
        outcome = "error"
        try:
            result = await method(*args)
            outcome = "success"
            return result
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            observation.reset(token)
            await run_db(self._finish, outcome, started, target)


class UsageTracker:
    def __init__(self, repository=None):
        self.repository = repository

    async def begin(self, operation, provider, model=None, *, project_id=None,
                    measurement_id=None, query_index=None, connection_id=None,
                    prompt_execution_id=None, prompt_model_result_id=None, prompt_search_result_id=None):
        id = str(uuid4())
        if self.repository is not None:
            # A failed reservation prevents an untracked paid request.
            args = (id, operation, provider, model, project_id, measurement_id, query_index, connection_id)
            if any(value is not None for value in (prompt_execution_id, prompt_model_result_id, prompt_search_result_id)):
                args += (prompt_execution_id, prompt_model_result_id, prompt_search_result_id)
            await run_db(self.repository.begin, *args)
        return UsageAttempt(self.repository, id, operation)
