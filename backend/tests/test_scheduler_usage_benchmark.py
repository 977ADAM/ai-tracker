"""Exercise the synthetic clients and financial assertions without a server."""

import asyncio
from collections import Counter
from dataclasses import asdict
from decimal import Decimal

import pytest

from app.domain.measurement_recovery import RecoveryPlan
from app.domain.pricing import calculate_cost
from app.domain.seo_answer import SeoConnectionSnapshot
from app.integrations.sentiment import LlmSentimentClassifier
from app.service.api_usage import UsageTracker
from app.service.measurement_limits import MeasurementLimits
from tests.engine_benchmark import snapshot
from tests.legacy.measurement_worker import MeasurementWorker
from tests.scheduler_usage_benchmark import (
    HOST,
    MeteredSynthetic,
    expected_totals,
    rates,
    validate_ledger,
)
from tests.test_api_usage import Ledger
from tests.test_parallel_measurements import Repository


def test_expected_default_financial_totals():
    assert expected_totals(50, 20, 3) == {
        "attempts": 7000, "cost_usd": Decimal("17.6"), "input_tokens": 3300000,
        "output_tokens": 1650000, "total_tokens": 4950000, "cached_tokens": 900000,
        "cache_creation_tokens": 300000, "reasoning_tokens": 600000, "search_calls": 1000,
    }


@pytest.mark.parametrize("metered", [True, False])
def test_metered_synthetic_worker(metered):
    async def scenario():
        saved = snapshot("metered-unit", 2, 2)
        fixture = MeteredSynthetic(0.005)
        ledger = Ledger()
        models = saved["project"]["connection_ids"]
        providers = {c["connection_id"]: fixture.provider(SeoConnectionSnapshot(**c), "unused")
                     for c in saved["connections"]}
        repo = Repository(2)
        plan = RecoveryPlan(snapshot=saved, pending_models=frozenset((i, m) for i in range(2) for m in models),
                            pending_sentiments={}, pending_search={0: None, 1: None})
        worker = MeasurementWorker(repo, parallel_models=2,
                                   limits=MeasurementLimits(models=2, per_connection=1, sentiment=1, search=1),
                                   usage=UsageTracker(ledger if metered else None))
        await worker.run("unit", asyncio.Event(), providers,
                         LlmSentimentClassifier(fixture.classifier_client()), fixture, recovery=plan)
        assert repo.events[-1] == ("finish", "completed")
        assert fixture.stats()["calls"] == {"model": 4, "sentiment": 4, "search_submit": 2, "search_poll": 2}
        if not metered:
            assert not ledger.rows
            return
        rows = []
        keys = Counter()
        for i in range(2):
            keys["unit", "p", "search_submit", i, None] = 1
            for c in models:
                for op in ("model", "sentiment"):
                    keys["unit", "p", op, i, c] = 1
        for row in ledger.rows.values():
            op, stats = row["operation"], row["stats"]
            tariff = rates(model=op != "search_submit")
            if op == "sentiment":
                tariff |= {"cached_per_million": None, "creation_per_million": None}
            cost = calculate_cost(op, stats, tariff)
            assert row["provider"] == ("searchapi.api.cloud.yandex.net" if op == "search_submit" else HOST)
            rows.append({**asdict(stats), "measurement_id": row["measurement"], "project_id": "p",
                         "query_index": row["query"], "connection_id": row["connection"], "operation": op,
                         "outcome": row["outcome"], "usage_status": stats.status(op), "pricing_id": "v1",
                         "cost_usd": cost, "cost_status": "calculated"})
        expected = expected_totals(1, 2, 2)
        validate_ledger(rows, keys, expected)
        with pytest.raises(RuntimeError, match="duplicate"):
            validate_ledger(rows + rows[:1], keys, expected)
        with pytest.raises(RuntimeError, match="accounting"):
            validate_ledger([rows[0] | {"cost_usd": Decimal(0)}, *rows[1:]], keys, expected)
        with pytest.raises(RuntimeError, match="misattributed"):
            validate_ledger([rows[0] | {"project_id": "wrong"}, *rows[1:]], keys, expected)

    asyncio.run(scenario())
