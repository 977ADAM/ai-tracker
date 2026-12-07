"""Allowlisted project payloads; domain validation owns business limits."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.project_types import (
    Aggregates,
    ClassifierSnapshot,
    Comparison,
    ConnectionLabel,
    ConnectionSnapshot,
    Estimate,
    Progress,
    ProjectSummary,
)
from app.domain.search import SEARCH_DEPTHS, TOP_RESULTS


class ProjectQuerySchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    category: str | None = None
    group: str | None = None


class IdentifiedProjectQuerySchema(ProjectQuerySchema):
    id: str | None = None
    revision: int | None = Field(default=None, ge=1, strict=True)


class CompetitorSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand: str
    site_url: str = ""


class ProjectSearchEngine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["yandex"]
    region: int = Field(default=213, strict=True)
    depth: int = Field(default=TOP_RESULTS, strict=True, json_schema_extra={"enum": SEARCH_DEPTHS})


class ProjectSettingsSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = ""
    brand: str
    site_url: str
    include_subdomains: bool = True
    brand_description: str = ""
    brand_aliases: list[str] = []
    competitors: list[CompetitorSchema] = []
    queries: list[IdentifiedProjectQuerySchema] = []
    search_engines: list[ProjectSearchEngine] = Field(default_factory=list, max_length=1)


class ProjectConnectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connection_id: str
    name: str | None = Field(default=None, description="Display name from the response, ignored on write.")


class ProjectRequest(ProjectSettingsSchema):
    connections: list[ProjectConnectionRequest] = Field(default_factory=list)

    def to_settings(self) -> dict:
        settings = self.model_dump(exclude={"search_engines", "connections", "expected_revision"})
        settings["connection_ids"] = [connection.connection_id for connection in self.connections]
        engine = next(iter(self.search_engines), None)
        settings["yandex_enabled"] = engine is not None
        if engine is not None:
            settings.update(yandex_region=engine.region, yandex_depth=engine.depth)
        return settings


class ProjectUpdateRequest(ProjectRequest):
    expected_revision: int | None = Field(default=None, strict=True, ge=1)


class ProjectResponse(ProjectSettingsSchema):
    model_config = ConfigDict(extra="ignore")
    id: str
    revision: int
    created_at: str
    updated_at: str
    connections: list[ConnectionLabel]


class MeasurementSearchEngine(ProjectSearchEngine):
    mode: str


class MeasurementSnapshotResponse(BaseModel):
    project: ProjectSettingsSchema
    connections: list[ConnectionSnapshot]
    classifier: ClassifierSnapshot
    search_engines: list[MeasurementSearchEngine]
    metric_version: str


class MeasurementReportResponse(BaseModel):
    id: str
    project_id: str
    series_key: str
    status: str
    created_at: str
    finished_at: str | None
    estimate: Estimate
    incomplete: bool
    progress: Progress
    aggregates: Aggregates
    comparison: Comparison
    snapshot: MeasurementSnapshotResponse


class MeasurementHistoryResponse(BaseModel):
    items: list[MeasurementReportResponse]
    cursor: str | None


class ProjectListResponse(BaseModel):
    items: list[ProjectSummary]
    cursor: str | None
