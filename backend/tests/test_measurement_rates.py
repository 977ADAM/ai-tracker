"""Local rolling-minute quotas, without external APIs or PostgreSQL."""

import asyncio
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.measurement_rate_config import MeasurementRateConfig, RatePolicy
from app.service.measurement_limits import MeasurementLimits, RateWindow
from tests.legacy.measurement_worker import MeasurementWorker
from tests.test_parallel_measurements import Classifier, Repository


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def test_rolling_window_counts_dispatch_not_reservation_time():
    clock = Clock()
    window = RateWindow(RatePolicy(2, 100), clock)
    assert window.available(60)
    window.reserve(60)
    clock.now = 61
    assert not window.available(41)
    window.dispatch(60)
    assert window.available(40)
    window.reserve(40)
    window.dispatch(40)
    assert not window.available(0)
    clock.now = 120.99
    assert not window.available(1)
    clock.now = 121
    assert window.available(100)
    assert window.tokens == 0


def test_rates_wait_without_consuming_global_capacity():
    async def scenario():
        clock = Clock()
        limits = MeasurementLimits(models=1, rates=MeasurementRateConfig(model=RatePolicy(rpm=1)), clock=clock)
        stop = asyncio.Event()
        async with limits.reserve('model', stop.is_set, 'a') as lease:
            lease.dispatch()
        admitted = asyncio.Event()

        async def waiter():
            async with limits.reserve('model', stop.is_set, 'a') as lease:
                assert lease is not None
                lease.dispatch()
                admitted.set()

        task = asyncio.create_task(waiter())
        try:
            await asyncio.sleep(.02)
            assert not admitted.is_set()
            async with asyncio.timeout(1):
                async with limits.reserve('model', stop.is_set, 'b') as lease:
                    lease.dispatch()
            clock.now = 60
            await asyncio.wait_for(admitted.wait(), 1)
            await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())


def test_pending_reservation_released_but_dispatched_not_refunded():
    async def scenario():
        limits = MeasurementLimits(rates=MeasurementRateConfig(model=RatePolicy(1, 100)), clock=Clock())
        stop = asyncio.Event()
        async with limits.reserve('model', stop.is_set, 'a', token_cost=100) as lease:
            assert lease is not None
        async with limits.reserve('model', stop.is_set, 'a', token_cost=100) as lease:
            lease.dispatch()
        async def wait():
            async with limits.reserve('model', stop.is_set, 'a', token_cost=1) as lease:
                assert lease is None
        task = asyncio.create_task(wait())
        await asyncio.sleep(.02)
        assert not task.done()
        stop.set()
        await asyncio.wait_for(task, 1)
    asyncio.run(scenario())


def test_pending_budget_prevents_concurrent_overbooking():
    async def scenario():
        clock = Clock()
        limits = MeasurementLimits(rates=MeasurementRateConfig(model=RatePolicy(tpm=100)), clock=clock)
        stop = asyncio.Event()
        entered = asyncio.Event()
        async def wait():
            async with limits.reserve('model', stop.is_set, 'a', token_cost=50) as lease:
                assert lease is not None
                lease.dispatch()
                entered.set()
        async with limits.reserve('model', stop.is_set, 'a', token_cost=60) as first:
            task = asyncio.create_task(wait())
            try:
                await asyncio.sleep(.02)
                clock.now = 70
                await asyncio.sleep(.11)
                assert not entered.is_set()
                first.dispatch()
                clock.now = 130
                await asyncio.wait_for(entered.wait(), 1)
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        await task
    asyncio.run(scenario())


def test_settings_overrides_and_estimate():
    rates = Settings.from_env({
        'AI_TRACKER_MEASUREMENT_MODEL_RPM': '12',
        'AI_TRACKER_MEASUREMENT_MODEL_TPM': '10000',
        'AI_TRACKER_MEASUREMENT_SENTIMENT_RPM': '7',
        'AI_TRACKER_MEASUREMENT_CONNECTION_RATES': '{"a":{"rpm":3},"b":{"tpm":0}}',
        'AI_TRACKER_MEASUREMENT_TOKEN_OUTPUT_RESERVE': '100',
    }).measurement_rates
    limits = MeasurementLimits(rates=rates)
    assert limits.policy('model', 'a') == RatePolicy(3, 10000)
    assert limits.policy('model', 'b') == RatePolicy(12, 0)
    assert limits.policy('model', 'c') == RatePolicy(12, 10000)
    assert limits.policy('sentiment') == RatePolicy(7, 0)
    assert limits.policy('search') == RatePolicy()
    assert rates.estimate('я') == 358
    assert Settings.from_env({}).measurement_rates.model == RatePolicy()


@pytest.mark.parametrize('raw', ['[]', '{"a":true}', '{"a":{"rpm":-1}}', '{"a":{"tpm":true}}', '{"a":{"foo":2}}', '{bad'])
def test_invalid_configuration_rejected_without_raw_value(raw):
    with pytest.raises(ValueError, match='AI_TRACKER_MEASUREMENT_CONNECTION_RATES'):
        Settings.from_env({'AI_TRACKER_MEASUREMENT_CONNECTION_RATES': raw})


@pytest.mark.parametrize('raw', ['-1', '1.2', 'bad'])
def test_invalid_scalar_rejected(raw):
    with pytest.raises(ValueError, match='AI_TRACKER_MEASUREMENT_MODEL_RPM'):
        Settings.from_env({'AI_TRACKER_MEASUREMENT_MODEL_RPM': raw})


class Provider:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail

    def answer(self, text):
        self.calls += 1
        if self.fail:
            raise ValueError('external failure')
        return SimpleNamespace(text=text)

    def close(self):
        pass


def test_worker_oversize_model_never_sent():
    async def scenario():
        repo, provider = Repository(queries=1), Provider()
        worker = MeasurementWorker(repo, limits=MeasurementLimits(rates=MeasurementRateConfig(model=RatePolicy(tpm=1))))
        await worker.run('m', asyncio.Event(), {'a': provider}, Classifier())
        assert not provider.calls and not repo.sent
        assert ('answer', (0, 'a'), False) in repo.events
    asyncio.run(scenario())


def test_worker_oversize_sentiment_never_sent():
    async def scenario():
        repo, provider = Repository(queries=1), Provider()
        worker = MeasurementWorker(repo, limits=MeasurementLimits(rates=MeasurementRateConfig(sentiment=RatePolicy(tpm=1))))
        await worker.run('m', asyncio.Event(), {'a': provider}, Classifier())
        assert provider.calls == 1
        assert repo.sent == {('model', (0, 'a'))}
        assert ('sentiment', (0, 'a'), False) in repo.events
    asyncio.run(scenario())


def test_worker_failed_call_consumes_quota_and_waiter_cancel_does_not_send():
    async def scenario():
        limits = MeasurementLimits(rates=MeasurementRateConfig(model=RatePolicy(rpm=1)), clock=Clock())
        provider, repo = Provider(fail=True), Repository(queries=1)
        await MeasurementWorker(repo, limits=limits).run('m', asyncio.Event(), {'a': provider}, Classifier())
        assert provider.calls == 1
        second, second_repo = Provider(), Repository(queries=1)
        stop = asyncio.Event()
        task = asyncio.create_task(MeasurementWorker(second_repo, limits=limits).run('m2', stop, {'a': second}, Classifier()))
        await asyncio.sleep(.03)
        stop.set()
        await asyncio.wait_for(task, 1)
        assert second.calls == 0 and not second_repo.sent
    asyncio.run(scenario())
