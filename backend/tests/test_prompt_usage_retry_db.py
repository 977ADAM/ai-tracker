"""Database tests for durable attribution and explicit paid retries."""
from uuid import UUID

import pytest

from app.core import database
from app.core.errors import RunConflict, StorageError, ValidationError
from app.db.api_usage import ApiUsageRepository
from app.domain.api_usage import UsageStats
from app.domain.seo_answer import SeoAnswer
from tests.test_prompt_batches import _prepare


def test_linked_ledger_cascades_and_prevents_duplicate_dispatch(database_dsn):
    repo, rev, snap = _prepare(database_dsn, search=True)
    repo.enqueue_batch('p', rev, snap)
    model = repo.claim('model')
    search = repo.claim('search')
    ledger = ApiUsageRepository(database_dsn)
    args = ('model', 'example.com', 'model', 'p', None, None, model['connection_id'],
            model['execution_id'], model['id'], None)
    ledger.begin('m', *args)
    ledger.begin('tone', 'sentiment', *args[1:])
    with pytest.raises(StorageError):
        ledger.begin('duplicate', *args)
    with pytest.raises(ValidationError):
        ledger.begin('wrong', *args[:-2], search['id'], None)
    ledger.begin('s', 'search_submit', 'searchapi.api.cloud.yandex.net', None, 'p', None, None,
                 None, search['execution_id'], None, search['id'])
    with database.connect(database_dsn) as db:
        rows = {r['id']: r for r in db.execute('SELECT * FROM api_usage')}
        assert set(rows) == {'m','tone','s'}
        assert rows['m']['prompt_execution_id'] == UUID(model['execution_id'])
        assert rows['m']['prompt_model_result_id'] == UUID(model['id'])
        assert rows['s']['prompt_search_result_id'] == UUID(search['id'])
        assert all(r['measurement_id'] is None for r in rows.values())
        db.execute("DELETE FROM projects WHERE id='p'")
        db.commit()
    ledger.finish('m', 'model', 'success', 12, UsageStats(2, 3, 5))
    with database.connect(database_dsn) as db:
        assert db.execute('SELECT * FROM api_usage').fetchall() == []


def test_retry_reopens_only_failed_target_and_preserves_attempts(database_dsn):
    repo, rev, snap = _prepare(database_dsn)
    batch = repo.enqueue_batch('p', rev, snap)
    first = repo.claim('model')
    repo.recover_uncertain()
    second = repo.claim('model')
    answer = SeoAnswer('Example', 'text', 'not_requested', (), (), 'model', 0)
    assert repo.finish_model(second['id'], answer)
    assert repo.get_batch(batch)['status'] == 'interrupted'
    with pytest.raises(RunConflict):
        repo.retry_attempt(second['execution_id'], 'model', second['id'])
    retry = repo.retry_attempt(first['execution_id'], 'model', first['id'])
    assert retry['attempt'] == 2
    assert repo.get_batch(batch)['status'] == 'running'
    with pytest.raises(RunConflict):
        repo.retry_attempt(first['execution_id'], 'model', first['id'])
    job = repo.claim('model')
    assert job['id'] == retry['id']
    assert repo.finish_model(job['id'], answer)
    assert repo.get_batch(batch)['status'] == 'completed'
    assert repo.claim('model') is None
    rows = repo.get(first['execution_id'])['model_results']
    assert [(r['attempt'], r['status']) for r in rows] == [(1, 'interrupted'), (2, 'success')]
    with pytest.raises(RunConflict):
        repo.retry_attempt(first['execution_id'], 'model', first['id'])


def test_search_retry_does_not_repeat_model(database_dsn):
    repo, rev, snap = _prepare(database_dsn, search=True)
    snap['project']['queries'] = snap['project']['queries'][:1]
    execution = repo.enqueue('p', rev, snap['project']['queries'][0]['id'], snap)
    model = repo.claim('model')
    repo.finish_model(model['id'], SeoAnswer('Example', 'text', 'not_requested', (), (), 'model', 0))
    search = repo.claim('search')
    repo.finish_search(search['id'], None, error='failed')
    retry = repo.retry_attempt(execution, 'search', search['id'])
    assert repo.claim('model') is None
    job = repo.claim('search')
    assert job['id'] == retry['id'] and job['operation_id'] is None
    assert repo.finish_search(job['id'], [])
    assert repo.get(execution)['status'] == 'completed'


def test_upgrade_preserves_legacy_ledger_and_downgrade_refuses_new_usage():
    from tests.conftest import BASE_DSN
    from tests.foundation_benchmark import migrate, temporary_schema
    from tests.test_migration_legacy_drop import run_alembic
    from tests.test_prompt_executions_migration import (
        _execution,
        _model,
        _project_prompt,
    )

    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, 'upgrade', '0015_import_prompt_history')
        with database.connect(dsn) as db:
            db.execute("""INSERT INTO api_usage(id,operation,provider,project_id,measurement_id,query_index,connection_id)
                VALUES ('old','model','example.com','old-project','old-measurement',0,'c')""")
            before = dict(db.execute("SELECT * FROM api_usage WHERE id='old'").fetchone())
            db.commit()
        migrate(dsn, 'upgrade', '0016_prompt_usage')
        with database.connect(dsn) as db:
            after = dict(db.execute("SELECT * FROM api_usage WHERE id='old'").fetchone())
            for key in ('prompt_execution_id','prompt_model_result_id','prompt_search_result_id'):
                assert after.pop(key) is None
            assert after == before
            p = _project_prompt(db, 'p')
            e = _execution(db, 'p', p)
            m = _model(db, e)
            db.commit()
        ledger = ApiUsageRepository(dsn)
        ledger.begin('new', 'model', 'example.com', 'model', 'p', None, None,
                     'connection', str(e), str(m), None)
        result = run_alembic(dsn, 'downgrade', '0015_import_prompt_history')
        assert result.returncode != 0
        assert 'Cannot downgrade: prompt usage history exists' in result.stderr + result.stdout
        with database.connect(dsn) as db:
            assert db.execute('SELECT count(*) FROM api_usage').fetchone()[0] == 2
