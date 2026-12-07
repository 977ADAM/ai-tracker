"""Service contracts against an in-memory repository, not a live database."""

from copy import deepcopy
from datetime import date
from decimal import Decimal

import pytest

from app.core.errors import ValidationError
from tests.legacy.analytics_repository import AnalyticsFilter
from app.domain.analytics import SampleFilter, connection_key
from tests.legacy.analytics import AnalyticsService
from tests.test_analytics_domain import draft, ledger, row, snapshot

DAY = date(2026, 11, 30)
PERIOD = AnalyticsFilter(date(2026, 11, 1), DAY)


class FakeRepository:
    def __init__(self, items, *, evidence=None, costs=None):
        self.items = items
        self.evidence = evidence or {}
        self.costs = costs or {}
        self.calls = []

    def list_series(self, project_id):
        assert project_id == 'p'
        result = []
        for key in dict.fromkeys(k for k, _ in self.items):
            reports = [r for k, r in self.items if k == key]
            completed = [r for r in reports if r['status'] == 'completed']
            result.append({'series_key': key, 'completed_count': len(completed),
                           'measurement_count': len(reports),
                           'first_created_at': min(r['created_at'] for r in reports),
                           'last_completed_at': max((r['created_at'] for r in completed), default=None),
                           'last_created_at': max(r['created_at'] for r in reports)})
        return sorted(result, key=lambda s: (s['last_completed_at'] or '', s['last_created_at']), reverse=True)

    def read_page(self, project_id, filters, cursor):
        assert project_id == 'p' and not filters.complete_only
        self.calls.append(('page', filters.series_key, cursor))
        items = [{'series_key': key, 'report': report, 'summary_cached': True}
                 for key, report in sorted(self.items, key=lambda x: (x[1]['created_at'], x[1]['id']), reverse=True)
                 if key == filters.series_key and filters.start_date.isoformat() <= report['created_at'][:10] <= filters.end_date.isoformat()]
        # Small pages exercise pagination and ordering in all tests.
        start = int(cursor or 0)
        return {'items': items[start:start + 2], 'cursor': str(start + 2) if start + 2 < len(items) else None}

    def read_evidence(self, project_id, ids, **kwargs):
        assert project_id == 'p'
        self.calls.append(('evidence', list(ids), kwargs))
        return {'models': {id: self.evidence.get(id, ([], []))[0] for id in ids},
                'searches': {id: self.evidence.get(id, ([], []))[1] for id in ids}}

    def read_costs(self, project_id, ids):
        assert project_id == 'p'
        self.calls.append(('costs', list(ids)))
        return {id: self.costs.get(id, ledger()) for id in ids}


def test_selects_latest_completed_series_and_excludes_incomplete_with_counts():
    good = draft('good', day=29)
    old = draft('old', day=25)
    partial = draft('partial', rows=[row(0, 'a', 'Brand')], day=30)
    failed = draft('failed', status='failed', day=30)
    repo = FakeRepository([('old', old), ('s', good), ('s', partial), ('s', failed),
                           ('terminal-only', draft('terminal', status='cancelled', day=30))])
    report = AnalyticsService(repo).report('p', PERIOD)
    assert report['series_key'] == 's'
    assert report['measurements'] == {'total': 3, 'included': 1, 'excluded': 2,
                                      'excluded_incomplete': 2, 'excluded_sample': 0}
    assert report['metrics']['visibility'] == 1
    assert [p['measurement_id'] for p in report['timeline']] == ['good']
    assert len([x for x in repo.calls if x[0] == 'page']) == 2
    assert not any(x[0] == 'evidence' for x in repo.calls)
    assert 'incomplete_measurements_excluded' in report['warnings']


def test_explicit_series_never_mixes_and_empty_period_does_not_switch_series():
    repo = FakeRepository([('old', draft('old', day=10)), ('new', draft('new', day=30))])
    service = AnalyticsService(repo)
    report = service.report('p', AnalyticsFilter(date(2026, 11, 1), DAY, 'old'))
    assert report['series_key'] == 'old' and [p['measurement_id'] for p in report['timeline']] == ['old']
    report = service.report('p', AnalyticsFilter(date(2026, 11, 1), date(2026, 11, 20)))
    assert report['series_key'] == 'new' and report['metrics']['visibility'] is None
    assert 'no_measurements' in report['warnings']
    with pytest.raises(ValidationError):
        service.report('p', AnalyticsFilter(DAY, DAY, 'missing'))


def test_empty_and_terminal_only_series():
    report = AnalyticsService(FakeRepository([])).report('p', PERIOD)
    assert report['series_key'] is None and report['cost']['status'] == 'unavailable'
    repo = FakeRepository([('failed', draft('failed', status='failed', rows=[]))])
    service = AnalyticsService(repo)
    assert service.report('p', PERIOD)['series_key'] is None
    report = service.report('p', AnalyticsFilter(DAY, DAY, complete_only=False))
    assert report['series_key'] == 'failed' and report['metrics']['coverage'] == 0
    assert report['metrics']['visibility'] is None


def test_timeline_order_deltas_and_incomplete_guard():
    complete1 = draft('a', day=28, rows=[row(i, c, 'Brand' if i == 0 else 'Other', sentiment='positive')
                                          for i in range(2) for c in ('a', 'b')])
    complete2 = draft('b', day=29, rows=[row(i, c, 'Brand', sentiment='negative') for i in range(2) for c in ('a', 'b')])
    incomplete = draft('c', day=30, rows=[row(0, 'a', 'Brand')])
    report = AnalyticsService(FakeRepository([('s', complete2), ('s', incomplete), ('s', complete1)])).report(
        'p', AnalyticsFilter(date(2026, 11, 1), DAY, complete_only=False))
    a, b, c = report['timeline']
    assert [p['measurement_id'] for p in (a, b, c)] == ['a', 'b', 'c']
    assert a['visibility_delta_pp'] is None and b['visibility_delta_pp'] == 50
    assert b['positive_sentiment_delta_pp'] == -100 and b['citation_delta_pp'] is None
    assert c['visibility_delta_pp'] is None and c['comparison_reason'] == 'incomplete_measurement'
    assert report['metrics']['visibility'] == .7778


def test_combined_filter_no_cost_attribution_and_exact_sources():
    snap = snapshot()
    urls = [f'https://site{i}.example.com' for i in range(25)]
    rows = [row(0, 'a', 'Brand', urls=urls), row(0, 'b', 'Rival'), row(1, 'a', 'Rival'), row(1, 'b', 'Other')]
    searches = [{'query_index': 0, 'status': 'success', 'documents': []}]
    repo = FakeRepository([('s', draft('a', snap, rows, searches))], evidence={'a': (rows, searches)})
    report = AnalyticsService(repo).report('p', PERIOD, sample=SampleFilter(connection_id='a', group='sales',
                                                 category='commercial'), include_sources=True)
    assert report['metrics']['planned_answers'] == 1 and report['metrics']['visibility'] == 1
    assert len(report['sources']) == 25 and len(report['prompts']) == 1
    assert report['cost'] is None and report['timeline'][0]['cost'] is None
    assert not any(c[0] == 'costs' for c in repo.calls)
    assert 'search_metrics_not_filtered_by_model' in report['warnings']
    assert ('evidence', ['a'], {'connection_id': 'a', 'group': 'sales', 'category': 'commercial'}) in repo.calls


def test_filtered_model_identity_and_missing_connection_exclusion():
    old = snapshot()
    renamed = deepcopy(old)
    renamed['connections'][0]['name'] = 'Renamed'
    replaced = deepcopy(old)
    replaced['connections'][0]['connection_id'] = 'replacement'
    rows = [row(i, 'a', 'Brand') for i in range(2)]
    repo = FakeRepository([('s', draft('a', old, day=28)), ('s', draft('b', renamed, day=29)),
                           ('s', draft('c', replaced))], evidence={'a': (rows, []), 'b': (rows, [])})
    service = AnalyticsService(repo)
    report = service.report('p', PERIOD, sample=SampleFilter(model_key=connection_key(old['connections'][0])))
    assert report['measurements']['excluded_sample'] == 1
    assert report['metrics']['planned_answers'] == 4
    assert report['timeline'][1]['visibility_delta_pp'] == 0
    assert report['models'][0]['name'] == 'Renamed'
    assert len(report['models']) == 1
    changed = deepcopy(old)
    changed['connections'][0]['model'], changed['connections'][1]['model'] = 'b', 'a'
    repo = FakeRepository([('s', draft('a', old, day=29)), ('s', draft('b', changed))],
                          evidence={'a': (rows, []), 'b': (rows, [])})
    with pytest.raises(ValidationError, match='несопоставимые'):
        AnalyticsService(repo).report('p', PERIOD, sample=SampleFilter(connection_id='a'))


def test_costs_only_for_selected_ids_and_no_historical_zero():
    repo = FakeRepository([('s', draft('a', day=29)), ('s', draft('b')), ('other', draft('outside'))],
                          costs={'a': ledger('0.12', attempts=4, priced=4, model_successes=4), 'b': ledger()})
    report = AnalyticsService(repo).report('p', AnalyticsFilter(date(2026, 11, 1), DAY, 's'))
    assert report['cost']['known_cost_usd'] == Decimal('0.12')
    assert report['cost']['cost_usd'] is None and report['cost']['missing_measurements'] == 1
    assert report['timeline'][0]['cost']['cost_per_mention_usd'] == Decimal('0.03')
    assert [c for c in repo.calls if c[0] == 'costs'] == [('costs', ['b', 'a'])]


def test_source_mode_only_reads_evidence_when_requested():
    rows = [row(0, 'a', 'Brand', urls=['https://external.example.com'])]
    report = draft('m', rows=rows)
    repo = FakeRepository([('s', report)], evidence={'m': (rows, [])})
    service = AnalyticsService(repo)
    filters = AnalyticsFilter(DAY, DAY, complete_only=False)
    cached = service.report('p', filters)
    assert cached['sources'] is None and not any(c[0] == 'evidence' for c in repo.calls)
    exact = service.report('p', filters, include_sources=True)
    assert exact['metrics'] == cached['metrics']
    assert exact['sources'] == [{'domain': 'external.example.com', 'answers': 1, 'citations': 1}]


def test_cost_query_uses_bound_project_and_ids_and_checks_all_requested_ids(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace

    from app.core.errors import RunNotFound
    from tests.legacy.analytics_repository import AnalyticsRepository

    calls = []
    repo = AnalyticsRepository('fake')
    monkeypatch.setattr(repo, '_begin_read', lambda db, project_id: calls.append(('begin', project_id)))

    class DB:
        def execute(self, sql, params):
            calls.append((sql, params))
            return SimpleNamespace(fetchall=lambda: [{'measurement_id': 'a', **ledger()}])

    @contextmanager
    def connection():
        yield DB()

    monkeypatch.setattr(repo, 'connection', connection)
    assert repo.read_costs('p', ['a', 'a']) == {'a': ledger()}
    sql, params = calls[-1]
    assert params == ('p', ['a']) and sql.count('?') == len(params)
    assert 'u.project_id=m.project_id' in sql and 'm.status IN' in sql
    assert 'u.started_at' not in sql  # no restriction to attempt date
    with pytest.raises(RunNotFound):
        repo.read_costs('p', ['a', 'foreign'])
    with pytest.raises(ValidationError):
        repo.read_costs('p', ['a'] * 101)


def test_dashboard_reuses_pages_and_unfiltered_options_with_exact_model_predicate():
    snap = snapshot()
    rows = [row(i, c, 'Brand') for i in range(2) for c in ('a', 'b')]
    saved = draft('m', snap, rows)
    repo = FakeRepository([('s', saved)], evidence={'m': (rows, [])})
    service = AnalyticsService(repo)
    sample = SampleFilter(model_key=connection_key(snap['connections'][0]), group='sales')
    result = service.dashboard('p', PERIOD, sample=sample)
    assert result['metrics']['planned_answers'] == 1
    assert len(result['models']) == len(result['prompts']) == 1
    assert len(result['option_models']) == len(result['option_prompts']) == 2
    assert result['option_error'] is None
    assert len([c for c in repo.calls if c[0] == 'page']) == 1
    assert len([c for c in repo.calls if c[0] == 'evidence']) == 1
    assert next(c[2]['connection_id'] for c in repo.calls if c[0] == 'evidence') == 'a'
    assert not any(c[0] == 'costs' for c in repo.calls)
    repo.calls.clear()
    all_rows = service.dashboard('p', PERIOD, sample=SampleFilter())
    assert all_rows['option_models'] == all_rows['models']
    assert all_rows['option_prompts'] == all_rows['prompts']
    assert len([c for c in repo.calls if c[0] == 'page']) == 1
    assert next(c[2]['include_searches'] for c in repo.calls if c[0] == 'evidence') is False


def test_dashboard_options_include_measurements_excluded_by_sample():
    repo = FakeRepository([('s', draft('m'))])
    result = AnalyticsService(repo).dashboard('p', PERIOD, sample=SampleFilter(group='missing'))
    assert result['measurements']['included'] == 0
    assert result['measurements']['excluded_sample'] == 1
    assert len(result['option_models']) == 2 and len(result['option_prompts']) == 2


def test_dashboard_exact_position_uses_filtered_evidence():
    snap = snapshot()
    rows = [row(0, 'a', 'Other\n\nBrand'), row(1, 'a', 'Brand'),
            row(0, 'b', 'Brand'), row(1, 'b', 'Other')]
    repo = FakeRepository([('s', draft('m', snap, rows))], evidence={'m': (rows, [])})
    result = AnalyticsService(repo).dashboard('p', PERIOD, sample=SampleFilter(connection_id='a', group='sales'))
    assert result['average_mention_paragraph'] == 2
    assert result['mention_paragraph_count'] == 1
    assert result['mention_paragraph_timeline'] == [2]
    assert result['sample_signature']
