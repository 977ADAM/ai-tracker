"""Real PostgreSQL: atomic scheduled admission, stale revisions and races."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from app.core import database
from app.core.errors import RunConflict, StorageError
from app.db.projects import ProjectRepository
from app.domain.projects import normalize_project
from tests.legacy.measurement_repository import MeasurementRepository
from tests.legacy.schedule_repository import ScheduleRepository
from tests.test_projects_measurements import project, snapshot
from tests.test_schedule_schema import NOW, schedule


def setup(dsn, **changes):
    p = ProjectRepository(dsn).create(normalize_project(project()))
    with database.connect(dsn) as db:
        schedule(db, project_id=p["id"], enabled=1, next_run_at=NOW, timezone="UTC", **changes)
        db.commit()
    return p, ScheduleRepository(dsn)


_DEFAULT_PREPARED = object()


def decide(repo, row, p, *, started=NOW, now=NOW, prepared=_DEFAULT_PREPARED):
    if prepared is _DEFAULT_PREPARED:
        prepared = (snapshot(), {})
    return repo.decide(row, started, p["revision"], prepared, clock=lambda: now)


def state(dsn):
    with database.connect(dsn) as db:
        return (db.execute("SELECT * FROM schedule_runs").fetchall(),
                db.execute("SELECT * FROM project_measurements").fetchall(),
                db.execute("SELECT * FROM project_schedules").fetchone())


def test_atomic_admission_and_duplicate_candidate(legacy_database_dsn):
    p, repo = setup(legacy_database_dsn)
    row = repo.due(NOW)[0]
    assert decide(repo, row, p) == "enqueued"
    assert decide(repo, row, p) is None
    logs, jobs, schedule_row = state(legacy_database_dsn)
    assert len(logs) == len(jobs) == 1
    assert logs[0]["measurement_id"] == jobs[0]["id"]
    assert jobs[0]["status"] == "queued"
    assert schedule_row["next_run_at"] == NOW + timedelta(days=1)
    with database.connect(legacy_database_dsn) as db:
        assert db.execute("SELECT count(*) FROM project_model_rows").fetchone()[0] == 1


def test_missed_span_no_catchup(legacy_database_dsn):
    p, repo = setup(legacy_database_dsn)
    now = NOW + timedelta(days=10, seconds=1)
    assert decide(repo, repo.due(now)[0], p, started=now, now=now) == "skipped_missed"
    logs, jobs, schedule_row = state(legacy_database_dsn)
    assert not jobs and logs[0]["scheduled_for"] == NOW
    assert schedule_row["next_run_at"] == NOW + timedelta(days=11)


def test_failed_configuration(legacy_database_dsn):
    p, repo = setup(legacy_database_dsn)
    assert decide(repo, repo.due(NOW)[0], p, prepared=None) == "failed"
    logs, jobs, _ = state(legacy_database_dsn)
    assert not jobs and logs[0]["outcome"] == "failed"


def test_stale_schedule_or_project_revision(legacy_database_dsn):
    p, repo = setup(legacy_database_dsn)
    row = repo.due(NOW)[0]
    with database.connect(legacy_database_dsn) as db:
        db.execute("UPDATE project_schedules SET revision=revision+1")
        db.commit()
    assert decide(repo, row, p) is None
    ProjectRepository(legacy_database_dsn).update(p["id"], normalize_project(project(brand="new")))
    assert decide(repo, repo.due(NOW)[0], p) is None
    assert state(legacy_database_dsn)[:2] == ([], [])


def test_manual_and_scheduled_admission_race(legacy_database_dsn):
    p, repo = setup(legacy_database_dsn)
    row = repo.due(NOW)[0]
    barrier = Barrier(2)
    def manual():
        barrier.wait(timeout=5)
        try:
            MeasurementRepository(legacy_database_dsn).create(p["id"], snapshot(), {}, "queued")
            return "manual"
        except RunConflict:
            return "conflict"
    def automatic():
        barrier.wait(timeout=5)
        return decide(repo, row, p)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(manual), pool.submit(automatic)
        assert (a.result(timeout=10), b.result(timeout=10)) in (("manual", "skipped_active"), ("conflict", "enqueued"))
    logs, jobs, _ = state(legacy_database_dsn)
    assert len(logs) == len(jobs) == 1


def test_transaction_rolls_back_if_journal_write_fails(legacy_database_dsn):
    p, repo = setup(legacy_database_dsn)
    # Force the last write to fail after inserting the measurement and model rows.
    with database.connect(legacy_database_dsn) as db:
        db.execute("ALTER TABLE schedule_runs ADD CONSTRAINT test_reject_enqueued CHECK (outcome <> 'enqueued')")
        db.commit()
    try:
        with pytest.raises(StorageError):
            decide(repo, repo.due(NOW)[0], p)
        logs, jobs, row = state(legacy_database_dsn)
        assert not logs and not jobs and row["next_run_at"] == NOW
    finally:
        with database.connect(legacy_database_dsn) as db:
            db.execute("ALTER TABLE schedule_runs DROP CONSTRAINT test_reject_enqueued")
            db.commit()
