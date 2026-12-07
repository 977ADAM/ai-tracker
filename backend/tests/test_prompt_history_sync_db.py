"""Exercise the final sync and legacy financial links on a throwaway schema."""

from sqlalchemy import create_engine
import pytest

from app.core import database
from app.service.prompt_history_sync import _sqlalchemy_url, run_sync
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema
from tests.test_prompt_history_migration import CREATED, FINISHED, _measurement, _project, _sources


def _usage(db, id, mid, connection='c', operation='model'):
    db.execute("""INSERT INTO api_usage(id,project_id,measurement_id,query_index,connection_id,
        operation,provider,model,started_at,finished_at,duration_ms,outcome,usage_status,
        cost_status,cost_usd) VALUES (?,'p',?,0,?,?, 'deepseek','deepseek-chat',?,?,60000,
        'success','reported','calculated',0.001)""", (id, mid, connection, operation, CREATED, FINISHED))


def test_final_sync_preserves_ledger_and_maps_only_exact_legacy_keys():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, 'upgrade', '0017_legacy_usage_links')
        with database.connect(dsn) as db:
            _project(db)
            _measurement(db, 'late', [{'text': 'Existing'}])
            _usage(db, 'call1', 'late')
            _usage(db, 'call2', 'late')  # two charges, one historical result
            _usage(db, 'sentiment', 'late', operation='sentiment')
            _usage(db, 'search', 'late', connection=None, operation='search_submit')
            _usage(db, 'missing-result', 'late', 'different')
            _usage(db, 'deleted', 'deleted-measurement')
            db.commit()
            original = _sources(db)
        engine = create_engine(_sqlalchemy_url(dsn))
        try:
            dry = run_sync(engine, apply=False)
            assert dry['history'] == dict(batches=1, executions=1, model_results=1, search_results=1)
            assert dry['legacy_usage']['linked_result']['entries'] == 4
            assert dry['legacy_usage']['missing_result']['entries'] == 1
            assert dry['legacy_usage']['missing_execution']['entries'] == 1
            with database.connect(dsn) as db:
                assert db.execute('SELECT count(*) FROM execution_batches').fetchone()[0] == 0
            result = run_sync(engine, apply=True)
            assert result['history'] == dry['history']
            assert run_sync(engine, apply=True) == result
            with database.connect(dsn) as db:
                assert _sources(db) == original
                links = {row['usage_id']: row for row in db.execute('SELECT * FROM legacy_prompt_usage_links').fetchall()}
                assert len(links) == 6
                assert links['call1']['prompt_model_result_id'] == links['call2']['prompt_model_result_id']
                assert links['call1']['prompt_model_result_id'] == links['sentiment']['prompt_model_result_id']
                assert links['call1']['prompt_model_result_id'] is not None
                assert links['search']['prompt_search_result_id'] is not None
                assert links['search']['prompt_model_result_id'] is None
                assert links['deleted']['prompt_execution_id'] is None
                assert links['missing-result']['prompt_execution_id'] is not None
                assert links['missing-result']['prompt_model_result_id'] is None
        finally:
            engine.dispose()


def test_final_sync_refuses_live_engine_and_active_legacy_measurements():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, 'upgrade', '0017_legacy_usage_links')
        engine = create_engine(_sqlalchemy_url(dsn))
        try:
            with database.connect(dsn, autocommit=True) as db:
                db.execute('SELECT pg_advisory_lock(730281, hashtext(current_schema()::text))')
                with pytest.raises(RuntimeError, match='Stop all application'):
                    run_sync(engine, apply=True)
            with database.connect(dsn) as db:
                _project(db)
                _measurement(db, 'active', [{'text': 'Existing'}], status='queued')
                db.commit()
            with pytest.raises(RuntimeError, match='Finish or cancel'):
                run_sync(engine, apply=True)
            with database.connect(dsn) as db:
                assert db.execute('SELECT count(*) FROM execution_batches').fetchone()[0] == 0
        finally:
            engine.dispose()


def test_imported_measurement_cannot_be_deleted_through_legacy_repository():
    from app.core.errors import RunConflict
    from app.db.measurements import MeasurementRepository
    from app.db.prompt_executions import PromptExecutionRepository

    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, 'upgrade', 'head')
        with database.connect(dsn) as db:
            _project(db)
            _measurement(db, 'imported', [{'text': 'Existing'}])
            db.commit()
        engine = create_engine(_sqlalchemy_url(dsn))
        try:
            run_sync(engine, apply=True)
            legacy = MeasurementRepository(dsn)
            with pytest.raises(RunConflict, match='уже перенесён'):
                legacy.delete('imported')
            with database.connect(dsn) as db:
                assert db.execute("SELECT 1 FROM project_measurements WHERE id='imported'").fetchone()
                _measurement(db, 'not-imported', [{'text': 'Existing'}])
                db.commit()
            legacy.delete('not-imported')
            PromptExecutionRepository(dsn).require_legacy_drained()
            assert run_sync(engine, apply=False)['history']['batches'] == 1

            # Detect corruption caused by a previous version or direct SQL.
            with database.connect(dsn) as db:
                db.execute("DELETE FROM project_measurements WHERE id='imported'")
                db.commit()
            with pytest.raises(RunConflict, match='Исходный замер'):
                PromptExecutionRepository(dsn).require_legacy_drained()
        finally:
            engine.dispose()
