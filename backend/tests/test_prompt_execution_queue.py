"""Integration tests; require the project's real PostgreSQL fixtures."""

from concurrent.futures import ThreadPoolExecutor

from app.core import database
from app.db.prompt_executions import PromptExecutionRepository
from app.domain.seo_answer import SeoAnswer
from tests.test_prompt_executions_migration import _project_prompt


def _enqueue(dsn, *, search=False):
    with database.connect(dsn) as db:
        prompt = str(_project_prompt(db, 'p'))
        revision = db.execute("SELECT revision FROM projects WHERE id='p'").fetchone()[0]
        db.commit()
    snapshot = {
        'project': {'brand': 'Example', 'site_url': 'https://example.com',
                    'queries': [{'id': prompt, 'revision': 1, 'text': 'Prompt', 'category': None, 'group': None}]},
        'connections': [{'connection_id': c, 'kind': 'openai', 'model': 'model'} for c in ('a', 'b')],
        'yandex': {'region': 213} if search else None,
    }
    repo = PromptExecutionRepository(dsn)
    return repo, repo.enqueue('p', revision, prompt, snapshot)


def _status(dsn, execution):
    with database.connect(dsn) as db:
        return db.execute('SELECT status FROM prompt_executions WHERE id=CAST(? AS UUID)', (execution,)).fetchone()[0]


def test_distinct_claims_and_partial_success(database_dsn):
    repo, execution = _enqueue(database_dsn)
    with ThreadPoolExecutor(2) as pool:
        first, second = list(pool.map(repo.claim, ['model', 'model']))
    assert first['id'] != second['id']
    assert repo.claim('model') is None
    assert _status(database_dsn, execution) == 'running'
    answer = SeoAnswer('Example example.com', 'text', 'not_requested', (), (), 'model', 0)
    assert repo.finish_model(first['id'], answer)
    assert repo.finish_model(second['id'], None, error='failed')
    assert _status(database_dsn, execution) == 'completed'
    assert not repo.finish_model(second['id'], answer)


def test_recovery_never_resends_and_cancel_rejects_late_result(database_dsn):
    repo, execution = _enqueue(database_dsn, search=True)
    first = repo.claim('model')
    search = repo.claim('search')
    assert repo.mark_search_waiting(search['id'], 'operation')
    assert repo.recover_uncertain() == 1
    assert repo.recover_uncertain() == 0
    second = repo.claim('model')
    assert first['id'] != second['id']
    assert repo.claim('search') is None
    assert repo.cancel(execution)
    assert not repo.finish_model(second['id'], None)
    assert not repo.finish_search(search['id'], [])
    assert _status(database_dsn, execution) == 'cancelled'
    with database.connect(database_dsn) as db:
        assert db.execute('SELECT operation_id FROM prompt_search_results').fetchone()[0] == 'operation'


def test_persist_answer_before_classification_and_recover_pending(database_dsn):
    from app.domain.sentiment import SentimentResult

    repo, execution = _enqueue(database_dsn)
    first, second = repo.claim('model'), repo.claim('model')
    answer = SeoAnswer('Example example.com', 'text', 'not_requested', (), (), 'model', 0)
    assert repo.finish_model(first['id'], answer, defer_sentiment=True)
    assert repo.finish_model(second['id'], None, error='failed')
    assert _status(database_dsn, execution) == 'running'
    assert repo.recover_uncertain(resume_search=True) == 0
    claimed = repo.claim_sentiment()
    assert claimed['id'] == first['id']
    assert claimed['evidence']['text'] == answer.text
    assert repo.finish_sentiment(first['id'], SentimentResult('neutral', 'Example'))
    assert _status(database_dsn, execution) == 'completed'
    assert repo.claim_sentiment() is None


def test_search_waiting_survives_recovery_and_sentiment_is_not_replayed(database_dsn):
    repo, execution = _enqueue(database_dsn, search=True)
    first, second = repo.claim('model'), repo.claim('model')
    answer = SeoAnswer('Example example.com', 'text', 'not_requested', (), (), 'model', 0)
    assert repo.finish_model(first['id'], answer, defer_sentiment=True)
    assert repo.finish_model(second['id'], None, error='failed')
    assert repo.claim_sentiment()['id'] == first['id']
    search = repo.claim('search')
    assert repo.mark_search_waiting(search['id'], 'saved-op')
    assert repo.recover_uncertain(resume_search=True) == 1
    assert repo.claim_sentiment() is None
    assert repo.claim('search') is None
    assert repo.waiting_search()['operation_id'] == 'saved-op'
    assert repo.finish_search(search['id'], [])
    assert _status(database_dsn, execution) == 'completed'
    with database.connect(database_dsn) as db:
        row = db.execute('SELECT status,sentiment_status,evidence FROM prompt_model_results WHERE id=CAST(? AS UUID)', (first['id'],)).fetchone()
        assert row['status'] == 'success'
        assert row['sentiment_status'] == 'interrupted'
        assert row['evidence']['text'] == answer.text


def test_cancel_preserves_answer_and_rejects_late_sentiment(database_dsn):
    from app.domain.sentiment import SentimentResult

    repo, execution = _enqueue(database_dsn)
    first = repo.claim('model')
    answer = SeoAnswer('Example example.com', 'text', 'not_requested', (), (), 'model', 0)
    assert repo.finish_model(first['id'], answer, defer_sentiment=True)
    assert repo.claim_sentiment()['id'] == first['id']
    assert repo.cancel(execution)
    assert not repo.finish_sentiment(first['id'], SentimentResult('neutral', 'Example'))
    with database.connect(database_dsn) as db:
        row = db.execute('SELECT status,sentiment_status,evidence FROM prompt_model_results WHERE id=CAST(? AS UUID)', (first['id'],)).fetchone()
        assert row['status'] == 'success'
        assert row['sentiment_status'] == 'interrupted'
        assert row['evidence']['text'] == answer.text


def test_execution_history_and_project_scope(database_dsn):
    import pytest
    from app.core.errors import RunNotFound, ValidationError

    repo, first = _enqueue(database_dsn)
    first_report = repo.get(first)
    prompt_id = str(first_report['prompt_id'])
    assert 'snapshot' not in first_report
    assert first_report['text'] == 'Prompt'
    assert len(first_report['model_results']) == 2
    with database.connect(database_dsn) as db:
        revision = db.execute("SELECT revision FROM projects WHERE id='p'").fetchone()[0]
        snapshot = db.execute('SELECT snapshot FROM prompt_executions WHERE id=CAST(? AS UUID)', (first,)).fetchone()[0]
    second = repo.enqueue('p', revision, prompt_id, snapshot)
    page = repo.list_page('p', prompt_id, limit=1)
    assert len(page['items']) == 1 and page['cursor']
    next_page = repo.list_page('p', prompt_id, page['cursor'], limit=1)
    assert next_page['cursor'] is None
    assert {str(page['items'][0]['id']), str(next_page['items'][0]['id'])} == {first, second}
    with pytest.raises(ValidationError):
        repo.list_page('other', prompt_id, page['cursor'])
    with pytest.raises(RunNotFound):
        repo.list_page('other', prompt_id)
