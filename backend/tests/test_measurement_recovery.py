"""Restart and shutdown tests without paid API calls or PostgreSQL."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.domain.measurement_recovery import RecoveryPlan
from app.domain.models import Connection
from app.domain.sentiment import PROMPT_VERSION
from tests.legacy.measurement_worker import MeasurementWorker
from tests.legacy.measurements import MeasurementService
from tests.test_parallel_measurements import Repository, wait_thread


def recovery_plan(*, models=(), sentiments=None, search=None):
    return RecoveryPlan(
        snapshot={
            "project": {"brand": "b", "queries": [{"text": str(i)} for i in range(3)]},
            "connections": [{"connection_id": "p", "name": "P", "kind": "openai",
                             "endpoint": "https://example.com", "model": "model",
                             "answer_mode": "text", "thinking_disabled": False}],
            "classifier": {"endpoint": "https://example.com", "model": "judge",
                           "prompt_version": PROMPT_VERSION},
        },
        pending_models=frozenset(models), pending_sentiments=sentiments or {},
        pending_search=search or {},
    )


def test_resume_only_pending_model_and_saved_answer_sentiment_and_search():
    async def scenario():
        repo = Repository(3)
        plan = recovery_plan(models=[(2, "p")], sentiments={(1, "p"): "saved"},
                             search={0: "existing-operation", 2: None})
        calls = []

        class Provider:
            def answer(self, text):
                calls.append(("answer", text))
                return SimpleNamespace(text="new")

            def close(self):
                calls.append(("close",))

        class Classifier:
            async def classify(self, brand, text):
                calls.append(("sentiment", text))
                return object()

        class Gateway:
            async def submit(self, text, region):
                calls.append(("submit", text))
                return "new-operation"

            async def result(self, operation):
                calls.append(("poll", operation))
                return []

        await MeasurementWorker(repo).run("m", asyncio.Event(), {"p": Provider()},
                                          Classifier(), Gateway(), recovery=plan)
        assert calls == [("poll", "existing-operation"), ("sentiment", "saved"),
                         ("answer", "2"), ("sentiment", "new"), ("submit", "2"),
                         ("poll", "new-operation"), ("close",)]
        assert repo.sent == {("model", (2, "p")), ("sentiment", (1, "p")),
                             ("sentiment", (2, "p")), ("search", 2)}
        assert repo.events[-1] == ("finish", "completed")

    asyncio.run(scenario())


def test_shutdown_leaves_sent_marker_and_drains_thread_before_releasing_lock():
    async def scenario():
        repo = Repository(1)
        entered, release, closed = threading.Event(), threading.Event(), threading.Event()
        class Provider:
            def answer(self, text):
                entered.set()
                assert release.wait(5)
                return SimpleNamespace(text="late")

            def close(self):
                closed.set()

        class Lock:
            def close(self):
                assert closed.is_set()
                repo.record("lock_closed")

        service = MeasurementService(repo, None, None, None, None, None)
        service._engine_lock = Lock()
        service._schedule("m", {"p": Provider()}, None, None)
        await wait_thread(entered)
        shutdown = asyncio.create_task(service.close())
        try:
            async with asyncio.timeout(3):
                while service.tasks:
                    await asyncio.sleep(0.001)
            assert not shutdown.done()
            assert repo.events == [("sent", "model", (0, "p"))]
        finally:
            release.set()
        await shutdown
        assert repo.events == [("sent", "model", (0, "p")), ("lock_closed",)]
        assert closed.is_set()

    asyncio.run(scenario())


@pytest.mark.parametrize("changed", [False, True])
def test_startup_uses_saved_snapshot_and_rejects_changed_provider(changed):
    async def scenario():
        repo = Repository(3)
        plan = recovery_plan(models=[(2, "p")])
        lock = SimpleNamespace(close=lambda: repo.record("unlock"))
        repo.acquire_engine_lock = lambda: (repo.record("lock"), lock)[1]
        repo.requeue_running = lambda: None
        repo.recovery_ids = lambda: (repo.record("ids"), [] if any(e[0] == "finish" for e in repo.events) else ["m"])[1]
        repo.prepare_recovery = lambda id: (repo.record("prepare", id), plan)[1]
        current = Connection(
            "p", "P", "openai", "changed" if changed else "model", endpoint="https://example.com",
        )
        created = []

        class Provider:
            def answer(self, text):
                repo.record("answer_call", text)
                return SimpleNamespace(text="new")

            def close(self):
                repo.record("close")

        def factory(saved, key):
            created.append((saved.model, key))
            return Provider()

        async def complete(*args):
            raise ValueError("synthetic")

        service = MeasurementService(
            repo, None, SimpleNamespace(resolve=lambda id: (current, "fake")),
            SimpleNamespace(build_client=lambda: SimpleNamespace(endpoint="https://example.com",
                                                                 model="judge", complete=complete)),
            None, factory,
        )
        await service.startup()
        await asyncio.gather(*service.tasks.values())
        await service.close()
        assert repo.events[:3] == [("lock",), ("ids",), ("prepare", "m")]
        if changed:
            assert not created and ("finish", "interrupted") in repo.events
            assert not repo.sent
        else:
            assert created == [("model", "fake")]
            assert ("answer_call", "2") in repo.events
            assert ("finish", "completed") in repo.events
        assert repo.events[-1] == ("unlock",)

    asyncio.run(scenario())


def test_failed_lock_prevents_any_recovery():
    async def scenario():
        repo = Repository()
        def fail():
            raise RuntimeError("locked")
        repo.acquire_engine_lock = fail
        service = MeasurementService(repo, None, None, None, None, None)
        with pytest.raises(RuntimeError, match="locked"):
            await service.startup()
        assert not service.tasks and not repo.events

    asyncio.run(scenario())


def test_sentiment_only_recovery_does_not_create_model_provider():
    async def scenario():
        repo = Repository(3)
        plan = recovery_plan(sentiments={(1, "p"): "stored-answer"})
        calls = []

        class Classifier:
            async def classify(self, brand, text):
                calls.append(text)
                return object()

        await MeasurementWorker(repo).run("m", asyncio.Event(), {"p": None},
                                          Classifier(), recovery=plan)
        assert calls == ["stored-answer"]
        assert repo.sent == {("sentiment", (1, "p"))}
        assert repo.events[-1] == ("finish", "completed")

    asyncio.run(scenario())


def test_recovery_with_no_remaining_work_finishes_without_external_calls():
    async def scenario():
        repo = Repository(3)
        await MeasurementWorker(repo).run("m", asyncio.Event(), {}, None,
                                          recovery=recovery_plan())
        assert repo.events == [("finish", "completed")]
        assert not repo.sent

    asyncio.run(scenario())
