"""Project settings and dashboard summaries from saved measurements."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.errors import ConfigurationError
from app.domain.project_types import Page, ProjectRecord, ProjectSummary
from app.domain.projects import normalize_project

if TYPE_CHECKING:
    from app.db.measurements import MeasurementRepository
    from app.db.projects import ProjectRepository
    from app.service.connections import ConnectionService
    from app.service.search_settings import SearchSettingsService


class ProjectService:
    def __init__(
        self,
        repository: ProjectRepository,
        measurements: MeasurementRepository,
        connections: ConnectionService,
        search_settings: SearchSettingsService | None = None,
    ) -> None:
        self.repository, self.measurements, self.connections = (
            repository,
            measurements,
            connections,
        )

        self.search_settings = search_settings

    def _require_search(self) -> None:
        if self.search_settings is None:
            raise ConfigurationError("Настройте и включите поиск Яндекса")
        self.search_settings.public()
        if not self.search_settings.enabled() or self.search_settings.gateway_snapshot() is None:
            raise ConfigurationError("Настройте и включите поиск Яндекса")

    def create(self, payload: object) -> ProjectRecord:
        p = normalize_project(payload)
        for id in p["connection_ids"]:
            self.connections.require(id)
        if p["yandex_enabled"]:
            self._require_search()
        return self.repository.create(p)

    def update(
        self,
        id: str,
        payload: object,
        expected_revision: int | None = None,
    ) -> ProjectRecord:
        p = normalize_project(payload)
        previous = self.repository.get(id)
        for connection_id in p["connection_ids"]:
            if connection_id not in previous.get("connection_ids", []):
                self.connections.require(connection_id)
        if p["yandex_enabled"] and (
            not previous["yandex_enabled"] or previous.get("yandex_depth", 10) != p.get("yandex_depth", 10)
        ):
            self._require_search()
        return self.repository.update(id, p, expected_revision=expected_revision)

    def get(self, id: str) -> ProjectRecord:
        return self.repository.get(id)

    def list_page(self, cursor: str | None = None, limit: int = 20) -> Page[ProjectSummary]:
        result = self.repository.list_page(cursor, limit)
        items = result["items"]
        measurements = self.measurements.dashboard_measurements([p["id"] for p in items])
        names: dict[str, str] = {}
        if any(p["connection_ids"] for p in items):
            for connection in self.connections.all():
                names.setdefault(connection.id, connection.name)
        summaries: list[ProjectSummary] = []
        for p in items:
            reports = measurements.get(p["id"], {})
            summaries.append(
                {
                    **p,
                    "latest_measurement": reports.get("completed"),
                    "active_measurement": reports.get("running") or reports.get("queued"),
                    "connections": [
                        {"connection_id": id, "name": names.get(id, "Удалённая модель")}
                        for id in p["connection_ids"]
                    ],
                }
            )
        return {"items": summaries, "cursor": result["cursor"]}

    def delete(self, id: str) -> None:
        self.repository.delete(id)
