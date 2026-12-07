"""Explicit prompt-first dashboard contract; no synthetic measurement IDs."""
from typing import Literal

from pydantic import BaseModel, Field

from app.api.schemas.analytics import AnalyticsPeriod


class PromptMetrics(BaseModel):
    terminal_results: int
    executed_prompts: int
    executions: int
    successful_answers: int
    brand_mentions: int
    visibility: float | None
    raw_visibility: float | None
    citation_rate: float | None
    citation_eligible_answers: int
    cited_answers: int
    average_mention_paragraph: float | None
    mention_paragraph_count: int
    coverage: float | None
    legacy_results: int


class ModelOption(BaseModel):
    model_key: str
    name: str
    model: str
    connection_id: str


class ModelMetrics(ModelOption, PromptMetrics):
    pass


class DailyModelMetrics(PromptMetrics):
    model_key: str


class DailyMetrics(BaseModel):
    date: str
    metrics: PromptMetrics
    models: list[DailyModelMetrics]


class Delta(BaseModel):
    value: float | None
    reason: Literal['no_eligible_results', 'incompatible_cohort'] | None


class Comparison(BaseModel):
    visibility_delta_pp: Delta
    citation_delta_pp: Delta
    mentions_delta: Delta
    mention_paragraph_delta: Delta


class Options(BaseModel):
    models: list[ModelOption]
    groups: list[str]
    categories: list[str]


class PromptDashboard(BaseModel):
    project_id: str
    analytics_version: Literal['prompt-analytics-v1']
    complete_only: bool
    period: AnalyticsPeriod
    previous_period: AnalyticsPeriod
    metrics: PromptMetrics
    previous_metrics: PromptMetrics
    comparison: Comparison
    models: list[ModelMetrics]
    timeline: list[DailyMetrics]
    options: Options
    warnings: list[str]


class SentimentMetrics(BaseModel):
    positive: int
    neutral: int
    negative: int
    unknown: int
    positive_sentiment: float | None


class DetailedMetrics(PromptMetrics):
    sentiment: SentimentMetrics


class PromptBreakdown(DetailedMetrics):
    prompt_id: str
    revision: int
    text: str
    group: str
    category: str | None


class GroupBreakdown(DetailedMetrics):
    group: str


class ModelBreakdown(ModelOption, DetailedMetrics):
    pass


class CompetitorBreakdown(BaseModel):
    brand: str
    site_url: str
    successful_answers: int
    brand_mentions: int
    visibility: float | None
    raw_visibility: float | None
    competitive_gap_pp: float | None


class SourceCounts(BaseModel):
    answers: int
    citations: int


class DomainSource(SourceCounts):
    domain: str


class PageSource(SourceCounts):
    url: str


class SearchBreakdown(BaseModel):
    brand: str
    site_url: str
    is_project_site: bool
    region: int | None
    depth: int
    include_subdomains: bool
    search_key: str
    terminal_results: int
    successful: int
    found: int
    visibility: float | None
    average_position: float | None


class DetailFilters(BaseModel):
    connection_id: str | None = None
    model_key: str | None = None
    group: str | None = None
    category: str | None = None
    model_keys: list[str] = Field(default_factory=list)
    groups: list[str] = Field(default_factory=list)


class PromptDetails(BaseModel):
    project_id: str
    analytics_version: Literal['prompt-analytics-v1']
    complete_only: bool
    period: AnalyticsPeriod
    filters: DetailFilters
    metrics: PromptMetrics
    sentiment: SentimentMetrics
    prompts: list[PromptBreakdown]
    groups: list[GroupBreakdown]
    models: list[ModelBreakdown]
    competitors: list[CompetitorBreakdown]
    sources: list[DomainSource]
    pages: list[PageSource]
    search: list[SearchBreakdown]
    warnings: list[str]
