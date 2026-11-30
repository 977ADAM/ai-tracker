from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.api.schemas.pricing import PricingRecord, PricingWrite
from app.domain.api_usage import UsageStats
from app.domain.pricing import calculate_cost


def tariff(**overrides):
    return {"input_per_million": Decimal("2"), "output_per_million": Decimal("4"),
            "cached_per_million": None, "creation_per_million": None,
            "search_per_thousand": Decimal(0), **overrides}


@pytest.mark.parametrize("stats, rates, expected", [
    (UsageStats(1000, 500, 1500), {}, "0.004"),
    (UsageStats(1000, 500, 1500, 300, 100, 200),
     {"cached_per_million": Decimal("1"), "creation_per_million": Decimal("3")}, "0.0038"),
    (UsageStats(1000, 500, 1500, search_calls=2), {"search_per_thousand": Decimal("5")}, "0.014"),
    (UsageStats(0, 0, 0), {}, "0"),
    (UsageStats(1, 0, 1), {"input_per_million": Decimal("0.00000050")}, "0.000000000001"),
    (UsageStats(1000, 500, 1500, 300), {"cached_per_million": Decimal("0")}, "0.0034"),
    (UsageStats(1000, 500, 1500), {"cached_per_million": Decimal("1")}, None),
    (UsageStats(1000, 500, 1500), {"creation_per_million": Decimal("3")}, None),
    (UsageStats(1000, 500, 1500, 800, 300), {}, None),
    (UsageStats(1000, 500, 1500), {"search_per_thousand": Decimal("5")}, None),
    (UsageStats(1000, 500, 1500), {"search_per_thousand": None}, None),
    (UsageStats(1000, 500, 1500, search_calls=0), {"search_per_thousand": None}, "0.004"),
    (UsageStats(1000, 500, 1500, search_calls=1), {"search_per_thousand": None}, None),
    (UsageStats(input_tokens=1000), {}, None),
    (UsageStats(1000, 500, 1499), {}, None),
])
def test_cost(stats, rates, expected):
    assert calculate_cost("model", stats, tariff(**rates)) == (Decimal(expected) if expected is not None else None)


def test_search_and_unknown_tariff():
    rate = tariff(search_per_thousand=Decimal("3.5"))
    assert calculate_cost("search_submit", UsageStats(search_calls=1), rate) == Decimal("0.0035")
    assert calculate_cost("search_submit", UsageStats(), rate) is None
    assert calculate_cost("search_submit", UsageStats(), tariff()) is None
    assert calculate_cost("model", UsageStats(1, 1, 2), None) is None


BASE = {"provider": "api.example.com", "model": "model", "expected_revision": 0,
        "input_per_million": "1.50", "output_per_million": "2", "search_per_thousand": "0"}


@pytest.mark.parametrize("changes", [
    {"provider": "https://example.com"}, {"provider": "user@host"}, {"model": "model "},
    {"input_per_million": 1.5}, {"input_per_million": "-1"}, {"input_per_million": "1e3"},
    {"input_per_million": "1000001"}, {"input_per_million": "0.000000001"},
    {"output_per_million": None}, {"model": ""}, {"expected_revision": True}, {"currency": "EUR"},
])
def test_bad_prices(changes):
    with pytest.raises(ValidationError):
        PricingWrite.model_validate(BASE | changes)


def test_valid_search_and_decimal_serialization():
    from datetime import UTC, datetime

    assert PricingWrite(provider="searchapi.api.cloud.yandex.net", model="", expected_revision=0,
                        search_per_thousand="1.25").model == ""
    record = PricingRecord(id="id", provider="api.example.com", model="m", revision=1,
                           created_at=datetime.now(UTC), **tariff(search_per_thousand=Decimal("0E-8")))
    assert record.model_dump(mode="json")["search_per_thousand"] == "0.00000000"
