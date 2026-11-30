"""Queue admission and restart without provider calls or a database server."""

import asyncio
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.service.measurements import MeasurementService


class QueueRepository:
    def __init__(self, states):
        self.states = dict(states)
        self.claimed = []
        self.locked = False

    def acquire_engine_lock(self):
        self.locked = True
        return SimpleNamespace(close=lambda: setattr(self, "locked", False))

    def requeue_running(self):
        assert self.locked
        for id, status in self.states.items():
            if status == "running":
                self.states[id] = "queued"

    def recovery_ids(self):
        return [id for id, status in self.states.items() if status in ("queued", "running")]

    def prepare_recovery(self, id):
        if self.states[id] not in ("queued", "running"):
            return None
        self.states[id] = "running"
        self.claimed.append(id)
        return object()

    def cancel(self, id):
        self.states[id] = "cancelled"
        return {"status": "cancelled"}

    def progress(self, id):
        return {"status": self.states[id]}


async def until(predicate):
    async with asyncio.timeout(3):
        while not predicate():
            await asyncio.sleep(0.001)


def make_service(repo, limit):
    service = MeasurementService(repo, None, None, None, None, None, max_active=limit)
    gates = {id: asyncio.Event() for id in repo.states}
    active = set()
    peak = []

    async def work(id, event, *args, **kwargs):
        active.add(id)
        peak.append(len(active))
        try:
            await gates[id].wait()
            if not event.is_set():
                repo.states[id] = "completed"
        finally:
            active.remove(id)

    async def resume(id, plan):
        service._schedule(id, {}, None, None, recovery=plan)

    service.worker.run = work
    service._resume = resume
    return service, gates, peak


def test_fifo_and_automatic_dispatch_after_completion_and_cancel():
    async def scenario():
        repo = QueueRepository((id, "queued") for id in "abcde")
        service, gates, peak = make_service(repo, 2)
        await service.startup()
        try:
            assert repo.claimed == ["a", "b"]
            await service.cancel("c")
            gates["a"].set()
            await until(lambda: repo.claimed == ["a", "b", "d"])
            await service.cancel("b")
            await until(lambda: repo.claimed == ["a", "b", "d", "e"])
            assert repo.states["c"] == "cancelled"
            gates["d"].set()
            gates["e"].set()
            await until(lambda: not service.tasks)
            assert max(peak) == 2
        finally:
            await service.close()
        assert not repo.locked
    asyncio.run(scenario())


def test_startup_requeues_previous_running_work_respects_lower_capacity():
    async def scenario():
        repo = QueueRepository([("a", "running"), ("b", "running"), ("c", "queued")])
        service, gates, _ = make_service(repo, 1)
        await service.startup()
        assert repo.states == {"a": "running", "b": "queued", "c": "queued"}
        await service.close()
        assert repo.states["a"] == "running"  # next owner will requeue again
        second, gates, _ = make_service(repo, 1)
        await second.startup()
        try:
            assert repo.claimed == ["a", "a"]
            gates["a"].set()
            await until(lambda: repo.claimed[-1] == "b")
            assert repo.states["c"] == "queued"
        finally:
            await second.close()
    asyncio.run(scenario())


def test_concurrent_dispatch_is_serialized():
    async def scenario():
        repo = QueueRepository((id, "queued") for id in "abc")
        service, _, peak = make_service(repo, 1)
        try:
            await asyncio.gather(*(service._dispatch() for _ in range(6)))
            assert repo.claimed == ["a"]
            assert list(service.tasks) == ["a"]
            assert max(peak) == 1
        finally:
            await service.close()
    asyncio.run(scenario())


@pytest.mark.parametrize("value,expected", [("1", 1), ("16", 16), ("0", 3), ("17", 3), ("bad", 3)])
def test_active_measurement_setting(value, expected):
    assert Settings.from_env({"AI_TRACKER_MEASUREMENT_MAX_ACTIVE": value}).measurement_max_active == expected


def test_start_persists_snapshot_without_constructing_provider_while_queue_full():
    async def scenario():
        repo = QueueRepository([("a", "queued")])
        service, _, _ = make_service(repo, 1)
        project = {"name": "Project", "brand": "Brand", "site_url": "https://example.com",
                   "queries": [{"text": "q"}], "connection_ids": ["p"], "yandex_enabled": False}
        service.projects = SimpleNamespace(get=lambda id: project)
        service.connections = SimpleNamespace(require=lambda id: SimpleNamespace(
            id="p", name="P", kind="openai", endpoint="https://example.com", model="test",
            answer_mode="text", thinking_disabled=False), api_key=lambda id: "fake-secret")
        service.seo_settings = SimpleNamespace(build_client=lambda: SimpleNamespace(
            endpoint="https://example.com", model="judge"))
        service.provider_factory = lambda *args: pytest.fail("Provider created while queued")
        created = []

        def create(project_id, snapshot, estimate, status):
            assert status == "queued"
            created.append((project_id, snapshot, estimate))
            repo.states["b"] = status
            return "b"

        repo.create = create
        await service.startup()
        try:
            result = await service.start("project-b")
            assert result["id"] == "b" and result["status"] == "queued"
            assert repo.claimed == ["a"]
            assert created[0][1]["project"]["queries"] == [{"text": "q"}]
            assert "fake-secret" not in repr(created)
            await service.cancel("b")
            assert repo.states["b"] == "cancelled"
        finally:
            await service.close()
    asyncio.run(scenario())
