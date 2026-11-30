"""Thread handoff and cancellation tests with no real provider or database."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from app.core import diagnostics
from app.service.async_database import run_db
from app.service.measurement_worker import MeasurementWorker
from app.service.measurements import MeasurementService


async def wait_thread(event):
    async with asyncio.timeout(3):
        while not event.is_set():
            await asyncio.sleep(0.001)


def test_db_call_keeps_loop_responsive_and_copies_context():
    async def scenario():
        loop_thread = threading.get_ident()
        entered, release = threading.Event(), threading.Event()
        token = diagnostics.request_id.set("test-request")

        def query():
            entered.set()
            assert release.wait(3)
            return threading.get_ident(), diagnostics.request_id.get()

        task = asyncio.create_task(run_db(query))
        try:
            await wait_thread(entered)
            assert not task.done()
        finally:
            release.set()
            diagnostics.request_id.reset(token)
        thread, request_id = await task
        assert thread != loop_thread
        assert request_id == "test-request"

    asyncio.run(scenario())


def test_cancellation_drains_write_and_runs_cleanup_once():
    async def scenario():
        entered, release = threading.Event(), threading.Event()
        calls = []

        def create():
            entered.set()
            assert release.wait(3)
            calls.append("committed")
            return "measurement"

        async def cleanup(id):
            calls.append(("cleanup", id))

        task = asyncio.create_task(run_db(create, on_cancel=cleanup))
        try:
            await wait_thread(entered)
            for _ in range(2):
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done()
            assert calls == []
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert calls == ["committed", ("cleanup", "measurement")]

    asyncio.run(scenario())


def test_db_failure_propagates():
    def fail():
        raise ValueError("failure")

    with pytest.raises(ValueError, match="failure"):
        asyncio.run(run_db(fail))


class Provider:
    def __init__(self):
        self.answered = 0
        self.closed = False

    def answer(self, text):
        self.answered += 1
        return SimpleNamespace(text=text)

    def close(self):
        self.closed = True


class Repository:
    def __init__(self):
        self.calls = []
        self.threads = []
        self.entered, self.release = threading.Event(), threading.Event()
        self.block_mark = False

    def record(self, name):
        self.calls.append(name)
        self.threads.append(threading.get_ident())

    def get(self, id):
        self.record("get")
        return {
            "snapshot": {"project": {"queries": [{"text": "q"}], "brand": "b"}},
            "aggregates": {"successful": 1},
        }

    def mark_sent(self, id, kind, key):
        self.record(kind)
        if self.block_mark and kind == "model":
            self.entered.set()
            assert self.release.wait(3)
        return True

    def save_answer(self, *args):
        self.record("answer")
        return True

    def save_sentiment(self, *args):
        self.record("save_sentiment")
        return True

    def save_search_operation(self, *args):
        self.record("search_operation")
        return True

    def save_search_result(self, *args):
        self.record("search_result")
        return True

    def finish(self, id, status):
        self.record(status)

    def cancel(self, id):
        self.record("cancelled")
        return {"status": "cancelled"}


def test_worker_preserves_order_and_offloads_all_repository_calls():
    async def scenario():
        repository, provider = Repository(), Provider()

        class Classifier:
            async def classify(self, brand, text):
                return object()

        await MeasurementWorker(repository).run(
            "m", asyncio.Event(), {"p": provider}, Classifier()
        )
        assert repository.calls == [
            "get", "model", "answer", "sentiment", "save_sentiment", "get", "completed"
        ]
        assert all(t != threading.get_ident() for t in repository.threads)
        assert provider.answered == 1 and provider.closed

    asyncio.run(scenario())


def test_worker_cancellation_waits_for_mark_sent_and_never_calls_provider():
    async def scenario():
        repository, provider = Repository(), Provider()
        repository.block_mark = True
        event = asyncio.Event()
        worker = asyncio.create_task(
            MeasurementWorker(repository).run("m", event, {"p": provider}, None)
        )
        try:
            await wait_thread(repository.entered)
            event.set()
            worker.cancel()
            await asyncio.sleep(0)
            assert not worker.done()
            assert repository.calls == ["get", "model"]
        finally:
            repository.release.set()
        await worker
        assert repository.calls == ["get", "model", "interrupted"]
        assert provider.answered == 0 and provider.closed

    asyncio.run(scenario())


def test_cancel_event_signaled_on_loop_after_repository_cancel():
    async def scenario():
        repository = Repository()
        service = MeasurementService(repository, None, None, None, None, None)
        loop_thread = threading.get_ident()

        class Event(asyncio.Event):
            def set(self):
                assert threading.get_ident() == loop_thread
                assert repository.calls == ["cancelled"]
                super().set()

        event = service.events["m"] = Event()
        assert await service.cancel("m") == {"status": "cancelled"}
        assert event.is_set()
        assert repository.threads[0] != loop_thread

    asyncio.run(scenario())


def test_shutdown_closes_worker_even_before_it_starts():
    async def scenario():
        repository, provider = Repository(), Provider()
        service = MeasurementService(repository, None, None, None, None, None)
        event = service.events["m"] = asyncio.Event()
        service.tasks["m"] = asyncio.create_task(
            MeasurementWorker(repository).run("m", event, {"p": provider}, None)
        )
        await service.close()
        assert repository.calls == ["interrupted"]
        assert provider.answered == 0 and provider.closed

    asyncio.run(scenario())


def test_cancelled_start_interrupts_committed_measurement_without_paid_calls():
    async def scenario():
        repository = Repository()

        def create(*args):
            repository.record("create")
            repository.entered.set()
            assert repository.release.wait(3)
            return "m"

        repository.create = create
        project = {
            "queries": [{"text": "q"}],
            "connection_ids": ["p"],
            "yandex_enabled": False,
            "brand": "b",
        }
        connection = SimpleNamespace(
            id="p", name="test", kind="openai", endpoint="https://example.com",
            model="test", answer_mode="text", thinking_disabled=False,
        )

        def provider_factory(*args):
            pytest.fail("No paid provider may be constructed after cancellation")

        service = MeasurementService(
            repository,
            SimpleNamespace(get=lambda id: project),
            SimpleNamespace(require=lambda id: connection, api_key=lambda id: "fake"),
            SimpleNamespace(build_client=lambda: SimpleNamespace(endpoint="fake", model="fake")),
            None,
            provider_factory,
        )
        task = asyncio.create_task(service.start("project"))
        try:
            await wait_thread(repository.entered)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done()
        finally:
            repository.release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert repository.calls == ["create", "interrupted"]
        assert not service.tasks and not service.events

    asyncio.run(scenario())


def test_worker_offloads_search_repository_calls():
    async def scenario():
        repository = Repository()

        class Gateway:
            async def submit(self, text, region):
                assert repository.calls == ["get", "search"]
                return "operation"

            async def result(self, operation):
                assert repository.calls[-1] == "search_operation"
                return []

        await MeasurementWorker(repository).run(
            "m", asyncio.Event(), {}, None, Gateway()
        )
        assert repository.calls == [
            "get", "search", "search_operation", "search_result", "get", "completed"
        ]
        assert all(t != threading.get_ident() for t in repository.threads)

    asyncio.run(scenario())


def test_cancel_request_cancellation_still_signals_committed_state():
    async def scenario():
        repository = Repository()
        service = MeasurementService(repository, None, None, None, None, None)
        event = service.events["m"] = asyncio.Event()

        def cancel(id):
            repository.entered.set()
            assert repository.release.wait(3)
            return {"status": "cancelled"}

        repository.cancel = cancel
        task = asyncio.create_task(service.cancel("m"))
        try:
            await wait_thread(repository.entered)
            task.cancel()
            await asyncio.sleep(0)
            assert not task.done() and not event.is_set()
        finally:
            repository.release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert event.is_set()

    asyncio.run(scenario())
