"""Index the stable ordering used by project list pages."""

from alembic import op

revision = "0012_project_list_ordering"
down_revision = "0011_project_prompts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX projects_created_at_id_idx ON projects (created_at DESC, id DESC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX projects_created_at_id_idx")
