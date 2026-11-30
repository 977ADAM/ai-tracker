"""Opt-in project monthly admission budgets in USD."""

from alembic import op

revision = "0008_project_budgets"
down_revision = "0007_model_pricing"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE project_budgets (
            project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
            monthly_limit_usd NUMERIC(18,6),
            measurement_reserve_usd NUMERIC(18,6),
            CHECK ((monthly_limit_usd IS NULL AND measurement_reserve_usd IS NULL)
                OR (monthly_limit_usd IS NOT NULL AND monthly_limit_usd > 0 AND monthly_limit_usd <= 1000000
                    AND measurement_reserve_usd IS NOT NULL AND measurement_reserve_usd > 0
                    AND measurement_reserve_usd <= monthly_limit_usd))
        )
    """)


def downgrade() -> None:
    op.execute("LOCK TABLE project_budgets IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM project_budgets) THEN
                RAISE EXCEPTION 'Export and explicitly clear budget settings before downgrade';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE project_budgets")
