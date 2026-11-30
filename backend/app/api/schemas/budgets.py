"""Exact decimal USD strings for budget settings and status."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

Amount = Annotated[str, Field(pattern=r"^(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,6})?$", max_length=14)]


class BudgetWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: int = Field(ge=0, le=2147483646)
    monthly_limit_usd: Amount | None
    measurement_reserve_usd: Amount | None

    @model_validator(mode="after")
    def valid_budget(self):
        limit, reserve = self.monthly_limit_usd, self.measurement_reserve_usd
        if limit is None and reserve is None:
            return self
        if limit is None or reserve is None or not 0 < Decimal(reserve) <= Decimal(limit) <= 1_000_000:
            raise ValueError("Invalid budget")
        return self


class BudgetResponse(BaseModel):
    revision: int
    monthly_limit_usd: Decimal | None
    measurement_reserve_usd: Decimal | None
    spent_usd: Decimal
    remaining_usd: Decimal | None
    last_measurement_cost_usd: Decimal | None
    unknown_calls: int
    period_start: datetime
    period_end: datetime
    status: Literal["disabled", "unknown", "blocked", "warning", "available"]

    @field_serializer("monthly_limit_usd", "measurement_reserve_usd", "spent_usd", "remaining_usd", "last_measurement_cost_usd")
    def money(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None
