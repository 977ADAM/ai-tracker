"""Real PostgreSQL: scheduled batches are admitted atomically and at most once."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from app.core import database
from app.core.errors import StorageError
from app.db.api_usage import ApiUsageRepository
from app.db.schedules import ScheduleRepository
from tests.test_prompt_batches import _prepare
from tests.test_schedule_schema import NOW, schedule


def setup(dsn):
    queue, revision, snapshot = _prepare(dsn)
    with database.connect(dsn) as db:
        schedule(db, enabled=1, next_run_at=NOW, timezone='UTC')
        db.commit()
    schedules = ScheduleRepository(dsn)
    candidate = schedules.due(NOW)[0]
    return queue, schedules, candidate, revision, snapshot


def decide(schedules, candidate, revision, snapshot, *, now=NOW, started=NOW):
    return schedules.decide_prompt(candidate, started, revision, (snapshot, {}), clock=lambda: now)


def test_prompt_schedule_race_and_history(database_dsn):
    queue, schedules, candidate, revision, snapshot = setup(database_dsn)
    barrier = Barrier(2)

    def run():
        barrier.wait(timeout=5)
        return decide(schedules, candidate, revision, snapshot)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(run), pool.submit(run)
        assert {a.result(timeout=10), b.result(timeout=10)} == {None, 'enqueued'}
    item, = schedules.runs('p')['items']
    assert item['measurement_id'] is None and item['batch_id']
    assert schedules.get('p')['next_run_at'] == NOW + timedelta(days=1)
    report = queue.get_batch(item['batch_id'])
    assert report['trigger_type'] == 'scheduled' and len(report['executions']) == 2
    with database.connect(database_dsn) as db:
        assert db.execute('SELECT count(*) FROM execution_batches').fetchone()[0] == 1
        assert db.execute("SELECT to_regclass('project_measurements')").fetchone()[0] is None
        assert db.execute("SELECT count(*) FROM prompt_executions WHERE trigger_type='scheduled'").fetchone()[0] == 2
    assert queue.claim('model') is not None


def test_prompt_schedule_skips_active_and_budget(database_dsn):
    queue, schedules, candidate, revision, snapshot = setup(database_dsn)
    batch = queue.enqueue_batch('p', revision, snapshot)
    assert decide(schedules, candidate, revision, snapshot) == 'skipped_active'
    assert queue.cancel_batch(batch)
    tomorrow = NOW + timedelta(days=1)
    ApiUsageRepository(database_dsn).begin('unknown', 'generation', 'example.com', 'm', 'p', None, None, None)
    with database.connect(database_dsn) as db:
        db.execute("INSERT INTO project_budgets(project_id,monthly_limit_usd,measurement_reserve_usd) VALUES ('p',10,1)")
        db.execute("UPDATE api_usage SET started_at=? WHERE id='unknown'", (tomorrow,))
        db.commit()
    assert decide(schedules, schedules.due(tomorrow)[0], revision, snapshot, now=tomorrow) == 'skipped_budget'
    assert all(r['batch_id'] is None for r in schedules.runs('p')['items'])


def test_prompt_schedule_rolls_back_batch_when_history_write_fails(database_dsn):
    _, schedules, candidate, revision, snapshot = setup(database_dsn)
    with database.connect(database_dsn) as db:
        db.execute("ALTER TABLE schedule_runs ADD CONSTRAINT test_reject_batch CHECK (batch_id IS NULL)")
        db.commit()
    try:
        with pytest.raises(StorageError):
            decide(schedules, candidate, revision, snapshot)
        with database.connect(database_dsn) as db:
            for table in ('execution_batches', 'prompt_executions', 'prompt_model_results', 'schedule_runs'):
                assert db.execute(f'SELECT count(*) FROM {table}').fetchone()[0] == 0
        assert schedules.get('p')['next_run_at'] == NOW
    finally:
        with database.connect(database_dsn) as db:
            db.execute('ALTER TABLE schedule_runs DROP CONSTRAINT test_reject_batch')
            db.commit()
