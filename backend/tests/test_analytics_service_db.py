"""ANL-003 integration contracts on the migrated PostgreSQL test schema."""

from datetime import date
from decimal import Decimal

import pytest

from app.core import database
from app.core.errors import RunNotFound
from app.domain.analytics import SampleFilter
from tests.legacy.analytics import AnalyticsService
from tests.legacy.analytics_repository import AnalyticsFilter
from tests.test_analytics_repository import (
    history as history_fixture,  # noqa: F401 (named fixture)
)

DAY = date(2026, 11, 30)


def test_costs_are_project_scoped_and_not_limited_by_attempt_date(history, legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        db.execute("""INSERT INTO model_pricing(id,provider,model,revision,input_per_million,output_per_million)
                    VALUES('tariff','openai','a',1,1,1)""")
        # Attempt time differs from measurement creation date.
        db.execute("""INSERT INTO api_usage(id,project_id,measurement_id,query_index,connection_id,
                    operation,provider,model,started_at,finished_at,duration_ms,outcome,pricing_id,cost_status,cost_usd)
                    VALUES('priced','p','b',0,'a','model','openai','a','2026-12-01T00:00:00Z',
                    '2026-12-01T00:00:01Z',1000,'success','tariff','calculated',0.012345678901)""")
        db.execute("""INSERT INTO api_usage(id,project_id,measurement_id,query_index,connection_id,
                    operation,provider,model) VALUES('unknown','p','b',1,'a','model','openai','a')""")
        # Ledger retains identifiers independently of measurement FK; ensure
        # incorrectly linked foreign-project data cannot pollute the report.
        db.execute("""INSERT INTO api_usage(id,project_id,measurement_id,query_index,connection_id,
                    operation,provider,model) VALUES('foreign-ledger','other','b',0,'a','model','openai','a')""")
        db.commit()
    totals = history.read_costs('p', ['b', 'c', 'b'])
    assert totals['b']['known_cost_usd'] == Decimal('0.012345678901')
    assert totals['b']['attempts'] == 2 and totals['b']['priced_attempts'] == 1
    assert totals['b']['unpriced_attempts'] == 1 and totals['b']['started_attempts'] == 1
    assert totals['c']['attempts'] == 0 and totals['c']['known_cost_usd'] is None
    assert history.read_costs('p', []) == {}
    for id in ('foreign', 'active', 'unknown-id'):
        with pytest.raises(RunNotFound):
            history.read_costs('p', ['b', id])
    report = AnalyticsService(history).report('p', AnalyticsFilter(DAY, DAY, 's'))
    assert report['metrics']['visibility'] == 1
    assert report['cost']['known_cost_usd'] == Decimal('0.012345678901')
    assert report['cost']['cost_usd'] is None and report['cost']['missing_measurements'] == 2


def test_service_cached_and_filtered_analytics_against_saved_history(history):
    service = AnalyticsService(history)
    report = service.report('p', AnalyticsFilter(DAY, DAY, 's'))
    assert report['measurements'] == {'total': 7, 'included': 3, 'excluded': 4,
                                      'excluded_incomplete': 4, 'excluded_sample': 0}
    assert report['metrics']['planned_answers'] == 12
    assert report['metrics']['brand_mentions'] == 12
    assert [p['measurement_id'] for p in report['timeline']] == ['a', 'b', 'c']
    filtered = service.report('p', AnalyticsFilter(DAY, DAY, 's'),
                              sample=SampleFilter(connection_id='a', group='sales', category='commercial'),
                              include_sources=True)
    assert filtered['metrics']['planned_answers'] == 3
    assert filtered['metrics']['brand_mentions'] == 3
    assert filtered['sources'] == [] and filtered['cost'] is None
    assert len(filtered['models']) == 1 and len(filtered['prompts']) == 1
