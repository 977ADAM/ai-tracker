"""SCH-002: real PostgreSQL constraints and non-destructive migration."""

from datetime import UTC, datetime

import pytest

from app.core import database
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import (
    migrate,
    seed,
    source_fingerprints,
    temporary_schema,
)
from tests.test_migration_legacy_drop import run_alembic

NOW = datetime(2026, 11, 30, 9, tzinfo=UTC)
NEXT = datetime(2026, 12, 1, 9, tzinfo=UTC)


def project(db, id="p"):
    db.execute("INSERT INTO projects(id,created_at,updated_at) VALUES(?,?,?)", (id, "now", "now"))


def measurement(db, id="m", project_id="p"):
    db.execute("INSERT INTO project_measurements VALUES(?,?,?,?,?,?,?,?)",
               (id, project_id, "{}", "key", "{}", "completed", "now", "now"))


def schedule(db, **overrides):
    fields = {
        "project_id": "p",
        "enabled": 0,
        "frequency": "daily",
        "timezone": "Europe/Paris",
        "minute_of_day": 540,
        "weekdays_mask": None,
        "month_day": None,
        "interval_days": None,
        "anchor_date": None,
        "next_run_at": None,
    }
    fields.update(overrides)
    columns = ",".join(fields)
    placeholders = ",".join("?" for _ in fields)
    db.execute(f"INSERT INTO project_schedules ({columns}) VALUES ({placeholders})", tuple(fields.values()))


def occurrence(db, *, project_id="p", scheduled_for=NOW, outcome="enqueued", measurement_id=None):
    db.execute("""INSERT INTO schedule_runs(project_id,scheduled_for,schedule_revision,outcome,measurement_id)
               VALUES(?,?,1,?,?)""", (project_id, scheduled_for, outcome, measurement_id))


@pytest.mark.parametrize("fields", [
    {},
    {"frequency": "weekly", "weekdays_mask": 21},
    {"frequency": "monthly", "month_day": 28},
    {"frequency": "interval", "interval_days": 14, "anchor_date": NOW.date()},
    {"enabled": 1, "next_run_at": NEXT},
])
def test_valid_schedules(database_dsn, fields):
    with database.connect(database_dsn) as db:
        project(db)
        schedule(db, **fields)
        row = db.execute("SELECT * FROM project_schedules").fetchone()
        assert row["revision"] == 1
        assert row["enabled"] == fields.get("enabled", 0)
        assert row["next_run_at"] == fields.get("next_run_at")
        with pytest.raises(database.UniqueViolation):
            schedule(db, **fields)


@pytest.mark.parametrize("fields", [
    {"frequency": "weekly"},
    {"frequency": "weekly", "weekdays_mask": 128},
    {"frequency": "daily", "month_day": 1},
    {"frequency": "monthly"},
    {"frequency": "monthly", "month_day": 29},
    {"frequency": "interval", "interval_days": 14},
    {"frequency": "interval", "interval_days": 0, "anchor_date": NOW.date()},
    {"enabled": 1},
    {"enabled": 0, "next_run_at": NEXT},
    {"minute_of_day": 1440},
    {"timezone": " "},
])
def test_invalid_schedules(database_dsn, fields):
    with database.connect(database_dsn) as db:
        project(db)
        with pytest.raises(database.IntegrityError):
            schedule(db, **fields)


def test_due_index_and_occurrence_identity(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        project(db)
        schedule(db, enabled=1, next_run_at=NEXT)
        measurement(db)
        occurrence(db, measurement_id="m")
        assert db.execute("SELECT project_id FROM project_schedules WHERE enabled=1 AND next_run_at<=?",
                          (NEXT,)).fetchone()[0] == "p"
        assert db.execute("SELECT 1 FROM pg_indexes WHERE schemaname=current_schema() AND indexname='project_schedules_due'").fetchone()
        # Same instant with a different offset is still the same occurrence.
        with pytest.raises(database.UniqueViolation):
            occurrence(db, scheduled_for="2026-11-30T10:00:00+01:00", outcome="skipped_active")


@pytest.mark.parametrize("outcome,project_id,measurement_id", [
    ("enqueued", "other", "m"),
    ("skipped_active", "p", "m"),
    ("enqueued", "p", "missing"),
    ("invalid", "p", None),
])
def test_invalid_run_links(legacy_database_dsn, outcome, project_id, measurement_id):
    with database.connect(legacy_database_dsn) as db:
        project(db)
        project(db, "other")
        measurement(db)
        with pytest.raises(database.IntegrityError):
            occurrence(db, project_id=project_id, outcome=outcome, measurement_id=measurement_id)


def test_measurement_can_only_link_to_one_occurrence(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        project(db)
        measurement(db)
        occurrence(db, measurement_id="m")
        with pytest.raises(database.UniqueViolation):
            occurrence(db, scheduled_for=NEXT, measurement_id="m")


def test_measurement_deletion_retains_occurrence_project_deletion_cascades(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        project(db)
        schedule(db)
        measurement(db)
        occurrence(db, measurement_id="m")
        db.execute("DELETE FROM project_measurements WHERE id='m'")
        row = db.execute("SELECT * FROM schedule_runs").fetchone()
        assert row["outcome"] == "enqueued" and row["measurement_id"] is None
        measurement(db, id="m2")
        occurrence(db, scheduled_for=NEXT, measurement_id="m2")
        db.execute("DELETE FROM projects WHERE id='p'")
        assert db.execute("SELECT count(*) FROM schedule_runs").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM project_schedules").fetchone()[0] == 0


def test_upgrade_preserves_history_and_downgrade_refuses_schedule_loss():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0004_measurement_queue")
        seed(dsn, projects=1, measurements=2, prompts=1, models=1)
        before = source_fingerprints(dsn)
        migrate(dsn, "upgrade", "0005_project_schedules")
        assert source_fingerprints(dsn) == before
        with database.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM project_schedules").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM schedule_runs").fetchone()[0] == 0
            schedule(db, project_id="p1")
            db.commit()
        result = run_alembic(dsn, "downgrade", "0004_measurement_queue")
        assert result.returncode != 0
        assert "Export and explicitly clear schedule data before downgrade" in result.stderr
        with database.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM project_schedules").fetchone()[0] == 1
            db.execute("DELETE FROM project_schedules")
            occurrence(db, project_id="p1", outcome="skipped_missed")
            db.commit()
        result = run_alembic(dsn, "downgrade", "0004_measurement_queue")
        assert result.returncode != 0
        with database.connect(dsn) as db:
            db.execute("DELETE FROM schedule_runs")
            db.commit()
        migrate(dsn, "downgrade", "0004_measurement_queue")
        assert source_fingerprints(dsn) == before
