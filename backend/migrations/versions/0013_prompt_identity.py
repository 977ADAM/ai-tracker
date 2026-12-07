"""Give current prompts stable identities and immutable content revisions."""

from alembic import op

revision = "0013_prompt_identity"
down_revision = "0012_project_list_ordering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("LOCK TABLE projects, project_prompts IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        ALTER TABLE project_prompts
            ADD COLUMN id UUID NOT NULL DEFAULT gen_random_uuid(),
            ADD COLUMN revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
            ADD COLUMN created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            ADD COLUMN updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            ADD COLUMN archived_at TIMESTAMPTZ,
            DROP CONSTRAINT project_prompts_pkey,
            ALTER COLUMN position DROP NOT NULL,
            ADD PRIMARY KEY (id),
            ADD CONSTRAINT project_prompts_order UNIQUE (project_id, position)
                DEFERRABLE INITIALLY DEFERRED,
            ADD CONSTRAINT project_prompts_active_position
                CHECK ((archived_at IS NULL) = (position IS NOT NULL))
    """)
    op.execute("""
        CREATE TABLE prompt_revisions (
            prompt_id UUID NOT NULL REFERENCES project_prompts(id) ON DELETE CASCADE,
            revision INTEGER NOT NULL CHECK (revision >= 1),
            text TEXT NOT NULL,
            category TEXT,
            group_name TEXT,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (prompt_id, revision)
        )
    """)
    # These are the versions known at migration time, not reconstructed history.
    op.execute("""
        INSERT INTO prompt_revisions (prompt_id, revision, text, category, group_name)
        SELECT id, revision, text, category, group_name FROM project_prompts
    """)


def downgrade() -> None:
    # Downgrading is intentionally lossy for identities, revisions and archives.
    op.execute("LOCK TABLE projects, project_prompts, prompt_revisions IN ACCESS EXCLUSIVE MODE")
    op.execute("DROP TABLE prompt_revisions")
    op.execute("DELETE FROM project_prompts WHERE archived_at IS NOT NULL")
    op.execute("""
        ALTER TABLE project_prompts
            DROP CONSTRAINT project_prompts_pkey,
            DROP CONSTRAINT project_prompts_order,
            DROP CONSTRAINT project_prompts_active_position,
            DROP COLUMN id, DROP COLUMN revision, DROP COLUMN created_at,
            DROP COLUMN updated_at, DROP COLUMN archived_at,
            ALTER COLUMN position SET NOT NULL,
            ADD PRIMARY KEY (project_id, position)
    """)
