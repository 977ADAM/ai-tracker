from copy import deepcopy
from datetime import date
from io import BytesIO
from zipfile import ZipFile

from app.api.schemas.prompt_analytics import PromptDetails
from app.domain.analytics import SampleFilter
from app.domain.analytics_export import csv_bytes, xlsx_bytes
from app.domain.prompt_analytics_details import details
from app.domain.prompt_analytics_export import prompt_export_tables

DAY = date(2026, 12, 1)


def model_row(**changes):
    row = {'snapshot': {'project': {'brand': 'Brand', 'site_url': 'https://example.com',
        'include_subdomains': False, 'queries': [{'text': '=PROMPT()', 'group': 'g', 'category': 'cat'}],
        'competitors': [{'brand': 'Rival', 'site_url': 'https://rival.com'}], 'yandex_region': 213, 'yandex_depth': 10},
        'connections': [{'connection_id': 'a', 'name': 'A', 'model': 'm'}], 'metric_version': 'v'},
        'execution_id': 'e1', 'prompt_id': 'p1', 'prompt_revision': 1, 'connection_id': 'a', 'status': 'success',
        'brand_mentioned': True, 'day': DAY, 'legacy_imported': False, 'sentiment_status': 'completed',
        'sentiment': {'label': 'positive', 'evidence': 'Brand'},
        'evidence': {'text': 'Brand and Rival', 'answer_mode': 'text', 'search_status': 'completed', 'search_results': [],
                      'citations': [{'url': url, 'title': None, 'cited_text': None, 'block_index': 0, 'order': i}
                                 for i, url in enumerate(['https://external.com/a#x','https://external.com/a',
                                     'https://external.com/b','https://example.com'],1)], 'model': 'm', 'search_calls': 1}}
    row.update(changes)
    return row


def search_row(row, **changes):
    return {'snapshot': row['snapshot'], 'search_key': 'yandex', 'status': 'success', 'legacy_imported': False,
                'documents': [{'url': 'https://sub.example.com'}, {'url': 'https://example.com'},
                           {'url': 'https://rival.com'}]} | changes


def test_sentiment_and_sources_deduplicate_by_answer_and_url():
    a = model_row()
    b = model_row(execution_id='e2', sentiment_status='error', sentiment=None)
    report = details([a, b], [], SampleFilter())
    assert report['sentiment'] == {'positive': 1, 'neutral': 0, 'negative': 0, 'unknown': 1, 'positive_sentiment': 1}
    assert report['sources'] == [{'domain': 'external.com', 'answers': 2, 'citations': 6}]
    assert report['pages'][0] == {'url': 'https://external.com/a', 'answers': 2, 'citations': 4}
    assert report['competitors'][0]['visibility'] == 1
    assert report['prompts'][0]['executions'] == 2


def test_competitor_uses_only_configured_answers_and_weighted_prompts():
    a = model_row()
    b = model_row(prompt_id='p2', execution_id='e2', brand_mentioned=False)
    b['evidence']['text'] = 'Neither'
    c = model_row(prompt_id='p3', execution_id='e3')
    c['snapshot']['project']['competitors'] = []
    report = details([a]*10+[b,c], [], SampleFilter())
    rival = report['competitors'][0]
    assert rival['successful_answers'] == 11
    assert rival['visibility'] == .5
    assert rival['raw_visibility'] == .9091
    assert rival['competitive_gap_pp'] == 0


def test_versions_and_filters_and_unknown_sentiment():
    a = model_row()
    b = model_row(prompt_revision=2, execution_id='e2', sentiment_status='pending')
    c = model_row(prompt_id='p3', execution_id='e3')
    c['snapshot']['project']['queries'][0]['group'] = 'other'
    report = details([a,b,c], [], SampleFilter(groups=('g',)))
    assert [r['revision'] for r in report['prompts']] == [1,2]
    assert report['sentiment']['unknown'] == 1
    assert report['metrics']['terminal_results'] == 2


def test_search_independent_filters_and_scope():
    a = model_row()
    other = deepcopy(a)
    other['snapshot']['project']['queries'][0]['group'] = 'other'
    report = details([a], [search_row(a), search_row(other)], SampleFilter(groups=('g',), model_keys=('missing',)))
    assert report['metrics']['successful_answers'] == 0
    own = next(r for r in report['search'] if r['is_project_site'])
    assert own['average_position'] == 2 and own['successful'] == 1
    assert 'search_ignores_model_filters' in report['warnings']


def test_search_only_and_failed_not_zero_visibility():
    a = model_row()
    report = details([], [search_row(a, status='error', documents=None)], SampleFilter())
    assert report['metrics']['visibility'] is None
    assert all(r['visibility'] is None and r['terminal_results'] == 1 for r in report['search'])


def test_export_contract_and_formula_safety():
    a = model_row()
    raw = dict(project_id='p', analytics_version='prompt-analytics-v1', complete_only=False,
               period={'start_date': DAY, 'end_date': DAY, 'timezone': 'UTC'}, filters={}, **details([a], [search_row(a)], SampleFilter()))
    report = PromptDetails.model_validate(raw).model_dump(mode='json')
    assert "'=PROMPT()" in csv_bytes(prompt_export_tables(report)).decode('utf-8-sig')
    with ZipFile(BytesIO(xlsx_bytes(prompt_export_tables(report)))) as z:
        assert len([n for n in z.namelist() if n.startswith('xl/worksheets/sheet')]) == 9
        assert b'<f>' not in z.read('xl/worksheets/sheet3.xml')
