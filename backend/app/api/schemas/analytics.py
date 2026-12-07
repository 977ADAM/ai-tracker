"""Public, read-only analytics contracts. Shares are fractions, deltas are pp."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

Key = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
FilterText = Annotated[str, Field(min_length=1, max_length=512)]
DateText = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]


class AnalyticsQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: DateText | None = None
    end_date: DateText | None = None
    series_key: FilterText | None = None
    complete_only: bool = True
    connection_id: FilterText | None = None
    model_key: Key | None = None
    group: FilterText | None = None
    category: FilterText | None = None
    model_keys: list[Key] = Field(default_factory=list, max_length=50)
    groups: list[FilterText] = Field(default_factory=list, max_length=50)

    @field_validator("complete_only", mode="before")
    @classmethod
    def boolean_query(cls, value):
        if isinstance(value, bool):
            return value
        if value in ("true", "false"):
            return value == "true"
        raise ValueError("Expected true or false")

    @field_validator("series_key", "connection_id", "group", "category")
    @classmethod
    def nonblank(cls, value):
        if value is not None and not value.strip():
            raise ValueError("Blank filter")
        return value

    @model_validator(mode="after")
    def validate_period(self):
        for singular, values in ((self.model_key, self.model_keys), (self.group, self.groups)):
            if (singular is not None and values) or len(set(values)) != len(values) or any(not v.strip() for v in values):
                raise ValueError("Invalid multiple filter")
        if (self.start_date is None) != (self.end_date is None):
            raise ValueError("Specify both dates")
        start, end = self.dates()
        if not 0 <= (end - start).days < 366 or end == date.max:
            raise ValueError("Invalid report period (maximum 366 days)")
        return self

    def dates(self, today: date | None = None) -> tuple[date, date]:
        if self.start_date is not None and self.end_date is not None:
            return date.fromisoformat(self.start_date), date.fromisoformat(self.end_date)
        end = today if today is not None else datetime.now(UTC).date()
        return end - timedelta(days=29), end


class AnalyticsSeriesItem(BaseModel):
    series_key: str
    measurement_count: int
    completed_count: int
    first_created_at: str
    last_created_at: str
    last_completed_at: str | None


class AnalyticsSeriesResponse(BaseModel):
    project_id: str
    items: list[AnalyticsSeriesItem]


class AnalyticsPeriod(BaseModel):
    start_date: date
    end_date: date
    timezone: Literal["UTC"]


class AnalyticsFilters(BaseModel):
    complete_only: bool
    connection_id: str | None
    model_key: str | None
    group: str | None
    category: str | None
    include_sources: bool
    model_keys: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)


class AnalyticsMeasurements(BaseModel):
    total: int
    included: int
    excluded: int
    excluded_incomplete: int
    excluded_sample: int


class AnalyticsMetadata(BaseModel):
    project_id: str
    metric_version: str
    analytics_version: str
    series_key: str | None
    period: AnalyticsPeriod
    filters: AnalyticsFilters
    measurements: AnalyticsMeasurements
    warnings: list[str]


class AnalyticsSentiment(BaseModel):
    positive: int
    neutral: int
    negative: int
    unknown: int


class AnalyticsShare(BaseModel):
    successes: int
    denominator: int
    share: float | None


class AnalyticsPositions(BaseModel):
    first: AnalyticsShare
    early: AnalyticsShare
    late: AnalyticsShare
    absent: AnalyticsShare
    ahead: AnalyticsShare


class VisibilityMetrics(BaseModel):
    planned_answers: int
    successful_answers: int
    brand_mentions: int
    visibility: float | None
    coverage: float | None
    sentiment: AnalyticsSentiment
    positive_sentiment: float | None


class DetailedMetrics(VisibilityMetrics):
    citation_rate: float | None
    citation: AnalyticsShare
    position: AnalyticsPositions


class AnalyticsMetrics(DetailedMetrics):
    share_of_voice: float | None
    share_of_voice_denominator: int


class AnalyticsCost(BaseModel):
    status: Literal["recorded", "partial", "unavailable"]
    known_cost_usd: Decimal | None
    cost_usd: Decimal | None
    cost_per_mention_usd: Decimal | None
    attempts: int
    priced_attempts: int
    unknown_attempts: int
    unpriced_attempts: int
    started_attempts: int
    missing_measurements: int
    missing_success_records: int

    @field_serializer("known_cost_usd", "cost_usd", "cost_per_mention_usd")
    def exact_decimal(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None


class AnalyticsModel(DetailedMetrics):
    model_key: str
    connection_id: str
    name: str
    kind: str
    model: str
    answer_mode: str


class AnalyticsCompetitor(BaseModel):
    brand: str
    site_url: str
    successful_answers: int
    brand_mentions: int
    visibility: float | None
    share_of_voice: float | None
    competitive_gap_pp: float | None


class AnalyticsPrompt(VisibilityMetrics):
    text: str
    category: str | None
    group: str | None


class AnalyticsGroup(VisibilityMetrics):
    name: str


class AnalyticsSource(BaseModel):
    domain: str
    answers: int
    citations: int


class AnalyticsSearch(BaseModel):
    brand: str
    site_url: str
    is_project_site: bool
    successful: int
    found: int
    visibility: float | None
    average_position: float | None


class AnalyticsPoint(BaseModel):
    measurement_id: str
    created_at: str
    status: Literal["completed", "failed", "cancelled", "interrupted"]
    complete: bool
    metrics: AnalyticsMetrics
    models: list[AnalyticsModel]
    competitors: list[AnalyticsCompetitor]
    cost: AnalyticsCost | None
    previous_id: str | None
    visibility_delta_pp: float | None
    citation_delta_pp: float | None
    positive_sentiment_delta_pp: float | None
    comparison_reason: str | None


class AnalyticsOverview(AnalyticsMetadata):
    metrics: AnalyticsMetrics
    cost: AnalyticsCost | None


class AnalyticsTimeline(AnalyticsMetadata):
    timeline: list[AnalyticsPoint]


class AnalyticsModels(AnalyticsMetadata):
    models: list[AnalyticsModel]


class AnalyticsCompetitors(AnalyticsMetadata):
    competitors: list[AnalyticsCompetitor]


class AnalyticsPrompts(AnalyticsMetadata):
    prompts: list[AnalyticsPrompt]
    groups: list[AnalyticsGroup]


class AnalyticsSources(AnalyticsMetadata):
    sources: list[AnalyticsSource]


class AnalyticsSearchResponse(AnalyticsMetadata):
    search: list[AnalyticsSearch]


class AnalyticsExportQuery(AnalyticsQuery):
    format: Literal['csv', 'xlsx']


class AnalyticsExportReport(AnalyticsOverview, AnalyticsTimeline, AnalyticsModels,
                            AnalyticsCompetitors, AnalyticsPrompts, AnalyticsSources,
                            AnalyticsSearchResponse):
    """Union of the existing public projections, for one export calculation."""


class AnalyticsDashboardReport(AnalyticsExportReport):
    """All dashboard sections and filter options in one consistent response."""
    series: list[AnalyticsSeriesItem]
    option_models: list[AnalyticsModel]
    option_prompts: list[AnalyticsPrompt]
    option_error: str | None
    sample_signature: str | None = None
    average_mention_paragraph: float | None = None
    mention_paragraph_count: int = 0
    mention_paragraph_timeline: list[float | None] = Field(default_factory=list)
