"""Manual USD prices are decimal strings, never binary floats."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

Rate = Annotated[str, Field(pattern=r"^(?:0|[1-9][0-9]{0,6})(?:\.[0-9]{1,8})?$", max_length=16)]


class PricingWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    provider: str = Field(pattern=r"^[a-z0-9][a-z0-9.:-]{0,254}$")
    model: str = Field(max_length=255)
    expected_revision: int = Field(ge=0, le=2147483646)
    input_per_million: Rate | None = None
    output_per_million: Rate | None = None
    cached_per_million: Rate | None = None
    creation_per_million: Rate | None = None
    search_per_thousand: Rate | None = None

    @model_validator(mode="after")
    def valid_rates(self):
        from app.domain.pricing import RATE_FIELDS

        if self.model != self.model.strip() or any(ord(c) < 32 or ord(c) == 127 for c in self.model):
            raise ValueError("Invalid model")
        if any(Decimal(value) > 1_000_000 for name in RATE_FIELDS
               if (value := getattr(self, name)) is not None):
            raise ValueError("Invalid rate")
        if self.model:
            if self.input_per_million is None or self.output_per_million is None:
                raise ValueError("Token prices are required")
        elif self.search_per_thousand is None or any(getattr(self, name) is not None for name in RATE_FIELDS[:-1]):
            raise ValueError("Search-only tariff must contain only search price")
        return self


class PricingRecord(BaseModel):
    id: str
    provider: str
    model: str
    revision: int
    created_at: datetime
    input_per_million: Decimal | None
    output_per_million: Decimal | None
    cached_per_million: Decimal | None
    creation_per_million: Decimal | None
    search_per_thousand: Decimal | None

    @field_serializer("input_per_million", "output_per_million", "cached_per_million",
                      "creation_per_million", "search_per_thousand")
    def serialize_rate(self, value: Decimal | None) -> str | None:
        return format(value, "f") if value is not None else None


class PricingResponse(BaseModel):
    items: list[PricingRecord]
