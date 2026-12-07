"""External timeouts isolate failures without retries or database access."""

import asyncio
import threading
from types import SimpleNamespace

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ProviderError
from app.integrations.deepseek_web import DeepSeekWebClient
from app.integrations.openai_chat import OpenAIChatClient
from app.integrations.seo_llm import SeoLlmClient
from app.integrations.yandex_search import YandexSearchGateway
from tests.legacy.measurement_worker import MeasurementWorker
from tests.test_parallel_measurements import Classifier, Repository, wait_thread


class RecordingRepository(Repository):
    def __init__(self):
        super().__init__(queries=2)
        self.errors = []

    def get(self, id):
        report = super().get(id)
        report['aggregates']['successful'] = sum(
            event[0] == 'answer' and event[2] for event in self.events
        )
        return report

    def save_answer(self, id, key, answer, error=None):
        if error:
            self.errors.append(('model', key, error))
        return super().save_answer(id, key, answer, error)

    def save_sentiment(self, id, key, sentiment, error=None):
        if error:
            self.errors.append(('sentiment', key, error))
        return super().save_sentiment(id, key, sentiment, error)

    def save_search_result(self, id, key, docs, error=None):
        if error:
            self.errors.append(('search', key, error))
        return super().save_search_result(id, key, docs, error)


class Provider:
    def __init__(self, release=None, error=None):
        self.release, self.error = release, error
        self.calls = []
        self.closed = threading.Event()
        self.close_count = 0
        self.entered = threading.Event()

    def answer(self, text):
        self.calls.append(text)
        self.entered.set()
        if self.release is not None:
            assert self.release.wait(5)
        if self.error is not None:
            raise self.error
        return SimpleNamespace(text=text)

    def close(self):
        self.close_count += 1
        self.closed.set()


@pytest.mark.parametrize('healthy', [False, True])
def test_model_deadline_quarantines_only_one_connection(healthy):
    async def scenario():
        repo = RecordingRepository()
        release = threading.Event()
        slow = Provider(release)
        good = Provider()
        providers = {'slow': slow, **({'good': good} if healthy else {})}

        class Gateway:
            async def submit(self, text, region):
                return text

            async def result(self, operation):
                return []

        worker = MeasurementWorker(repo, model_timeout=.1)
        task = asyncio.create_task(worker.run('m', asyncio.Event(), providers, Classifier(), Gateway()))
        try:
            await wait_thread(slow.entered)
            await asyncio.wait_for(task, 3)
            assert slow.calls == ['0'] and not slow.closed.is_set()
            assert ('model', (1, 'slow')) not in repo.sent
            assert len(repo.errors) == 2
            assert all(error[0] == 'model' for error in repo.errors)
            assert len([e for e in repo.events if e[0] == 'search_result']) == 2
            assert repo.events[-1] == ('finish', 'completed' if healthy else 'failed')
            if healthy:
                assert good.calls == ['0', '1'] and good.close_count == 1
        finally:
            release.set()
            await task
        await wait_thread(slow.closed)
        assert slow.close_count == 1
        assert not any(e[0] == 'answer' and e[1][1] == 'slow' and e[2] for e in repo.events)

    asyncio.run(scenario())


def test_sentiment_timeout_preserves_answers():
    async def scenario():
        repo = RecordingRepository()
        calls = []

        class SlowClassifier:
            async def classify(self, brand, text):
                calls.append(text)
                if text == '0':
                    await asyncio.sleep(10)
                return object()

        await MeasurementWorker(repo, sentiment_timeout=.02).run(
            'm', asyncio.Event(), {'a': Provider()}, SlowClassifier()
        )
        assert calls == ['0', '1']
        assert repo.get('m')['aggregates']['successful'] == 2
        assert len(repo.errors) == 1 and repo.errors[0][:2] == ('sentiment', (0, 'a'))
        assert repo.events[-1] == ('finish', 'completed')

    asyncio.run(scenario())


@pytest.mark.parametrize('phase', ['submit', 'poll'])
def test_search_deadline_does_not_resubmit_or_stop_next_query(phase):
    async def scenario():
        repo = RecordingRepository()
        submissions = []

        class Gateway:
            async def submit(self, text, region):
                submissions.append(text)
                if phase == 'submit' and text == '0':
                    await asyncio.sleep(10)
                return text

            async def result(self, operation):
                if phase == 'poll' and operation == '0':
                    return None
                return []

        await MeasurementWorker(repo, search_timeout=.03).run(
            'm', asyncio.Event(), {'a': Provider()}, Classifier(), Gateway()
        )
        assert submissions == ['0', '1']
        assert len(repo.errors) == 1 and repo.errors[0][:2] == ('search', 0)
        assert ('search_result', 1) in repo.events
        assert repo.events[-1] == ('finish', 'completed')

    asyncio.run(scenario())


def test_search_storage_error_is_not_an_external_error():
    async def scenario():
        repo = RecordingRepository()
        submissions = []

        class Gateway:
            async def submit(self, text, region):
                submissions.append(text)
                return text

            async def result(self, operation):
                return []

        def fail(*args):
            raise RuntimeError('database failed')

        repo.save_search_operation = fail
        await MeasurementWorker(repo).run('m', asyncio.Event(), {}, Classifier(), Gateway())
        assert submissions == ['0'] and not repo.errors
        assert repo.events[-1] == ('finish', 'failed')

    asyncio.run(scenario())


def test_provider_error_classification_and_no_retry(caplog):
    async def scenario():
        repo = RecordingRepository()
        limited = Provider(error=ProviderError('Превышен лимит', kind='rate_limit', retry_after=0))
        unknown = Provider(error=RuntimeError('secret-upstream-body'))
        await MeasurementWorker(repo).run(
            'm', asyncio.Event(), {'limited': limited, 'unknown': unknown, 'ok': Provider()}, Classifier()
        )
        assert limited.calls == unknown.calls == ['0', '1']
        assert len(repo.errors) == 4
        assert repo.events[-1] == ('finish', 'completed')
        assert 'secret-upstream-body' not in repr(repo.errors)

    asyncio.run(scenario())
    assert 'category=rate_limit' in caplog.text
    assert 'category=external' in caplog.text
    assert 'secret-upstream-body' not in caplog.text


@pytest.mark.parametrize('status,category', [(401, 'authorization'), (429, 'rate_limit'), (503, 'unavailable')])
def test_classified_model_statuses(status, category):
    for check, value in [(OpenAIChatClient._check_status, httpx.Response(status)),
                         (SeoLlmClient._check_status, httpx.Response(status)),
                         (DeepSeekWebClient._check_status, status)]:
        with pytest.raises(ProviderError) as raised:
            check(value)
        assert raised.value.kind == category


@pytest.mark.parametrize('phase', ['submit', 'result'])
def test_yandex_http_429_is_classified(phase):
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _: httpx.Response(429, text='secret-upstream-body')
        )) as client:
            gateway = YandexSearchGateway('secret-key', 'folder', client)
            with pytest.raises(ProviderError) as raised:
                if phase == 'submit':
                    await gateway.submit('query', 213)
                else:
                    await gateway.result('operation')
            assert raised.value.kind == 'rate_limit'
            assert 'secret' not in str(raised.value)
    asyncio.run(scenario())


@pytest.mark.parametrize('raw,expected', [('1', 1), ('3600', 3600), ('0', 120), ('3601', 120), ('bad', 120)])
def test_timeout_config(raw, expected):
    s = Settings.from_env({'AI_TRACKER_MEASUREMENT_MODEL_TIMEOUT_SECONDS': raw,
                           'AI_TRACKER_MEASUREMENT_SENTIMENT_TIMEOUT_SECONDS': raw,
                           'AI_TRACKER_MEASUREMENT_SEARCH_TIMEOUT_SECONDS': raw})
    assert (s.measurement_model_timeout, s.measurement_sentiment_timeout, s.measurement_search_timeout) == (expected,) * 3
