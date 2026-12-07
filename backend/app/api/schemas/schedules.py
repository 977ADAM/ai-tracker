"""Strict schedule API contracts; calendar validation is shared with the engine."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Frequency = Literal["daily", "weekly", "monthly", "interval"]
Outcome = Literal["enqueued", "skipped_active", "skipped_missed", "skipped_budget", "skipped_disabled", "failed"]


class ScheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool = False
    frequency: Frequency
    timezone: str
    time: str
    weekdays: list[int] | None = None
    month_day: int | None = None
    interval_days: int | None = None
    anchor_date: str | None = None


class ScheduleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: int = Field(ge=0, le=2147483647)
    schedule: ScheduleInput


class SchedulePreview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schedule: ScheduleInput
    count: int = Field(default=5, ge=1, le=20)


class ScheduleRecord(ScheduleInput):
    anchor_date: date | None = None
    next_run_at: datetime | None


class ScheduleResponse(BaseModel):
    revision: int
    schedule: ScheduleRecord | None
    scheduler_enabled: bool


class PreviewResponse(BaseModel):
    occurrences: list[datetime]


class ScheduleRun(BaseModel):
    scheduled_for: datetime
    schedule_revision: int
    decided_at: datetime
    outcome: Outcome
    measurement_id: str | None
    batch_id: str | None = None


class ScheduleRunsResponse(BaseModel):
    items: list[ScheduleRun]
    cursor: str | None
