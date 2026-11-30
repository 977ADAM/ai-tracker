"""Bounded, read-only usage report in UTC and exact USD decimal strings."""

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator


class UsageReportQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    start_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    end_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    scope: Literal["all", "project", "unassigned"] = "all"
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    measurement_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_period(self):
        start, end = date.fromisoformat(self.start_date), date.fromisoformat(self.end_date)
        if not 0 <= (end - start).days < 366 or end == date.max:
            raise ValueError("Invalid report period (maximum 366 days)")
        if (self.scope == "project") != (self.project_id is not None):
            raise ValueError("Project scope requires project_id")
        if self.scope == "unassigned" and self.measurement_id is not None:
            raise ValueError("Unassigned usage cannot belong to a measurement")
        return self


class UsageTotals(BaseModel):
    attempts: int
    priced_attempts: int
    unknown_cost_attempts: int
    unpriced_attempts: int
    started_attempts: int
    reported_attempts: int
    partial_attempts: int
    unknown_usage_attempts: int
    cost_usd: Decimal | None
    input_tokens: Decimal | None
    output_tokens: Decimal | None
    total_tokens: Decimal | None
    cached_tokens: Decimal | None
    cache_creation_tokens: Decimal | None
    reasoning_tokens: Decimal | None
    search_calls: Decimal | None

    @field_serializer("cost_usd", "input_tokens", "output_tokens", "total_tokens", "cached_tokens",
                      "cache_creation_tokens", "reasoning_tokens", "search_calls")
    def exact_decimal(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None


class UsageGroup(UsageTotals):
    period: date | None = None
    project_id: str | None = None
    project_name: str | None = None
    provider: str | None = None
    model: str | None = None
    operation: str | None = None
    measurement_id: str | None = None


class UsageBreakdown(BaseModel):
    items: list[UsageGroup]
    total_groups: int


class UsageReport(BaseModel):
    query: UsageReportQuery
    totals: UsageTotals
    daily: UsageBreakdown
    monthly: UsageBreakdown
    projects: UsageBreakdown
    models: UsageBreakdown
    operations: UsageBreakdown
    measurements: UsageBreakdown
