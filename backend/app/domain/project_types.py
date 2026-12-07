"""Static contracts for project and measurement data, not runtime validators.

Persisted JSON is still read by the repositories. Optional legacy fields stay
optional; the HTTP/BFF validation and metric versions are unchanged.
"""

from typing import Literal, NotRequired, TypedDict


class ProjectQuery(TypedDict):
    id: NotRequired[str]
    revision: NotRequired[int]
    text: str
    category: NotRequired[str | None]
    group: NotRequired[str | None]


class Competitor(TypedDict):
    brand: str
    site_url: str


class ProjectSettings(TypedDict):
    name: str
    brand: str
    site_url: str
    include_subdomains: NotRequired[bool]
    brand_description: NotRequired[str]
    brand_aliases: NotRequired[list[str]]
    competitors: list[Competitor]
    queries: list[ProjectQuery]
    connection_ids: list[str]
    yandex_enabled: bool
    yandex_region: NotRequired[int]
    yandex_depth: NotRequired[int]


class ProjectRecord(ProjectSettings):
    id: str
    revision: int
    created_at: str
    updated_at: str


class ProjectListRecord(TypedDict):
    id: str
    name: str
    brand: str
    site_url: str
    connection_ids: list[str]
    created_at: str


class Page[T](TypedDict):
    items: list[T]
    cursor: str | None


class Progress(TypedDict):
    model_done: int
    model_total: int
    sentiment_done: int
    sentiment_total: int
    search_done: int
    search_total: int


class MeasurementProgress(TypedDict):
    id: str
    status: str
    progress: Progress


class SentimentDelta(TypedDict):
    positive: int
    neutral: int
    negative: int


class SentimentCounts(SentimentDelta):
    unknown: int


class Visibility(TypedDict):
    successful: int
    mentioned: int
    visibility: float | None
    sentiment: SentimentCounts


class MetricValue(TypedDict):
    denominator: int
    successes: int
    share: float | None
    average_position: float | None


class ModelMetric(Visibility):
    connection_id: str
    name: str
    planned: int
    position: dict[str, MetricValue]
    citation: MetricValue


class QueryMetric(Visibility, ProjectQuery):
    pass


class GroupMetric(Visibility):
    name: str


class CompetitorMetric(Competitor):
    successful: int
    mentioned: int
    visibility: float | None


class SourceMetric(TypedDict):
    domain: str
    answers: int
    citations: int


class SearchMetric(Competitor):
    successful: int
    found: int
    visibility: float | None
    average_position: float | None


class Aggregates(Visibility):
    planned: int
    models: list[ModelMetric]
    queries: list[QueryMetric]
    groups: NotRequired[list[GroupMetric]]
    sources: list[SourceMetric]
    competitors: list[CompetitorMetric]
    model_errors: int
    search_errors: int
    progress: Progress
    search: list[SearchMetric]


class Comparison(TypedDict):
    visibility_delta: float | None
    mentioned_delta: int | None
    sentiment_delta: SentimentDelta | None
    reason: str | None
    previous_id: NotRequired[str]


class SentimentValue(TypedDict):
    label: Literal["positive", "neutral", "negative", "unknown"]
    evidence: NotRequired[str]


class CitationValue(TypedDict):
    url: str
    title: str | None
    cited_text: str | None
    block_index: int
    order: int


class ModelReportRow(TypedDict):
    query_index: int
    connection_id: str
    status: str
    answer: NotRequired[str | None]
    query: NotRequired[str]
    category: NotRequired[str | None]
    group: NotRequired[str | None]
    provider_name: NotRequired[str]
    evidence: NotRequired[dict[str, object] | None]
    brand_mentioned: NotRequired[bool]
    domain_mentioned: NotRequired[bool]
    sentiment_status: NotRequired[str]
    sentiment: NotRequired[SentimentValue | None]
    error: NotRequired[str | None]
    sentiment_error: NotRequired[str | None]
    answer_mode: NotRequired[str]
    citations: NotRequired[list[CitationValue]]
    search_status: NotRequired[str | None]
    search_calls: NotRequired[int | None]
    search_queries: NotRequired[list[str]]
    search_results: NotRequired[list[dict[str, str | None]]]


class SearchDocumentValue(TypedDict):
    url: str
    title: NotRequired[str]


class SearchReportRow(TypedDict):
    status: str
    documents: list[SearchDocumentValue]
    query_index: NotRequired[int]
    query: NotRequired[str]
    error: NotRequired[str | None]


class RowsPage(Page[ModelReportRow | SearchReportRow]):
    kind: str


class ConnectionSnapshot(TypedDict):
    connection_id: str
    name: str
    kind: str
    endpoint: str
    model: str
    answer_mode: str
    thinking_disabled: bool
    provider_id: NotRequired[str]
    folder_id: NotRequired[str]


class ClassifierSnapshot(TypedDict):
    endpoint: str
    model: str
    prompt_version: str


class YandexSnapshot(TypedDict):
    region: int
    mode: str
    depth: NotRequired[int]


class MeasurementSnapshot(TypedDict):
    project: ProjectSettings
    connections: list[ConnectionSnapshot]
    classifier: ClassifierSnapshot
    yandex: YandexSnapshot | None
    metric_version: str


class Estimate(TypedDict):
    model_calls: int
    sentiment_calls: int
    search_calls: int


class MeasurementStarted(TypedDict):
    id: str
    project_id: str
    status: str
    estimate: Estimate


class ComparableMeasurement(TypedDict):
    snapshot: MeasurementSnapshot
    status: str
    aggregates: Aggregates


class MeasurementData(ComparableMeasurement):
    id: str
    project_id: str
    series_key: str
    created_at: str
    finished_at: str | None
    estimate: Estimate
    incomplete: bool
    progress: Progress


class MeasurementDraft(MeasurementData):
    comparison: None


class MeasurementReport(MeasurementData):
    comparison: Comparison


class ConnectionLabel(TypedDict):
    connection_id: str
    name: str


class ProjectSummary(TypedDict):
    id: str
    name: str
    brand: str
    site_url: str
    connections: list[ConnectionLabel]
    active_measurement: MeasurementProgress | None
