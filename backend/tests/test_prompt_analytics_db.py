"""Integration coverage of the real queue, SQL analytics and HTTP contract."""
from datetime import UTC, datetime

from app.db.prompt_analytics import PromptAnalyticsRepository
from app.domain.analytics import SampleFilter
from app.domain.seo_answer import SeoAnswer
from tests.test_prompt_batches import _prepare


def test_prompt_dashboard_partial_batch_retry_and_filters(database_dsn, client):
    repo, rev, snap = _prepare(database_dsn)
    snap['connections'][0]['name'] = 'Model A'
    repo.enqueue_batch('p', rev, snap)
    first, second = repo.claim('model'), repo.claim('model')
    answer = SeoAnswer('Example', 'text', 'not_requested', (), (), 'model', 0)
    assert repo.finish_model(first['id'], answer)
    assert repo.finish_model(second['id'], None, error='failed')
    today = datetime.now(UTC).date()
    reader = PromptAnalyticsRepository(database_dsn)
    incomplete = reader.dashboard('p', today, today, SampleFilter(), complete_only=False)
    assert incomplete['metrics']['terminal_results'] == 2
    assert incomplete['metrics']['coverage'] == .5
    assert incomplete['metrics']['visibility'] == 1
    assert reader.dashboard('p', today, today, SampleFilter(), complete_only=True)['metrics']['terminal_results'] == 1
    retry = repo.retry_attempt(second['execution_id'], 'model', second['id'])
    assert repo.claim('model')['id'] == retry['id']
    assert repo.finish_model(retry['id'], SeoAnswer('No brand', 'text', 'not_requested', (), (), 'model', 0))
    final = reader.dashboard('p', today, today, SampleFilter(), complete_only=False)
    assert final['metrics']['terminal_results'] == 2
    assert final['metrics']['executed_prompts'] == 2
    assert final['metrics']['visibility'] == .5
    path = '/api/v1/projects/p/analytics/prompt-dashboard'
    params = [('start_date', today.isoformat()), ('end_date', today.isoformat()), ('complete_only', 'false'),
              ('model_keys', final['models'][0]['model_key'])]
    response = client.get(path, params=params)
    assert response.status_code == 200, response.text
    assert response.json()['metrics']['visibility'] == .5
    assert response.headers['cache-control'] == 'no-store'
    assert client.get(path, params={'series_key': 'legacy'}).status_code == 400
    assert client.get('/api/v1/projects/missing/analytics/prompt-dashboard').status_code == 404


def test_prompt_details_and_export_search_retry(database_dsn, client):
    from app.domain.search import SearchDocument
    from app.domain.sentiment import SentimentResult

    repo, rev, snap = _prepare(database_dsn, search=True)
    snap['connections'][0]['name'] = 'Model A'
    snap['project']['competitors'] = [{'brand': 'Rival', 'site_url': 'https://rival.com'}]
    snap['project']['yandex_region'] = 213
    snap['project']['yandex_depth'] = 10
    repo.enqueue_batch('p', rev, snap)
    for _ in range(2):
        model = repo.claim('model')
        assert repo.finish_model(model['id'], SeoAnswer('Example and Rival', 'text', 'not_requested', (), (), 'model', 0),
                                 sentiment=SentimentResult('positive', 'Example'))
    first, second = repo.claim('search'), repo.claim('search')
    assert repo.finish_search(first['id'], None, error='failed')
    assert repo.finish_search(second['id'], [SearchDocument('https://rival.com')])
    retry = repo.retry_attempt(first['execution_id'], 'search', first['id'])
    assert repo.claim('search')['id'] == retry['id']
    assert repo.finish_search(retry['id'], [SearchDocument('https://example.com')])
    today = datetime.now(UTC).date().isoformat()
    params = {'start_date': today, 'end_date': today, 'complete_only': 'false'}
    path = '/api/v1/projects/p/analytics/'
    response = client.get(path+'prompt-details', params=params)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['sentiment']['positive'] == 2
    assert report['competitors'][0]['visibility'] == 1
    own = next(r for r in report['search'] if r['is_project_site'])
    assert own['terminal_results'] == 2 and own['found'] == 1
    assert len(report['prompts']) == 2
    exported = client.get(path+'prompt-export', params={**params, 'format': 'csv'})
    assert exported.status_code == 200 and 'attachment' in exported.headers['content-disposition']
    assert 'Rival' in exported.text
    assert client.get(path+'prompt-details', params={'series_key': 'legacy'}).status_code == 400
