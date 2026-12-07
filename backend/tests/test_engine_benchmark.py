"""Exercise the synthetic clients with the actual worker without PostgreSQL."""

import asyncio
from collections import Counter
from types import SimpleNamespace

import pytest

from app.domain.measurement_recovery import RecoveryPlan
from app.domain.seo_answer import SeoConnectionSnapshot
from app.integrations.sentiment import LlmSentimentClassifier
from app.service.measurement_limits import MeasurementLimits
from tests.engine_benchmark import Synthetic, answer_text, seed, snapshot
from tests.legacy.measurement_worker import MeasurementWorker
from tests.test_parallel_measurements import Repository


def test_synthetic_clients_and_call_accounting():
    async def scenario():
        saved = snapshot("unit", 2, 3)
        fixture = Synthetic(0.005)
        models = saved["project"]["connection_ids"]
        prompts = [q["text"] for q in saved["project"]["queries"]]
        repo = Repository(2)
        providers = {c["connection_id"]: fixture.provider(SeoConnectionSnapshot(**c), "unused")
                     for c in saved["connections"]}
        plan = RecoveryPlan(snapshot=saved, pending_models=frozenset((i, m) for i in range(2) for m in models),
                            pending_sentiments={}, pending_search={0: None, 1: None})
        worker = MeasurementWorker(repo, parallel_models=2,
                                   limits=MeasurementLimits(models=2, per_connection=1, sentiment=1, search=1))
        await worker.run("unit", asyncio.Event(), providers,
                         LlmSentimentClassifier(fixture.classifier_client()), fixture, recovery=plan)
        expected = Counter({("model", (m, q)): 1 for m in models for q in prompts})
        expected.update({("sentiment", answer_text(m, q)): 1 for m in models for q in prompts})
        expected.update({(kind, q): 1 for kind in ("search_submit", "search_poll") for q in prompts})
        assert fixture.calls == expected
        stats = fixture.stats()
        assert 1 <= stats["peak_model"] <= 2
        assert stats["peak_sentiment"] == stats["peak_search"] == stats["peak_per_connection"] == 1
        assert repo.events[-1] == ("finish", "completed")
        assert sum(event[0] == "answer" and event[2] for event in repo.events if event[0] == "answer") == 6

    asyncio.run(scenario())


def test_seed_uses_distinct_prompt_keys_and_queued_state():
    created = []

    def create(pid, saved, estimate, status):
        assert status == "queued"
        assert estimate == {"model_calls": 6, "sentiment_calls": 6, "search_calls": 2}
        created.append(saved)
        return pid

    repo = SimpleNamespace(create=create)
    projects = SimpleNamespace(create=lambda p: {"id": p["name"]})
    ids, expected = seed(repo, projects, "test", 2, 3, 4)
    assert len(set(ids)) == len(created) == 4
    assert Counter(kind for kind, _ in expected) == {"model": 24, "sentiment": 24, "search_submit": 8, "search_poll": 8}
    assert all(v == 1 for v in expected.values())


def test_duplicate_calls_are_rejected():
    fixture = Synthetic(0)
    for _ in range(2):
        with fixture.call("search_poll", "same"):
            pass
    with pytest.raises(RuntimeError, match="Duplicate"):
        fixture.stats()
