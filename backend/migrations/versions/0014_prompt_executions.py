"""Add prompt-centric storage without moving or executing legacy measurements.

A batch is optional. Every execution belongs to one immutable prompt revision.
A result row represents one attempt, not a mutable slot for all retries.
Legacy imports may lack exact dispatch/completion times; do not invent them.
"""

from alembic import op

revision = "0014_prompt_executions"
down_revision = "0013_prompt_identity"
branch_labels = None
depends_on = None


# Shared checks for job/attempt timestamps. A pre-dispatch failure or cancellation
# may finish without starting. The engine will enforce state transitions and
# aggregate child states transactionally; these are row-level invariants only.
def _timing(active: str, initial: str, terminal: str) -> str:
    return f"""
        CHECK (isfinite(created_at)),
        CHECK (started_at IS NULL OR (isfinite(started_at) AND started_at >= created_at)),
        CHECK (finished_at IS NULL OR (isfinite(finished_at) AND finished_at >= created_at
            AND (started_at IS NULL OR finished_at >= started_at))),
        CHECK (status NOT IN ({initial}) OR (started_at IS NULL AND finished_at IS NULL)),
        CHECK (status NOT IN ({active}) OR (started_at IS NOT NULL AND finished_at IS NULL)),
        CHECK (status NOT IN ({terminal}) OR (finished_at IS NOT NULL OR legacy_imported)),
        CHECK (NOT legacy_imported OR status IN ({terminal}))
    """


_PARENT_TIMING = _timing("'running'", "'queued'", "'completed','failed','cancelled','interrupted'")
_MODEL_TIMING = _timing("'sent'", "'pending'", "'success','error','cancelled','interrupted'")
_SEARCH_TIMING = _timing("'sent','waiting'", "'pending'", "'success','error','cancelled','interrupted'")


def upgrade() -> None:
    # The redundant unique key permits a composite FK that rejects mismatched
    # project IDs without trusting application-side validation.
    op.execute("""
        ALTER TABLE project_prompts ADD CONSTRAINT project_prompt_project_identity
        UNIQUE (project_id, id)
    """)
    op.execute(f"""
        CREATE TABLE execution_batches (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            trigger_type TEXT NOT NULL CHECK (trigger_type IN ('manual','scheduled','legacy')),
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued','running','completed','failed','cancelled','interrupted')),
            snapshot JSONB NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
            legacy_imported BOOLEAN NOT NULL DEFAULT FALSE,
            legacy_measurement_id TEXT UNIQUE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            UNIQUE (project_id, id, legacy_imported),
            CHECK (legacy_imported = (trigger_type = 'legacy')),
            CHECK (legacy_imported = (legacy_measurement_id IS NOT NULL)),
            {_PARENT_TIMING}
        )
    """)
    op.execute(f"""
        CREATE TABLE prompt_executions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            project_id TEXT NOT NULL,
            prompt_id UUID NOT NULL,
            prompt_revision INTEGER NOT NULL CHECK (prompt_revision >= 1),
            batch_id UUID,
            trigger_type TEXT NOT NULL CHECK (trigger_type IN ('manual','scheduled','legacy')),
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued','running','completed','failed','cancelled','interrupted')),
            snapshot JSONB NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
            legacy_imported BOOLEAN NOT NULL DEFAULT FALSE,
            legacy_query_index INTEGER CHECK (legacy_query_index >= 0),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            FOREIGN KEY (project_id, prompt_id)
                REFERENCES project_prompts(project_id, id) ON DELETE CASCADE,
            FOREIGN KEY (prompt_id, prompt_revision)
                REFERENCES prompt_revisions(prompt_id, revision),
            FOREIGN KEY (project_id, batch_id, legacy_imported)
                REFERENCES execution_batches(project_id, id, legacy_imported),
            UNIQUE (batch_id, legacy_query_index),
            CHECK (legacy_imported = (trigger_type = 'legacy')),
            CHECK (legacy_imported = (legacy_query_index IS NOT NULL)),
            CHECK (NOT legacy_imported OR batch_id IS NOT NULL),
            {_PARENT_TIMING}
        )
    """)
    # The connection configuration at execution time belongs in the execution
    # snapshot, with no API secrets. The connection_id is not an FK: connections
    # live in settings files and may subsequently be deleted or edited.
    op.execute(f"""
        CREATE TABLE prompt_model_results (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            execution_id UUID NOT NULL REFERENCES prompt_executions(id) ON DELETE CASCADE,
            connection_id TEXT NOT NULL CHECK (length(btrim(connection_id)) > 0),
            provider TEXT NOT NULL CHECK (length(btrim(provider)) > 0),
            model TEXT NOT NULL CHECK (length(btrim(model)) > 0),
            attempt INTEGER NOT NULL DEFAULT 1 CHECK (attempt >= 1),
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','sent','success','error','cancelled','interrupted')),
            evidence JSONB CHECK (jsonb_typeof(evidence) = 'object'),
            brand_mentioned BOOLEAN,
            domain_mentioned BOOLEAN,
            sentiment_status TEXT NOT NULL DEFAULT 'not_applicable' CHECK (sentiment_status IN (
                'not_applicable','pending','sent','completed','unknown','cancelled','interrupted'
            )),
            sentiment JSONB CHECK (jsonb_typeof(sentiment) = 'object'),
            error TEXT,
            sentiment_error TEXT,
            legacy_imported BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            UNIQUE (execution_id, connection_id, attempt),
            CHECK (status <> 'success' OR (evidence IS NOT NULL
                AND brand_mentioned IS NOT NULL AND domain_mentioned IS NOT NULL)),
            CHECK (sentiment_status <> 'completed' OR sentiment IS NOT NULL),
            {_MODEL_TIMING}
        )
    """)
    # search_key identifies one search configuration within the execution.
    # Persist the operation ID to allow polling an already dispatched search.
    op.execute(f"""
        CREATE TABLE prompt_search_results (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            execution_id UUID NOT NULL REFERENCES prompt_executions(id) ON DELETE CASCADE,
            search_key TEXT NOT NULL CHECK (length(btrim(search_key)) > 0),
            provider TEXT NOT NULL CHECK (length(btrim(provider)) > 0),
            attempt INTEGER NOT NULL DEFAULT 1 CHECK (attempt >= 1),
            status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN (
                'pending','sent','waiting','success','error','cancelled','interrupted'
            )),
            operation_id TEXT,
            documents JSONB CHECK (jsonb_typeof(documents) = 'array'),
            error TEXT,
            legacy_imported BOOLEAN NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            UNIQUE (execution_id, search_key, attempt),
            CHECK (status <> 'success' OR documents IS NOT NULL),
            CHECK (status <> 'waiting' OR (operation_id IS NOT NULL AND length(btrim(operation_id)) > 0)),
            {_SEARCH_TIMING}
        )
    """)
    for statement in (
        "CREATE INDEX execution_batches_history ON execution_batches(project_id, created_at DESC, id)",
        "CREATE INDEX prompt_executions_history ON prompt_executions(prompt_id, created_at DESC, id)",
        "CREATE INDEX prompt_executions_project_time ON prompt_executions(project_id, created_at DESC, id)",
        "CREATE INDEX prompt_executions_batch ON prompt_executions(batch_id) WHERE batch_id IS NOT NULL",
        "CREATE INDEX prompt_executions_revision ON prompt_executions(prompt_id, prompt_revision)",
        "CREATE INDEX prompt_model_results_queue ON prompt_model_results(created_at, id) WHERE status = 'pending'",
        "CREATE INDEX prompt_search_results_queue ON prompt_search_results(created_at, id) WHERE status = 'pending'",
        "CREATE INDEX prompt_search_results_waiting ON prompt_search_results(created_at, id) WHERE status = 'waiting'",
        "CREATE INDEX prompt_model_results_sentiment_queue ON prompt_model_results(created_at, id) WHERE sentiment_status = 'pending'",
        "CREATE UNIQUE INDEX prompt_model_one_active_attempt ON prompt_model_results(execution_id, connection_id) WHERE status IN ('pending','sent')",
        "CREATE UNIQUE INDEX prompt_search_one_active_attempt ON prompt_search_results(execution_id, search_key) WHERE status IN ('pending','sent','waiting')",
    ):
        op.execute(statement)


def downgrade() -> None:
    # Refuse to discard new history. Lock first to exclude concurrent inserts.
    op.execute("""
        LOCK TABLE execution_batches, prompt_executions, prompt_model_results,
            prompt_search_results IN ACCESS EXCLUSIVE MODE
    """)
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM execution_batches)
                OR EXISTS (SELECT 1 FROM prompt_executions)
                OR EXISTS (SELECT 1 FROM prompt_model_results)
                OR EXISTS (SELECT 1 FROM prompt_search_results) THEN
                RAISE EXCEPTION 'Cannot downgrade: prompt execution history is not empty';
            END IF;
        END $$
    """)
    for table in ("prompt_search_results", "prompt_model_results", "prompt_executions", "execution_batches"):
        op.execute(f"DROP TABLE {table}")
    op.execute("ALTER TABLE project_prompts DROP CONSTRAINT project_prompt_project_identity")
