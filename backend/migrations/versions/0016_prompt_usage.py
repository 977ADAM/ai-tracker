"""Attribute new paid calls to prompt attempts without deleting ledger history."""

from alembic import op

revision = '0016_prompt_usage'
down_revision = '0015_import_prompt_history'
branch_labels = None
depends_on = None

_LEGACY = """
    (operation IN ('model','sentiment','search_submit') AND measurement_id IS NOT NULL
        AND project_id IS NOT NULL AND query_index IS NOT NULL)
    OR (operation = 'generation' AND project_id IS NOT NULL AND measurement_id IS NULL AND query_index IS NULL)
    OR (operation = 'connection_test' AND project_id IS NULL AND measurement_id IS NULL AND query_index IS NULL)
"""


def upgrade():
    # 0006 used an unnamed CHECK. Locate it by its referenced columns, not by
    # an installation-specific generated name. Abort on unexpected schemas.
    op.execute("""
        DO $$ DECLARE constraint_name text; matches integer; BEGIN
            SELECT min(conname::text), count(*) INTO constraint_name, matches
            FROM pg_constraint WHERE conrelid='api_usage'::regclass AND contype='c'
              AND pg_get_constraintdef(oid) LIKE '%measurement_id%'
              AND pg_get_constraintdef(oid) LIKE '%query_index%'
              AND pg_get_constraintdef(oid) LIKE '%operation%';
            IF matches <> 1 THEN
                RAISE EXCEPTION 'Expected exactly one legacy api_usage scope constraint';
            END IF;
            EXECUTE format('ALTER TABLE api_usage DROP CONSTRAINT %I', constraint_name);
        END $$
    """)
    # Like measurement_id, these are durable historical identifiers, not FKs.
    # The repository checks ownership before dispatch; deletion never erases costs.
    op.execute(f"""
        ALTER TABLE api_usage
        ADD COLUMN prompt_execution_id UUID,
        ADD COLUMN prompt_model_result_id UUID,
        ADD COLUMN prompt_search_result_id UUID,
        ADD CONSTRAINT api_usage_scope CHECK (
            (prompt_execution_id IS NULL AND prompt_model_result_id IS NULL
                AND prompt_search_result_id IS NULL AND ({_LEGACY}))
            OR (prompt_execution_id IS NOT NULL AND project_id IS NOT NULL
                AND measurement_id IS NULL AND query_index IS NULL AND (
                    (operation IN ('model','sentiment') AND prompt_model_result_id IS NOT NULL
                        AND prompt_search_result_id IS NULL AND connection_id IS NOT NULL)
                    OR (operation='search_submit' AND prompt_search_result_id IS NOT NULL
                        AND prompt_model_result_id IS NULL)
                ))
        )
    """)
    op.execute('CREATE INDEX api_usage_prompt_execution ON api_usage(prompt_execution_id) WHERE prompt_execution_id IS NOT NULL')
    op.execute('CREATE UNIQUE INDEX api_usage_prompt_model_operation ON api_usage(prompt_model_result_id,operation) WHERE prompt_model_result_id IS NOT NULL')
    op.execute('CREATE UNIQUE INDEX api_usage_prompt_search_operation ON api_usage(prompt_search_result_id,operation) WHERE prompt_search_result_id IS NOT NULL')


def downgrade():
    op.execute('LOCK TABLE api_usage IN ACCESS EXCLUSIVE MODE')
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM api_usage WHERE prompt_execution_id IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade: prompt usage history exists';
            END IF;
        END $$
    """)
    op.execute(f"""
        ALTER TABLE api_usage DROP CONSTRAINT api_usage_scope,
        DROP COLUMN prompt_execution_id, DROP COLUMN prompt_model_result_id,
        DROP COLUMN prompt_search_result_id,
        ADD CONSTRAINT api_usage_legacy_scope CHECK ({_LEGACY})
    """)
