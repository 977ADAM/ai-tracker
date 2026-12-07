"""Prompt-centric schema invariants on real PostgreSQL (no external API calls)."""

import subprocess

import pytest

from app.core import database
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema


def _project_prompt(db, project_id):
    db.execute(
        "INSERT INTO projects(id,name,created_at,updated_at) VALUES (?,?,?,?)",
        (project_id, project_id, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
    )
    prompt_id = db.execute(
        "INSERT INTO project_prompts(project_id,position,text) VALUES (?,0,'Prompt') RETURNING id",
        (project_id,),
    ).fetchone()[0]
    db.execute(
        "INSERT INTO prompt_revisions(prompt_id,revision,text) VALUES (?,1,'Prompt')",
        (prompt_id,),
    )
    return prompt_id


def _execution(db, project_id, prompt_id, batch_id=None, revision=1):
    return db.execute(
        """INSERT INTO prompt_executions(project_id,prompt_id,prompt_revision,batch_id,trigger_type,snapshot)
           VALUES (?,?,?,?,'manual','{}') RETURNING id""",
        (project_id, prompt_id, revision, batch_id),
    ).fetchone()[0]


def _batch(db, project_id):
    return db.execute(
        """INSERT INTO execution_batches(project_id,trigger_type,snapshot)
           VALUES (?,'manual','{}') RETURNING id""", (project_id,),
    ).fetchone()[0]


def test_execution_is_independent_and_references_a_project_prompt_revision(database_dsn):
    with database.connect(database_dsn) as db:
        p = _project_prompt(db, "p")
        q = _project_prompt(db, "q")
        batch = _batch(db, "p")
        other_batch = _batch(db, "q")
        independent = _execution(db, "p", p)
        grouped = _execution(db, "p", p, batch)
        db.commit()
        rows = db.execute("SELECT id,batch_id,status FROM prompt_executions").fetchall()
        assert {r["id"]: (r["batch_id"], r["status"]) for r in rows} == {
            independent: (None, "queued"), grouped: (batch, "queued"),
        }
    for project, prompt, batch_id, revision in (
        ("p", q, None, 1), ("p", p, other_batch, 1), ("p", p, None, 99),
    ):
        with database.connect(database_dsn) as db, pytest.raises(database.ForeignKeyViolation):
            _execution(db, project, prompt, batch_id, revision)
    with database.connect(database_dsn) as db:
        db.execute("UPDATE project_prompts SET archived_at=now(),position=NULL WHERE id=?", (p,))
        assert db.execute("SELECT count(*) FROM prompt_executions WHERE prompt_id=?", (p,)).fetchone()[0] == 2
        db.commit()
    with database.connect(database_dsn) as db, pytest.raises(database.ForeignKeyViolation):
        db.execute("DELETE FROM execution_batches WHERE id=?", (batch,))
    with database.connect(database_dsn) as db:
        db.execute("DELETE FROM projects WHERE id='p'")
        db.commit()
        assert db.execute("SELECT count(*) FROM prompt_executions").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM execution_batches").fetchone()[0] == 1


def _model(db, execution_id, attempt=1):
    return db.execute(
        """INSERT INTO prompt_model_results(execution_id,connection_id,provider,model,attempt)
           VALUES (?,'connection','openai','model',?) RETURNING id""", (execution_id, attempt),
    ).fetchone()[0]


def test_attempts_keep_failures_and_prevent_concurrent_duplicates(database_dsn):
    with database.connect(database_dsn) as db:
        p = _project_prompt(db, "p")
        execution_id = _execution(db, "p", p)
        first = _model(db, execution_id)
        db.commit()
    with database.connect(database_dsn) as db, pytest.raises(database.UniqueViolation):
        _model(db, execution_id, 2)
    with database.connect(database_dsn) as db:
        db.execute("UPDATE prompt_model_results SET status='error',finished_at=now() WHERE id=?", (first,))
        second = _model(db, execution_id, 2)
        db.commit()
    with database.connect(database_dsn) as db, pytest.raises(database.IntegrityError):
        db.execute("UPDATE prompt_model_results SET status='success',finished_at=now() WHERE id=?", (second,))
    with database.connect(database_dsn) as db:
        db.execute("""UPDATE prompt_model_results SET status='success',finished_at=now(),
                   evidence='{}',brand_mentioned=TRUE,domain_mentioned=FALSE WHERE id=?""", (second,))
        db.commit()
        rows = db.execute("SELECT attempt,status FROM prompt_model_results ORDER BY attempt").fetchall()
        assert rows == [{"attempt": 1, "status": "error"}, {"attempt": 2, "status": "success"}]
    with database.connect(database_dsn) as db, pytest.raises(database.UniqueViolation):
        _model(db, execution_id, 2)
    with database.connect(database_dsn) as db:
        db.execute("DELETE FROM projects WHERE id='p'")
        db.commit()
        assert db.execute("SELECT count(*) FROM prompt_model_results").fetchone()[0] == 0


def test_search_waiting_and_exact_timestamps(database_dsn):
    with database.connect(database_dsn) as db:
        p = _project_prompt(db, "p")
        execution_id = _execution(db, "p", p)
        search_id = db.execute(
            """INSERT INTO prompt_search_results(execution_id,search_key,provider)
               VALUES (?,'yandex-213','yandex') RETURNING id""", (execution_id,),
        ).fetchone()[0]
        db.commit()
    for sql in (
        "UPDATE prompt_search_results SET status='waiting',started_at=now() WHERE id=?",
        "UPDATE prompt_search_results SET status='success',documents='[]' WHERE id=?",
        "UPDATE prompt_search_results SET status='sent',started_at=created_at-interval '1 second' WHERE id=?",
        "UPDATE prompt_search_results SET status='invented' WHERE id=?",
    ):
        with database.connect(database_dsn) as db, pytest.raises(database.IntegrityError):
            db.execute(sql, (search_id,))
    with database.connect(database_dsn) as db:
        db.execute("""UPDATE prompt_search_results SET status='waiting',started_at=now(),
                   operation_id='operation' WHERE id=?""", (search_id,))
        db.commit()
    with database.connect(database_dsn) as db, pytest.raises(database.UniqueViolation):
        db.execute("""INSERT INTO prompt_search_results(execution_id,search_key,provider,attempt)
                   VALUES (?,'yandex-213','yandex',2)""", (execution_id,))
    with database.connect(database_dsn) as db:
        db.execute("UPDATE prompt_search_results SET status='success',documents='[]',finished_at=now() WHERE id=?", (search_id,))
        db.commit()
        assert db.execute("SELECT documents FROM prompt_search_results WHERE id=?", (search_id,)).fetchone()[0] == []


def test_legacy_import_can_leave_unknown_answer_timestamps_null(database_dsn):
    with database.connect(database_dsn) as db:
        p = _project_prompt(db, "p")
        batch = db.execute(
            """INSERT INTO execution_batches(project_id,trigger_type,status,snapshot,legacy_imported,legacy_measurement_id)
               VALUES ('p','legacy','completed','{}',TRUE,'old-measurement') RETURNING id""",
        ).fetchone()[0]
        execution_id = db.execute(
            """INSERT INTO prompt_executions(project_id,prompt_id,prompt_revision,batch_id,trigger_type,status,
                       snapshot,legacy_imported,legacy_query_index)
               VALUES ('p',?,1,?,'legacy','completed','{}',TRUE,0) RETURNING id""", (p, batch),
        ).fetchone()[0]
        row = db.execute(
            """INSERT INTO prompt_model_results(execution_id,connection_id,provider,model,status,
                       evidence,brand_mentioned,domain_mentioned,legacy_imported)
               VALUES (?,'connection','openai','model','success','{}',TRUE,FALSE,TRUE)
               RETURNING started_at,finished_at""", (execution_id,),
        ).fetchone()
        assert row == {"started_at": None, "finished_at": None}
        db.commit()
    with database.connect(database_dsn) as db, pytest.raises(database.UniqueViolation):
        db.execute(
            """INSERT INTO prompt_executions(project_id,prompt_id,prompt_revision,batch_id,trigger_type,status,
                       snapshot,legacy_imported,legacy_query_index)
               VALUES ('p',?,1,?,'legacy','completed','{}',TRUE,0)""", (p, batch),
        )


def test_upgrade_preserves_measurements_and_downgrade_refuses_new_history():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0013_prompt_identity")
        with database.connect(dsn) as db:
            p = _project_prompt(db, "p")
            db.execute("""INSERT INTO project_measurements(id,project_id,snapshot_json,comparison_key,
                       estimate_json,status,created_at) VALUES ('old','p','{}','key','{}','completed','old-time')""")
            db.execute("""INSERT INTO project_model_rows(measurement_id,query_index,connection_id,status,evidence_json)
                       VALUES ('old',0,'model','success','{}')""")
            db.execute("""INSERT INTO project_search_rows(measurement_id,query_index,status,documents_json)
                       VALUES ('old',0,'success','[]')""")
            db.commit()
            original = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in (
                "project_measurements", "project_model_rows", "project_search_rows",
            )}
        migrate(dsn, "upgrade", "0014_prompt_executions")
        with database.connect(dsn) as db:
            for table, rows in original.items():
                assert db.execute(f"SELECT * FROM {table}").fetchall() == rows
            assert db.execute("SELECT count(*) FROM prompt_executions").fetchone()[0] == 0
        migrate(dsn, "downgrade", "0013_prompt_identity")
        with database.connect(dsn) as db:
            assert db.execute("SELECT to_regclass('prompt_executions')").fetchone()[0] is None
            for table, rows in original.items():
                assert db.execute(f"SELECT * FROM {table}").fetchall() == rows
        migrate(dsn, "upgrade", "0014_prompt_executions")
        with database.connect(dsn) as db:
            _execution(db, "p", p)
            db.commit()
        with pytest.raises(subprocess.CalledProcessError):
            migrate(dsn, "downgrade", "0013_prompt_identity")
        with database.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM prompt_executions").fetchone()[0] == 1
            assert db.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0014_prompt_executions"
