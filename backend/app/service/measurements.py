"""Validate configuration once, capture it, then own background measurement tasks."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import asdict
from typing import TYPE_CHECKING, cast

from app.core.errors import ConfigurationError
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
from app.service.measurement_worker import MeasurementWorker

if TYPE_CHECKING:
    from app.db.measurements import MeasurementRepository
    from app.db.projects import ProjectRepository
    from app.service.connections import ConnectionService
    from app.service.search_settings import SearchSettingsService
    from app.service.seo_settings import SeoSettingsService


class MeasurementService:
    def __init__(
        self,
        repository: MeasurementRepository,
        projects: ProjectRepository,
        connections: ConnectionService,
        seo_settings: SeoSettingsService,
        search_settings: SearchSettingsService,
        provider_factory: Callable[[SeoConnectionSnapshot, str], SeoAnswerProvider],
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
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self.events: dict[str, asyncio.Event] = {}

    async def start(self, project_id: str) -> MeasurementStarted:
        project = self.projects.get(project_id)
        # Strip storage metadata without changing the historical snapshot shape.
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
        keys: dict[str, str] = {}
        for id in p["connection_ids"]:
            c = self.connections.require(id)
            key = self.connections.api_key(id)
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
                )
            )
            keys[id] = key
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
            "connections": [cast(ConnectionSnapshot, asdict(c)) for c in snapshots],
            "classifier": {
                "endpoint": client.endpoint,
                "model": client.model,
                "prompt_version": PROMPT_VERSION,
            },
            "yandex": {"region": p["yandex_region"], "mode": "async"}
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
        id = self.repository.create(project_id, snapshot, estimate)
        providers: dict[str, SeoAnswerProvider] = {}
        try:
            for c in snapshots:
                providers[c.connection_id] = self.provider_factory(
                    c, keys[c.connection_id]
                )
        except Exception:  # noqa: BLE001 - adapter setup must not expose credentials
            for provider in providers.values():
                provider.close()
            self.repository.finish(id, "failed")
            raise ConfigurationError("Не удалось подготовить модели замера") from None
        event = asyncio.Event()
        self.events[id] = event
        task = asyncio.create_task(
            MeasurementWorker(self.repository).run(
                id,
                event,
                providers,
                LlmSentimentClassifier(
                    client, p.get("brand_aliases", []), p.get("brand_description", "")
                ),
                gateway,
            )
        )
        self.tasks[id] = task

        def finished(done: asyncio.Task[None]) -> None:
            if not done.cancelled():
                done.exception()  # Consume failures even if storage became unavailable.
            self.tasks.pop(id, None)
            self.events.pop(id, None)

        task.add_done_callback(finished)
        return {
            "id": id,
            "project_id": project_id,
            "status": "running",
            "estimate": estimate,
        }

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

    def cancel(self, id: str) -> MeasurementReport:
        result = self.repository.cancel(id)
        if id in self.events:
            self.events[id].set()
        return result

    def delete(self, id: str) -> None:
        self.repository.delete(id)

    async def close(self) -> None:
        for event in self.events.values():
            event.set()
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
