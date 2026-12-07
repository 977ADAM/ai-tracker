"""The destructive step must follow validation, not precede it."""
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch

import pytest

migration = import_module('migrations.versions.0019_drop_measurement_storage')


class FakeConnection:
    def __init__(self, *, bad_count=False, bad_summary=False, bad_schedule=False):
        self.statements = []
        self.bad_count = bad_count
        self.bad_summary = bad_summary
        self.bad_schedule = bad_schedule
        self.schedule_moved = False

    def execute(self, query):
        sql = ' '.join(str(query).split())
        self.statements.append(sql)
        n = 0
        if sql.startswith('SELECT count(*) FROM '):
            table = sql.split()[3]
            n = {'project_measurements': 2, 'execution_batches': 2,
                 'project_model_rows': 6, 'prompt_model_results': 5 if self.bad_count else 6,
                 'project_search_rows': 3, 'prompt_search_results': 3,
                 'prompt_executions': 3, 'measurement_summaries': 1,
                 'schedule_runs': 2}.get(table, 0)
            if table == 'schedule_runs' and 'WHERE' in sql:
                n = 0 if self.schedule_moved else 1
        elif sql.startswith('UPDATE execution_batches'):
            n = 0 if self.bad_summary else 1
        elif sql.startswith('UPDATE schedule_runs'):
            self.schedule_moved = True
            n = 0 if self.bad_schedule else 1
        return SimpleNamespace(scalar_one=lambda: n, rowcount=n)


REPORT = {'history': {'batches': 2, 'executions': 3, 'model_results': 6, 'search_results': 3},
          'legacy_usage': {'linked_result': {'entries': 6}}}


@pytest.mark.parametrize('bad, message', [('bad_count', 'history count'), ('bad_summary', 'summary count'),
                                         ('bad_schedule', 'schedule links')])
def test_reconciliation_failure_precedes_any_drop(bad, message):
    db = FakeConnection(**{bad: True})
    with patch.object(migration, 'synchronize', return_value=REPORT):
        with pytest.raises(RuntimeError, match=message):
            migration.retire(db)
    assert not any(sql.startswith('DROP TABLE') for sql in db.statements)


def test_retirement_only_drops_four_expected_tables_after_reconciliation():
    db = FakeConnection()
    with patch.object(migration, 'synchronize', return_value=REPORT), \
         patch.object(migration, '_legacy_usage_report', return_value=REPORT['legacy_usage']):
        migration.retire(db)
    assert [sql for sql in db.statements if sql.startswith('DROP TABLE')] == [
        'DROP TABLE measurement_summaries', 'DROP TABLE project_search_rows',
        'DROP TABLE project_model_rows', 'DROP TABLE project_measurements']
    assert all('CASCADE' not in sql for sql in db.statements if sql.startswith('DROP TABLE'))
    assert next(i for i,s in enumerate(db.statements) if s.startswith('UPDATE schedule_runs')) < next(
        i for i,s in enumerate(db.statements) if s.startswith('DROP TABLE'))


def test_post_drop_financial_mismatch_raises_for_transaction_rollback():
    db = FakeConnection()
    with patch.object(migration, 'synchronize', return_value=REPORT), \
         patch.object(migration, '_legacy_usage_report', return_value={}):
        with pytest.raises(RuntimeError, match='financial links changed'):
            migration.retire(db)


def test_import_failure_precedes_all_ddl():
    db = FakeConnection()
    with patch.object(migration, 'synchronize', side_effect=RuntimeError('corrupt')):
        with pytest.raises(RuntimeError, match='corrupt'):
            migration.retire(db)
    assert not db.statements


def test_downgrade_refuses_to_recreate_empty_history():
    with pytest.raises(RuntimeError, match='irreversible'):
        migration.downgrade()
