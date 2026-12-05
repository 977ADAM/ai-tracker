"""Provider-cost normalization using the same JSON responses as measurements."""

from decimal import Decimal

import httpx
import pytest

from app.core.errors import ProviderError
from app.domain.api_usage import UsageObservation, observation
from app.domain.pricing import calculate_cost, calculate_search_cost
from app.integrations.provider_catalog import build_catalog_answer_provider

TARIFF = {
    "input_per_million": Decimal(2),
    "output_per_million": Decimal(4),
    "cached_per_million": None,
    "creation_per_million": None,
    "search_per_thousand": Decimal(3),
}


def response_usage(provider, usage, *, search=True, status="completed"):
    model = "grok-4" if provider == "xai" else "perplexity/sonar"
    reported = UsageObservation()
    token = observation.set(reported)
    client = build_catalog_answer_provider(
        provider, model, "secret", None, search,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=(
            '{"status":"' + status + '","output":[{"type":"message","role":"assistant",'
            '"content":[{"type":"output_text","text":"OK"}]}],"usage":' + usage + '}'
        ))),
    )
    try:
        try:
            client.answer("Prompt")
        except ProviderError:
            if status == "completed":
                raise
        return reported.stats
    finally:
        client.close()
        observation.reset(token)


def test_xai_exact_total_overrides_tariff_and_includes_tools():
    stats = response_usage("xai", '{"num_server_side_tools_used":2,"cost_in_usd_ticks":123456789}')
    assert stats.reported_cost_usd == Decimal("0.0123456789")
    assert calculate_cost("model", stats, None) == Decimal("0.0123456789")
    assert calculate_cost("model", stats, TARIFF) == Decimal("0.0123456789")
    assert calculate_search_cost(stats, TARIFF) is None


def test_perplexity_keeps_one_exact_total_and_separate_search_detail():
    stats = response_usage("perplexity", '''{
        "tool_calls_details":{"search_web":{"invocation":1}},
        "cost":{"currency":"USD","tool_calls_cost":0.002500000001,"total_cost":0.007250000001}
    }''')
    assert calculate_cost("model", stats, TARIFF) == Decimal("0.007250000001")
    assert calculate_search_cost(stats, None) == Decimal("0.002500000001")


@pytest.mark.parametrize("price", ["-1", "true", '"0.01"', "1e90", "1e-123456", "NaN"])
def test_malformed_provider_price_stays_unknown(price):
    stats = response_usage("perplexity", '{"cost":{"currency":"USD","total_cost":' + price + '}}', search=False)
    assert stats.reported_cost_usd is None
    assert calculate_cost("model", stats, None) is None


def test_perplexity_tools_cost_must_belong_only_to_search_and_fit_total():
    for usage in (
        """{"cost":{"currency":"USD","total_cost":0.008,"tool_calls_cost":0.009},
            "tool_calls_details":{"search_web":{"invocation":1}}}""",
        """{"cost":{"currency":"USD","total_cost":0.008,"tool_calls_cost":0.004},
            "tool_calls_details":{"search_web":{"invocation":1},"fetch_url":{"invocation":1}}}""",
    ):
        stats = response_usage("perplexity", usage)
        assert stats.reported_cost_usd == Decimal("0.008")
        assert calculate_search_cost(stats, TARIFF) is None


def test_perplexity_rejects_non_usd_and_xai_records_explicit_zero():
    stats = response_usage("perplexity", '{"cost":{"currency":"EUR","total_cost":0.02}}', search=False)
    assert stats.reported_cost_usd is None
    stats = response_usage("xai", '{"num_server_side_tools_used":0,"cost_in_usd_ticks":0}', search=False)
    assert calculate_cost("model", stats, None) == Decimal(0)
    assert calculate_search_cost(stats, None) == Decimal(0)


def test_a_failed_billed_response_still_preserves_reported_total():
    stats = response_usage("xai", '{"cost_in_usd_ticks":158500}', status="failed")
    assert calculate_cost("model", stats, None) == Decimal("0.00001585")
    assert calculate_search_cost(stats, None) is None
