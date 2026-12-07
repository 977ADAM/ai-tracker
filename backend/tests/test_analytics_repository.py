"""ANL-002: query contracts and integration tests against migrated PostgreSQL."""

from datetime import UTC, date, datetime

import pytest

from app.core import database
from app.core.errors import RunNotFound, ValidationError
from app.db.project_storage import cursor_encode, encode
from tests.legacy.analytics_repository import (
    AnalyticsFilter,
    AnalyticsRepository,
    _page_query,
)
from tests.legacy.measurement_repository import (
    SUMMARY_METRIC_VERSION,
    MeasurementRepository,
)

DAY = date(2026, 11, 30)
FILTER = AnalyticsFilter(DAY, DAY)
ALL = AnalyticsFilter(DAY, DAY, complete_only=False)


@pytest.mark.parametrize('start,end', [(DAY, date(2026, 11, 29)), (DAY, date.max),
                                        (datetime(2026, 11, 30, tzinfo=UTC), DAY),
                                        (datetime(2026, 11, 30, tzinfo=UTC).replace(tzinfo=None), DAY),
                                        ('2026-11-30', DAY)])
def test_unit_invalid_dates(start, end):
    with pytest.raises(ValidationError):
        AnalyticsFilter(start, end)


@pytest.mark.parametrize('limit', [0, 101, True, 1.5])
def test_unit_invalid_limit(limit):
    with pytest.raises(ValidationError):
        _page_query('p', FILTER, None, limit)


def test_unit_query_uses_bound_values_and_half_open_range():
    key = "x' OR 1=1 --"
    filters = AnalyticsFilter(DAY, DAY, key)
    sql, params = _page_query('p', filters, None, 10)
    assert key not in sql
    assert params == (SUMMARY_METRIC_VERSION, 'p', '2026-11-30', '2026-12-01', key, 11)
    assert sql.count('?') == len(params)
    assert 'm.created_at>=?' in sql and 'm.created_at<?' in sql
    assert '(m.created_at,m.id)<(?,?)' not in sql


def test_unit_cursor_scope_and_order():
    cursor = cursor_encode([*FILTER.scope('p'), '2026-11-30T00:00:00+00:00', 'm'])
    sql, params = _page_query('p', FILTER, cursor, 2)
    assert '(m.created_at,m.id)<(?,?)' in sql
    assert params[-3:] == ('2026-11-30T00:00:00+00:00', 'm', 3)
    for project, filters, invalid in [('other', FILTER, cursor), ('p', ALL, cursor),
                                      ('p', FILTER, 'broken'), ('p', FILTER, cursor_encode([]))]:
        with pytest.raises(ValidationError):
            _page_query(project, filters, invalid, 2)


def snapshot():
    return {
        'project': {'name': 'Old project', 'brand': 'Brand', 'site_url': 'https://brand.example.com',
                    'brand_aliases': [], 'competitors': [], 'connection_ids': ['a', 'b'],
                    'queries': [{'text': 'First', 'group': 'sales', 'category': 'commercial'},
                                {'text': 'Second', 'group': 'research', 'category': 'informational'}],
                    'yandex_enabled': True},
        'connections': [{'connection_id': id, 'name': id, 'kind': 'openai',
                         'endpoint': 'https://api.example.com', 'model': id,
                         'answer_mode': 'text', 'thinking_disabled': False} for id in ('a', 'b')],
        'classifier': {'endpoint': 'https://api.example.com', 'model': 'classify', 'prompt_version': 'v1'},
        'yandex': {'region': 213, 'mode': 'default'}, 'metric_version': 'test',
    }


def seed(db, id, *, project='p', series='s', status='completed',
         created='2026-11-30T12:00:00+00:00', error=False, search_error=False):
    db.execute('INSERT INTO project_measurements VALUES(?,?,?,?,?,?,?,?)',
               (id, project, encode(snapshot()), series,
                encode({'model_calls': 4, 'sentiment_calls': 4, 'search_calls': 2}),
                status, created, None if status in ('queued', 'running') else created))
    for index in range(2):
        for connection in ('a', 'b'):
            evidence = {'text': 'Brand is recommended', 'answer_mode': 'text',
                        'search_status': 'not_requested', 'search_results': [], 'citations': [],
                        'model': connection, 'search_calls': None}
            failed = error and index == 0 and connection == 'a'
            db.execute('''INSERT INTO project_model_rows
                (measurement_id,query_index,connection_id,status,evidence_json,brand_mentioned,sentiment_status)
                VALUES(?,?,?,?,?,?,?)''',
                (id, index, connection, 'error' if failed else 'success',
                 None if failed else encode(evidence), 0 if failed else 1, 'unknown'))
        db.execute('''INSERT INTO project_search_rows(measurement_id,query_index,status,documents_json)
            VALUES(?,?,?,?)''', (id, index, 'error' if search_error and index == 0 else 'success', '[]'))


@pytest.fixture(name="history")
def history(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        for id in ('p', 'other', 'empty'):
            db.execute('INSERT INTO projects(id,created_at,updated_at) VALUES(?,?,?)', (id, '2026-01-01', '2026-01-01'))
        seed(db, 'a', created='2026-11-30T00:00:00+00:00')
        seed(db, 'b')
        seed(db, 'c')  # exact timestamp tie: id breaks it
        seed(db, 'stale', series='new', created='2026-11-30T23:59:59.999999+00:00')
        seed(db, 'incomplete', error=True)
        seed(db, 'search-error', search_error=True)
        seed(db, 'failed', status='failed')
        seed(db, 'cancelled', status='cancelled')
        seed(db, 'active', status='running')
        seed(db, 'before', created='2026-11-29T23:59:59+00:00')
        seed(db, 'after', created='2026-12-01T00:00:00+00:00')
        seed(db, 'foreign', project='other')
        # Use the actual report writer for valid persisted aggregates.
        repo = MeasurementRepository(legacy_database_dsn)
        for id in ('b', 'incomplete'):
            repo._store_summary(db, db.execute('SELECT * FROM project_measurements WHERE id=?', (id,)).fetchone())
        db.execute('''INSERT INTO measurement_summaries(measurement_id,metric_version,aggregates)
                      VALUES(?,?,CAST(? AS jsonb))''', ('stale', 'obsolete', '{}'))
        db.commit()
    return AnalyticsRepository(legacy_database_dsn)


def ids(page):
    return [item['report']['id'] for item in page['items']]


def test_complete_period_pagination_cache_and_compatibility(history, legacy_database_dsn):
    first = history.read_page('p', FILTER, limit=2)
    assert ids(first) == ['stale', 'c'] and first['cursor']
    second = history.read_page('p', FILTER, first['cursor'], limit=2)
    assert ids(second) == ['b', 'a'] and second['cursor'] is None
    assert not first['items'][0]['summary_cached'] and second['items'][0]['summary_cached']
    legacy = MeasurementRepository(legacy_database_dsn)
    for item in first['items'] + second['items']:
        draft = item['report']
        assert draft['aggregates'] == legacy.get(draft['id'])['aggregates']
        assert not draft['incomplete']
    # Read-only fallback: stale and missing caches were not mutated.
    with database.connect(legacy_database_dsn) as db:
        stored = {r['measurement_id']: r['metric_version'] for r in db.execute('SELECT * FROM measurement_summaries')}
    assert stored == {'b': SUMMARY_METRIC_VERSION, 'incomplete': SUMMARY_METRIC_VERSION, 'stale': 'obsolete'}


def test_series_terminal_status_and_empty_project(history):
    assert ids(history.read_page('p', AnalyticsFilter(DAY, DAY, 'new'))) == ['stale']
    assert set(ids(history.read_page('p', ALL))) == {'a', 'b', 'c', 'stale', 'incomplete', 'search-error', 'failed', 'cancelled'}
    assert {r['series_key'] for r in history.list_series('p')} == {'s', 'new'}
    assert history.list_series('empty') == []
    assert history.read_page('empty', FILTER) == {'items': [], 'cursor': None}
    with pytest.raises(RunNotFound):
        history.read_page('absent', FILTER)


def test_combined_snapshot_filters_and_isolation(history):
    result = history.read_evidence('p', ['b', 'incomplete'], connection_id='a', group='sales', category='commercial')
    assert [r['query'] for r in result['models']['b']] == ['First']
    assert result['models']['incomplete'][0]['status'] == 'error'
    assert all(len(rows) == 1 for rows in result['searches'].values())
    assert history.read_evidence('p', ['b'], group='missing')['models'] == {'b': []}
    assert len(history.read_evidence('p', ['b', 'b'])['models']['b']) == 4
    for id in ('foreign', 'active', 'unknown'):
        with pytest.raises(RunNotFound):
            history.read_evidence('p', ['b', id])
    assert history.read_evidence('p', []) == {'models': {}, 'searches': {}}


def test_page_plan_on_real_postgres(history, legacy_database_dsn):
    sql, params = _page_query('p', FILTER, None, 20)
    with database.connect(legacy_database_dsn) as db:
        db.execute('SET TRANSACTION READ ONLY')
        plan = db.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + sql, params).fetchone()[0][0]
    assert plan['Plan']['Actual Rows'] == 4


def test_unit_batched_cache_fallback_read_only(monkeypatch):
    from contextlib import contextmanager

    from app.domain.measurement_report import build_measurement_report

    snap = snapshot()
    aggregate = build_measurement_report(snap, [], [])
    base = {'project_id': 'p', 'comparison_key': 's', 'snapshot_json': encode(snap),
            'estimate_json': '{}', 'status': 'completed', 'created_at': '2026-11-30T12:00:00+00:00',
            'finished_at': '2026-11-30T12:00:01+00:00'}
    rows = [base | {'id': 'cached', 'cached_aggregates': aggregate},
            base | {'id': 'missing', 'cached_aggregates': None}]
    calls = []

    class Result(list):
        def fetchone(self):
            return self[0] if self else None

        def fetchall(self):
            return self

    class DB:
        def execute(self, sql, params=()):
            calls.append((sql, params))
            if sql.startswith('SELECT 1 FROM projects'):
                return Result([{'exists': 1}])
            if 's.aggregates AS cached_aggregates' in sql:
                return Result(rows)
            if 'SELECT r.* FROM project_' in sql:
                return Result()
            assert sql.startswith('SET TRANSACTION')
            return Result()

    @contextmanager
    def connection(write=False):
        assert not write
        yield DB()

    repo = AnalyticsRepository('unused')
    monkeypatch.setattr(repo, 'connection', connection)
    page = repo.read_page('p', ALL)
    assert ids(page) == ['cached', 'missing']
    assert [r['summary_cached'] for r in page['items']] == [True, False]
    assert page['items'][0]['report']['aggregates'] == page['items'][1]['report']['aggregates']
    assert page['items'][1]['report']['incomplete']
    assert len(calls) == 5
    assert calls[0][0] == 'SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'
    assert all(params == ('p', ['missing']) for _, params in calls[-2:])


def test_unit_evidence_query_combines_filters_without_interpolating():
    calls = []

    class DB:
        def execute(self, sql, params):
            calls.append((sql, params))
            return []

    group = "sales' OR 1=1 --"
    AnalyticsRepository._raw_rows(DB(), 'p', ['m'], 'a', group, 'commercial')
    assert len(calls) == 2
    for sql, params in calls:
        assert group not in sql
        assert sql.count('?') == len(params)
        assert 'm.project_id=?' in sql and 'm.id=ANY(?)' in sql
        assert params[:4] == ('p', ['m'], group, 'commercial')
    assert calls[0][1][-1] == 'a' and 'r.connection_id=?' in calls[0][0]
    assert 'r.connection_id=?' not in calls[1][0]


def test_unit_source_read_skips_yandex_query():
    calls = []

    class DB:
        def execute(self, sql, params):
            calls.append((sql, params))
            return []

    AnalyticsRepository._raw_rows(DB(), 'p', ['m'], include_searches=False)
    assert len(calls) == 1 and 'project_model_rows' in calls[0][0]


def test_snapshot_is_stable_across_committed_changes(history, legacy_database_dsn):
    with history.snapshot('p') as reader:
        before = reader.list_series('p')
        page = reader.read_page('p', FILTER, limit=1)
        costs = reader.read_costs('p', ['b'])
        with database.connect(legacy_database_dsn) as writer:
            seed(writer, 'new-after-snapshot', created='2026-11-30T23:59:59.999999+00:00')
            writer.execute('DELETE FROM project_model_rows WHERE measurement_id=?', ('b',))
            writer.execute("""INSERT INTO api_usage(id,project_id,measurement_id,query_index,connection_id,
                operation,provider,model) VALUES('new-ledger','p','b',0,'a','model','openai','a')""")
            writer.commit()
        assert reader.list_series('p') == before
        assert reader.read_page('p', FILTER, limit=1) == page
        assert len(reader.read_evidence('p', ['b'])['models']['b']) == 4
        assert reader.read_costs('p', ['b']) == costs
        with pytest.raises(RunNotFound):
            reader.list_series('other')
    assert history.list_series('p') != before
    assert history.read_evidence('p', ['b'])['models']['b'] == []
    assert history.read_costs('p', ['b'])['b']['attempts'] == costs['b']['attempts'] + 1
