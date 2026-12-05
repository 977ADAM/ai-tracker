"""Keep provider-reported totals and separately attributable search costs."""

from alembic import op

revision = "0009_provider_costs"
down_revision = "0008_project_budgets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE api_usage
        DROP CONSTRAINT api_usage_cost_consistency,
        ADD COLUMN search_cost_usd NUMERIC(38,12),
        ADD CONSTRAINT api_usage_search_cost_consistency CHECK (
            search_cost_usd IS NULL OR (
                search_cost_usd >= 0 AND outcome <> 'started'
                AND (cost_usd IS NULL OR search_cost_usd <= cost_usd)
            )
        ),
        ADD CONSTRAINT api_usage_cost_consistency CHECK (
            (cost_status = 'unpriced' AND pricing_id IS NULL AND cost_usd IS NULL)
            OR (cost_status = 'unknown' AND pricing_id IS NOT NULL AND cost_usd IS NULL)
            OR (cost_status = 'calculated' AND cost_usd IS NOT NULL AND outcome <> 'started')
        )
    """)


def downgrade() -> None:
    op.execute("LOCK TABLE api_usage IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM api_usage WHERE search_cost_usd IS NOT NULL
                    OR (cost_status = 'calculated' AND pricing_id IS NULL)
            ) THEN
                RAISE EXCEPTION 'Export and explicitly clear provider cost data before downgrade';
            END IF;
        END $$
    """)
    op.execute("""
        ALTER TABLE api_usage
        DROP CONSTRAINT api_usage_search_cost_consistency,
        DROP CONSTRAINT api_usage_cost_consistency,
        DROP COLUMN search_cost_usd,
        ADD CONSTRAINT api_usage_cost_consistency CHECK (
            (cost_status = 'unpriced' AND pricing_id IS NULL AND cost_usd IS NULL)
            OR (cost_status = 'unknown' AND pricing_id IS NOT NULL AND cost_usd IS NULL)
            OR (cost_status = 'calculated' AND pricing_id IS NOT NULL
                AND cost_usd IS NOT NULL AND outcome <> 'started')
        )
    """)
