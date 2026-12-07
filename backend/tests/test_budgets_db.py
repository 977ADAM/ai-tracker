"""Real PostgreSQL admission and accounting checks; no external API calls."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.core import database
from app.core.errors import BudgetExceeded
from app.db.api_usage import ApiUsageRepository
from app.db.budgets import BudgetRepository
from app.db.projects import ProjectRepository
from app.domain.api_usage import UsageStats
from app.domain.budget import month_bounds
from app.domain.projects import normalize_project
from tests.legacy.budget_repository import BudgetRepository as LegacyBudgetRepository
from tests.legacy.measurement_repository import MeasurementRepository
from tests.legacy.usage_repository import ApiUsageRepository as LegacyUsageRepository
from tests.test_pricing import BASE as TARIFF
from tests.test_projects_measurements import project, snapshot
from tests.test_scheduler_db import decide, setup, state


def add_project(dsn):
    return ProjectRepository(dsn).create(normalize_project(project()))


def _legacy_tariff(dsn):
    from app.db.pricing import PricingRepository

    values = {k: Decimal(v) if v is not None else None for k, v in TARIFF.items()
              if k in ('input_per_million','output_per_million','cached_per_million',
                       'creation_per_million','search_per_thousand')}
    for field in ('cached_per_million', 'creation_per_million', 'search_per_thousand'):
        values.setdefault(field, None)
    PricingRepository(dsn).save(TARIFF['provider'], TARIFF['model'], 0, values)


def test_budget_api_and_revisions(client, database_dsn):
    p = add_project(database_dsn)
    url = f'/api/v1/projects/{p["id"]}/budget'
    initial = client.get(url).json()
    assert initial['revision'] == 0 and initial['status'] == 'disabled'
    body = {'expected_revision': 0, 'monthly_limit_usd': '100', 'measurement_reserve_usd': '20'}
    response = client.put(url, json=body)
    assert response.status_code == 200, response.text
    assert response.json()['revision'] == 1 and response.json()['status'] == 'available'
    assert client.put(url, json=body).status_code == 409
    assert client.put(url, json=body | {'expected_revision': 1}).json()['revision'] == 1
    assert client.put(url, json=body | {'expected_revision': 1, 'monthly_limit_usd': None, 'measurement_reserve_usd': None}).json()['status'] == 'disabled'
    assert client.get('/api/v1/projects/no-such-project/budget').status_code == 404


def test_manual_budget_and_unknown_cost(legacy_database_dsn):
    p = add_project(legacy_database_dsn)
    id = p['id']
    budgets = LegacyBudgetRepository(legacy_database_dsn)
    measurements = MeasurementRepository(legacy_database_dsn)
    ledger = LegacyUsageRepository(legacy_database_dsn)
    _legacy_tariff(legacy_database_dsn)
    budgets.save(id, 0, Decimal(10), Decimal(9))
    ledger.begin('g', 'generation', TARIFF['provider'], TARIFF['model'], id, None, None, None)
    with pytest.raises(BudgetExceeded, match='неизвестной'):
        measurements.create(id, snapshot(), {}, 'queued')
    ledger.finish('g', 'generation', 'success', 1, UsageStats(1000000, 0, 1000000))
    assert budgets.get(id)['spent_usd'] == Decimal('1.5')
    with pytest.raises(BudgetExceeded, match='недостаточно'):
        measurements.create(id, snapshot(), {}, 'queued')
    assert not measurements.recovery_ids()
    budgets.save(id, 1, Decimal(10), Decimal('8.5'))
    job = measurements.create(id, snapshot(), {}, 'queued')
    assert measurements.progress(job)['status'] == 'queued'


def test_month_boundary_and_project_isolation(client, database_dsn):
    first, second = add_project(database_dsn), add_project(database_dsn)
    budgets = BudgetRepository(database_dsn)
    ledger = ApiUsageRepository(database_dsn)
    budgets.save(first['id'], 0, Decimal(10), Decimal(1))
    budgets.save(second['id'], 0, Decimal(10), Decimal(1))
    start, _ = month_bounds(datetime.now(UTC))
    ledger.begin('old', 'generation', 'example.com', 'm', first['id'], None, None, None)
    ledger.begin('new', 'generation', 'example.com', 'm', second['id'], None, None, None)
    with database.connect(database_dsn) as db:
        db.execute("UPDATE api_usage SET started_at=? WHERE id='old'", (start - timedelta(microseconds=1),))
        db.commit()
    assert budgets.get(first['id'])['status'] == 'available'
    assert budgets.get(second['id'])['status'] == 'unknown'


def test_scheduler_skips_budget_and_advances(legacy_database_dsn):
    from tests.test_schedule_schema import NOW

    p, repo = setup(legacy_database_dsn)
    LegacyBudgetRepository(legacy_database_dsn).save(p['id'], 0, Decimal(10), Decimal(1))
    LegacyUsageRepository(legacy_database_dsn).begin('unknown', 'generation', 'example.com', 'm', p['id'], None, None, None)
    with database.connect(legacy_database_dsn) as db:
        db.execute("UPDATE api_usage SET started_at=? WHERE id='unknown'", (NOW,))
        db.commit()
    row = repo.due(NOW)[0]
    assert decide(repo, row, p) == 'skipped_budget'
    assert decide(repo, row, p) is None
    logs, jobs, schedule = state(legacy_database_dsn)
    assert len(logs) == 1 and not jobs
    assert logs[0]['outcome'] == 'skipped_budget' and logs[0]['measurement_id'] is None
    assert schedule['next_run_at'] == NOW + timedelta(days=1)


def test_concurrent_manual_and_scheduled_admission(legacy_database_dsn):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.core.errors import RunConflict
    from tests.test_schedule_schema import NOW

    p, repo = setup(legacy_database_dsn)
    LegacyBudgetRepository(legacy_database_dsn).save(p['id'], 0, Decimal(10), Decimal(10))
    row = repo.due(NOW)[0]
    barrier = Barrier(2)

    def manual():
        barrier.wait(timeout=5)
        try:
            MeasurementRepository(legacy_database_dsn).create(p['id'], snapshot(), {}, 'queued')
            return 'manual'
        except RunConflict:
            return 'conflict'

    def scheduled():
        barrier.wait(timeout=5)
        return decide(repo, row, p)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(manual), pool.submit(scheduled)
        assert (a.result(timeout=10), b.result(timeout=10)) in (('manual', 'skipped_active'), ('conflict', 'enqueued'))
    logs, jobs, _ = state(legacy_database_dsn)
    assert len(logs) == len(jobs) == 1


def test_historical_reference_does_not_replace_reserve(legacy_database_dsn):
    p = add_project(legacy_database_dsn)
    id = p['id']
    budgets = LegacyBudgetRepository(legacy_database_dsn)
    ledger = LegacyUsageRepository(legacy_database_dsn)
    measurements = MeasurementRepository(legacy_database_dsn)
    _legacy_tariff(legacy_database_dsn)
    job = measurements.create(id, snapshot(), {})
    ledger.begin('answer', 'model', TARIFF['provider'], TARIFF['model'], id, job, 0, 'm1')
    ledger.finish('answer', 'model', 'success', 1, UsageStats(1000000, 0, 1000000))
    measurements.finish(job, 'completed')
    result = budgets.save(id, 0, Decimal(10), Decimal(5))
    assert result['last_measurement_cost_usd'] == Decimal('1.5')
    assert result['measurement_reserve_usd'] == Decimal(5)
    ledger.begin('unknown', 'sentiment', TARIFF['provider'], TARIFF['model'], id, job, 0, 'm1')
    assert budgets.get(id)['last_measurement_cost_usd'] is None


def test_database_budget_constraints(database_dsn):
    p = add_project(database_dsn)
    for limit, reserve in ((None, 1), (10, None), (0, 1), (1, 2), (1, 0)):
        with database.connect(database_dsn) as db, pytest.raises(database.IntegrityError):
            db.execute('INSERT INTO project_budgets(project_id, monthly_limit_usd, measurement_reserve_usd) VALUES(?,?,?)', (p['id'], limit, reserve))


def test_manual_admission_rechecks_ledger_after_project_lock(legacy_database_dsn):
    from concurrent.futures import ThreadPoolExecutor

    from tests.test_measurement_concurrency import waits_for_lock

    p = add_project(legacy_database_dsn)
    id = p['id']
    LegacyBudgetRepository(legacy_database_dsn).save(id, 0, Decimal(10), Decimal(1))
    runs = MeasurementRepository(legacy_database_dsn)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with database.connect(legacy_database_dsn) as db:
            db.execute('SELECT id FROM projects WHERE id=? FOR UPDATE', (id,))
            future = pool.submit(runs.create, id, snapshot(), {}, 'queued')
            try:
                assert waits_for_lock(db, future)
                db.execute("INSERT INTO api_usage(id, operation, provider, project_id) VALUES('pending', 'generation', 'example.com', ?)", (id,))
            finally:
                db.commit()
        with pytest.raises(BudgetExceeded):
            future.result(timeout=5)
    assert not runs.recovery_ids()


def test_budget_migration_preserves_history_and_guards_downgrade():
    from tests.conftest import BASE_DSN
    from tests.foundation_benchmark import (
        migrate,
        seed,
        source_fingerprints,
        temporary_schema,
    )
    from tests.test_migration_legacy_drop import run_alembic

    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, 'upgrade', '0007_model_pricing')
        seed(dsn, projects=1, measurements=1, prompts=1, models=1)
        before = source_fingerprints(dsn)
        migrate(dsn, 'upgrade', '0008_project_budgets')
        assert source_fingerprints(dsn) == before
        with database.connect(dsn) as db:
            assert db.execute('SELECT count(*) FROM project_budgets').fetchone()[0] == 0
        with database.connect(dsn) as db:
            db.execute("INSERT INTO project_budgets(project_id,monthly_limit_usd,measurement_reserve_usd) VALUES ('p1',10,1)")
            db.commit()
        result = run_alembic(dsn, 'downgrade', '0007_model_pricing')
        assert result.returncode != 0 and 'Export and explicitly clear budget settings' in result.stderr + result.stdout
        with database.connect(dsn) as db:
            db.execute('DELETE FROM project_budgets')
            db.commit()
        migrate(dsn, 'downgrade', '0007_model_pricing')
        assert source_fingerprints(dsn) == before
