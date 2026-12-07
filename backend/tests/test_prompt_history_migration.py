"""Exercise the data migration on real PostgreSQL in a throwaway schema."""

from importlib import import_module
import json
import subprocess

import pytest
from sqlalchemy import create_engine

from app.core import database
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema

MIGRATION = "0015_import_prompt_history"
PREVIOUS = "0014_prompt_executions"
CREATED = "2026-01-01T00:00:00+00:00"
FINISHED = "2026-01-01T00:01:00+00:00"
SOURCES = ("project_measurements", "project_model_rows", "project_search_rows", "api_usage", "schedule_runs", "measurement_summaries")


def _project(db):
    db.execute("INSERT INTO projects(id,name,created_at,updated_at) VALUES ('p','p',?,?)", (CREATED, CREATED))
    ids = []
    for position, query in enumerate(("Existing", "Ambiguous", "Ambiguous")):
        prompt_id = db.execute("INSERT INTO project_prompts(project_id,position,text) VALUES ('p',?,?) RETURNING id", (position, query)).fetchone()[0]
        db.execute("INSERT INTO prompt_revisions(prompt_id,revision,text) VALUES (?,1,?)", (prompt_id, query))
        ids.append(prompt_id)
    return ids


def _measurement(db, mid, queries, status="completed"):
    snapshot = {"project": {"queries": queries}, "connections": [{"connection_id": "c", "kind": "openai", "provider_id": "deepseek", "model": "deepseek-chat"}], "yandex": {"region": 213}, "classifier": {}, "metric_version": "test"}
    db.execute("""INSERT INTO project_measurements(id,project_id,snapshot_json,comparison_key,estimate_json,status,created_at,finished_at)
        VALUES (?,'p',?,'comparison','{}',?,?,?)""", (mid, json.dumps(snapshot), status, CREATED, FINISHED if status == "completed" else None))
    for i, _ in enumerate(queries):
        db.execute("""INSERT INTO project_model_rows(measurement_id,query_index,connection_id,status,evidence_json,brand_mentioned,sentiment_status,sentiment_json)
            VALUES (?,?,'c','success',?,1,'completed',?)""", (mid, i, json.dumps({"text": f"answer {i}", "citations": []}), json.dumps({"label": "positive"})))
        db.execute("""INSERT INTO project_search_rows(measurement_id,query_index,status,operation_id,documents_json)
            VALUES (?,?,'success','op',?)""", (mid, i, json.dumps([{"url": "https://example.com"}])))


def _sources(db):
    return {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in SOURCES}


def test_import_preserves_sources_copies_answers_and_is_idempotent():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", PREVIOUS)
        with database.connect(dsn) as db:
            a, _, _ = _project(db)
            _measurement(db, "old", [{"text": "Existing", "id": str(a), "revision": 1}, {"text": "Ambiguous"}, {"text": "Removed"}])
            _measurement(db, "other", [{"text": "Existing"}])
            db.execute("""INSERT INTO api_usage(id,project_id,measurement_id,query_index,connection_id,
                operation,provider,model,started_at,finished_at,duration_ms,outcome,usage_status,
                input_tokens,output_tokens,cost_status,cost_usd)
                VALUES ('usage','p','old',0,'c','model','deepseek','deepseek-chat',?, ?,60000,
                'success','reported',10,20,'calculated',0.001)""", (CREATED, FINISHED))
            db.commit()
            original = _sources(db)
        migrate(dsn, "upgrade", MIGRATION)
        with database.connect(dsn) as db:
            assert _sources(db) == original
            assert db.execute("SELECT count(*) FROM execution_batches").fetchone()[0] == 2
            rows = db.execute("""SELECT e.*, b.legacy_measurement_id FROM prompt_executions e
                JOIN execution_batches b ON e.batch_id=b.id ORDER BY b.legacy_measurement_id,e.legacy_query_index""").fetchall()
            assert len(rows) == 4
            assert rows[0]["prompt_id"] == rows[3]["prompt_id"] == a
            assert [r["snapshot"]["_legacy"]["identity_match"] for r in rows] == ["explicit_revision", "isolated", "isolated", "unique_content"]
            assert all(r["started_at"] is None and r["finished_at"] is None for r in rows)
            assert db.execute("SELECT count(*) FROM project_prompts WHERE archived_at IS NOT NULL").fetchone()[0] == 2
            model = db.execute("SELECT * FROM prompt_model_results WHERE execution_id=?", (rows[0]["id"],)).fetchone()
            assert model["provider"] == "deepseek" and model["model"] == "deepseek-chat"
            assert model["evidence"]["text"] == "answer 0" and model["sentiment"] == {"label": "positive"}
            assert model["finished_at"] is None and model["brand_mentioned"] is True
            assert db.execute("SELECT count(*) FROM prompt_search_results").fetchone()[0] == 4
            first_ids = {r["id"] for r in rows}
        engine = create_engine(dsn.replace("postgresql://", "postgresql+psycopg://", 1).replace("postgres://", "postgresql+psycopg://", 1))
        try:
            importer = import_module(f"migrations.versions.{MIGRATION}").import_history
            with engine.begin() as connection:
                assert importer(connection) == (2, 4, 4, 4)
            # Simulate one more legacy measurement produced before final cutover.
            with database.connect(dsn) as db:
                _measurement(db, "third", [{"text": "Removed"}])
                db.commit()
            with engine.begin() as connection:
                assert importer(connection) == (3, 5, 5, 5)
        finally:
            engine.dispose()
        with database.connect(dsn) as db:
            assert {r["id"] for r in db.execute("SELECT id FROM prompt_executions").fetchall()}.issuperset(first_ids)
            assert db.execute("SELECT count(*) FROM project_prompts WHERE archived_at IS NOT NULL").fetchone()[0] == 3
        with pytest.raises(subprocess.CalledProcessError):
            migrate(dsn, "downgrade", PREVIOUS)


@pytest.mark.parametrize("problem", ["active", "missing_prompt", "bad_time"])
def test_import_refuses_unsafe_source_and_rolls_back(problem):
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", PREVIOUS)
        with database.connect(dsn) as db:
            _project(db)
            _measurement(db, "a-good", [{"text": "Existing"}])
            _measurement(db, "z-bad", [{"text": "Removed"}], status="queued" if problem == "active" else "completed")
            if problem == "missing_prompt":
                db.execute("UPDATE project_model_rows SET query_index=99 WHERE measurement_id='z-bad'")
            if problem == "bad_time":
                db.execute("UPDATE project_measurements SET created_at='unknown' WHERE id='z-bad'")
            db.commit()
        with pytest.raises(subprocess.CalledProcessError):
            migrate(dsn, "upgrade", MIGRATION)
        with database.connect(dsn) as db:
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == PREVIOUS
            assert db.execute("SELECT count(*) FROM execution_batches").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM project_prompts WHERE archived_at IS NOT NULL").fetchone()[0] == 0
