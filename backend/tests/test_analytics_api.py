"""HTTP contracts exercised with the real service and an in-memory repository."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.api.deps.dependencies import get_container
from app.api.errors import app_error_handler, request_validation_handler
from app.api.openapi import install_openapi
from app.api.router import api_router
from app.api.schemas.analytics import AnalyticsQuery
from app.core.errors import AppError, RunNotFound, StorageError, ValidationError
from app.db.analytics import AnalyticsFilter
from app.domain.analytics import SampleFilter, connection_key
from app.main import API_PREFIX
from app.service.analytics import AnalyticsService
from tests.test_analytics_domain import draft, ledger, row, snapshot
from tests.test_analytics_service import FakeRepository

PATH = "/api/v1/projects/p/analytics"
PERIOD = "?start_date=2026-11-01&end_date=2026-11-30"


@pytest.fixture
def api():
    report = draft('m')
    repo = FakeRepository([('s', report)], costs={'m': ledger()})
    service = AnalyticsService(repo)
    spy = Mock(wraps=service)
    spy.list_series.return_value = [{
        'series_key': 's', 'measurement_count': 1, 'completed_count': 1,
        'first_created_at': report['created_at'], 'last_created_at': report['created_at'],
        'last_completed_at': report['created_at'], 'private': 'secret',
    }]
    app = FastAPI()
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    app.include_router(api_router, prefix=API_PREFIX)
    app.dependency_overrides[get_container] = lambda: SimpleNamespace(analytics=spy)
    install_openapi(app, title='Test', version='1')
    with TestClient(app) as client:
        yield client, spy, repo


@pytest.mark.parametrize('endpoint,fields', [
    ('overview', {'metrics', 'cost'}), ('timeline', {'timeline'}),
    ('models', {'models'}), ('competitors', {'competitors'}),
    ('prompts', {'prompts', 'groups'}), ('sources', {'sources'}), ('search', {'search'}),
])
def test_read_only_endpoints(api, endpoint, fields):
    client, spy, repo = api
    result = client.get(f'{PATH}/{endpoint}{PERIOD}')
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    data = result.json()
    assert set(data) == fields | {'project_id', 'metric_version', 'analytics_version', 'series_key',
                                 'period', 'filters', 'measurements', 'warnings'}
    assert data['project_id'] == 'p' and data['series_key'] == 's'
    assert data['measurements']['included'] == 1
    assert data['period'] == {'start_date': '2026-11-01', 'end_date': '2026-11-30', 'timezone': 'UTC'}
    spy.report.assert_called_once_with('p', AnalyticsFilter(date(2026, 11, 1), date(2026, 11, 30)),
                                       sample=SampleFilter(), include_sources=endpoint == 'sources')
    assert any(call[0] == 'evidence' for call in repo.calls) == (endpoint == 'sources')
    if endpoint == 'overview':
        assert data['metrics']['visibility'] == 1
        assert data['cost']['cost_usd'] is None
    if endpoint == 'timeline':
        assert data['timeline'][0]['previous_id'] is None
        assert data['timeline'][0]['visibility_delta_pp'] is None
    assert client.post(f'{PATH}/{endpoint}').status_code == 405


def test_series_projection(api):
    client, spy, _ = api
    response = client.get(PATH + '/series')
    assert response.status_code == 200
    assert response.json()['items'][0]['series_key'] == 's'
    assert 'private' not in response.json()['items'][0]
    spy.list_series.assert_called_once_with('p')
    spy.report.assert_not_called()
    assert client.get(PATH + '/series?group=x').status_code == 400


def test_exact_money_and_nested_projection(api):
    client, spy, _ = api
    data = spy.report('p', AnalyticsFilter(date(2026, 11, 1), date(2026, 11, 30)))
    data['cost']['known_cost_usd'] = Decimal('0.000000000000000000012345678901')
    data['metrics']['position']['first']['secret'] = 'hidden'
    data['secret'] = 'hidden'
    spy.report.return_value = data
    response = client.get(PATH + '/overview' + PERIOD)
    assert response.status_code == 200, response.text
    assert response.json()['cost']['known_cost_usd'] == '0.000000000000000000012345678901'
    assert response.json()['cost']['cost_usd'] is None
    assert 'secret' not in response.text


def test_combined_filters_and_missing_cost(api):
    client, spy, repo = api
    repo.evidence = {'m': ([row(0, 'a', 'Brand')], [])}
    response = client.get(PATH + '/overview' + PERIOD +
                          '&series_key=s&complete_only=false&connection_id=a&group=sales&category=commercial')
    assert response.status_code == 200, response.text
    spy.report.assert_called_once_with('p', AnalyticsFilter(date(2026, 11, 1), date(2026, 11, 30), 's', False),
                                       sample=SampleFilter(connection_id='a', group='sales', category='commercial'),
                                       include_sources=False)
    assert response.json()['cost'] is None


def test_model_key_filter(api):
    client, spy, repo = api
    key = connection_key(snapshot()['connections'][0])
    repo.evidence = {'m': ([row(0, 'a', 'Brand'), row(1, 'a', 'Brand')], [])}
    response = client.get(PATH + '/models' + PERIOD + '&model_key=' + key)
    assert response.status_code == 200, response.text
    assert response.json()['models'][0]['model_key'] == key
    assert len(response.json()['models']) == 1
    assert spy.report.call_args.kwargs['sample'] == SampleFilter(model_key=key)


@pytest.mark.parametrize('query', [
    '?start_date=2026-11-01', '?end_date=2026-11-30', '?start_date=bad&end_date=2026-11-30',
    '?start_date=2026-02-30&end_date=2026-03-01', '?start_date=2026-12-01&end_date=2026-11-30',
    '?start_date=2025-01-01&end_date=2026-11-30', '?start_date=9999-12-31&end_date=9999-12-31',
    '?complete_only=1', '?complete_only=true&complete_only=false', '?unknown=1', '?group=%20',
    '?model_key=invalid', '?connection_id=', '?series_key=', '?include_sources=true',
])
def test_invalid_query_never_calls_service(api, query):
    client, spy, _ = api
    response = client.get(PATH + '/overview' + query)
    assert response.status_code == 400, response.text
    assert isinstance(response.json()['detail'], str)
    spy.report.assert_not_called()


@pytest.mark.parametrize('error,status', [(RunNotFound('missing'), 404), (StorageError('storage'), 503),
                                         (ValidationError('incompatible'), 400)])
def test_application_error_contract(api, error, status):
    client, spy, _ = api
    spy.report.side_effect = error
    response = client.get(PATH + '/overview' + PERIOD)
    assert response.status_code == status
    assert response.json() == {'detail': str(error)}


def test_default_period_and_openapi(api):
    assert AnalyticsQuery().dates(date(2026, 11, 30)) == (date(2026, 11, 1), date(2026, 11, 30))
    client, _, _ = api
    response = client.get(PATH + '/overview')
    assert response.status_code == 200, response.text
    schema = client.get('/openapi.json').json()
    operation = schema['paths']['/api/v1/projects/{id}/analytics/overview']['get']
    assert {p['name'] for p in operation['parameters']} == {
        'id', 'start_date', 'end_date', 'series_key', 'complete_only', 'connection_id', 'model_key', 'group', 'category'}
    assert '422' not in operation['responses'] and '400' in operation['responses']
    assert 'AnalyticsOverview' in schema['components']['schemas']


@pytest.mark.parametrize('format,media_type', [
    ('csv', 'text/csv'),
    ('xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
])
def test_export_uses_one_report_and_actual_filters(api, format, media_type):
    from io import BytesIO
    from zipfile import ZipFile

    client, spy, _ = api
    result = client.get(f'{PATH}/export{PERIOD}&format={format}&series_key=s&complete_only=false&group=sales')
    assert result.status_code == 200, result.text if result.status_code != 200 else ''
    assert result.headers['content-type'].split(';')[0] == media_type
    assert result.headers['cache-control'] == 'no-store'
    assert result.headers['x-content-type-options'] == 'nosniff'
    assert result.headers['content-disposition'] == f'attachment; filename="analytics-p-2026-11-01-2026-11-30.{format}"'
    spy.report.assert_called_once_with('p', AnalyticsFilter(date(2026, 11, 1), date(2026, 11, 30), 's', False),
                                       sample=SampleFilter(group='sales'), include_sources=True)
    if format == 'xlsx':
        with ZipFile(BytesIO(result.content)) as book:
            assert book.testzip() is None
    else:
        assert result.content.startswith(b'\xef\xbb\xbf')


@pytest.mark.parametrize('query', ['', '?format=pdf', '?format=csv&format=xlsx', '?format=xlsx&include_sources=true',
                                    '?format=csv&start_date=2026-11-01', '?format=csv&group=a&group=b'])
def test_export_rejects_bad_query_before_service(api, query):
    client, spy, _ = api
    assert client.get(PATH + '/export' + query).status_code == 400
    spy.report.assert_not_called()


def test_export_openapi_binary_contract(api):
    client, _, _ = api
    operation = client.get('/openapi.json').json()['paths']['/api/v1/projects/{id}/analytics/export']['get']
    assert 'format' in {p['name'] for p in operation['parameters']}
    assert set(operation['responses']['200']['content']) == {
        'text/csv', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
    assert '422' not in operation['responses']


def test_dashboard_matches_legacy_projections_with_single_page_scan(api):
    client, spy, repo = api
    result = client.get(PATH + '/dashboard' + PERIOD)
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    data = result.json()
    assert len([c for c in repo.calls if c[0] == 'page']) == 1
    spy.dashboard.assert_called_once()
    spy.report.assert_not_called()
    assert data['option_models'] == data['models']
    assert data['option_prompts'] == data['prompts']
    assert data['option_error'] is None
    for endpoint, fields in [('overview', ('metrics', 'cost')), ('timeline', ('timeline',)),
                             ('models', ('models',)), ('competitors', ('competitors',)),
                             ('prompts', ('prompts', 'groups')), ('sources', ('sources',)),
                             ('search', ('search',))]:
        legacy = client.get(PATH + '/' + endpoint + PERIOD).json()
        for field in fields:
            assert data[field] == legacy[field]
    assert client.get(PATH + '/dashboard?group=x&group=y').status_code == 400
    assert client.post(PATH + '/dashboard').status_code == 405


def test_multiple_query_filters_and_response_metadata(api):
    client, spy, repo = api
    keys = [connection_key(c) for c in snapshot()['connections']]
    repo.evidence = {'m': ([row(i, c, 'Brand') for i in range(2) for c in ('a', 'b')], [])}
    response = client.get(PATH + '/overview', params=[
        ('start_date', '2026-11-01'), ('end_date', '2026-11-30'),
        ('model_keys', keys[0]), ('model_keys', keys[1]), ('groups', 'sales'), ('groups', 'Без группы')])
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['filters']['model_keys'] == keys
    assert result['filters']['groups'] == ['sales', 'Без группы']
    assert result['metrics']['planned_answers'] == 4
    assert spy.report.call_args.kwargs['sample'] == SampleFilter(model_keys=tuple(keys), groups=('sales', 'Без группы'))


@pytest.mark.parametrize('query', ['?groups=x&groups=x', '?group=x&groups=y', '?model_keys=invalid', '?groups=%20'])
def test_invalid_multiple_filters(api, query):
    client, spy, _ = api
    assert client.get(PATH + '/overview' + query).status_code == 400
    spy.report.assert_not_called()
