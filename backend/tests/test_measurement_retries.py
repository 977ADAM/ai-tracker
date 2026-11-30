"""Retry only operation polling; never replay a potentially paid POST."""

import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.core.errors import ProviderError
from app.core.retry_policy import can_retry_poll, cooldown_seconds, parse_retry_after
from app.integrations.deepseek_web import DeepSeekWebClient
from app.integrations.openai_chat import OpenAIChatClient
from app.integrations.seo_llm import SeoLlmClient
from app.integrations.yandex_search import YandexSearchGateway
from app.service.measurement_limits import MeasurementLimits
from app.service import measurement_worker
from app.service.measurement_worker import MeasurementWorker
from tests.test_measurement_rates import Clock
from tests.test_measurement_timeouts import Provider, RecordingRepository
from tests.test_parallel_measurements import Classifier


@pytest.mark.parametrize('value,expected', [
    ('12', 12), ('0', 0), (' 3 ', 3), ('-1', None), ('1.5', None),
    ('not a date', None), (None, None),
    ('Thu, 01 Jan 2026 00:01:00 GMT', 60),
    ('Wed, 31 Dec 2025 23:59:00 GMT', 0),
])
def test_retry_after(value, expected):
    assert parse_retry_after(value, now=datetime(2026, 1, 1, tzinfo=timezone.utc)) == expected


@pytest.mark.parametrize('status,allowed', [(429, True), (503, True), (500, True),
    (502, True), (504, True), (400, False), (401, False), (403, False), (404, False)])
def test_poll_status_policy(status, allowed):
    assert can_retry_poll(ProviderError(status_code=status)) is allowed


def test_cooldown_does_not_consume_capacity_and_is_not_shortened():
    async def scenario():
        clock = Clock()
        limits = MeasurementLimits(models=1, clock=clock)
        stop = asyncio.Event()
        limits.note_failure('model', ProviderError(kind='rate_limit'), 'a')
        assert limits.cooldown_remaining('model', 'a') == 30
        limits.note_failure('model', ProviderError(kind='rate_limit', retry_after=1), 'a')
        assert limits.cooldown_remaining('model', 'a') == 30
        admitted = asyncio.Event()

        async def waiter():
            async with limits.reserve('model', stop.is_set, 'a') as lease:
                assert lease is None
                admitted.set()

        task = asyncio.create_task(waiter())
        await asyncio.sleep(.01)
        async with limits.reserve('model', stop.is_set, 'b') as lease:
            assert lease is not None
        assert not admitted.is_set()
        stop.set()
        await asyncio.wait_for(task, 1)
        clock.now = 30
        assert limits.cooldown_remaining('model', 'a') == 0
        assert limits.cooldown_remaining('sentiment') == 0
    asyncio.run(scenario())


def test_cooldown_scope_and_503():
    limits = MeasurementLimits(clock=Clock())
    limits.note_failure('sentiment', ProviderError(kind='rate_limit', retry_after=10))
    limits.note_failure('search', ProviderError(kind='unavailable', status_code=503, retry_after=20))
    assert limits.cooldown_remaining('sentiment') == 10
    assert limits.cooldown_remaining('search') == 20
    assert limits.cooldown_remaining('model', 'a') == 0
    assert cooldown_seconds(ProviderError(kind='unavailable', status_code=503)) == 0
    assert cooldown_seconds(ProviderError('rate limited', kind='rate_limit', retry_after=0)) == 0


@pytest.mark.parametrize('status', [429, 503])
def test_adapters_keep_retry_after_without_body(status):
    response = httpx.Response(status, headers={'Retry-After': '12'}, text='secret-body')
    for check in [lambda: OpenAIChatClient._check_status(response),
                  lambda: SeoLlmClient._check_status(response),
                  lambda: DeepSeekWebClient._check_status(status, '12')]:
        with pytest.raises(ProviderError) as raised:
            check()
        assert raised.value.retry_after == 12
        assert raised.value.status_code == status
        assert 'secret-body' not in str(raised.value)


def test_yandex_keeps_retry_after_for_both_methods():
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req:
            httpx.Response(429, headers={'Retry-After': '5'}))) as client:
            gateway = YandexSearchGateway('key', 'folder', client)
            for call in [lambda: gateway.submit('q', 213), lambda: gateway.result('id')]:
                with pytest.raises(ProviderError) as raised:
                    await call()
                assert raised.value.status_code == 429
                assert raised.value.retry_after == 5
    asyncio.run(scenario())


@pytest.mark.parametrize('phase', ['submit', 'poll'])
def test_only_existing_search_operation_is_retried(monkeypatch, phase):
    monkeypatch.setattr(measurement_worker, 'poll_backoff', lambda attempt: .001)

    async def scenario():
        repo = RecordingRepository()
        submits, polls = [], []

        class Gateway:
            async def submit(self, text, region):
                submits.append(text)
                if phase == 'submit' and text == '0':
                    raise ProviderError('rate limited', kind='rate_limit', retry_after=0)
                return text

            async def result(self, operation):
                polls.append(operation)
                if phase == 'poll' and operation == '0' and polls.count('0') < 3:
                    raise ProviderError('rate limited', kind='rate_limit', retry_after=0)
                return []

        await MeasurementWorker(repo).run('m', asyncio.Event(), {'a': Provider()}, Classifier(), Gateway())
        assert submits == ['0', '1']
        assert polls == (['1'] if phase == 'submit' else ['0', '0', '0', '1'])
        assert len(repo.errors) == (1 if phase == 'submit' else 0)
    asyncio.run(scenario())


def test_poll_retry_budget_and_deadline(monkeypatch):
    monkeypatch.setattr(measurement_worker, 'poll_backoff', lambda attempt: .001)

    async def scenario():
        repo = RecordingRepository()
        polls = []

        class Gateway:
            async def submit(self, text, region):
                return text

            async def result(self, operation):
                polls.append(operation)
                raise ProviderError('network failed', kind='transport') if operation == '0' else ProviderError(
                    'rate limited', kind='rate_limit', retry_after=60)

        await MeasurementWorker(repo, search_timeout=.2).run(
            'm', asyncio.Event(), {'a': Provider()}, Classifier(), Gateway())
        assert polls == ['0', '0', '0', '1']
        assert len(repo.errors) == 2
    asyncio.run(scenario())


def test_cancellation_during_backoff_does_not_poll_again(monkeypatch):
    monkeypatch.setattr(measurement_worker, 'poll_backoff', lambda attempt: 10)

    async def scenario():
        repo = RecordingRepository()
        cancel = asyncio.Event()
        polls = []

        class Gateway:
            async def submit(self, text, region):
                return text

            async def result(self, operation):
                polls.append(operation)
                cancel.set()
                raise ProviderError(kind='transport')

        await asyncio.wait_for(MeasurementWorker(repo).run(
            'm', cancel, {'a': Provider()}, Classifier(), Gateway()), 1)
        assert polls == ['0']
        assert not repo.errors
    asyncio.run(scenario())


def test_model_and_sentiment_post_are_not_retried():
    async def scenario():
        repo = RecordingRepository()
        failed = Provider(error=ProviderError('unavailable', kind='unavailable', status_code=503))
        calls = []

        class FailingClassifier:
            async def classify(self, brand, text):
                calls.append(text)
                raise ProviderError('rate limited', kind='rate_limit', retry_after=0)

        await MeasurementWorker(repo).run('m', asyncio.Event(), {
            'bad': failed, 'good': Provider(),
        }, FailingClassifier())
        assert failed.calls == calls == ['0', '1']
        assert len(repo.errors) == 4
        assert repo.events[-1] == ('finish', 'completed')
    asyncio.run(scenario())
