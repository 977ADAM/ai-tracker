"""Real PostgreSQL ledger persistence and migration coverage."""

from app.core import database
from app.db.api_usage import ApiUsageRepository
from app.domain.api_usage import UsageStats
from tests.test_schedule_schema import measurement, project


def test_attempt_attribution_late_finish_and_retention(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        project(db)
        measurement(db)
        db.commit()
    from tests.legacy.usage_repository import (
        ApiUsageRepository as LegacyUsageRepository,
    )

    repo = LegacyUsageRepository(legacy_database_dsn)
    repo.begin("a", "model", "example.com", "model", None, "m", 0, "c")
    with database.connect(legacy_database_dsn) as db:
        row = db.execute("SELECT * FROM api_usage WHERE id='a'").fetchone()
        assert row["project_id"] == "p" and row["measurement_id"] == "m"
        assert row["outcome"] == "started" and row["usage_status"] == "unknown"
        assert row["input_tokens"] is None and row["finished_at"] is None
        db.execute("DELETE FROM projects WHERE id='p'")
        db.commit()
    repo.finish("a", "model", "success", 20, UsageStats(12, 3, 15, 5))
    repo.finish("a", "model", "error", 40, UsageStats())
    with database.connect(legacy_database_dsn) as db:
        row = db.execute("SELECT * FROM api_usage WHERE id='a'").fetchone()
        assert row["project_id"] == "p" and row["outcome"] == "success"
        assert row["usage_status"] == "reported" and row["total_tokens"] == 15
        assert row["duration_ms"] == 20 and row["finished_at"] is not None


def test_generation_and_global_probe_attribution(client, database_dsn):
    with database.connect(database_dsn) as db:
        project(db)
        project(db, "other")
        db.commit()
    repo = ApiUsageRepository(database_dsn)
    repo.begin("g", "generation", "example.com", "model", "p", None, None, None)
    repo.finish("g", "generation", "error", 10, UsageStats(input_tokens=3))
    repo.begin("c", "connection_test", "example.com", "model", None, None, None, None)
    repo.finish("c", "connection_test", "cancelled", 20, UsageStats())
    with database.connect(database_dsn) as db:
        rows = db.execute("SELECT * FROM api_usage ORDER BY id").fetchall()
        assert rows[0]["project_id"] is None and rows[0]["usage_status"] == "unknown"
        assert rows[1]["project_id"] == "p" and rows[1]["usage_status"] == "partial"
        assert rows[1]["input_tokens"] == 3 and rows[1]["output_tokens"] is None
    repo.begin("late", "generation", "example.com", "model", "p", None, None, None)
    repo.begin("other", "generation", "example.com", "model", "other", None, None, None)
    assert client.delete("/api/v1/projects/p").status_code == 204
    repo.finish("late", "generation", "success", 20, UsageStats())
    with database.connect(database_dsn) as db:
        assert db.execute("SELECT id FROM api_usage ORDER BY id").fetchall() == [
            {"id": "c"},
            {"id": "other"},
        ]


def test_project_usage_migration_preserves_previously_orphaned_expenses():
    from tests.conftest import BASE_DSN
    from tests.foundation_benchmark import migrate, temporary_schema

    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0019_drop_measurement_storage")
        with database.connect(dsn) as db:
            db.execute("""
                INSERT INTO api_usage (id, operation, provider, project_id)
                VALUES ('historical', 'generation', 'example.com', 'already-deleted')
            """)
            db.commit()
        migrate(dsn, "upgrade", "0020_cascade_project_usage")
        with database.connect(dsn) as db:
            assert db.execute("SELECT project_id FROM api_usage WHERE id='historical'").fetchone()[0] == "already-deleted"


def test_usage_migration_preserves_existing_measurements_and_refuses_destructive_downgrade():
    from tests.conftest import BASE_DSN
    from tests.foundation_benchmark import (
        migrate,
        seed,
        source_fingerprints,
        temporary_schema,
    )
    from tests.test_migration_legacy_drop import run_alembic

    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0005_project_schedules")
        seed(dsn, projects=1, measurements=1, prompts=1, models=1)
        before = source_fingerprints(dsn)
        migrate(dsn, "upgrade", "0006_api_usage")
        assert source_fingerprints(dsn) == before
        with database.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM api_usage").fetchone()[0] == 0
        # This test deliberately runs at revision 0006, before pricing columns exist.
        with database.connect(dsn) as db:
            db.execute("INSERT INTO api_usage (id, operation, provider, model) VALUES (?, ?, ?, ?)",
                       ("c", "connection_test", "example.com", "model"))
            db.commit()
        result = run_alembic(dsn, "downgrade", "0005_project_schedules")
        assert result.returncode != 0
        assert "Export and explicitly clear usage data before downgrade" in result.stderr + result.stdout
        assert source_fingerprints(dsn) == before
        with database.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM api_usage").fetchone()[0] == 1
            db.execute("DELETE FROM api_usage")
            db.commit()
        migrate(dsn, "downgrade", "0005_project_schedules")
        assert source_fingerprints(dsn) == before
