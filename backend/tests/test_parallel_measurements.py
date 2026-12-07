"""Deterministic provider overlap tests; no database or paid API required."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from tests.legacy import measurement_worker
from tests.legacy.measurement_worker import MeasurementWorker


class Repository:
    def __init__(self, queries=2):
        self.queries = queries
        self.events = []
        self.sent = set()
        self.lock = threading.Lock()

    def record(self, *event):
        with self.lock:
            self.events.append(event)

    def get(self, id):
        return {
            "snapshot": {"project": {"brand": "b", "queries": [
                {"text": str(i)} for i in range(self.queries)
            ]}},
            "aggregates": {"successful": 1},
        }

    def mark_sent(self, id, kind, key):
        with self.lock:
            assert (kind, key) not in self.sent
            self.sent.add((kind, key))
            self.events.append(("sent", kind, key))
        return True

    def save_answer(self, id, key, answer, error=None):
        self.record("answer", key, answer is not None)
        return True

    def save_sentiment(self, id, key, sentiment, error=None):
        self.record("sentiment", key, sentiment is not None)
        return True

    def save_search_operation(self, id, key, operation):
        self.record("search_operation", key)
        return True

    def save_search_result(self, id, key, docs, error=None):
        self.record("search_result", key)
        return True

    def finish(self, id, status):
        self.record("finish", status)


class Tracker:
    def __init__(self, repository, target):
        self.repository = repository
        self.target = target
        self.entered = threading.Event()
        self.release = threading.Event()
        self.active = self.peak = 0
        self.lock = threading.Lock()

    def enter(self):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            if self.active == self.target:
                self.entered.set()

    def leave(self):
        with self.lock:
            self.active -= 1


class Provider:
    def __init__(self, name, tracker, *, fail=False):
        self.name, self.tracker, self.fail = name, tracker, fail
        self.calls = []
        self.closed = threading.Event()
        self.close_count = 0
        self.in_call = False

    def answer(self, text):
        assert not self.in_call and not self.closed.is_set()
        self.in_call = True
        self.calls.append(text)
        repo = self.tracker.repository
        assert ("model", (int(text), self.name)) in repo.sent
        repo.record("call", (int(text), self.name))
        self.tracker.enter()
        try:
            assert self.tracker.release.wait(5)
            if self.fail:
                raise ValueError("provider failure")
            return SimpleNamespace(text=text)
        finally:
            self.tracker.leave()
            self.in_call = False

    def close(self):
        assert not self.in_call
        self.close_count += 1
        self.closed.set()


class Classifier:
    async def classify(self, brand, text):
        return object()


async def wait_thread(event):
    async with asyncio.timeout(3):
        while not event.is_set():
            await asyncio.sleep(0.001)


@pytest.mark.parametrize("limit", [1, 2, 3, 5])
def test_exact_overlap_and_all_pairs_once(limit):
    async def scenario():
        repo = Repository()
        tracker = Tracker(repo, limit)
        providers = {str(i): Provider(str(i), tracker) for i in range(5)}
        task = asyncio.create_task(MeasurementWorker(repo, parallel_models=limit).run(
            "m", asyncio.Event(), providers, Classifier()
        ))
        try:
            await wait_thread(tracker.entered)
            assert tracker.active == tracker.peak == limit
        finally:
            tracker.release.set()
        await task
        assert tracker.peak == limit
        assert all(p.calls == ["0", "1"] and p.close_count == 1 for p in providers.values())
        assert len(repo.sent) == 20
        first_next = min(i for i, e in enumerate(repo.events) if e[0] == "call" and e[1][0] == 1)
        assert sum(e[0] == "sentiment" and e[1][0] == 0 for e in repo.events[:first_next]) == 5
        assert repo.events[-1] == ("finish", "completed")

    asyncio.run(scenario())


def test_failure_isolated_and_search_waits_for_current_group():
    async def scenario():
        repo = Repository()
        tracker = Tracker(repo, 2)
        tracker.release.set()
        providers = {"a": Provider("a", tracker, fail=True), "b": Provider("b", tracker)}

        class Gateway:
            async def submit(self, text, region):
                i = int(text)
                assert ("answer", (i, "a"), False) in repo.events
                assert ("sentiment", (i, "b"), True) in repo.events
                return text

            async def result(self, operation):
                return []

        await MeasurementWorker(repo).run("m", asyncio.Event(), providers, Classifier(), Gateway())
        assert all(p.calls == ["0", "1"] for p in providers.values())
        assert len([e for e in repo.events if e[0] == "search_result"]) == 2
        assert repo.events[-1] == ("finish", "completed")

    asyncio.run(scenario())


@pytest.mark.parametrize("hard_cancel", [False, True])
def test_cancel_stops_waiting_models_and_future_queries(hard_cancel):
    async def scenario():
        repo = Repository()
        tracker = Tracker(repo, 2)
        providers = {str(i): Provider(str(i), tracker) for i in range(5)}
        event = asyncio.Event()
        task = asyncio.create_task(MeasurementWorker(repo, parallel_models=2).run(
            "m", event, providers, Classifier()
        ))
        try:
            await wait_thread(tracker.entered)
            event.set()
            if hard_cancel:
                task.cancel()
                await task
                assert not any(p.closed.is_set() for p in providers.values() if p.calls)
                assert repo.events[-1] == ("finish", "interrupted")
        finally:
            tracker.release.set()
        await task
        for p in providers.values():
            await wait_thread(p.closed)
        assert sum(len(p.calls) for p in providers.values()) == 2
        assert all(p.close_count == 1 for p in providers.values())
        assert not any(e[0] == "sentiment" for e in repo.events)

    asyncio.run(scenario())


def test_timeout_does_not_retry_or_close_active_client(monkeypatch):
    monkeypatch.setattr(measurement_worker, "MODEL_TIMEOUT_SECONDS", 0.05)

    async def scenario():
        repo = Repository()
        tracker = Tracker(repo, 1)
        providers = {str(i): Provider(str(i), tracker) for i in range(3)}
        task = asyncio.create_task(MeasurementWorker(repo, parallel_models=1).run(
            "m", asyncio.Event(), providers, Classifier()
        ))
        try:
            await wait_thread(tracker.entered)
            await task
            assert repo.events[-1] == ("finish", "completed")  # fake repository reports one success
            assert all(p.calls == ["0"] for p in providers.values())
            assert all(not p.closed.is_set() for p in providers.values())
            assert all(("answer", (1, key), False) in repo.events for key in providers)
        finally:
            tracker.release.set()
        for p in providers.values():
            await wait_thread(p.closed)
        assert all(p.close_count == 1 for p in providers.values())

    asyncio.run(scenario())


@pytest.mark.parametrize("raw,expected", [(None, 3), ("1", 1), ("5", 5), ("0", 3), ("6", 3), ("x", 3)])
def test_parallel_setting(raw, expected):
    env = {} if raw is None else {"AI_TRACKER_MEASUREMENT_PARALLEL_MODELS": raw}
    assert Settings.from_env(env).measurement_parallel_models == expected


def test_repository_failure_blocks_queued_calls():
    async def scenario():
        repo = Repository()
        tracker = Tracker(repo, 1)
        tracker.release.set()
        providers = {str(i): Provider(str(i), tracker) for i in range(3)}

        def fail_write(*args):
            raise RuntimeError("write failed")

        repo.save_answer = fail_write
        await MeasurementWorker(repo, parallel_models=1).run(
            "m", asyncio.Event(), providers, Classifier()
        )
        assert providers["0"].calls == ["0"]
        assert all(not p.calls for p in list(providers.values())[1:])
        assert repo.events[-1] == ("finish", "failed")
        assert all(p.close_count == 1 for p in providers.values())

    asyncio.run(scenario())
