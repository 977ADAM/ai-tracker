"""Retire the old measurement tables only after an online, transactional reconciliation."""

from alembic import context, op
from sqlalchemy import text

from app.service.prompt_history_sync import _legacy_usage_report, synchronize

revision = '0019_drop_measurement_storage'
down_revision = '0018_prompt_schedule'
branch_labels = None
depends_on = None


# No CASCADE: an unexpected dependency must abort rather than delete other objects.
def retire(db):
    report = synchronize(db)  # acquires the shared engine lock and verifies each copied row
    db.execute(text('LOCK TABLE schedule_runs, measurement_summaries IN ACCESS EXCLUSIVE MODE'))
    # The importer verifies each measurement, including each raw answer and search row.
    # An additional aggregate check protects against unexpected orphan/extra imports.
    for source, target, key in (
        ('project_measurements', 'execution_batches', 'batches'),
        ('project_model_rows', 'prompt_model_results', 'model_results'),
        ('project_search_rows', 'prompt_search_results', 'search_results'),
    ):
        old = db.execute(text(f'SELECT count(*) FROM {source}')).scalar_one()
        new = db.execute(text(f'SELECT count(*) FROM {target} WHERE legacy_imported')).scalar_one()
        if old != new or old != report['history'][key]:
            raise RuntimeError(f'Legacy history count differs: {source}')
    if db.execute(text('SELECT count(*) FROM prompt_executions WHERE legacy_imported')).scalar_one() != report['history']['executions']:
        raise RuntimeError('Legacy execution count differs')

    # Preserve the old cached aggregates as historical metadata, not as inputs to
    # the new analytics engine. No historical metric values are silently lost.
    summaries = db.execute(text('SELECT count(*) FROM measurement_summaries')).scalar_one()
    copied = db.execute(text("""UPDATE execution_batches b SET snapshot=jsonb_set(
        b.snapshot, '{_legacy,summary}', jsonb_build_object('metric_version',s.metric_version,
            'aggregates',s.aggregates,'created_at',s.created_at), true)
        FROM measurement_summaries s WHERE b.legacy_measurement_id=s.measurement_id
        AND b.legacy_imported AND NOT jsonb_exists(b.snapshot->'_legacy', 'summary')""")).rowcount
    if copied != summaries:
        raise RuntimeError('Legacy summary count differs')

    # Old occurrences with a deleted measurement already have a NULL reference;
    # keep these decisions. For all surviving links, require an exact project match.
    occurrences = db.execute(text('SELECT count(*) FROM schedule_runs')).scalar_one()
    linked = db.execute(text('SELECT count(*) FROM schedule_runs WHERE measurement_id IS NOT NULL')).scalar_one()
    moved = db.execute(text("""UPDATE schedule_runs s SET batch_id=b.id, measurement_id=NULL
        FROM execution_batches b WHERE b.legacy_imported AND b.project_id=s.project_id
        AND b.legacy_measurement_id=s.measurement_id AND s.batch_id IS NULL""")).rowcount
    if moved != linked or db.execute(text('SELECT count(*) FROM schedule_runs WHERE measurement_id IS NOT NULL')).scalar_one():
        raise RuntimeError('Legacy schedule links could not be reconciled')
    if db.execute(text('SELECT count(*) FROM schedule_runs')).scalar_one() != occurrences:
        raise RuntimeError('Schedule occurrence count differs')
    db.execute(text('ALTER TABLE schedule_runs DROP CONSTRAINT schedule_run_batch_link, '
                    'DROP CONSTRAINT schedule_run_measurement_project, DROP CONSTRAINT schedule_run_link, '
                    'DROP COLUMN measurement_id, ADD CONSTRAINT schedule_run_batch_link '
                    "CHECK (batch_id IS NULL OR outcome='enqueued')"))

    for table in ('measurement_summaries', 'project_search_rows', 'project_model_rows', 'project_measurements'):
        db.execute(text(f'DROP TABLE {table}'))
    # The view uses only surviving tables. The ledger itself is never rewritten.
    if _legacy_usage_report(db) != report['legacy_usage']:
        raise RuntimeError('Legacy financial links changed during retirement')


def upgrade():
    if context.is_offline_mode():
        raise RuntimeError('0019 requires online PostgreSQL and verified historical data')
    retire(op.get_bind())


def downgrade():
    raise RuntimeError('0019 is irreversible; restore the pre-0019 PostgreSQL backup to downgrade')
