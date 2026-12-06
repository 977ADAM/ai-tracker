"""Move project prompts from a JSON array to ordered rows."""

from alembic import op

revision = "0011_project_prompts"
down_revision = "0010_project_columns"
branch_labels = None
depends_on = None

_PROMPT_JSON = "jsonb_build_object('text', prompt.text, 'category', prompt.category, 'group', prompt.group_name)"


def upgrade() -> None:
    op.execute("LOCK TABLE projects IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        CREATE TABLE project_prompts (
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK (position >= 0),
            text TEXT NOT NULL,
            category TEXT,
            group_name TEXT,
            PRIMARY KEY (project_id, position)
        )
    """)
    op.execute("""
        INSERT INTO project_prompts (project_id, position, text, category, group_name)
        SELECT p.id, source.ordinality - 1, source.value->>'text',
               source.value->>'category', source.value->>'group'
        FROM projects p
        CROSS JOIN LATERAL jsonb_array_elements(p.queries) WITH ORDINALITY AS source(value, ordinality)
    """)
    # Missing optional fields and JSON null both represent an unset category or group.
    op.execute(f"""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM projects p
                CROSS JOIN LATERAL jsonb_array_elements(p.queries) WITH ORDINALITY AS source(value, ordinality)
                JOIN project_prompts prompt ON prompt.project_id = p.id AND prompt.position = source.ordinality - 1
                WHERE source.value - ARRAY['text','category','group'] <> '{{}}'::jsonb
                   OR jsonb_strip_nulls(source.value) IS DISTINCT FROM jsonb_strip_nulls({_PROMPT_JSON})
            ) THEN
                RAISE EXCEPTION 'Prompt fields could not be preserved during migration';
            END IF;
        END $$;
    """)
    op.execute("ALTER TABLE projects DROP COLUMN queries")


def downgrade() -> None:
    op.execute("""
        ALTER TABLE projects ADD COLUMN queries JSONB NOT NULL DEFAULT '[]'
            CHECK (jsonb_typeof(queries) = 'array')
    """)
    op.execute("LOCK TABLE project_prompts IN ACCESS EXCLUSIVE MODE")
    op.execute(f"""
        UPDATE projects p
        SET queries = COALESCE((
            SELECT jsonb_agg({_PROMPT_JSON} ORDER BY prompt.position)
            FROM project_prompts prompt WHERE prompt.project_id = p.id
        ), '[]'::jsonb)
    """)
    op.execute("DROP TABLE project_prompts")
