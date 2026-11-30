"""Pure contract checks, runnable without a PostgreSQL connection."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.api.schemas.usage import UsageReportQuery, UsageTotals

BASE = {"start_date": "2026-01-01", "end_date": "2026-12-31"}


@pytest.mark.parametrize("updates", [
    {"start_date": "2026-02-30"}, {"end_date": "2027-01-03"},
    {"end_date": "2025-12-31"}, {"start_date": "2026-1-01"},
    {"end_date": "9999-12-31", "start_date": "9999-12-30"},
    {"scope": "project"}, {"project_id": "p"}, {"scope": "unassigned", "measurement_id": "m"},
    {"scope": "project", "project_id": ""}, {"scope": "project", "project_id": "x" * 129},
    {"scope": "invalid"}, {"currency": "EUR"}, {"measurement_id": 1},
])
def test_invalid_query(updates):
    with pytest.raises(ValidationError):
        UsageReportQuery.model_validate(BASE | updates)


@pytest.mark.parametrize("updates", [
    {}, {"scope": "project", "project_id": "p", "measurement_id": "m"},
    {"scope": "unassigned"}, {"measurement_id": "m"},
    {"start_date": "2024-01-01", "end_date": "2024-12-31"},
    {"end_date": "2026-01-01"},
])
def test_valid_query(updates):
    value = UsageReportQuery.model_validate(BASE | updates)
    assert value.model_dump()["scope"] == updates.get("scope", "all")


def test_money_and_token_totals_keep_exact_precision_and_nulls():
    totals = UsageTotals(attempts=3, priced_attempts=1, unknown_cost_attempts=1, unpriced_attempts=1,
        started_attempts=1, reported_attempts=1, partial_attempts=1, unknown_usage_attempts=1,
        cost_usd=Decimal("0.000000000001"), input_tokens=Decimal("9007199254740993"),
        output_tokens=0, total_tokens=None, cached_tokens=None, cache_creation_tokens=None,
        reasoning_tokens=None, search_calls=0)
    result = totals.model_dump(mode="json")
    assert result["cost_usd"] == "0.000000000001"
    assert result["input_tokens"] == "9007199254740993"
    assert result["output_tokens"] == "0"
    assert result["total_tokens"] is None
    assert result["cached_tokens"] is None
