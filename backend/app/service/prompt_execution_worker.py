"""Opt-in standalone dispatcher for prompt attempts; not wired into lifespan yet.

Use the legacy engine's exclusive session lock. Do not start both dispatchers.
The current implementation processes one claimed job at a time; a timed-out
synchronous call keeps its lease and client until its actual thread exits.
"""

import asyncio
from dataclasses import asdict
from datetime import UTC, datetime
from functools import partial

from app.core.errors import ConfigurationError, ProviderError
from app.core.retry_policy import POLL_RETRIES, can_retry_poll, poll_backoff
from app.domain.api_usage import provider_host
from app.domain.sentiment import PROMPT_VERSION, SYSTEM, parse_sentiment, sentiment_input
from app.domain.seo_answer import SeoConnectionSnapshot, answer_from_dict
from app.integrations.sentiment import LlmSentimentClassifier
from app.service.async_database import run_db
from app.service.measurement_worker import ProviderCall, close_provider, consume_result, external_error


class PromptExecutionWorker:
    def __init__(self, repository, engine_repository, connections, seo_settings,
                 search_settings, provider_factory, *, usage, limits,
                 model_timeout=120, sentiment_timeout=120, search_timeout=120,
                 poll_interval=1):
        if usage.repository is None:
            raise ValueError('Prompt worker requires a durable usage ledger')
        if not all(0 < t <= 3600 for t in (model_timeout, sentiment_timeout, search_timeout, poll_interval)):
            raise ValueError('Invalid prompt worker timeout')
        self.repository, self.engine_repository = repository, engine_repository
        self.connections, self.seo_settings, self.search_settings = connections, seo_settings, search_settings
        self.provider_factory, self.usage = provider_factory, usage
        self.limits = limits
        self.model_timeout, self.sentiment_timeout, self.search_timeout = model_timeout, sentiment_timeout, search_timeout
        self.poll_interval = poll_interval
        self._running = False
        self._lock = None
        self._deferred = set()
        self._next = 0

    @classmethod
    def from_measurements(cls, repository, measurements):
        """Reuse configured limits, adapters and usage tracker, not the legacy loop."""
        worker = measurements.worker
        return cls(repository, measurements.repository, measurements.connections,
                   measurements.seo_settings, measurements.search_settings,
                   measurements.provider_factory, usage=worker.usage, limits=worker.limits,
                   model_timeout=worker.model_timeout, sentiment_timeout=worker.sentiment_timeout,
                   search_timeout=worker.search_timeout)

    async def run(self, stop, *, ready=None, require_legacy_drained=False):
        """Explicit owner lifecycle. A DB failure stops dispatch, never resends.

        The caller must pass the measurement repository for the same database
        and stop the old engine first. Stop is cooperative; no new work is
        claimed once it is observed. A subsequent run performs recovery.
        """
        if self._running:
            raise RuntimeError('Prompt worker already running')
        if (self.repository.dsn != self.engine_repository.dsn
                or getattr(self.usage.repository, 'dsn', self.repository.dsn) != self.repository.dsn):
            raise ValueError('Prompt worker repositories must share the same DSN')
        self._running = True

        async def release_cancelled(lock):
            await run_db(lock.close)

        try:
            self._lock = await run_db(self.engine_repository.acquire_engine_lock, on_cancel=release_cancelled)
            if require_legacy_drained:
                await run_db(self.repository.require_legacy_drained)
            await run_db(partial(self.repository.recover_uncertain, resume_search=True))
            if ready is not None:
                ready.set()
            while not stop.is_set():
                if not await self._step(stop):
                    try:
                        await asyncio.wait_for(stop.wait(), self.poll_interval)
                    except TimeoutError:
                        pass
        finally:
            # Even a repeated cancellation cannot release the engine lock while
            # a potentially paid synchronous call still owns provider capacity.
            async def cleanup():
                if self._deferred:
                    await asyncio.gather(*tuple(self._deferred), return_exceptions=True)
                if self._lock is not None:
                    await run_db(self._lock.close)
            task = asyncio.create_task(cleanup())
            cancelled = False
            try:
                while not task.done():
                    try:
                        await asyncio.shield(task)
                    except asyncio.CancelledError:
                        cancelled = True
                task.result()
            finally:
                self._lock = None
                self._running = False
            if cancelled:
                raise asyncio.CancelledError

    async def _owned(self):
        if self._lock is None:
            raise RuntimeError('Prompt worker has no engine lock')
        # Fail closed on a broken ownership session; do not reconnect it.
        await run_db(lambda: self._lock.execute('SELECT 1').fetchone())

    async def _step(self, stop):
        await self._owned()
        # Round-robin across work types to avoid starving sentiment or search.
        kinds = ('model', 'sentiment', 'search')
        for offset in range(len(kinds)):
            if stop.is_set():
                return False
            index = (self._next + offset) % len(kinds)
            kind = kinds[index]
            if kind == 'sentiment':
                row = await run_db(self.repository.claim_sentiment)
            elif kind == 'search':
                row = await run_db(self.repository.waiting_search)
                if row is None:
                    row = await run_db(self.repository.claim, kind)
            else:
                row = await run_db(self.repository.claim, kind)
            if row is not None:
                self._next = (index + 1) % len(kinds)
                await getattr(self, '_' + kind)(row, stop)
                return True
        return False

    async def _active(self, kind, row, stop):
        if stop.is_set():
            return False
        await self._owned()
        if stop.is_set():
            return False
        active = await run_db(self.repository.is_active, kind, row['id'])
        return active and not stop.is_set()

    async def _begin(self, kind, row, stop, operation, provider, model=None):
        if not await self._active(kind, row, stop):
            return None
        attempt = await self.usage.begin(operation, provider, model,
                                         project_id=row['project_id'],
                                         connection_id=row.get('connection_id'),
                                         prompt_execution_id=str(row['execution_id']),
                                         prompt_model_result_id=row['id'] if kind in ('model','sentiment') else None,
                                         prompt_search_result_id=row['id'] if kind == 'search' else None)
        # Ledger creation precedes dispatch; a concurrent cancel can leave an
        # unknown ledger row, never a request without a ledger reservation.
        return attempt if await self._active(kind, row, stop) else None

    async def _model(self, row, stop):
        save = partial(self.repository.finish_model, row['id'])
        cid = row['connection_id']
        snapshot = row['snapshot']
        provider = None
        deferred = False
        try:
            saved = next(c for c in snapshot['connections'] if c['connection_id'] == cid)
            current, key = await run_db(self.connections.resolve, cid)
            if not key or any((current.kind != saved['kind'], (current.endpoint or '') != saved['endpoint'],
                               current.model != saved['model'], current.answer_mode != saved['answer_mode'],
                               current.thinking_disabled != saved['thinking_disabled'],
                               current.provider_id != saved.get('provider_id'), current.folder_id != saved.get('folder_id'))):
                raise ConfigurationError('Подключение модели изменилось')
            if row['model'] != saved['model']:
                raise ConfigurationError('Модель задания не соответствует снимку')
            text = snapshot['project']['queries'][0]['text']
            provider = self.provider_factory(SeoConnectionSnapshot(**saved), key)
        except Exception as exc:
            await run_db(partial(save, None, error=external_error(exc, 'model', 'Не удалось подготовить модель')))
            return
        try:
            cost = self.limits.rates.estimate(text)
            if not self.limits.fits('model', cid, cost):
                await run_db(partial(save, None, error='Оценка токенов превышает локальный лимит TPM'))
                return
            async with self.limits.reserve('model', stop.is_set, cid, token_cost=cost) as lease:
                if lease is None:
                    return
                host = 'api.deepseek.com' if saved['answer_mode'] == 'deepseek_web' else provider_host(saved['endpoint'])
                attempt = await self._begin('model', row, stop, 'model', host, saved['model'])
                if attempt is None:
                    return
                call = ProviderCall(provider)
                lease.dispatch()
                task = asyncio.create_task(asyncio.to_thread(attempt.call_sync, call.answer, text))

                def defer():
                    nonlocal deferred
                    deferred = True
                    call.defer_close()
                    lease.hold_until(task)
                    self._deferred.add(task)
                    task.add_done_callback(self._deferred.discard)
                    task.add_done_callback(consume_result)

                try:
                    done, _ = await asyncio.wait({task}, timeout=self.model_timeout)
                except asyncio.CancelledError:
                    defer()
                    raise
                if not done:
                    defer()
                    await run_db(partial(save, None, error=external_error(TimeoutError(), 'model', 'Не удалось получить ответ модели')))
                    return
                try:
                    answer = task.result()
                    answer_from_dict(asdict(answer))
                    if saved['answer_mode'] == 'catalog_web' and answer.search_status != 'completed':
                        raise ProviderError('API не подтвердил выполнение интернет-поиска', kind='payload')
                except Exception as exc:
                    self.limits.note_failure('model', exc, cid)
                    await run_db(partial(save, None, error=external_error(exc, 'model', 'Не удалось получить ответ модели')))
                    return
            await run_db(partial(save, answer, defer_sentiment=True))
        finally:
            if not deferred:
                close_provider(provider)

    async def _sentiment(self, row, stop):
        save = partial(self.repository.finish_sentiment, row['id'])
        p = row['snapshot']['project']
        metadata = row['snapshot']['classifier']
        try:
            answer = answer_from_dict(row['evidence']).text
            client = await run_db(self.seo_settings.build_client)
            if (client is None or client.endpoint != metadata['endpoint'] or client.model != metadata['model']
                    or metadata['prompt_version'] != PROMPT_VERSION):
                raise ConfigurationError('Настройки служебной LLM изменились')
            classifier = LlmSentimentClassifier(client, p.get('brand_aliases', []), p.get('brand_description', ''))
        except Exception as exc:
            await run_db(partial(save, None, error=external_error(exc, 'sentiment', 'Не удалось подготовить тональность')))
            return
        cost = self.limits.rates.estimate(SYSTEM, sentiment_input(p['brand'], answer,
                    p.get('brand_aliases', []), p.get('brand_description', '')))
        if not self.limits.fits('sentiment', None, cost):
            await run_db(partial(save, None, error='Оценка токенов тональности превышает локальный лимит TPM'))
            return
        async with self.limits.reserve('sentiment', stop.is_set, token_cost=cost) as lease:
            if lease is None:
                return
            attempt = await self._begin('sentiment', row, stop, 'sentiment', provider_host(metadata['endpoint']), metadata['model'])
            if attempt is None:
                return
            lease.dispatch()
            try:
                sentiment = await asyncio.wait_for(attempt.call_async(classifier.classify, p['brand'], answer), self.sentiment_timeout)
                parse_sentiment(asdict(sentiment), answer)
            except Exception as exc:
                self.limits.note_failure('sentiment', exc)
                await run_db(partial(save, None, error=external_error(exc, 'sentiment', 'Не удалось определить тональность')))
                return
        await run_db(partial(save, sentiment))

    async def _search(self, row, stop):
        save = partial(self.repository.finish_search, row['id'])
        p = row['snapshot']['project']
        config = row['snapshot']['yandex']
        try:
            await run_db(self.search_settings.public)
            gateway = self.search_settings.gateway_snapshot()
            if gateway is None or not self.search_settings.enabled() or not config or config['mode'] != 'async':
                raise ConfigurationError('Поиск Яндекса недоступен')
        except Exception as exc:
            await run_db(partial(save, None, error=external_error(exc, 'search', 'Не удалось подготовить поиск')))
            return
        depth = config.get('depth', 10)
        depth_args = () if depth == 10 else (depth,)
        operation = row.get('operation_id') if row['status'] == 'waiting' else None
        async with self.limits.reserve('search', stop.is_set) as lease:
            if lease is None or not await self._active('search', row, stop):
                return
            loop = asyncio.get_running_loop()
            elapsed = max(0, (datetime.now(UTC) - row['started_at']).total_seconds()) if operation else 0
            deadline = loop.time() + self.search_timeout - elapsed

            async def call(method, *args):
                remaining = deadline - loop.time()
                if remaining <= 0:
                    raise TimeoutError
                return await asyncio.wait_for(method(*args), remaining)

            async def wait(delay):
                remaining = deadline - loop.time()
                if remaining <= 0 or delay >= remaining:
                    raise TimeoutError
                try:
                    await asyncio.wait_for(stop.wait(), delay)
                except TimeoutError:
                    pass

            async def fail(exc):
                self.limits.note_failure('search', exc)
                await run_db(partial(save, None, error=external_error(exc, 'search', 'Не удалось получить результаты Яндекса')))

            if operation is None:
                attempt = await self._begin('search', row, stop, 'search_submit', 'searchapi.api.cloud.yandex.net')
                if attempt is None:
                    return
                lease.dispatch()
                try:
                    operation = await call(attempt.call_async, gateway.submit, p['queries'][0]['text'], config['region'], *depth_args)
                    if not isinstance(operation, str) or not operation.strip():
                        raise ProviderError('API не вернул идентификатор операции', kind='payload')
                except Exception as exc:
                    await fail(exc)
                    return
                if not await run_db(self.repository.mark_search_waiting, row['id'], operation):
                    return
            retries = 0
            while await self._active('search', row, stop):
                try:
                    delay = self.limits.cooldown_remaining('search')
                    if delay:
                        await wait(delay)
                        continue
                    docs = await call(gateway.result, operation, *depth_args)
                except Exception as exc:
                    self.limits.note_failure('search', exc)
                    if retries < POLL_RETRIES and can_retry_poll(exc):
                        try:
                            await wait(max(poll_backoff(retries), self.limits.cooldown_remaining('search')))
                        except TimeoutError:
                            await fail(exc)
                            return
                        retries += 1
                        continue
                    await fail(exc)
                    return
                if docs is not None:
                    await run_db(partial(save, docs[:depth]))
                    return
                try:
                    await wait(min(1, max(0, deadline - loop.time())))
                except TimeoutError as exc:
                    await fail(exc)
                    return
