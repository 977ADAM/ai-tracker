"""0019 must preserve original answers, charges and schedule history or abort."""
from decimal import Decimal

import pytest
from sqlalchemy import create_engine

from app.core import database
from app.core.errors import RunConflict, ValidationError
from app.db.api_usage import ApiUsageRepository
from app.db.budgets import BudgetRepository
from app.db.engine_lock import EngineLockRepository
from app.db.projects import ProjectRepository
from app.db.prompt_executions import PromptExecutionRepository
from app.db.schedules import ScheduleRepository
from app.domain.api_usage import UsageStats
from app.domain.seo_answer import SeoAnswer
from app.service.prompt_history_sync import _sqlalchemy_url, run_sync
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema
from tests.test_migration_legacy_drop import run_alembic
from tests.test_prompt_batches import _prepare
from tests.test_prompt_history_migration import (
    CREATED,
    FINISHED,
    _measurement,
    _project,
)
from tests.test_prompt_history_sync_db import _usage

PREVIOUS = '0018_prompt_schedule'
REVISION = '0019_drop_measurement_storage'
OLD_TABLES = ('project_measurements','project_model_rows','project_search_rows','measurement_summaries')


def test_retirement_keeps_payload_ledger_summary_and_schedule():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, 'upgrade', PREVIOUS)
        with database.connect(dsn) as db:
            _project(db)
            _measurement(db, 'old', [{'text': 'Existing'}])
            _usage(db, 'charge', 'old')
            _usage(db, 'missing', 'removed-measurement')
            db.execute("INSERT INTO measurement_summaries(measurement_id,metric_version,aggregates) VALUES ('old','v1','{\"visible\":1}')")
            db.execute("""INSERT INTO schedule_runs(project_id,scheduled_for,schedule_revision,outcome,measurement_id)
                VALUES ('p',?,1,'enqueued','old'), ('p',?,1,'skipped_active',NULL)""", (CREATED, FINISHED))
            db.commit()
            ledger = db.execute('SELECT * FROM api_usage ORDER BY id').fetchall()
        engine = create_engine(_sqlalchemy_url(dsn))
        try:
            # Existing imported history plus an additional late legacy measurement.
            assert run_sync(engine, apply=True)['history']['batches'] == 1
            with database.connect(dsn) as db:
                _measurement(db, 'late', [{'text': 'Existing'}])
                db.commit()
            migrate(dsn, 'upgrade', REVISION)
            with database.connect(dsn) as db:
                assert all(db.execute('SELECT to_regclass(?)', (t,)).fetchone()[0] is None for t in OLD_TABLES)
                assert db.execute('SELECT * FROM api_usage ORDER BY id').fetchall() == ledger
                old = db.execute("SELECT id,snapshot FROM execution_batches WHERE legacy_measurement_id='old'").fetchone()
                assert old['snapshot']['_legacy']['summary']['aggregates'] == {'visible': 1}
                assert db.execute('SELECT count(*) FROM prompt_model_results').fetchone()[0] == 2
                assert db.execute('SELECT count(*) FROM prompt_search_results').fetchone()[0] == 2
                assert db.execute("SELECT count(*) FROM prompt_model_results WHERE evidence->>'text'='answer 0'").fetchone()[0] == 2
                runs = db.execute('SELECT * FROM schedule_runs ORDER BY scheduled_for').fetchall()
                assert runs[0]['batch_id'] == old['id'] and runs[1]['batch_id'] is None
                assert 'measurement_id' not in runs[0]
            repo = PromptExecutionRepository(dsn)
            repo.require_prompt_schema()
            assert repo.get_batch(str(old['id']))['cost']['known_cost_usd'] == '0.001000000000'
            assert ScheduleRepository(dsn).runs('p')['items'][1]['measurement_id'] == 'old'
            assert run_alembic(dsn, 'downgrade', PREVIOUS).returncode != 0
        finally:
            engine.dispose()


@pytest.mark.parametrize('problem', ['active','corrupt','live-engine','unexpected-dependency'])
def test_retirement_refuses_unsafe_database_without_dropping_tables(problem):
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, 'upgrade', PREVIOUS)
        with database.connect(dsn) as db:
            _project(db)
            _measurement(db, 'old', [{'text': 'Existing'}], status='queued' if problem=='active' else 'completed')
            db.commit()
        engine = create_engine(_sqlalchemy_url(dsn))
        lock = None
        try:
            if problem == 'corrupt':
                run_sync(engine, apply=True)
                with database.connect(dsn) as db:
                    db.execute("UPDATE prompt_model_results SET evidence='{}'")
                    db.commit()
            elif problem == 'live-engine':
                lock = EngineLockRepository(dsn).acquire_engine_lock()
            elif problem == 'unexpected-dependency':
                with database.connect(dsn) as db:
                    db.execute('CREATE VIEW unexpected_view AS SELECT id FROM project_measurements')
                    db.commit()
            result = run_alembic(dsn, 'upgrade', REVISION)
            assert result.returncode != 0
            with database.connect(dsn) as db:
                assert db.execute('SELECT version_num FROM alembic_version').fetchone()[0] == PREVIOUS
                assert all(db.execute('SELECT to_regclass(?)', (t,)).fetchone()[0] is not None for t in OLD_TABLES)
                assert db.execute('SELECT count(*) FROM project_measurements').fetchone()[0] == 1
                assert db.execute("SELECT count(*) FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='schedule_runs' AND column_name='measurement_id'").fetchone()[0] == 1
        finally:
            if lock is not None:
                lock.close()
            engine.dispose()


def test_current_budget_and_project_deletion_use_prompt_storage(database_dsn):
    repo, rev, snap = _prepare(database_dsn)
    batch = repo.enqueue_batch('p', rev, snap)
    projects = ProjectRepository(database_dsn)
    with pytest.raises(RunConflict):
        projects.delete('p')
    ledger = ApiUsageRepository(database_dsn)
    ledger.begin('global', 'connection_test', 'example.com', 'model', None, None, None, None)
    with pytest.raises(ValidationError):
        ledger.begin('old', 'model', 'example.com', 'model', 'p', 'old-measurement', 0, 'a')
    while job := repo.claim('model'):
        ledger.begin('charge-' + job['id'], 'model', 'example.com', 'model', 'p', None, None,
                     job['connection_id'], job['execution_id'], job['id'], None)
        ledger.finish('charge-' + job['id'], 'model', 'success', 1, UsageStats(reported_cost_usd=Decimal('0.005')))
        repo.finish_model(job['id'], SeoAnswer('Example', 'text', 'not_requested', (), (), 'model', 0))
    assert repo.get_batch(batch)['status'] == 'completed'
    assert BudgetRepository(database_dsn).get('p')['last_measurement_cost_usd'] == Decimal('0.010')
    projects.delete('p')
    with database.connect(database_dsn) as db:
        assert db.execute('SELECT id FROM api_usage').fetchall() == [{'id': 'global'}]
