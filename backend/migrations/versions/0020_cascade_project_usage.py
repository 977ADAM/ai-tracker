"""Delete usage when its project is deleted."""

from alembic import op

revision = "0020_cascade_project_usage"
down_revision = "0019_drop_measurement_storage"
branch_labels = None
depends_on = None


def upgrade():
    # Keep historical entries whose projects were deleted before this migration.
    # PostgreSQL still enforces the constraint on new writes and project deletions.
    op.execute("""
        ALTER TABLE api_usage ADD CONSTRAINT api_usage_project_fk
        FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE NOT VALID
    """)


def downgrade():
    op.drop_constraint("api_usage_project_fk", "api_usage", type_="foreignkey")
