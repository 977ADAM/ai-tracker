"""Bounded per-query model execution with durable boundaries before each call."""

import asyncio
import logging
from threading import Lock
from time import perf_counter

from app.core import diagnostics
from app.core.errors import AppError, RunNotFound
from app.domain.sentiment import SYSTEM, sentiment_input
from app.service.async_database import run_db
from app.service.measurement_limits import MeasurementLimits

log = logging.getLogger(__name__)
MODEL_TIMEOUT_SECONDS = 120


def safe_error(error, fallback):
    return str(error) if isinstance(error, AppError) else fallback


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
                 limits: MeasurementLimits | None = None):
        if not 1 <= parallel_models <= 5:
            raise ValueError("parallel_models must be between 1 and 5")
        self.repository = repository
        self.parallel_models = parallel_models
        self.limits = limits if limits is not None else MeasurementLimits()

    async def run(self, id, cancel_event, providers, classifier, gateway=None):
        started = perf_counter()
        deferred_close = set()
        stopped = asyncio.Event()
        interrupted = False
        slots = asyncio.Semaphore(self.parallel_models)

        def should_stop():
            return cancel_event.is_set() or stopped.is_set()

        async def model(i, q, connection_id, provider, p):
            nonlocal interrupted
            # A slot covers the answer and its sentiment; at most one call per
            # provider is active because the next query waits for this group.
            async with slots:
                if should_stop():
                    return
                key = (i, connection_id)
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
                    call = ProviderCall(provider)
                    lease.dispatch()
                    task = asyncio.create_task(
                        asyncio.to_thread(call.answer, q["text"])
                    )
                    try:
                        answer = await asyncio.wait_for(
                            asyncio.shield(task), MODEL_TIMEOUT_SECONDS
                        )
                    except (TimeoutError, asyncio.CancelledError) as exc:
                        # No retry: a timed-out thread can still be using its client.
                        # Stop admission before releasing the slot; other in-flight
                        # calls may save their results before the terminal commit.
                        interrupted = True
                        stopped.set()
                        deferred_close.add(connection_id)

                        call.defer_close()
                        lease.hold_until(task)
                        task.add_done_callback(consume_result)
                        await run_db(
                            self.repository.save_answer, id, key, None,
                            "Вызов модели прерван или превысил 120 секунд",
                        )
                        if isinstance(exc, asyncio.CancelledError):
                            raise
                        return
                    except Exception as exc:  # noqa: BLE001 - isolate external failure
                        if not await run_db(
                            self.repository.save_answer, id, key, None,
                            safe_error(exc, "Не удалось получить ответ модели"),
                        ):
                            stopped.set()
                        return
                if not await run_db(self.repository.save_answer, id, key, answer):
                    stopped.set()
                    return
                if should_stop():
                    return
                cost = self.limits.rates.estimate(
                    SYSTEM, sentiment_input(p["brand"], answer.text,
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
                        lease.dispatch()
                        try:
                            sentiment = await asyncio.wait_for(
                                classifier.classify(p["brand"], answer.text), 120
                            )
                        except Exception as exc:  # noqa: BLE001 - isolate external failure
                            await run_db(
                                self.repository.save_sentiment, id, key, None,
                                safe_error(exc, "Не удалось определить тональность"),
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
            p = (await run_db(self.repository.get, id))["snapshot"]["project"]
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
                    await run_db(self.repository.finish, id, "interrupted")
                    return
                if should_stop():
                    return
                if gateway is not None:
                    async with self.limits.reserve("search", should_stop) as lease:
                        if lease is None or should_stop():
                            return
                        if cancel_event.is_set() or not await run_db(
                            self.repository.mark_sent, id, "search", i
                        ):
                            return
                        if cancel_event.is_set():
                            return
                        try:
                            async with asyncio.timeout(120):
                                operation = await gateway.submit(
                                    q["text"], p.get("yandex_region", 213)
                                )
                                if not await run_db(
                                    self.repository.save_search_operation, id, i, operation
                                ):
                                    return
                                while not cancel_event.is_set():
                                    docs = await gateway.result(operation)
                                    if docs is not None:
                                        await run_db(
                                            self.repository.save_search_result, id, i, docs
                                        )
                                        break
                                    try:
                                        await asyncio.wait_for(cancel_event.wait(), 1)
                                    except TimeoutError:
                                        pass
                        except Exception as exc:  # noqa: BLE001 - keep one external failure isolated
                            await run_db(
                                self.repository.save_search_result,
                                id,
                                i,
                                None,
                                safe_error(exc, "Не удалось получить результаты Яндекса"),
                            )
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
            try:
                await run_db(self.repository.finish, id, "interrupted")
            except RunNotFound:
                return
        except Exception:
            log.error("Ошибка выполнения замера: measurement_id=%s request_id=%s", id, diagnostics.request_id.get())
            await run_db(self.repository.finish, id, "failed")
        finally:
            for connection_id, provider in providers.items():
                if connection_id not in deferred_close:
                    close_provider(provider)
            log.info(
                "measurement_worker measurement_id=%s request_id=%s duration_ms=%.3f",
                id, diagnostics.request_id.get(), diagnostics.elapsed_ms(started),
            )
