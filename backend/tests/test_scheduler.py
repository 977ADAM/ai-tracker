"""Scheduler orchestration and calendar checks without database or external APIs."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.domain.schedule_calendar import next_occurrence
from app.domain.schedule_policy import missed
from app.service.scheduler import Scheduler
from tests.legacy.scheduler import Scheduler as LegacyScheduler

NOW = datetime(2026, 11, 30, 9, tzinfo=UTC)


def rule(**changes):
    return {"timezone": "UTC", "frequency": "daily", "minute_of_day": 540} | changes


@pytest.mark.parametrize("value,expected", [("1", True), ("TRUE", True), ("0", False), ("yes", False), ("", False)])
def test_global_switch(value, expected):
    assert Settings.from_env({"AI_TRACKER_SCHEDULER_ENABLED": value}).scheduler_enabled is expected
    assert not Settings.from_env({}).scheduler_enabled


@pytest.mark.parametrize("settings,expected", [
    (rule(), NOW + timedelta(days=1)),
    (rule(frequency="weekly", weekdays_mask=1 << 2), NOW + timedelta(days=2)),
    (rule(frequency="monthly", month_day=1), NOW + timedelta(days=1)),
    (rule(frequency="interval", interval_days=14, anchor_date=date(2026, 11, 23)), NOW + timedelta(days=7)),
    (rule(frequency="interval", interval_days=14, anchor_date=date(2030, 1, 1)), datetime(2030, 1, 1, 9, tzinfo=UTC)),
])
def test_next_occurrence(settings, expected):
    assert next_occurrence(settings, NOW) == expected


def test_dst_gap_and_fold():
    settings = rule(timezone="Europe/Paris", minute_of_day=150)
    assert next_occurrence(settings, datetime(2026, 3, 29, 0, tzinfo=UTC)) == datetime(2026, 3, 30, 0, 30, tzinfo=UTC)
    assert next_occurrence(settings, datetime(2026, 10, 25, 0, tzinfo=UTC)) == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    assert next_occurrence(settings, datetime(2026, 10, 25, 0, 30, tzinfo=UTC)) == datetime(2026, 10, 26, 1, 30, tzinfo=UTC)


def test_misfire_cutoff():
    assert missed(NOW - timedelta(seconds=1), NOW, NOW)
    assert not missed(NOW, NOW, NOW + timedelta(seconds=60))
    assert missed(NOW, NOW, NOW + timedelta(seconds=61))


class Repo:
    def __init__(self, candidates):
        self.candidates = candidates
        self.decisions = []
        self.reads = 0

    def due(self, now):
        self.reads += 1
        return self.candidates

    def decide(self, candidate, started, revision, prepared):
        self.decisions.append((candidate["project_id"], revision, prepared))
        return "enqueued" if prepared else "failed"


class Measurements:
    def __init__(self):
        self.projects = SimpleNamespace(get=self.get)
        self.reads = []
        self.wakes = 0

    def get(self, project_id):
        self.reads.append(project_id)
        return {"id": project_id, "revision": 2}

    def prepare_start(self, project):
        if project["id"] == "bad":
            raise ConfigurationError("invalid")
        return ({"project": project}, {})

    def wake_queue(self):
        self.wakes += 1


def candidate(id, when=NOW):
    return {"project_id": id, "next_run_at": when}


def test_disabled_scheduler_never_reads_or_starts():
    async def scenario():
        repo, measurements = Repo([candidate("p")]), Measurements()
        scheduler = LegacyScheduler(repo, measurements)
        await scheduler.startup()
        await scheduler.tick()
        await scheduler.close()
        assert repo.reads == 0 and not measurements.reads
    asyncio.run(scenario())


def test_tick_missed_and_configuration_failure_do_not_prevent_other_project():
    async def scenario():
        repo = Repo([candidate("old", NOW - timedelta(seconds=1)), candidate("bad"), candidate("ok")])
        measurements = Measurements()
        scheduler = LegacyScheduler(repo, measurements, enabled=True, clock=lambda: NOW)
        scheduler.started_at = NOW
        await scheduler.tick()
        assert measurements.reads == ["bad", "ok"]
        assert repo.decisions[:2] == [("old", None, None), ("bad", 2, None)]
        assert repo.decisions[2][0:2] == ("ok", 2)
        assert measurements.wakes == 1
    asyncio.run(scenario())


def test_startup_and_shutdown_loop():
    async def scenario():
        repo, measurements = Repo([candidate("p")]), Measurements()
        scheduler = LegacyScheduler(repo, measurements, enabled=True, clock=lambda: NOW, poll_seconds=.01)
        await scheduler.startup()
        async with asyncio.timeout(2):
            while not repo.decisions:
                await asyncio.sleep(.001)
        await scheduler.close()
        reads = repo.reads
        await asyncio.sleep(.03)
        assert repo.reads == reads and scheduler._task is None
    asyncio.run(scenario())


def test_prompt_scheduler_uses_batch_decision_and_waits_for_runtime():
    from app.core.errors import RunConflict

    class Runtime:
        ready = False

        def require_running(self):
            if not self.ready:
                raise RunConflict('not running')

    async def scenario():
        repo, measurements, runtime = Repo([candidate('ok')]), Measurements(), Runtime()
        prompt_decisions = []

        def decide_prompt(candidate, started, revision, prepared):
            prompt_decisions.append((candidate['project_id'], revision, prepared))
            return 'enqueued'

        repo.decide_prompt = decide_prompt
        scheduler = Scheduler(repo, measurements, enabled=True, clock=lambda: NOW, prompt_runtime=runtime)
        scheduler.started_at = NOW
        await scheduler.tick()
        assert repo.reads == 0
        runtime.ready = True
        await scheduler.tick()
        assert len(prompt_decisions) == 1
        assert prompt_decisions[0][:2] == ('ok', 2)
        assert not repo.decisions and measurements.wakes == 0
        runtime.ready = False
        await scheduler.tick()
        assert len(prompt_decisions) == 1

    asyncio.run(scenario())
