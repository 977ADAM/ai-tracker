"""Dispatcher tests use fake queue, ledger and providers; no API/network calls."""

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
from threading import Event
from types import SimpleNamespace

import pytest

from app.core.errors import RunConflict
from app.core.measurement_rate_config import MeasurementRateConfig, RatePolicy
from app.domain.search import SearchDocument
from app.domain.sentiment import PROMPT_VERSION
from app.domain.seo_answer import SeoAnswer
from app.service.api_usage import UsageTracker
from app.service.measurement_limits import MeasurementLimits
from app.service.prompt_execution_worker import PromptExecutionWorker

SAVED = {'connection_id': 'm', 'name': 'Model', 'kind': 'openai', 'endpoint': 'https://api.example.com/v1',
             'model': 'model', 'answer_mode': 'text', 'thinking_disabled': False}
ANSWER = SeoAnswer('Example is good', 'text', 'not_requested', (), (), 'model', 0)


def row(**extra):
    return {'id': 'attempt', 'execution_id': 'execution', 'project_id': 'p', 'connection_id': 'm', 'model': 'model', 'status': 'sent',
                'started_at': datetime.now(UTC), 'snapshot': {
                    'project': {'brand': 'Example', 'queries': [{'text': 'Prompt'}]},
                    'connections': [SAVED], 'classifier': {'endpoint': SAVED['endpoint'], 'model': 'classifier',
                                                          'prompt_version': PROMPT_VERSION},
                    'yandex': {'region': 213, 'mode': 'async', 'depth': 10}}} | extra


class FakeQueue:
    dsn = 'test'

    def __init__(self, jobs):
        self.jobs, self.saved = jobs, []
        self.active = True

    def recover_uncertain(self, *, resume_search):
        assert resume_search
        self.saved.append(('recover',))

    def claim(self, kind):
        return self.jobs.pop(kind, None)

    def claim_sentiment(self):
        return self.claim('sentiment')

    def waiting_search(self):
        return self.claim('waiting')

    def is_active(self, kind, id):
        return self.active

    def finish_model(self, id, answer, **kw):
        self.saved.append(('model', answer, kw))

    def finish_sentiment(self, id, sentiment, **kw):
        self.saved.append(('sentiment', sentiment, kw))

    def finish_search(self, id, documents, **kw):
        self.saved.append(('search', documents, kw))

    def mark_search_waiting(self, id, operation):
        self.saved.append(('waiting', operation))
        return True


def setup(jobs, *, limits=None, timeout=1):
    queue = FakeQueue(jobs)
    events = []
    stop = asyncio.Event()
    lock = SimpleNamespace(execute=lambda _: SimpleNamespace(fetchone=lambda: (1,)),
                           close=lambda: events.append('unlock'))
    engine = SimpleNamespace(dsn='test', acquire_engine_lock=lambda: lock)
    ledger = SimpleNamespace(begin=lambda *a: events.append(('begin', a[1], a[4])),
                             finish=lambda *a: events.append(('finish', a[1], a[2])))
    def answer(text):
        assert text == 'Prompt'
        assert ('begin', 'model', 'p') in events
        events.append('answer')
        return ANSWER
    provider = SimpleNamespace(answer=answer, close=lambda: events.append('close'))
    current = SimpleNamespace(**SAVED, provider_id=None, folder_id=None)
    async def complete(*args):
        events.append('classify')
        return '{"label":"positive","evidence":"Example is good"}'
    seo = SimpleNamespace(build_client=lambda: SimpleNamespace(endpoint=SAVED['endpoint'], model='classifier', complete=complete))
    async def submit(*args):
        events.append('submit')
        return 'op'
    async def result(*args):
        events.append(('poll', args[0]))
        return (SearchDocument('https://example.com'),)
    gateway = SimpleNamespace(submit=submit, result=result)
    search = SimpleNamespace(public=dict, enabled=lambda: True, gateway_snapshot=lambda: gateway)
    worker = PromptExecutionWorker(queue, engine, SimpleNamespace(resolve=lambda _: (current, 'secret')),
                                   seo, search, lambda *args: provider, usage=UsageTracker(ledger),
                                   limits=limits or MeasurementLimits(), model_timeout=timeout, poll_interval=.005)
    return worker, queue, events, stop, provider, gateway


async def drain_jobs(worker, queue, stop):
    task = asyncio.create_task(worker.run(stop))
    try:
        async with asyncio.timeout(2):
            while queue.jobs or len(queue.saved) < 2:
                if task.done():
                    task.result()
                await asyncio.sleep(.001)
            # Current job may have been claimed; wait until it is persisted.
            await asyncio.sleep(.02)
    finally:
        stop.set()
        await task


def test_model_ledger_before_send_and_evidence_before_sentiment():
    async def scenario():
        w, q, events, stop, *_ = setup({'model': row()})
        await drain_jobs(w, q, stop)
        assert q.saved == [('recover',), ('model', ANSWER, {'defer_sentiment': True})]
        assert events == [('begin', 'model', 'p'), 'answer', ('finish', 'model', 'success'), 'close', 'unlock']
    asyncio.run(scenario())


def test_classifier_is_separate_and_uses_ledger():
    async def scenario():
        w, q, events, stop, *_ = setup({'sentiment': row(evidence=asdict(ANSWER))})
        await drain_jobs(w, q, stop)
        assert q.saved[1][0] == 'sentiment'
        assert q.saved[1][1].label == 'positive'
        assert events == [('begin', 'sentiment', 'p'), 'classify', ('finish', 'sentiment', 'success'), 'unlock']
    asyncio.run(scenario())


def test_resume_search_never_submits_again():
    async def scenario():
        w, q, events, stop, *_ = setup({'waiting': row(status='waiting', operation_id='saved-op')})
        await drain_jobs(w, q, stop)
        assert q.saved[1][0] == 'search'
        assert events == [('poll', 'saved-op'), 'unlock']
    asyncio.run(scenario())


def test_search_persists_operation_before_poll():
    async def scenario():
        w, q, events, stop, _, gateway = setup({'search': row()})
        original = gateway.result
        async def result(*args):
            assert ('waiting', 'op') in q.saved
            return await original(*args)
        gateway.result = result
        await drain_jobs(w, q, stop)
        assert q.saved[2][0] == 'search'
        assert events == [('begin', 'search_submit', 'p'), 'submit', ('finish', 'search_submit', 'success'), ('poll', 'op'), 'unlock']
    asyncio.run(scenario())


def test_rejected_ledger_never_dispatches():
    async def scenario():
        w, q, events, stop, *_ = setup({'model': row()})
        def fail(*args):
            raise RuntimeError('ledger unavailable')
        w.usage.repository.begin = fail
        with pytest.raises(RuntimeError, match='ledger unavailable'):
            await w.run(stop)
        assert events == ['close', 'unlock']
        assert q.saved == [('recover',)]
    asyncio.run(scenario())


def test_conflicting_engine_does_not_recover_or_dispatch():
    async def scenario():
        w, q, events, stop, *_ = setup({'model': row()})
        def conflict():
            raise RunConflict('legacy engine running')
        w.engine_repository.acquire_engine_lock = conflict
        with pytest.raises(RunConflict):
            await w.run(stop)
        assert not q.saved and not events
    asyncio.run(scenario())


def test_tpm_rejection_does_not_call_provider():
    async def scenario():
        limits = MeasurementLimits(rates=MeasurementRateConfig(model=RatePolicy(tpm=1)))
        w, q, events, stop, *_ = setup({'model': row()}, limits=limits)
        await drain_jobs(w, q, stop)
        assert q.saved[1][1] is None
        assert events == ['close', 'unlock']
    asyncio.run(scenario())


def test_timeout_keeps_lock_and_client_until_real_call_finishes():
    async def scenario():
        w, q, events, stop, provider, _ = setup({'model': row()}, timeout=.01)
        release = Event()
        def answer(_):
            release.wait(2)
            return ANSWER
        provider.answer = answer
        task = asyncio.create_task(w.run(stop))
        try:
            async with asyncio.timeout(1):
                while len(q.saved) < 2:
                    await asyncio.sleep(.001)
            assert q.saved[1][1] is None
            stop.set()
            await asyncio.sleep(.02)
            assert not task.done()
            assert 'close' not in events and 'unlock' not in events
        finally:
            release.set()
            stop.set()
            await task
        assert events[-1] == 'unlock'
        assert events.count('close') == 1
    asyncio.run(scenario())


def test_cancelled_job_does_not_dispatch():
    async def scenario():
        w, q, events, stop, *_ = setup({'model': row()})
        q.active = False
        original = q.is_active
        def check(*args):
            stop.set()
            return original(*args)
        q.is_active = check
        await w.run(stop)
        assert events == ['close', 'unlock']
        assert q.saved == [('recover',)]
    asyncio.run(scenario())


def test_changed_connection_is_not_used():
    async def scenario():
        w, q, events, stop, *_ = setup({'model': row()})
        current, _ = w.connections.resolve('m')
        current.model = 'changed'
        await drain_jobs(w, q, stop)
        assert q.saved[1][1] is None
        assert events == ['unlock']
    asyncio.run(scenario())


def test_classifier_error_is_not_a_model_error():
    async def scenario():
        w, q, events, stop, *_ = setup({'sentiment': row(evidence=asdict(ANSWER))})
        async def fail(*args):
            raise RuntimeError('upstream')
        client = w.seo_settings.build_client()
        client.complete = fail
        w.seo_settings.build_client = lambda: client
        await drain_jobs(w, q, stop)
        assert q.saved[1][0:2] == ('sentiment', None)
        assert 'error' in q.saved[1][2]
        assert ('finish', 'sentiment', 'error') in events
    asyncio.run(scenario())


@pytest.mark.parametrize('kind,operation,ids', [
    ('model', 'model', ('execution', 'attempt', None)),
    ('sentiment', 'sentiment', ('execution', 'attempt', None)),
    ('search', 'search_submit', ('execution', None, 'attempt')),
])
def test_ledger_receives_attempt_identity(kind, operation, ids):
    async def scenario():
        w, _, _, stop, _, _ = setup({})
        w._lock = SimpleNamespace(execute=lambda _: SimpleNamespace(fetchone=lambda: (1,)))
        calls = []
        w.usage.repository.begin = lambda *args: calls.append(args)
        await w._begin(kind, row(), stop, operation, 'example.com', 'model')
        assert len(calls) == 1
        assert calls[0][1] == operation
        assert calls[0][5:7] == (None, None)
        assert calls[0][-3:] == ids
    asyncio.run(scenario())
