from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest

from app.service import prompt_history_sync as sync


def test_ledger_report_keeps_unknown_costs_and_exact_decimals():
    db = MagicMock()
    # Independent fake results avoid coupling to SQLAlchemy internals.
    grouped, total = MagicMock(), MagicMock()
    grouped.mappings.return_value.all.return_value = [
        {'link_status': 'linked_result', 'entries': 2, 'priced_entries': 1, 'known_cost_usd': Decimal('0.001000000000')},
        {'link_status': 'missing_execution', 'entries': 1, 'priced_entries': 0, 'known_cost_usd': None},
    ]
    total.scalar_one.return_value = 3
    db.execute.side_effect = [grouped, total]
    result = sync._legacy_usage_report(db)
    assert result['linked_result']['known_cost_usd'] == '0.001000000000'
    assert result['missing_execution']['known_cost_usd'] is None
    total.scalar_one.return_value = 4
    db.execute.side_effect = [grouped, total]
    with pytest.raises(RuntimeError, match='count differs'):
        sync._legacy_usage_report(db)


def test_refuses_live_engine_before_import():
    db = MagicMock()
    db.dialect.name = 'postgresql'
    db.execute.return_value.scalar_one.return_value = False
    with patch.object(sync, 'import_module') as importer:
        with pytest.raises(RuntimeError, match='Stop all application'):
            sync.synchronize(db)
        importer.assert_not_called()


def test_refuses_wrong_revision_before_import():
    db = MagicMock()
    db.dialect.name = 'postgresql'
    db.execute.return_value.scalar_one.return_value = True
    db.execute.return_value.scalars.return_value.all.return_value = ['0016_prompt_usage']
    with patch.object(sync, 'import_module') as importer:
        with pytest.raises(RuntimeError, match='upgrade first'):
            sync.synchronize(db)
        importer.assert_not_called()


@pytest.mark.parametrize('apply', [False, True])
def test_dry_run_rolls_back_and_apply_exits_transaction(apply):
    engine = MagicMock()
    db = engine.connect.return_value.__enter__.return_value
    transaction = db.begin.return_value
    tx = transaction.__enter__.return_value
    with patch.object(sync, 'synchronize', return_value={'history': {}, 'legacy_usage': {}}):
        report = sync.run_sync(engine, apply=apply)
    assert tx.rollback.called == (not apply)
    assert transaction.__exit__.called
    assert report['mode'] == ('applied' if apply else 'checked_rolled_back')


def test_sync_uses_existing_importer_and_reports_total_counts():
    db = MagicMock()
    db.dialect.name = 'postgresql'
    db.execute.return_value.scalar_one.return_value = True
    db.execute.return_value.scalars.return_value.all.return_value = [sync._REVISION]
    with patch.object(sync, 'import_module') as importer, patch.object(sync, '_legacy_usage_report') as usage:
        importer.return_value.import_history.return_value = (2, 4, 8, 4)
        usage.return_value = {'linked_result': {'entries': 7}}
        result = sync.synchronize(db)
    importer.return_value.import_history.assert_called_once_with(db)
    usage.assert_called_once_with(db)
    assert result['history'] == {'batches': 2, 'executions': 4, 'model_results': 8, 'search_results': 4}
    assert result['legacy_usage']['linked_result']['entries'] == 7
