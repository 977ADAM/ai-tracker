"""Bounded per-query model execution with durable boundaries before each call."""

import asyncio
import logging
from threading import Lock
from time import perf_counter

from app.core import diagnostics
from app.core.errors import AppError, ProviderError, RunNotFound
from app.core.retry_policy import POLL_RETRIES, can_retry_poll, poll_backoff
from app.domain.api_usage import provider_host
from app.domain.measurement_recovery import RecoveryPlan
from app.domain.sentiment import SYSTEM, sentiment_input
from app.service.api_usage import UsageTracker
from app.service.async_database import run_db
from app.service.measurement_limits import MeasurementLimits

log = logging.getLogger(__name__)
MODEL_TIMEOUT_SECONDS = 120


def safe_error(error, fallback):
    return str(error) if isinstance(error, AppError) else fallback


def external_error(error, kind, fallback):
    """Log only bounded, non-sensitive classifications, never upstream bodies."""
    category = error.kind if isinstance(error, ProviderError) else (
        "timeout" if isinstance(error, TimeoutError) else "external"
    )
    if category not in {"provider", "timeout", "rate_limit", "authorization", "unavailable",
                        "transport", "payload", "rejected", "external"}:
        category = "external"
    log.warning("measurement_external_error operation=%s category=%s request_id=%s",
                kind, category, diagnostics.request_id.get())
    if category == "timeout" and not isinstance(error, AppError):
        return f"{fallback}: превышено время ожидания"
    return safe_error(error, fallback)


def close_provider(provider):
    try:
        provider.close()
    except Exception:  # noqa: BLE001 - safe external boundary
        log.warning("Не удалось закрыть клиент замера")


class ProviderCall:
    """Hand deferred close to the actual thread, not its cancellable task."""

    def __init__(self, provider):
        self.provider = provider
        self.lock = Lock()
        self.finished = False
        self.deferred = False

    def answer(self, text):
        try:
            return self.provider.answer(text)
        finally:
            with self.lock:
                self.finished = True
                close = self.deferred
            if close:
                close_provider(self.provider)

    def defer_close(self):
        with self.lock:
            self.deferred = True
            close = self.finished
        if close:
            close_provider(self.provider)


def consume_result(task):
    if not task.cancelled():
        task.exception()


class MeasurementWorker:
    def __init__(self, repository, *, parallel_models: int = 3,
                 limits: MeasurementLimits | None = None,
                 model_timeout: float | None = None,
                 sentiment_timeout: float = 120, search_timeout: float = 120,
                 usage: UsageTracker | None = None):
        if not 1 <= parallel_models <= 5:
            raise ValueError("parallel_models must be between 1 and 5")
        self.model_timeout = MODEL_TIMEOUT_SECONDS if model_timeout is None else model_timeout
        self.sentiment_timeout = sentiment_timeout
        self.search_timeout = search_timeout
        if not all(0 < value <= 3600 for value in (
            self.model_timeout, self.sentiment_timeout, self.search_timeout
        )):
            raise ValueError("measurement timeouts must be positive and at most 3600 seconds")
        self.repository = repository
        self.usage = usage if usage is not None else UsageTracker()
        self.parallel_models = parallel_models
        self.limits = limits if limits is not None else MeasurementLimits()
        self._deferred_tasks: set[asyncio.Task] = set()

    def _track_deferred(self, task):
        self._deferred_tasks.add(task)
        task.add_done_callback(self._deferred_tasks.discard)
        task.add_done_callback(consume_result)

    async def drain(self):
        # Do not release engine ownership while our own synchronous calls run.
        if self._deferred_tasks:
            await asyncio.gather(*(asyncio.shield(t) for t in self._deferred_tasks),
                                 return_exceptions=True)

    async def run(self, id, cancel_event, providers, classifier, gateway=None, *,
                  recovery: RecoveryPlan | None = None,
                  pause_event: asyncio.Event | None = None):
        started = perf_counter()
        deferred_close = set()
        stopped = asyncio.Event()
        interrupted = False
        slots = asyncio.Semaphore(self.parallel_models)

        def should_stop():
            return cancel_event.is_set() or stopped.is_set()

        def pausing():
            return pause_event is not None and pause_event.is_set()

        async def model(i, q, connection_id, provider, p):
            nonlocal interrupted
            # A slot covers the answer and its sentiment; at most one call per
            # provider is active because the next query waits for this group.
            async with slots:
                if should_stop():
                    return
                key = (i, connection_id)
                if recovery is not None and key not in recovery.pending_models:
                    if key in recovery.pending_sentiments:
                        await classify(key, p, recovery.pending_sentiments[key])
                    return
                if connection_id in deferred_close:
                    # The earlier timed-out client is quarantined for this run.
                    # No new external call or sent marker for this row.
                    if not await run_db(
                        self.repository.save_answer, id, key, None,
                        "Модель пропущена после таймаута предыдущего запроса",
                    ):
                        stopped.set()
                    return
                cost = self.limits.rates.estimate(q["text"])
                if not self.limits.fits("model", connection_id, cost):
                    if not await run_db(
                        self.repository.save_answer, id, key, None,
                        "Оценка токенов запроса превышает локальный лимит TPM",
                    ):
                        stopped.set()
                    return
                async with self.limits.reserve(
                    "model", should_stop, connection_id, token_cost=cost
                ) as lease:
                    if lease is None or should_stop():
                        return
                    if not await run_db(self.repository.mark_sent, id, "model", key):
                        stopped.set()
                        return
                    if should_stop():
                        return
                    metadata = connections.get(connection_id, {})
                    host = ("api.deepseek.com" if metadata.get("answer_mode") == "deepseek_web"
                            else provider_host(metadata.get("endpoint", "")))
                    attempt = await self.usage.begin(
                        "model", host, metadata.get("model"), measurement_id=id,
                        query_index=i, connection_id=connection_id,
                    )
                    if should_stop():
                        return
                    call = ProviderCall(provider)
                    lease.dispatch()
                    task = asyncio.create_task(
                        asyncio.to_thread(attempt.call_sync, call.answer, q["text"])
                    )
                    try:
                        done, _ = await asyncio.wait({task}, timeout=self.model_timeout)
                    except asyncio.CancelledError:
                        interrupted = True
                        stopped.set()
                        deferred_close.add(connection_id)
                        call.defer_close()
                        lease.hold_until(task)
                        self._track_deferred(task)
                        if not pausing():
                            await run_db(
                                self.repository.save_answer, id, key, None,
                                "Вызов модели прерван",
                            )
                        raise
                    if not done:
                        # A real thread can still be active. Quarantine only its
                        # client; independent models and queries can continue.
                        deferred_close.add(connection_id)
                        call.defer_close()
                        lease.hold_until(task)
                        self._track_deferred(task)
                        if not await run_db(
                            self.repository.save_answer, id, key, None,
                            external_error(TimeoutError(), "model", "Не удалось получить ответ модели"),
                        ):
                            stopped.set()
                        return
                    try:
                        answer = task.result()
                        if metadata.get("answer_mode") == "catalog_web" and answer.search_status != "completed":
                            raise ProviderError("API не подтвердил выполнение интернет-поиска", kind="payload")
                    except Exception as exc:  # noqa: BLE001 - isolate external failure
                        self.limits.note_failure("model", exc, connection_id)
                        if not await run_db(
                            self.repository.save_answer, id, key, None,
                            external_error(exc, "model", "Не удалось получить ответ модели"),
                        ):
                            stopped.set()
                        return
                if not await run_db(self.repository.save_answer, id, key, answer):
                    stopped.set()
                    return
                if should_stop():
                    return
                await classify(key, p, answer.text)

        async def classify(key, p, text):
            if should_stop():
                return
            cost = self.limits.rates.estimate(
                SYSTEM, sentiment_input(p["brand"], text,
                                        p.get("brand_aliases", []),
                                        p.get("brand_description", "")),
            )
            if not self.limits.fits("sentiment", None, cost):
                await run_db(
                    self.repository.save_sentiment, id, key, None,
                    "Оценка токенов тональности превышает локальный лимит TPM",
                )
                return
            async with self.limits.reserve("sentiment", should_stop, token_cost=cost) as lease:
                if lease is None or should_stop():
                    return
                if await run_db(self.repository.mark_sent, id, "sentiment", key):
                    if should_stop():
                        return
                    metadata = snapshot.get("classifier", {})
                    attempt = await self.usage.begin(
                        "sentiment", provider_host(metadata.get("endpoint", "")), metadata.get("model"),
                        measurement_id=id, query_index=key[0], connection_id=key[1],
                    )
                    if should_stop():
                        return
                    lease.dispatch()
                    try:
                        sentiment = await asyncio.wait_for(
                            attempt.call_async(classifier.classify, p["brand"], text), self.sentiment_timeout
                        )
                    except Exception as exc:  # noqa: BLE001 - isolate external failure
                        self.limits.note_failure("sentiment", exc)
                        await run_db(
                            self.repository.save_sentiment, id, key, None,
                            external_error(exc, "sentiment", "Не удалось определить тональность"),
                        )
                    else:
                        await run_db(self.repository.save_sentiment, id, key, sentiment)

        async def run_model(*args):
            nonlocal interrupted
            try:
                await model(*args)
            except asyncio.CancelledError:
                interrupted = True
                stopped.set()
                raise
            except Exception:
                stopped.set()
                raise

        try:
            if should_stop():
                return
            snapshot = recovery.snapshot if recovery else (await run_db(self.repository.get, id))["snapshot"]
            p = snapshot["project"]
            connections = {c["connection_id"]: c for c in snapshot.get("connections", [])}
            for i, q in enumerate(p["queries"]):
                if should_stop():
                    return
                # Structured concurrency: no child can outlive terminal-state
                # persistence, except a shielded external thread with its own
                # deferred client close. A repository failure drains siblings.
                try:
                    async with asyncio.TaskGroup() as group:
                        for connection_id, provider in providers.items():
                            group.create_task(
                                run_model(i, q, connection_id, provider, p)
                            )
                except* RunNotFound:
                    stopped.set()
                if interrupted:
                    if not pausing():
                        await run_db(self.repository.finish, id, "interrupted")
                    return
                if should_stop():
                    return
                if gateway is not None and (recovery is None or i in recovery.pending_search):
                    async with self.limits.reserve("search", should_stop) as lease:
                        if lease is None or should_stop():
                            return
                        operation = recovery.pending_search[i] if recovery is not None else None
                        if operation is None:
                            if cancel_event.is_set() or not await run_db(
                                self.repository.mark_sent, id, "search", i
                            ):
                                return
                            if cancel_event.is_set():
                                return
                        deadline = asyncio.get_running_loop().time() + self.search_timeout

                        async def search_call(method, *args, deadline=deadline):
                            remaining = deadline - asyncio.get_running_loop().time()
                            if remaining <= 0:
                                raise TimeoutError
                            return await asyncio.wait_for(method(*args), remaining)

                        async def search_failed(exc, *, query_index=i):
                            await run_db(
                                self.repository.save_search_result, id, query_index, None,
                                external_error(exc, "search", "Не удалось получить результаты Яндекса"),
                            )

                        depth = p.get("yandex_depth", 10)
                        # Keep legacy two-argument gateways compatible for TOP-10.
                        depth_args = () if depth == 10 else (depth,)
                        if operation is None:
                            attempt = await self.usage.begin(
                                "search_submit", "searchapi.api.cloud.yandex.net",
                                measurement_id=id, query_index=i,
                            )
                            if should_stop():
                                return
                            try:
                                operation = await search_call(
                                    attempt.call_async, gateway.submit, q["text"], p.get("yandex_region", 213), *depth_args
                                )
                            except Exception as exc:  # noqa: BLE001 - external boundary
                                self.limits.note_failure("search", exc)
                                await search_failed(exc)
                                continue
                            if not await run_db(
                                self.repository.save_search_operation, id, i, operation
                            ):
                                return
                        async def wait_poll(delay, *, deadline=deadline):
                            if cancel_event.is_set():
                                return
                            remaining = deadline - asyncio.get_running_loop().time()
                            if remaining <= 0 or delay >= remaining:
                                raise TimeoutError
                            if delay > 0:
                                try:
                                    await asyncio.wait_for(cancel_event.wait(), delay)
                                except TimeoutError:
                                    pass

                        retries = 0  # Total retry budget per submitted operation.
                        while not cancel_event.is_set():
                            try:
                                while not cancel_event.is_set():
                                    delay = self.limits.cooldown_remaining("search")
                                    if not delay:
                                        break
                                    await wait_poll(delay)
                                if cancel_event.is_set():
                                    return
                                docs = await search_call(gateway.result, operation, *depth_args)
                            except Exception as exc:  # noqa: BLE001 - external boundary
                                self.limits.note_failure("search", exc)
                                if retries < POLL_RETRIES and can_retry_poll(exc):
                                    delay = max(poll_backoff(retries),
                                                self.limits.cooldown_remaining("search"))
                                    retries += 1
                                    try:
                                        await wait_poll(delay)
                                    except TimeoutError:
                                        await search_failed(exc)
                                        break
                                    continue
                                await search_failed(exc)
                                break
                            if cancel_event.is_set():
                                return
                            if docs is not None:
                                await run_db(self.repository.save_search_result, id, i, docs[:depth])
                                break
                            remaining = deadline - asyncio.get_running_loop().time()
                            if remaining <= 0:
                                await search_failed(TimeoutError())
                                break
                            try:
                                await asyncio.wait_for(cancel_event.wait(), min(1, remaining))
                            except TimeoutError:
                                pass
            if not cancel_event.is_set():
                report = (await run_db(self.repository.get, id))["aggregates"]
                if not cancel_event.is_set():
                    await run_db(
                        self.repository.finish,
                        id,
                        "completed" if report["successful"] else "failed",
                    )
        except RunNotFound:
            return
        except asyncio.CancelledError:
            if pausing():
                return
            try:
                await run_db(self.repository.finish, id, "interrupted")
            except RunNotFound:
                return
        except Exception:  # noqa: BLE001 - terminal worker boundary persists failed status
            log.error("Ошибка выполнения замера: measurement_id=%s request_id=%s", id, diagnostics.request_id.get())
            await run_db(self.repository.finish, id, "failed")
        finally:
            for connection_id, provider in providers.items():
                if provider is not None and connection_id not in deferred_close:
                    close_provider(provider)
            log.info(
                "measurement_worker measurement_id=%s request_id=%s duration_ms=%.3f",
                id, diagnostics.request_id.get(), diagnostics.elapsed_ms(started),
            )
