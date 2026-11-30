"""Immutable USD tariff versions and per-attempt calculated cost."""

from alembic import op

revision = "0007_model_pricing"
down_revision = "0006_api_usage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE model_pricing (
            id TEXT PRIMARY KEY,
            provider TEXT NOT NULL CHECK (length(provider) BETWEEN 1 AND 255),
            model TEXT NOT NULL CHECK (length(model) <= 255),
            revision INTEGER NOT NULL CHECK (revision > 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            input_per_million NUMERIC(15,8) CHECK (input_per_million BETWEEN 0 AND 1000000),
            output_per_million NUMERIC(15,8) CHECK (output_per_million BETWEEN 0 AND 1000000),
            cached_per_million NUMERIC(15,8) CHECK (cached_per_million BETWEEN 0 AND 1000000),
            creation_per_million NUMERIC(15,8) CHECK (creation_per_million BETWEEN 0 AND 1000000),
            search_per_thousand NUMERIC(15,8) CHECK (search_per_thousand BETWEEN 0 AND 1000000),
            UNIQUE (provider, model, revision),
            CHECK ((model <> '' AND input_per_million IS NOT NULL AND output_per_million IS NOT NULL)
                OR (model = '' AND input_per_million IS NULL AND output_per_million IS NULL
                    AND cached_per_million IS NULL AND creation_per_million IS NULL
                    AND search_per_thousand IS NOT NULL))
        )
    """)
    op.execute("""
        ALTER TABLE api_usage
        ADD COLUMN pricing_id TEXT REFERENCES model_pricing(id),
        ADD COLUMN cost_usd NUMERIC(38,12) CHECK (cost_usd >= 0),
        ADD COLUMN cost_status TEXT NOT NULL DEFAULT 'unpriced',
        ADD CONSTRAINT api_usage_cost_consistency CHECK (
            (cost_status = 'unpriced' AND pricing_id IS NULL AND cost_usd IS NULL)
            OR (cost_status = 'unknown' AND pricing_id IS NOT NULL AND cost_usd IS NULL)
            OR (cost_status = 'calculated' AND pricing_id IS NOT NULL AND cost_usd IS NOT NULL AND outcome <> 'started')
        )
    """)


def downgrade() -> None:
    op.execute("LOCK TABLE api_usage, model_pricing IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM model_pricing) THEN
                RAISE EXCEPTION 'Export and explicitly clear pricing data before downgrade';
            END IF;
        END $$
    """)
    op.execute("ALTER TABLE api_usage DROP CONSTRAINT api_usage_cost_consistency, DROP COLUMN pricing_id, DROP COLUMN cost_usd, DROP COLUMN cost_status")
    op.execute("DROP TABLE model_pricing")
