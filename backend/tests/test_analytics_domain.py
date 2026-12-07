"""Pure ANL-003 calculations, using the existing report builder as input."""

from copy import deepcopy
from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from app.domain.analytics import (
    LedgerTotals,
    Rollup,
    SampleFilter,
    connection_key,
    exact_sources,
    filtered_report,
    percentage_gap,
    sample_signature,
)
from app.domain.answer_metrics import ModelRowValue, source_counts
from app.domain.measurement_report import build_measurement_report
from app.domain.projects import comparison_key
from app.domain.seo_answer import answer_from_dict


def snapshot():
    return {
        'project': {'name': 'Project', 'brand': 'Brand', 'site_url': 'https://brand.example.com',
                    'brand_aliases': ['Alias'], 'competitors': [{'brand': 'Rival', 'site_url': 'https://rival.example.com'}],
                    'connection_ids': ['a', 'b'], 'queries': [
                        {'text': 'First', 'group': 'sales', 'category': 'commercial'},
                        {'text': 'Second', 'group': None, 'category': 'informational'}],
                    'yandex_enabled': True},
        'connections': [{'connection_id': id, 'name': id, 'kind': 'openai',
                         'endpoint': 'https://api.example.com', 'model': id,
                         'answer_mode': 'text', 'thinking_disabled': False} for id in ('a', 'b')],
        'classifier': {'endpoint': 'https://api.example.com', 'model': 'classify', 'prompt_version': 'v1'},
        'yandex': {'region': 213, 'mode': 'default'}, 'metric_version': 'project-metrics-v2',
    }


def row(index, connection, answer='', *, status='success', sentiment='unknown', urls=None):
    evidence = {'text': answer, 'answer_mode': 'deepseek_web' if urls is not None else 'text',
                'search_status': 'completed' if urls is not None else 'not_requested',
                'search_results': [], 'citations': [
                    {'url': url, 'title': None, 'cited_text': None, 'block_index': 0, 'order': i}
                    for i, url in enumerate(urls or [], 1)], 'model': connection, 'search_calls': None}
    return {'query_index': index, 'connection_id': connection, 'status': status, 'answer': answer,
            'sentiment': {'label': sentiment}, 'evidence': evidence if status == 'success' else None}


def draft(id='m', snap=None, rows=None, searches=None, *, status='completed', day=30):
    snap = snapshot() if snap is None else snap
    rows = rows if rows is not None else [row(i, c['connection_id'], 'Brand')
                                         for i in range(len(snap['project']['queries'])) for c in snap['connections']]
    searches = searches if searches is not None else []
    agg = build_measurement_report(snap, rows, searches)
    return {'id': id, 'project_id': 'p', 'snapshot': snap, 'aggregates': agg, 'status': status,
            'created_at': f'2026-11-{day:02d}T12:00:00+00:00',
            'finished_at': f'2026-11-{day:02d}T13:00:00+00:00', 'comparison': None,
            'incomplete': agg['planned'] != agg['successful'] or agg['search_errors'] > 0,
            'progress': agg['progress'], 'estimate': {'model_calls': agg['planned'], 'sentiment_calls': 0, 'search_calls': 0}}


def ledger(cost=None, *, attempts=0, priced=0, unknown=0, unpriced=0, started=0, model_successes=0, sentiment_successes=0, search_successes=0):
    return {'attempts': attempts, 'priced_attempts': priced, 'unknown_attempts': unknown,
            'unpriced_attempts': unpriced, 'started_attempts': started,
            'known_cost_usd': Decimal(cost) if cost is not None else None,
            'recorded_model_successes': model_successes, 'recorded_sentiment_successes': sentiment_successes,
            'recorded_search_successes': search_successes}


def test_weighted_visibility_coverage_sentiment_and_competitor_gap():
    snap = snapshot()
    r = Rollup()
    one = draft(snap=snap, rows=[row(0, 'a', 'Alias Rival', sentiment='positive')])
    two = draft(snap=snap, rows=[row(0, 'a', 'Brand', sentiment='unknown'), row(0, 'b', 'Rival'),
                                row(1, 'a', 'Rival'), row(1, 'b', 'Other')])
    for report in (one, two):
        r.add(snap, report['aggregates'])
    result = r.metrics()
    assert result['visibility'] == .4  # 2/5, not (100%+25%)/2
    assert result['coverage'] == .625
    assert result['positive_sentiment'] == 1
    assert result['sentiment'] == {'positive': 1, 'neutral': 0, 'negative': 0, 'unknown': 1}
    assert result['share_of_voice'] == .4  # 2 own + 3 rival responses
    rival = r.breakdowns(False)['competitors'][0]
    assert rival['visibility'] == .6 and rival['competitive_gap_pp'] == -20


def test_null_denominators_and_zero_visibility_are_distinct():
    r = Rollup()
    assert r.metrics()['visibility'] is None
    assert r.metrics()['coverage'] is None
    assert r.metrics()['share_of_voice'] is None
    assert r.metrics()['citation_rate'] is None
    snap = snapshot()
    r.add(snap, draft(snap=snap, rows=[row(0, 'a', 'No match')])['aggregates'])
    assert r.metrics()['visibility'] == 0
    assert r.metrics()['coverage'] == .25
    assert r.metrics()['share_of_voice'] is None
    assert r.metrics()['citation_rate'] is None
    assert percentage_gap(0, 0, 1, 2) is None


def test_filtered_report_remaps_query_indexes_and_keeps_planned_counts():
    snap = snapshot()
    models = [row(0, 'a', 'Brand'), row(1, 'a', status='error'), row(1, 'b', 'Brand')]
    searches = [{'query_index': 0, 'status': 'success', 'documents': []},
                {'query_index': 1, 'status': 'success', 'documents': [{'url': 'https://brand.example.com'}]}]
    report = draft(snap=snap, rows=models, searches=searches)
    before = deepcopy(report), deepcopy(models), deepcopy(searches)
    filtered, aggregate, selected = filtered_report(report, SampleFilter(connection_id='a', group='Без группы',
                                                        category='informational'), models, searches)
    assert [q['text'] for q in filtered['project']['queries']] == ['Second']
    assert filtered['project']['connection_ids'] == ['a']
    assert aggregate['planned'] == 1 and aggregate['successful'] == 0
    assert aggregate['queries'][0]['successful'] == 0
    assert selected[0]['query_index'] == 0
    assert aggregate['search'][0]['found'] == 1  # model filter does not change Yandex
    assert (report, models, searches) == before


def test_missing_rows_do_not_reduce_planned_count():
    report = draft(rows=[])
    _, agg, _ = filtered_report(report, SampleFilter(connection_id='a'), [], [])
    assert agg['planned'] == 2 and agg['successful'] == 0 and agg['visibility'] is None


def test_model_identity_rename_replacement_and_config_change():
    snap = snapshot()
    renamed = deepcopy(snap)
    renamed['connections'][0]['name'] = 'Renamed'
    assert connection_key(snap['connections'][0]) == connection_key(renamed['connections'][0])
    replaced = deepcopy(renamed)
    replaced['connections'][0]['connection_id'] = 'other-id'
    assert comparison_key(snap) == comparison_key(replaced)
    assert sample_signature(snap, SampleFilter()) == sample_signature(replaced, SampleFilter())
    assert connection_key(snap['connections'][0]) != connection_key(replaced['connections'][0])
    assert sample_signature(snap, SampleFilter(connection_id='a')) != sample_signature(replaced, SampleFilter(connection_id='a'))
    changed = deepcopy(snap)
    changed['connections'][0]['thinking_disabled'] = True
    assert connection_key(changed['connections'][0]) != connection_key(snap['connections'][0])
    rollup = Rollup()
    for s in (snap, renamed, replaced):
        rollup.add(s, draft(snap=s)['aggregates'])
    assert len(rollup.breakdowns(False)['models']) == 3


def test_source_counts_all_domains_and_existing_top_twenty_contract():
    snap = snapshot()
    urls = [f'https://source{i:02d}.example.org/a' for i in range(25)]
    urls += ['https://source00.example.org/b', 'https://brand.example.com/a', 'https://sub.brand.example.com/a']
    model = row(0, 'a', 'Brand', urls=urls)
    counts = exact_sources(snap, [model, row(1, 'a', 'Brand', urls=[urls[0]])])
    assert len(counts) == 25
    assert counts[0] == {'domain': 'source00.example.org', 'answers': 2, 'citations': 3}
    old = source_counts([ModelRowValue('a', 0, 'found', seo_answer=answer_from_dict(model['evidence']))], 'brand.example.com')
    assert len(old) == 20
    r = Rollup()
    r.add(snap, draft(snap=snap, rows=[model])['aggregates'], counts)
    r.add(snap, draft(snap=snap, rows=[model])['aggregates'], counts)
    assert len(r.breakdowns(True)['sources']) == 25
    assert r.breakdowns(True)['sources'][0]['citations'] == 6
    assert r.breakdowns(False)['sources'] is None


def test_citation_denominator_completed_web_only_and_position_categories():
    snap = snapshot()
    model_rows = [row(0, 'a', 'Brand', urls=['https://brand.example.com/a']),
                  row(0, 'b', 'Brand'), row(1, 'a', 'Other', urls=[]),
                  row(1, 'b', 'Other\n\nAlias', urls=['https://sub.brand.example.com/x'])]
    r = Rollup()
    r.add(snap, draft(snap=snap, rows=model_rows)['aggregates'])
    assert r.metrics()['citation'] == {'successes': 2, 'denominator': 3, 'share': .6667}
    assert r.metrics()['position']['first']['successes'] == 2
    assert r.metrics()['position']['early']['successes'] == 1
    assert r.metrics()['position']['absent']['successes'] == 1


def test_search_mean_is_weighted_by_found_positions():
    snap = snapshot()
    own = {'url': 'https://brand.example.com'}
    other = {'url': 'https://other.example.com'}
    r = Rollup()
    for searches in ([{'query_index': 0, 'status': 'success', 'documents': [own]}],
                     [{'query_index': 0, 'status': 'success', 'documents': [other, own]},
                      {'query_index': 1, 'status': 'success', 'documents': [other, other, own]}]):
        r.add(snap, draft(snap=snap, searches=searches)['aggregates'])
    site = r.breakdowns(False)['search'][0]
    assert site['found'] == 3 and site['average_position'] == 2


def test_duplicate_rival_names_and_self_alias_are_not_double_counted():
    snap = snapshot()
    snap['project']['competitors'] += [{'brand': 'RIVAL', 'site_url': 'https://different.example.org'},
                                        {'brand': 'Alias', 'site_url': ''}]
    r = Rollup()
    r.add(snap, draft(snap=snap, rows=[row(0, 'a', 'Alias Rival')])['aggregates'])
    assert r.duplicate_brand_names
    assert r.metrics()['share_of_voice'] == .5
    assert len(r.breakdowns(False)['competitors']) == 1


def test_ledger_decimal_cost_and_zero_cost():
    total = LedgerTotals()
    total.add(ledger('0.000000000001', attempts=1, priced=1))
    total.add(ledger('0.000000000002', attempts=1, priced=1))
    assert total.result(2)['cost_usd'] == Decimal('0.000000000003')
    assert total.result(2)['cost_per_mention_usd'] == Decimal('0.0000000000015')
    assert total.result(0)['cost_per_mention_usd'] is None
    zero = LedgerTotals()
    zero.add(ledger('0', attempts=1, priced=1))
    assert zero.result(1)['cost_per_mention_usd'] == Decimal(0)


@pytest.mark.parametrize('bad', [ledger(), ledger(attempts=1, unknown=1),
                                  ledger(attempts=1, unpriced=1), ledger(attempts=1, unknown=1, started=1)])
def test_ledger_unknown_cost_does_not_become_zero(bad):
    total = LedgerTotals()
    total.add(ledger('1.25', attempts=1, priced=1))
    total.add(bad)
    result = total.result(2)
    assert result['known_cost_usd'] == Decimal('1.25')
    assert result['cost_usd'] is None and result['cost_per_mention_usd'] is None
    assert result['status'] == 'partial'


@pytest.mark.parametrize('kwargs', [{'connection_id': ''}, {'group': 3}, {'category': ' '}, {'model_key': False}])
def test_sample_filter_validation(kwargs):
    with pytest.raises(ValidationError):
        SampleFilter(**kwargs)


def test_priced_but_partially_missing_ledger_is_not_a_complete_cost():
    report = draft()
    total = LedgerTotals()
    total.add(ledger('0.12', attempts=1, priced=1, model_successes=1), report['aggregates'])
    result = total.result(4)
    assert result['missing_success_records'] == 3
    assert result['known_cost_usd'] == Decimal('0.12') and result['cost_usd'] is None


def test_timeline_rollup_skips_only_unused_details():
    saved = draft(rows=[row(0, 'a', 'Brand Rival', urls=['https://external.example.com'])])
    full, point = Rollup(), Rollup()
    full.add(saved['snapshot'], saved['aggregates'])
    point.add(saved['snapshot'], saved['aggregates'], details=False)
    assert point.metrics() == full.metrics()
    for key in ('models', 'competitors'):
        assert point.breakdowns(False, details=False)[key] == full.breakdowns(False)[key]
    assert not point.prompts and not point.groups and not point.search


def test_multiple_models_and_groups_are_intersected_before_aggregation():
    snap = snapshot()
    snap['connections'].append({**snap['connections'][0], 'connection_id': 'c', 'model': 'c'})
    snap['project']['connection_ids'].append('c')
    snap['project']['queries'].append({'text': 'Third', 'group': 'other', 'category': 'commercial'})
    rows = [row(i, c['connection_id'], 'Brand' if i == 0 else 'Other')
            for i in range(3) for c in snap['connections']]
    sample = SampleFilter(model_keys=tuple(connection_key(c) for c in snap['connections'][:2]),
                          groups=('sales', 'Без группы'))
    filtered, aggregates, selected = filtered_report(draft(snap=snap, rows=rows), sample, rows, [])
    assert [q['text'] for q in filtered['project']['queries']] == ['First', 'Second']
    assert filtered['project']['connection_ids'] == ['a', 'b']
    assert len(selected) == 4
    assert aggregates['planned'] == 4
    rollup = Rollup()
    rollup.add(filtered, aggregates)
    assert rollup.metrics()['brand_mentions'] == 2
    assert rollup.metrics()['visibility'] == .5


def test_exact_mention_paragraph_totals_do_not_approximate_buckets():
    from app.domain.analytics import mention_paragraph_totals

    rows = [row(0, 'a', 'Brand'), row(1, 'a', 'Other\n\nAlias'),
            row(0, 'b', 'One\n\nTwo\n\nThree\n\nFour\n\nhttps://brand.example.com'),
            row(1, 'b', 'Other'), row(1, 'b', 'Brand', status='error')]
    assert mention_paragraph_totals(snapshot(), rows) == (8, 3)
    assert mention_paragraph_totals(snapshot(), []) == (0, 0)
