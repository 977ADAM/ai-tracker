"""Resolve legacy ledger scope without rewriting or duplicating paid calls."""

from alembic import op

revision = '0017_legacy_usage_links'
down_revision = '0016_prompt_usage'
branch_labels = None
depends_on = None


def upgrade():
    # All joins use unique keys. Multiple historical charges for one result
    # remain distinct ledger rows; an absent/deleted result remains unlinked.
    op.execute("""
        CREATE VIEW legacy_prompt_usage_links AS
        SELECT u.id AS usage_id, e.id AS prompt_execution_id,
               r.id AS prompt_model_result_id, s.id AS prompt_search_result_id
        FROM api_usage u
        LEFT JOIN execution_batches b ON b.legacy_measurement_id=u.measurement_id
            AND b.project_id=u.project_id AND b.legacy_imported
        LEFT JOIN prompt_executions e ON e.batch_id=b.id
            AND e.legacy_query_index=u.query_index AND e.legacy_imported
        LEFT JOIN prompt_model_results r ON r.execution_id=e.id
            AND r.connection_id=u.connection_id AND r.attempt=1 AND r.legacy_imported
            AND u.operation IN ('model','sentiment')
        LEFT JOIN prompt_search_results s ON s.execution_id=e.id
            AND s.search_key='yandex' AND s.attempt=1 AND s.legacy_imported
            AND u.operation='search_submit'
        WHERE u.measurement_id IS NOT NULL
    """)


def downgrade():
    op.execute('DROP VIEW legacy_prompt_usage_links')
