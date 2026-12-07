"""Opt-in 300,000-answer workloads, no calls to external providers.

AI_TRACKER_ANALYTICS_LOAD=1 uv run pytest -s tests/test_analytics_load.py
The in-memory workload exercises service/aggregation; the PostgreSQL workload
also exercises migrations, real evidence queries, indexes, ledger and MVCC.
Timings are observations, not flaky machine-dependent pass/fail limits.
"""

import os
from datetime import date
from decimal import Decimal
from time import perf_counter

import pytest

from app.core import database
from app.db.project_storage import encode
from app.domain.analytics import SampleFilter
from tests.legacy.analytics import AnalyticsService
from tests.legacy.analytics_repository import (
    AnalyticsFilter,
    AnalyticsRepository,
    _page_query,
)
from tests.legacy.measurement_repository import SUMMARY_METRIC_VERSION
from tests.test_analytics_domain import draft, ledger, row, snapshot

pytestmark = pytest.mark.skipif(os.environ.get('AI_TRACKER_ANALYTICS_LOAD') != '1',
                                reason='Opt-in analytics load test')
RUNS = 300
PROMPTS = 500
ANSWERS = RUNS * PROMPTS * 2
DAY = date(2026, 11, 30)
PERIOD = AnalyticsFilter(DAY, DAY, 'load-series')


def workload():
    snap = snapshot()
    snap['project']['yandex_enabled'] = False
    snap['project']['queries'] = [
        {'text': f'Prompt {i}', 'group': f'Group {i % 10}', 'category': 'commercial'}
        for i in range(PROMPTS)
    ]
    rows = [row(i, c, 'Brand' if c == 'a' else 'Rival', urls=['https://external.example.com'])
            for i in range(PROMPTS) for c in ('a', 'b')]
    saved = draft('template', snap, rows)
    return snap, rows, saved


def check_report(report):
    assert report['measurements']['included'] == RUNS
    assert report['metrics']['successful_answers'] == ANSWERS == 300_000
    assert report['metrics']['planned_answers'] == ANSWERS
    assert report['metrics']['visibility'] == .5
    assert report['metrics']['citation']['denominator'] == ANSWERS
    assert report['sources'] == [{'domain': 'external.example.com', 'answers': ANSWERS, 'citations': ANSWERS}]
    assert len(report['timeline']) == RUNS
    assert len(report['option_prompts']) == PROMPTS
    assert len(report['groups']) == 10
    assert report['cost']['cost_usd'] == Decimal('0.300000000000')
    assert report['cost']['attempts'] == ANSWERS


def test_300k_service_load():
    _, rows, saved = workload()

    class PagedRepository:
        pages = 0
        evidence_rows = 0

        def list_series(self, project_id):
            return [{'series_key': 'load-series', 'completed_count': RUNS}]

        def read_page(self, project_id, filters, cursor):
            self.pages += 1
            end = int(cursor or RUNS)
            start = max(0, end - 20)
            return {'items': [{'series_key': 'load-series', 'summary_cached': True,
                               'report': {**saved, 'id': f'run-{i:04d}'}}
                              for i in range(end, start, -1)],
                    'cursor': str(start) if start else None}

        def read_evidence(self, project_id, ids, **kwargs):
            assert kwargs['include_searches'] is False
            self.evidence_rows += len(ids) * len(rows)
            return {'models': {id: rows for id in ids}, 'searches': {id: [] for id in ids}}

        def read_costs(self, project_id, ids):
            return {id: ledger('0.001', attempts=len(rows), priced=len(rows),
                               model_successes=len(rows)) for id in ids}

    repo = PagedRepository()
    started = perf_counter()
    result = AnalyticsService(repo).dashboard('p', PERIOD, sample=SampleFilter())
    check_report(result)
    assert repo.pages == 15 and repo.evidence_rows == ANSWERS
    print(f'300,000 answers, in-memory service: {perf_counter() - started:.2f}s')


def test_300k_postgresql_load(legacy_database_dsn):
    snap, rows, saved = workload()
    created = saved['created_at']
    with database.connect(legacy_database_dsn) as db:
        db.execute('INSERT INTO projects(id,created_at,updated_at) VALUES(?,?,?)', ('p', created, created))
        db.execute('''INSERT INTO project_measurements
            (id, project_id, snapshot_json, comparison_key, estimate_json, status, created_at, finished_at)
            SELECT 'load-' || lpad(i::text, 4, '0'), 'p', ?, 'load-series', ?, 'completed', ?, ?
            FROM generate_series(1, ?) AS i''',
                   (encode(snap), encode(saved['estimate']), created, created, RUNS))
        db.execute('''INSERT INTO project_model_rows
            (measurement_id,query_index,connection_id,status,evidence_json,brand_mentioned,sentiment_status)
            SELECT m.id, i, c.id, 'success', CASE WHEN c.id='a' THEN ? ELSE ? END,
                   CASE WHEN c.id='a' THEN 1 ELSE 0 END, 'unknown'
            FROM project_measurements m CROSS JOIN generate_series(0, ?) AS i
            CROSS JOIN (VALUES ('a'), ('b')) AS c(id) WHERE m.project_id='p' ''',
                   (encode(rows[0]['evidence']), encode(rows[1]['evidence']), PROMPTS - 1))
        db.execute('''INSERT INTO measurement_summaries(measurement_id,metric_version,aggregates)
            SELECT id, ?, CAST(? AS jsonb) FROM project_measurements WHERE project_id='p' ''',
                   (SUMMARY_METRIC_VERSION, encode(saved['aggregates'])))
        db.execute('''INSERT INTO model_pricing(id,provider,model,revision,input_per_million,output_per_million)
            VALUES('tariff-a','openai','a',1,1,1),('tariff-b','openai','b',1,1,1)''')
        db.execute('''INSERT INTO api_usage(id,project_id,measurement_id,query_index,connection_id,
            operation,provider,model,finished_at,duration_ms,outcome,pricing_id,cost_status,cost_usd)
            SELECT r.measurement_id || ':' || r.query_index || ':' || r.connection_id,
                   'p',r.measurement_id,r.query_index,r.connection_id,'model','openai',r.connection_id,
                   now(),1,'success','tariff-' || r.connection_id,'calculated',0.000001
            FROM project_model_rows r JOIN project_measurements m ON m.id=r.measurement_id
            WHERE m.project_id='p' ''')
        db.commit()
    repo = AnalyticsRepository(legacy_database_dsn)
    started = perf_counter()
    result = AnalyticsService(repo).dashboard('p', PERIOD, sample=SampleFilter())
    check_report(result)
    print(f'300,000 answers, PostgreSQL service: {perf_counter() - started:.2f}s')
    sql, params = _page_query('p', PERIOD, None, 100)
    with database.connect(legacy_database_dsn) as db:
        plan = db.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) ' + sql, params).fetchone()[0][0]
    assert plan['Plan']['Actual Rows'] == 101
    print('Page plan:', plan)
