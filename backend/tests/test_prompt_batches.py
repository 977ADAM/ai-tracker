"""Real PostgreSQL integration tests for atomic groups and recovery."""
from copy import deepcopy

import pytest

from app.core import database
from app.core.errors import ProjectRevisionConflict, ValidationError
from app.db.prompt_executions import PromptExecutionRepository
from app.domain.seo_answer import SeoAnswer
from tests.test_prompt_executions_migration import _project_prompt


def _prepare(dsn, search=False):
    with database.connect(dsn) as db:
        a = str(_project_prompt(db, 'p'))
        b = str(db.execute("INSERT INTO project_prompts(project_id,position,text) VALUES ('p',1,'Second') RETURNING id").fetchone()[0])
        db.execute("INSERT INTO prompt_revisions(prompt_id,revision,text) VALUES (CAST(? AS UUID),1,'Second')", (b,))
        rev = db.execute("SELECT revision FROM projects WHERE id='p'").fetchone()[0]
        db.commit()
    snapshot = {'project': {'brand': 'Example', 'site_url': 'https://example.com',
                'queries': [{'id': i, 'revision': 1, 'text': text, 'category': None, 'group': None}
                            for i, text in [(a, 'Prompt'), (b, 'Second')]]},
                'connections': [{'connection_id': 'a', 'kind': 'openai', 'model': 'model'}],
                'yandex': {'region': 213} if search else None}
    return PromptExecutionRepository(dsn), rev, snapshot


def test_batch_is_claimable_and_aggregates_terminal_children(database_dsn):
    repo, rev, snapshot = _prepare(database_dsn)
    batch = repo.enqueue_batch('p', rev, snapshot)
    report = repo.get_batch(batch)
    assert report['status'] == 'queued'
    assert len(report['executions']) == 2
    assert 'snapshot' not in report
    first = repo.claim('model')
    assert repo.get_batch(batch)['status'] == 'running'
    assert len(first['snapshot']['project']['queries']) == 1
    assert str(first['batch_id']) == batch
    answer = SeoAnswer('Example example.com', 'text', 'not_requested', (), (), 'model', 0)
    assert repo.finish_model(first['id'], answer, defer_sentiment=True)
    second = repo.claim('model')
    assert first['execution_id'] != second['execution_id']
    assert repo.finish_model(second['id'], None, error='failed')
    assert repo.get_batch(batch)['status'] == 'running'
    assert repo.claim_sentiment()['id'] == first['id']
    assert repo.finish_sentiment(first['id'], None, error='failed')
    report = repo.get_batch(batch)
    assert report['status'] == 'completed'
    assert report['started_at'] and report['finished_at']
    assert {e['status'] for e in report['executions']} == {'completed','failed'}
    assert repo.claim('model') is None


def test_batch_cancellation_and_recovery(database_dsn):
    repo, rev, snapshot = _prepare(database_dsn, search=True)
    batch = repo.enqueue_batch('p', rev, snapshot)
    first = repo.claim('model')
    assert repo.recover_uncertain(resume_search=True) == 1
    search = repo.claim('search')
    assert repo.mark_search_waiting(search['id'], 'saved-op')
    assert repo.recover_uncertain(resume_search=True) == 0
    assert repo.waiting_search()['id'] == search['id']
    assert repo.cancel_batch(batch)
    assert repo.get_batch(batch)['status'] == 'cancelled'
    assert all(e['status'] == 'cancelled' for e in repo.get_batch(batch)['executions'])
    assert not repo.finish_model(first['id'], None)
    assert not repo.finish_search(search['id'], [])
    assert repo.claim('model') is None and repo.claim('search') is None
    assert repo.waiting_search() is None
    assert not repo.cancel_batch(batch)


def test_single_child_cancel_refreshes_parent(database_dsn):
    repo, rev, snapshot = _prepare(database_dsn)
    batch = repo.enqueue_batch('p', rev, snapshot)
    children = repo.get_batch(batch)['executions']
    assert repo.cancel(str(children[0]['id']))
    assert repo.get_batch(batch)['status'] == 'queued'
    assert repo.cancel(str(children[1]['id']))
    assert repo.get_batch(batch)['status'] == 'cancelled'
    assert repo.get_batch(batch)['started_at'] is None


def test_batch_rolls_back_if_second_prompt_has_changed(database_dsn):
    repo, rev, snapshot = _prepare(database_dsn)
    invalid = deepcopy(snapshot)
    invalid['project']['queries'][1]['revision'] = 999
    with pytest.raises(ProjectRevisionConflict):
        repo.enqueue_batch('p', rev, invalid)
    with database.connect(database_dsn) as db:
        for table in ('execution_batches','prompt_executions','prompt_model_results'):
            assert db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0


def test_batch_cursor_is_scoped(database_dsn):
    repo, rev, snapshot = _prepare(database_dsn)
    ids = {repo.enqueue_batch('p', rev, snapshot) for _ in range(2)}
    page = repo.list_batches('p', limit=1)
    assert page['cursor']
    second = repo.list_batches('p', page['cursor'], 1)
    assert not second['cursor']
    assert {str(page['items'][0]['id']), str(second['items'][0]['id'])} == ids
    with pytest.raises(ValidationError):
        repo.list_batches('other', page['cursor'], 1)
