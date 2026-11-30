"""Persist external API attempts and reported usage; no historical estimates."""

from alembic import op

revision = "0006_api_usage"
down_revision = "0005_project_schedules"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Historical identifiers deliberately survive project/measurement deletion.
    # No prompts, answer bodies, credentials or URLs are stored here.
    op.execute("""
        CREATE TABLE api_usage (
            id TEXT PRIMARY KEY,
            project_id TEXT,
            measurement_id TEXT,
            query_index INTEGER CHECK (query_index >= 0),
            connection_id TEXT,
            operation TEXT NOT NULL CHECK (operation IN
                ('model','sentiment','search_submit','generation','connection_test')),
            provider TEXT NOT NULL,
            model TEXT,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            finished_at TIMESTAMPTZ,
            duration_ms BIGINT CHECK (duration_ms >= 0),
            outcome TEXT NOT NULL DEFAULT 'started' CHECK (outcome IN
                ('started','success','error','cancelled')),
            usage_status TEXT NOT NULL DEFAULT 'unknown' CHECK (usage_status IN
                ('unknown','partial','reported')),
            input_tokens BIGINT CHECK (input_tokens >= 0),
            output_tokens BIGINT CHECK (output_tokens >= 0),
            total_tokens BIGINT CHECK (total_tokens >= 0),
            cached_tokens BIGINT CHECK (cached_tokens >= 0),
            cache_creation_tokens BIGINT CHECK (cache_creation_tokens >= 0),
            reasoning_tokens BIGINT CHECK (reasoning_tokens >= 0),
            search_calls BIGINT CHECK (search_calls >= 0),
            CHECK ((outcome = 'started' AND finished_at IS NULL AND duration_ms IS NULL AND usage_status = 'unknown')
                OR (outcome <> 'started' AND finished_at IS NOT NULL AND duration_ms IS NOT NULL)),
            CHECK ((operation IN ('model','sentiment','search_submit') AND measurement_id IS NOT NULL
                    AND project_id IS NOT NULL AND query_index IS NOT NULL)
                OR (operation = 'generation' AND project_id IS NOT NULL AND measurement_id IS NULL AND query_index IS NULL)
                OR (operation = 'connection_test' AND project_id IS NULL AND measurement_id IS NULL AND query_index IS NULL)),
            CHECK (cached_tokens IS NULL OR input_tokens IS NULL OR cached_tokens <= input_tokens),
            CHECK (cache_creation_tokens IS NULL OR input_tokens IS NULL OR cache_creation_tokens <= input_tokens),
            CHECK (reasoning_tokens IS NULL OR output_tokens IS NULL OR reasoning_tokens <= output_tokens)
        )
    """)
    op.execute("CREATE INDEX api_usage_project_time ON api_usage(project_id, started_at)")
    op.execute("CREATE INDEX api_usage_measurement ON api_usage(measurement_id) WHERE measurement_id IS NOT NULL")
    op.execute("CREATE INDEX api_usage_time ON api_usage(started_at)")


def downgrade() -> None:
    op.execute("LOCK TABLE api_usage IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM api_usage) THEN
                RAISE EXCEPTION 'Export and explicitly clear usage data before downgrade';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE api_usage")
