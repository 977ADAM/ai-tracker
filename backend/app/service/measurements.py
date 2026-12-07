"""Validate configuration once, capture it, then own background measurement tasks."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import asdict
from typing import TYPE_CHECKING, cast

from app.core.errors import ConfigurationError
from app.domain.measurement_recovery import RecoveryPlan
from app.domain.project_types import (
    ConnectionSnapshot,
    Estimate,
    MeasurementProgress,
    MeasurementReport,
    MeasurementSnapshot,
    MeasurementStarted,
    Page,
    ProjectSettings,
    RowsPage,
)
from app.domain.sentiment import PROMPT_VERSION
from app.domain.seo_answer import SeoAnswerProvider, SeoConnectionSnapshot
from app.integrations.sentiment import LlmSentimentClassifier
from app.service.api_usage import UsageTracker
from app.service.async_database import run_db
from app.service.measurement_limits import MeasurementLimits
from app.service.measurement_worker import MeasurementWorker, close_provider

if TYPE_CHECKING:
    from app.core.database import Connection
    from app.db.measurements import MeasurementRepository
    from app.db.projects import ProjectRepository
    from app.service.connections import ConnectionService
    from app.service.search_settings import SearchSettingsService
    from app.service.seo_settings import SeoSettingsService


log = logging.getLogger(__name__)


class MeasurementService:
    def __init__(
        self,
        repository: MeasurementRepository,
        projects: ProjectRepository,
        connections: ConnectionService,
        seo_settings: SeoSettingsService,
        search_settings: SearchSettingsService,
        provider_factory: Callable[[SeoConnectionSnapshot, str], SeoAnswerProvider],
        *,
        parallel_models: int = 3,
        limits: MeasurementLimits | None = None,
        model_timeout: float | None = None,
        sentiment_timeout: float = 120,
        search_timeout: float = 120,
        max_active: int = 3,
        usage: UsageTracker | None = None,
    ) -> None:
        self.repository, self.projects, self.connections = (
            repository,
            projects,
            connections,
        )
        self.seo_settings, self.search_settings, self.provider_factory = (
            seo_settings,
            search_settings,
            provider_factory,
        )
        self.worker = MeasurementWorker(
            repository, parallel_models=parallel_models, limits=limits,
            model_timeout=model_timeout, sentiment_timeout=sentiment_timeout,
            search_timeout=search_timeout, usage=usage,
        )
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self.events: dict[str, asyncio.Event] = {}
        self._pause = asyncio.Event()
        self._engine_lock: Connection | None = None
        if not 1 <= max_active <= 16:
            raise ValueError("max_active must be between 1 and 16")
        self.max_active = max_active
        self._dispatch_lock = asyncio.Lock()
        self._queue_wakeup = asyncio.Event()
        self._queue_task: asyncio.Task[None] | None = None

    async def startup(self) -> None:
        """Recover only after taking exclusive engine ownership at lifespan startup."""
        if self._engine_lock is not None:
            raise RuntimeError("Measurement engine already started")
        self._pause = asyncio.Event()
        self._queue_wakeup = asyncio.Event()
        self._dispatch_lock = asyncio.Lock()

        async def release_cancelled(lock):
            await run_db(lock.close)

        self._engine_lock = await run_db(
            self.repository.acquire_engine_lock, on_cancel=release_cancelled
        )
        try:
            await run_db(self.repository.requeue_running)
            await self._dispatch()
            self._queue_task = asyncio.create_task(self._queue_loop())
        except BaseException:
            await self.close()
            raise

    async def _dispatch(self) -> None:
        """Only one dispatcher may claim work in this engine at a time."""
        async with self._dispatch_lock:
            if self._pause.is_set() or len(self.tasks) >= self.max_active:
                return
            for id in await run_db(self.repository.recovery_ids):
                if self._pause.is_set() or len(self.tasks) >= self.max_active:
                    break
                if id in self.tasks:
                    continue
                plan = await run_db(self.repository.prepare_recovery, id)
                if plan is not None and not self._pause.is_set():
                    await self._resume(id, plan)

    async def _queue_loop(self) -> None:
        """Wake immediately on completion/enqueue; retry transient DB errors."""
        while not self._pause.is_set():
            try:
                await asyncio.wait_for(self._queue_wakeup.wait(), timeout=5)
            except TimeoutError:
                pass
            self._queue_wakeup.clear()
            if self._pause.is_set():
                break
            try:
                await self._dispatch()
            except Exception:  # noqa: BLE001 - retry next tick without logging credentials
                log.warning("Не удалось обработать очередь замеров")

    async def _resume(self, id: str, plan: RecoveryPlan) -> None:
        snapshot = plan.snapshot
        p = snapshot["project"]
        providers: dict[str, SeoAnswerProvider | None] = {}
        try:
            pending_ids = {key[1] for key in plan.pending_models}
            sentiment_ids = {key[1] for key in plan.pending_sentiments}
            for saved in snapshot["connections"]:
                connection_id = saved["connection_id"]
                if connection_id not in pending_ids:
                    if connection_id in sentiment_ids:
                        # No provider client is needed to classify stored evidence.
                        providers[connection_id] = None
                    continue
                current, key = await run_db(self.connections.resolve, connection_id)
                if not key or any((
                    current.kind != saved["kind"],
                    (current.endpoint or "") != saved["endpoint"],
                    current.model != saved["model"],
                    current.answer_mode != saved["answer_mode"],
                    current.thinking_disabled != saved["thinking_disabled"],
                    current.provider_id != saved.get("provider_id"),
                    current.folder_id != saved.get("folder_id"),
                )):
                    raise ConfigurationError("Подключение модели изменилось")
                providers[connection_id] = self.provider_factory(
                    SeoConnectionSnapshot(**saved), key
                )
            if pending_ids - providers.keys() or sentiment_ids - providers.keys():
                raise ConfigurationError("Не найдено подключение замера")
            classifier = None
            if pending_ids or sentiment_ids:
                client = await run_db(self.seo_settings.build_client)
                saved = snapshot["classifier"]
                if (client is None or client.endpoint != saved["endpoint"]
                        or client.model != saved["model"]
                        or saved["prompt_version"] != PROMPT_VERSION):
                    raise ConfigurationError("Настройки служебной LLM изменились")
                classifier = LlmSentimentClassifier(
                    client, p.get("brand_aliases", []), p.get("brand_description", "")
                )
            gateway = None
            if plan.pending_search:
                await run_db(self.search_settings.public)
                gateway = self.search_settings.gateway_snapshot()
                if not self.search_settings.enabled() or gateway is None:
                    raise ConfigurationError("Поиск Яндекса недоступен")
        except Exception:  # noqa: BLE001 - never log configuration or secrets
            for provider in providers.values():
                if provider is not None:
                    close_provider(provider)
            log.warning("Не удалось восстановить настройки замера: measurement_id=%s", id)
            await run_db(self.repository.finish, id, "interrupted")
            return
        self._schedule(id, providers, classifier, gateway, recovery=plan)
        log.info("Восстановлен незавершённый замер: measurement_id=%s", id)

    def prepare_start(self, project) -> tuple[MeasurementSnapshot, Estimate]:
        """Build the same validated snapshot for manual and scheduled starts."""
        # Strip project-level storage metadata; keep prompt identities and revisions in new snapshots.
        p = cast(
            ProjectSettings,
            {
                k: v
                for k, v in project.items()
                if k not in ("id", "created_at", "updated_at", "revision")
            },
        )
        if not p["queries"] or not p["connection_ids"]:
            raise ConfigurationError("Добавьте запросы и выберите модели в проекте")
        snapshots: list[SeoConnectionSnapshot] = []
        for id in p["connection_ids"]:
            c, key = self.connections.resolve(id)
            if not key:
                raise ConfigurationError(f"Добавьте API-ключ модели «{c.name}»")
            snapshots.append(
                SeoConnectionSnapshot(
                    c.id,
                    c.name,
                    c.kind,
                    c.endpoint or "",
                    c.model,
                    c.answer_mode,
                    c.thinking_disabled,
                    c.provider_id,
                    c.folder_id,
                )
            )
        client = self.seo_settings.build_client()
        if client is None:
            raise ConfigurationError(
                "Настройте служебную LLM для определения тональности"
            )
        gateway = None
        if p["yandex_enabled"]:
            self.search_settings.public()  # Resolve current credentials before capturing gateway.
            gateway = self.search_settings.gateway_snapshot()
            if not self.search_settings.enabled() or gateway is None:
                raise ConfigurationError("Настройте и включите поиск Яндекса")
        snapshot: MeasurementSnapshot = {
            "project": p,
            "connections": [
                cast(ConnectionSnapshot, {k: v for k, v in asdict(c).items() if v is not None})
                for c in snapshots
            ],
            "classifier": {
                "endpoint": client.endpoint,
                "model": client.model,
                "prompt_version": PROMPT_VERSION,
            },
            "yandex": {"region": p["yandex_region"], "mode": "async",
                       "depth": p.get("yandex_depth", 10)}
            if gateway
            else None,
            "metric_version": "project-metrics-v2",
        }
        count = len(p["queries"]) * len(snapshots)
        estimate: Estimate = {
            "model_calls": count,
            "sentiment_calls": count,
            "search_calls": len(p["queries"]) if gateway else 0,
        }

        return snapshot, estimate

    def wake_queue(self) -> None:
        self._queue_wakeup.set()

    async def start(self, project_id: str) -> MeasurementStarted:
        if self._pause.is_set():
            raise ConfigurationError("Движок замеров останавливается")
        project = await run_db(self.projects.get, project_id)
        snapshot, estimate = await run_db(self.prepare_start, project)

        async def interrupt_created(measurement_id: str) -> None:
            await run_db(self.repository.finish, measurement_id, "interrupted")

        id = await run_db(
            self.repository.create,
            project_id,
            snapshot,
            estimate,
            "queued",
            on_cancel=interrupt_created,
        )
        # Persist first; after admission, the durable queue owns the job.
        self._queue_wakeup.set()
        await self._dispatch()
        return {
            "id": id,
            "project_id": project_id,
            "status": (await run_db(self.repository.progress, id))["status"],
            "estimate": estimate,
        }

    def _schedule(self, id, providers, classifier, gateway, *, recovery=None):
        event = asyncio.Event()
        self.events[id] = event
        if self._pause.is_set():
            event.set()
        task = asyncio.create_task(
            self.worker.run(id, event, providers, classifier, gateway,
                            recovery=recovery, pause_event=self._pause)
        )
        self.tasks[id] = task

        def finished(done: asyncio.Task[None]) -> None:
            if not done.cancelled():
                done.exception()  # Consume failures even if storage became unavailable.
            self.tasks.pop(id, None)
            self.events.pop(id, None)
            self._queue_wakeup.set()

        task.add_done_callback(finished)

    def progress(self, id: str) -> MeasurementProgress:
        return self.repository.progress(id)

    def get(self, id: str) -> MeasurementReport:
        return self.repository.get(id)

    def list_page(
        self,
        project_id: str,
        cursor: str | None = None,
        limit: int = 20,
    ) -> Page[MeasurementReport]:
        self.projects.get(project_id)
        return self.repository.list_page(project_id, cursor, limit)

    def rows_page(
        self,
        id: str,
        kind: str,
        cursor: str | None = None,
        limit: int = 50,
    ) -> RowsPage:
        return self.repository.rows_page(id, kind, cursor, limit)

    async def cancel(self, id: str) -> MeasurementReport:
        # Task state belongs to this event loop, not a FastAPI sync handler.
        async def signal(_result: MeasurementReport) -> None:
            event = self.events.get(id)
            if event is not None:
                event.set()
                # The durable cancelled state is committed before signalling.
                task = self.tasks.get(id)
                if task is not None and not task.done():
                    task.cancel()

        result = await run_db(self.repository.cancel, id, on_cancel=signal)
        await signal(result)
        self._queue_wakeup.set()
        return result

    def delete(self, id: str) -> None:
        self.repository.delete(id)

    async def close(self) -> None:
        self._pause.set()
        self._queue_wakeup.set()
        for event in self.events.values():
            event.set()
        if self._queue_task is not None:
            await self._queue_task
            self._queue_task = None
        # Do not release ownership while a direct start is claiming a job.
        async with self._dispatch_lock:
            pass
        tasks = list(self.tasks.values())
        # Enter worker finally blocks before cancelling newly scheduled tasks.
        await asyncio.sleep(0)
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        # Leave running rows durable for restart; never turn pending into sent.
        await self.worker.drain()
        if self._engine_lock is not None:
            lock, self._engine_lock = self._engine_lock, None
            await run_db(lock.close)
