"""Validate settings and capture immutable snapshots for prompt execution."""
from dataclasses import asdict
from typing import cast

from app.core.errors import ConfigurationError
from app.domain.project_types import (
    ConnectionSnapshot,
    Estimate,
    MeasurementSnapshot,
    ProjectSettings,
)
from app.domain.sentiment import PROMPT_VERSION
from app.domain.seo_answer import SeoConnectionSnapshot


class PromptPreparation:
    def __init__(self, projects, connections, seo_settings, search_settings):
        self.projects = projects
        self.connections = connections
        self.seo_settings = seo_settings
        self.search_settings = search_settings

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
