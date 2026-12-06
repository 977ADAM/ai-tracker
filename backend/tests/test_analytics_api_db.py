"""HTTP integration with the existing migrated history fixture."""

import pytest

from tests.test_analytics_repository import (
    history as history_fixture,  # noqa: F401 (named fixture)
)


@pytest.mark.parametrize('endpoint,key', [
    ('overview', 'metrics'), ('timeline', 'timeline'), ('models', 'models'),
    ('competitors', 'competitors'), ('prompts', 'prompts'), ('sources', 'sources'), ('search', 'search'),
])
def test_saved_history(client, history, endpoint, key):
    result = client.get(f'/api/v1/projects/p/analytics/{endpoint}', params={
        'start_date': '2026-11-30', 'end_date': '2026-11-30', 'series_key': 's',
    })
    assert result.status_code == 200, result.text
    data = result.json()
    assert data['measurements']['included'] == 3
    assert key in data
    if endpoint == 'overview':
        assert data['metrics']['brand_mentions'] == 12
    if endpoint == 'timeline':
        assert [p['measurement_id'] for p in data['timeline']] == ['a', 'b', 'c']


def test_series_and_project_isolation(client, history):
    series = client.get('/api/v1/projects/p/analytics/series')
    assert series.status_code == 200, series.text
    assert 's' in [item['series_key'] for item in series.json()['items']]
    for endpoint in ('series', 'overview', 'timeline', 'models', 'competitors', 'prompts', 'sources', 'search', 'dashboard'):
        assert client.get(f'/api/v1/projects/missing/analytics/{endpoint}').status_code == 404
    result = client.get('/api/v1/projects/p/analytics/overview', params={
        'start_date': '2026-11-30', 'end_date': '2026-11-30', 'series_key': 's',
        'connection_id': 'a', 'group': 'sales', 'category': 'commercial',
    })
    assert result.status_code == 200, result.text
    assert result.json()['metrics']['planned_answers'] == 3
    assert result.json()['cost'] is None


def test_export_saved_history_and_project_isolation(client, history):
    import csv
    from io import StringIO

    params = {'format': 'csv', 'start_date': '2026-11-30', 'end_date': '2026-11-30', 'series_key': 's'}
    result = client.get('/api/v1/projects/p/analytics/export', params=params)
    assert result.status_code == 200
    rows = list(csv.DictReader(StringIO(result.content.decode('utf-8-sig'))))
    assert next(row for row in rows if row['section'] == 'Overview')['brand_mentions'] == '12'
    assert [row['measurement_id'] for row in rows if row['section'] == 'Timeline'] == ['a', 'b', 'c']
    assert client.get('/api/v1/projects/missing/analytics/export', params={'format': 'csv'}).status_code == 404



def test_dashboard_saved_history(client, history):
    params = {'start_date': '2026-11-30', 'end_date': '2026-11-30', 'series_key': 's', 'group': 'sales'}
    response = client.get('/api/v1/projects/p/analytics/dashboard', params=params)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['metrics']['planned_answers'] == 6
    assert len(result['prompts']) == 1 and len(result['option_prompts']) == 2
    assert len(result['timeline']) == 3 and result['option_error'] is None
