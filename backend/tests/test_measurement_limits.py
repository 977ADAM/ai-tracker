"""Cross-measurement admission, cancellation and timeout without real API calls."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.service.measurement_limits import MeasurementLimits
from tests.legacy import measurement_worker
from tests.legacy.measurement_worker import MeasurementWorker
from tests.test_parallel_measurements import Classifier, Repository, wait_thread


class Calls:
    def __init__(self):
        self.lock = threading.Lock()
        self.release = threading.Event()
        self.active = self.peak = 0
        self.by_id = {}
        self.peaks = {}

    def enter(self, key):
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            n = self.by_id[key] = self.by_id.get(key, 0) + 1
            self.peaks[key] = max(n, self.peaks.get(key, 0))

    def leave(self, key):
        with self.lock:
            self.active -= 1
            self.by_id[key] -= 1


class Provider:
    def __init__(self, key, calls):
        self.key, self.calls = key, calls
        self.entered, self.closed = threading.Event(), threading.Event()
        self.count = 0

    def answer(self, text):
        self.count += 1
        self.calls.enter(self.key)
        self.entered.set()
        try:
            assert self.calls.release.wait(5)
            return SimpleNamespace(text=text)
        finally:
            self.calls.leave(self.key)

    def close(self):
        self.closed.set()


async def until(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(.001)


def start(limits, providers, cancel=None, classifier=None, gateway=None):
    repo = Repository(queries=1)
    worker = MeasurementWorker(repo, limits=limits)
    task = asyncio.create_task(worker.run(
        'm', cancel or asyncio.Event(), providers, classifier or Classifier(), gateway
    ))
    return repo, task


def test_global_and_per_connection_across_measurements():
    async def scenario():
        limits = MeasurementLimits(models=3, per_connection=2)
        calls = Calls()
        providers = [Provider(k, calls) for k in ['a', 'a', 'a', 'b', 'c']]
        runs = [start(limits, {p.key: p}) for p in providers]
        try:
            await until(lambda: calls.active == 3)
            assert calls.by_id.get('a', 0) <= 2
            assert calls.by_id.get('b', 0) + calls.by_id.get('c', 0) >= 1
        finally:
            calls.release.set()
            await asyncio.gather(*(task for _, task in runs))
        assert calls.peak == 3 and calls.peaks['a'] <= 2
        assert all(p.count == 1 and p.closed.is_set() for p in providers)
        assert all(repo.events[-1] == ('finish', 'completed') for repo, _ in runs)

    asyncio.run(scenario())


@pytest.mark.parametrize('hard_cancel', [False, True])
def test_cancel_while_waiting_does_not_mark_sent(hard_cancel):
    async def scenario():
        limits = MeasurementLimits(models=1)
        calls = Calls()
        a, b = Provider('a', calls), Provider('b', calls)
        _, first = start(limits, {'a': a})
        await wait_thread(a.entered)
        stop = asyncio.Event()
        repo, second = start(limits, {'b': b}, cancel=stop)
        try:
            await asyncio.sleep(.02)
            if hard_cancel:
                second.cancel()
            else:
                stop.set()
            await asyncio.wait_for(second, 1)
            assert not repo.sent and not b.count and b.closed.is_set()
        finally:
            calls.release.set()
            await first
        c = Provider('c', calls)
        _, third = start(limits, {'c': c})
        await third
        assert c.count == 1

    asyncio.run(scenario())


@pytest.mark.parametrize('hard_cancel', [False, True])
def test_active_thread_keeps_global_slot_after_interrupt(monkeypatch, hard_cancel):
    monkeypatch.setattr(measurement_worker, 'MODEL_TIMEOUT_SECONDS', .06)

    async def scenario():
        limits = MeasurementLimits(models=1)
        calls = Calls()
        a, b = Provider('a', calls), Provider('b', calls)
        repo1, first = start(limits, {'a': a})
        try:
            await wait_thread(a.entered)
            if hard_cancel:
                first.cancel()
            await first
            assert repo1.events[-1] == ('finish', 'interrupted' if hard_cancel else 'completed')
            assert not a.closed.is_set()
            repo2, second = start(limits, {'b': b})
            await asyncio.sleep(.12)
            assert not b.count and not repo2.sent
        finally:
            calls.release.set()
        await second
        assert calls.peak == 1 and b.count == 1
        assert a.closed.is_set() and b.closed.is_set()

    asyncio.run(scenario())


def test_independent_sentiment_and_search_limits():
    async def scenario():
        limits = MeasurementLimits(models=5, sentiment=2, search=1)
        calls = Calls()
        calls.release.set()
        sentiment_ready, search_ready = asyncio.Event(), asyncio.Event()
        sentiment_release, search_release = asyncio.Event(), asyncio.Event()
        active = {'sentiment': 0, 'search': 0}
        peaks = active.copy()

        class SlowClassifier:
            async def classify(self, brand, text):
                active['sentiment'] += 1
                peaks['sentiment'] = max(peaks['sentiment'], active['sentiment'])
                if active['sentiment'] == 2:
                    sentiment_ready.set()
                try:
                    await sentiment_release.wait()
                    return object()
                finally:
                    active['sentiment'] -= 1

        class Gateway:
            async def submit(self, text, region):
                active['search'] += 1
                peaks['search'] = max(peaks['search'], active['search'])
                search_ready.set()
                return text

            async def result(self, operation):
                await search_release.wait()
                active['search'] -= 1
                return []

        runs = [start(limits, {str(i): Provider(str(i), calls)},
                      classifier=SlowClassifier(), gateway=Gateway()) for i in range(4)]
        # A search-only fake run proves search can proceed despite saturated sentiment.
        runs.append(start(limits, {}, gateway=Gateway()))
        try:
            await asyncio.wait_for(sentiment_ready.wait(), 3)
            await asyncio.wait_for(search_ready.wait(), 3)
            assert active == {'sentiment': 2, 'search': 1}
            assert sum(p[0] == 'sent' and p[1] == 'sentiment' for repo, _ in runs for p in repo.events) == 2
            sentiment_release.set()
            await until(lambda: sum(p[0] == 'sentiment' for repo, _ in runs for p in repo.events) == 4)
            assert sum(p[0] == 'sent' and p[1] == 'search' for repo, _ in runs for p in repo.events) == 1
        finally:
            sentiment_release.set()
            search_release.set()
            await asyncio.gather(*(task for _, task in runs))
        assert peaks == {'sentiment': 2, 'search': 1}

    asyncio.run(scenario())


@pytest.mark.parametrize('raw,expected', [('1', 1), ('16', 16), ('17', 5), ('0', 5), ('bad', 5)])
def test_env_limits(raw, expected):
    s = Settings.from_env({'AI_TRACKER_MEASUREMENT_GLOBAL_MODELS': raw})
    assert s.measurement_global_models == expected
    assert (s.measurement_per_connection, s.measurement_global_sentiment, s.measurement_global_search) == (2, 3, 2)
