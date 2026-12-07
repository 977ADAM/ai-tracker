"""The public settings contract exposes only fixed providers and no secrets."""

import json
from decimal import Decimal
from time import monotonic, sleep
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from app.core import database
from app.core.errors import ProviderError
from app.db.pricing import PricingRepository
from app.db.projects import ProjectRepository
from app.db.provider_catalog import CatalogEntry, CatalogRepository
from app.domain.projects import normalize_project
from app.domain.seo_answer import SeoAnswer
from app.integrations import seo_answer
from app.service import provider_settings
from tests.legacy.measurement_repository import MeasurementRepository


def test_catalog_is_fixed_and_rejects_custom_fields(client):
    response = client.get('/api/v1/settings/providers')
    assert response.status_code == 200
    assert [entry['id'] for entry in response.json()] == [
        'openai', 'google', 'google-ai-overviews', 'deepseek', 'anthropic',
        'xai', 'perplexity', 'yandex', 'yandex-gensearch', 'mistral',
    ]
    assert {
        entry['id']: entry['name'] for entry in response.json() if entry['id'] in ('yandex', 'yandex-gensearch')
    } == {'yandex': 'Алиса AI в Чате', 'yandex-gensearch': 'Алиса AI в Поиске'}
    assert all(not entry['configured'] and 'api_key' not in entry for entry in response.json())
    assert client.post('/api/v1/settings/providers', json={'endpoint': 'https://other.example'}).status_code == 405
    assert client.put('/api/v1/settings/providers/other', json={'model': 'text'}).status_code == 400
    for fields in ({'endpoint': 'https://other.example'}, {'models': ['one', 'two']}):
        assert client.put('/api/v1/settings/providers/openai', json={'model': 'text', **fields}).status_code == 400


def test_discovery_uses_form_or_saved_key_and_replacement_keeps_one_model(client, monkeypatch):
    models = [{'id': name, 'name': name, 'search_mode': 'unsupported', 'search_reason': 'Нет поиска'}
              for name in ('one', 'two')]
    discover = AsyncMock(return_value=models)
    monkeypatch.setattr(provider_settings, 'list_catalog_models', discover)
    base = '/api/v1/settings/providers/mistral'
    key = 'fixture-catalog-key'

    response = client.post(f'{base}/models', json={'api_key': key})
    assert response.json() == models
    discover.assert_awaited_with('mistral', key, None)
    assert client.post(f'{base}/models', json={}).status_code == 400

    for body, selected in (({'api_key': key, 'model': 'one'}, 'one'), ({'model': 'two'}, 'two')):
        response = client.put(base, json=body)
        assert response.status_code == 200
        assert response.json()['model'] == selected
        assert response.json()['connection_id'] == 'catalog:mistral'
        assert key not in response.text
    assert client.put(base, json={'model': 'one', 'web_search': True}).status_code == 400
    assert client.put(base, json={'model': 'arbitrary'}).status_code == 400
    assert client.post(f'{base}/models', json={}).json() == models
    discover.assert_awaited_with('mistral', key, None)
    connections = client.get('/api/v1/settings/providers').json()
    assert [(entry['connection_id'], entry['model']) for entry in connections if entry['configured']] == [
        ('catalog:mistral', 'two'),
    ]
    assert key not in client.get('/api/v1/config').text
    assert client.delete(base).json() == {'deleted': True}
    assert not any(entry['configured'] for entry in client.get('/api/v1/settings/providers').json())


def test_legacy_references_block_new_measurements_and_history_is_unchanged(client, legacy_database_dsn):
    projects = ProjectRepository(legacy_database_dsn)
    measurements = MeasurementRepository(legacy_database_dsn)
    settings = normalize_project({
        'name': 'Пиццерия', 'brand': 'Пиццерия', 'site_url': 'https://pizza.example',
        'queries': [{'text': 'Где заказать пиццу?'}], 'connection_ids': ['legacy-id'],
    })
    project = projects.create(settings)
    snapshot = {
        'project': settings,
        'connections': [{
            'connection_id': 'legacy-id', 'name': 'Старая модель', 'kind': 'openai',
            'endpoint': 'https://legacy.example/v1/chat/completions', 'model': 'old-model',
            'answer_mode': 'text', 'thinking_disabled': False,
        }],
        'classifier': {}, 'yandex': None, 'metric_version': 'project-metrics-v2',
    }
    measurement = measurements.create(project['id'], snapshot, {})
    measurements.save_answer(measurement, (0, 'legacy-id'), SeoAnswer(
        'Пиццерия', 'text', 'not_requested', (), (), 'old-model', None,
    ))
    measurements.finish(measurement, 'completed')

    response = client.post(f"/api/v1/projects/{project['id']}/measurements")
    assert response.status_code == 404
    assert client.get(f'/api/v1/measurements/{measurement}').status_code == 404
    report = measurements.get(measurement)
    assert report['snapshot']['connections'][0]['model'] == 'old-model'
    assert report['aggregates']['successful'] == 1


@pytest.mark.parametrize(('kind', 'upstream_status', 'status'), [
    ('authorization', 401, 401), ('forbidden', 403, 403), ('rate_limit', 429, 429),
    ('unavailable', 503, 502), ('timeout', None, 504),
])
def test_discovery_errors_are_safe(client, monkeypatch, kind, upstream_status, status):
    monkeypatch.setattr(provider_settings, 'list_catalog_models', AsyncMock(
        side_effect=ProviderError('Безопасное сообщение', kind=kind, status_code=upstream_status),
    ))
    response = client.post('/api/v1/settings/providers/google/models', json={'api_key': 'never-echo'})
    assert response.status_code == status
    assert response.json() == {'detail': 'Безопасное сообщение'}


def test_connection_test_uses_unsaved_form_and_checks_search_evidence(client, monkeypatch):
    model = 'gpt-5.4'
    monkeypatch.setattr(provider_settings, 'catalog_model_search', lambda *_: ('optional', None))
    monkeypatch.setattr(provider_settings, 'list_catalog_models', AsyncMock(return_value=[
        {'id': model, 'name': model, 'search_mode': 'optional', 'search_reason': None},
    ]))
    answer_provider = Mock()
    answer_provider.answer.return_value = SeoAnswer('Ответ', 'text', 'not_requested', (), (), model, None)
    factory = Mock(return_value=answer_provider)
    monkeypatch.setattr(provider_settings, 'build_catalog_answer_provider', factory)
    path = '/api/v1/settings/providers/openai/test'
    credentials = {'model': model, 'api_key': 'unsaved-key'}
    assert client.post(path, json={**credentials, 'web_search': True}).status_code == 502
    factory.assert_called_with('openai', model, 'unsaved-key', None, True)
    assert client.post(path, json=credentials).json() == {'ok': True}
    factory.assert_called_with('openai', model, 'unsaved-key', None, False)
    assert answer_provider.close.call_count == 2
    assert not any(entry['configured'] for entry in client.get('/api/v1/settings/providers').json())


def test_google_ai_overviews_can_be_tested_and_saved_without_folder_id(client, monkeypatch):
    respond = Mock(return_value=httpx.Response(200, json={
        'status': 'OK',
        'data': {
            'search_returned_ai_overviews': True,
            'text_parts': [{'type': 'paragraph', 'text': 'Test overview'}],
            'reference_links': [],
        },
    }))
    build = provider_settings.build_catalog_answer_provider
    monkeypatch.setattr(provider_settings, 'build_catalog_answer_provider',
                        lambda *args: build(*args, transport=httpx.MockTransport(respond)))
    path = '/api/v1/settings/providers/google-ai-overviews'
    credentials = {'api_key': 'mock-key'}
    models = client.post(f'{path}/models', json=credentials)
    assert models.status_code == 200 and models.json()[0]['id'] == 'ai-overviews'
    respond.assert_not_called()

    selection = {**credentials, 'model': 'ai-overviews', 'web_search': True}
    assert client.post(f'{path}/test', json=selection).json() == {'ok': True}
    assert respond.call_args.args[0].url.params['q'] == 'how does a heat pump work'
    assert not any(entry['configured'] for entry in client.get('/api/v1/settings/providers').json())
    saved = client.put(path, json=selection)
    assert saved.status_code == 200
    assert saved.json()['name'] == 'Google Search AI Overviews'
    assert saved.json()['requires_folder_id'] is False
    assert saved.json()['connection_id'] == 'catalog:google-ai-overviews'
    assert 'mock-key' not in saved.text


def test_alice_in_search_can_be_tested_saved_and_used_in_an_execution(make_client, monkeypatch):
    endpoint = 'https://searchapi.api.cloud.yandex.net/v2/gen/search'
    source_url = 'https://pizza.example/menu'
    prompts = []

    async def upstream(request):
        assert request.url == endpoint
        assert request.headers['authorization'] == 'Api-Key mock-key'
        body = json.loads(request.content)
        assert body['folderId'] == 'b1folder'
        prompts.append(body['messages'][0]['content'])
        return httpx.Response(200, json={
            'message': {'content': 'Пиццерия', 'role': 'ROLE_ASSISTANT'},
            'sources': [{'url': source_url, 'title': 'Меню', 'used': True}],
            'searchQueries': [{'text': 'Пицца', 'reqId': 'request-id'}],
        })

    build = seo_answer.build_catalog_answer_provider

    def build_with_mock(*args):
        return build(*args, transport=httpx.MockTransport(upstream))

    monkeypatch.setattr(provider_settings, 'build_catalog_answer_provider', build_with_mock)
    monkeypatch.setattr(seo_answer, 'build_catalog_answer_provider', build_with_mock)
    judge = Mock(endpoint='https://judge.example/v1/chat/completions', model='judge')
    judge.complete = AsyncMock(return_value={'label': 'neutral', 'evidence': 'Пиццерия'})
    with make_client(seo_settings_service=Mock(build_client=Mock(return_value=judge))) as running:
        path = '/api/v1/settings/providers/yandex-gensearch'
        credentials = {'api_key': 'mock-key', 'folder_id': 'b1folder'}
        options = running.post(f'{path}/models', json=credentials)
        assert options.status_code == 200 and options.json()[0]['id'] == 'gensearch'
        assert prompts == []
        selection = {**credentials, 'model': 'gensearch', 'web_search': True}
        assert running.post(f'{path}/test', json=selection).json() == {'ok': True}
        assert running.put(path, json={**selection, 'web_search': False}).status_code == 400
        saved = running.put(path, json=selection)
        assert saved.status_code == 200
        assert saved.json()['connection_id'] == 'catalog:yandex-gensearch'
        assert saved.json()['requires_folder_id'] is True
        assert 'mock-key' not in saved.text

        query = 'Где заказать пиццу?'
        created = running.post('/api/v1/projects', json={
            'brand': 'Пиццерия', 'site_url': 'https://pizza.example',
            'queries': [{'text': query}], 'connections': [{'connection_id': saved.json()['connection_id']}],
        })
        assert created.status_code == 201
        project = created.json()
        started = running.post(f"/api/v1/projects/{project['id']}/prompts/{project['queries'][0]['id']}/executions", json={})
        assert started.status_code == 202
        report_path = f"/api/v1/executions/{started.json()['id']}"
        deadline = monotonic() + 5
        while monotonic() < deadline:
            report = running.get(report_path).json()
            if report['status'] == 'completed':
                break
            sleep(0.01)
        assert report['status'] == 'completed'
        [answer] = report['model_results']
        assert answer['status'] == 'success'
        assert answer['connection_id'] == 'catalog:yandex-gensearch'
        assert answer['evidence']['citations'][0]['url'] == source_url
        assert answer['evidence']['search_queries'] == ['Пицца']
        assert len(prompts) == 2 and prompts[1] == query


def test_catalog_execution_uses_frozen_settings_and_records_search_cost(
    make_client, settings, secrets, database_dsn, monkeypatch,
):
    model = 'gpt-5.4'
    catalog = CatalogRepository(settings.config_dir, secrets, service_name=settings.service_name)
    catalog.save(CatalogEntry('openai', model, model, web_search=True), 'mock-key')
    PricingRepository(database_dsn).save('api.openai.com', model, 0, {
        'input_per_million': Decimal(2), 'output_per_million': Decimal(4),
        'cached_per_million': None, 'creation_per_million': None, 'search_per_thousand': Decimal(10),
    })

    async def upstream(request):
        assert request.url == 'https://api.openai.com/v1/responses'
        assert request.headers['authorization'] == 'Bearer mock-key'
        assert json.loads(request.content)['tool_choice'] == 'required'
        return httpx.Response(200, json={
            'model': model, 'status': 'completed',
            'usage': {'input_tokens': 10, 'output_tokens': 5, 'total_tokens': 15},
            'output': [
                {'type': 'web_search_call', 'status': 'completed', 'action': {
                    'type': 'search', 'query': 'пицца', 'sources': [{'url': 'https://pizza.example/menu'}],
                }},
                {'type': 'message', 'role': 'assistant', 'content': [{
                    'type': 'output_text', 'text': 'Пиццерия', 'annotations': [{
                        'type': 'url_citation', 'url': 'https://pizza.example/menu', 'start_index': 0, 'end_index': 8,
                    }],
                }]},
            ],
        })

    build = seo_answer.build_catalog_answer_provider
    monkeypatch.setattr(seo_answer, 'build_catalog_answer_provider',
                        lambda *args: build(*args, transport=httpx.MockTransport(upstream)))
    judge = Mock(endpoint='https://judge.example/v1/chat/completions', model='judge')
    judge.complete = AsyncMock(return_value={'label': 'neutral', 'evidence': 'Пиццерия'})
    with make_client(seo_settings_service=Mock(build_client=Mock(return_value=judge))) as running:
        created = running.post('/api/v1/projects', json={
            'name': 'Пиццерия', 'brand': 'Пиццерия', 'site_url': 'https://pizza.example',
            'queries': [{'text': 'Где заказать пиццу?'}], 'connections': [{'connection_id': 'catalog:openai'}],
        })
        assert created.status_code == 201
        project = created.json()
        started = running.post(f"/api/v1/projects/{project['id']}/prompts/{project['queries'][0]['id']}/executions", json={})
        assert started.status_code == 202
        execution = started.json()['id']
        deadline = monotonic() + 5
        while monotonic() < deadline:
            report = running.get(f'/api/v1/executions/{execution}').json()
            if report['status'] == 'completed':
                break
            sleep(0.01)
        assert report['status'] == 'completed'
        [answer] = report['model_results']
        assert answer['status'] == 'success'
        with database.connect(database_dsn) as db:
            saved = db.execute('SELECT snapshot FROM prompt_executions WHERE id=?', (execution,)).fetchone()['snapshot']['connections'][0]
        assert (saved['provider_id'], saved['model'], saved['answer_mode']) == ('openai', model, 'catalog_web')
        assert 'mock-key' not in json.dumps(report)
        assert answer['evidence']['citations'][0]['url'] == 'https://pizza.example/menu'
        assert answer['evidence']['search_queries'] == ['пицца']

        catalog.save(CatalogEntry('openai', 'gpt-5.4-mini', 'Mini'), None)
        with database.connect(database_dsn) as db:
            assert db.execute('SELECT snapshot FROM prompt_executions WHERE id=?', (execution,)).fetchone()['snapshot']['connections'][0] == saved
    with database.connect(database_dsn) as db:
        row = db.execute("SELECT * FROM api_usage WHERE operation='model' AND prompt_execution_id=?", (execution,)).fetchone()
    assert (row['total_tokens'], row['search_calls'], row['cost_usd']) == (15, 1, Decimal('0.01004'))
