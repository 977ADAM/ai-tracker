"""Allow at most one queued or running measurement per project."""

from alembic import op

revision = "0004_measurement_queue"
down_revision = "0003_measurement_summaries"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX one_active_project_measurement")
    op.execute("""
        CREATE UNIQUE INDEX one_active_project_measurement
        ON project_measurements(project_id) WHERE status IN ('queued','running')
    """)


def downgrade() -> None:
    # Old engines cannot represent queued work. Refuse rather than lose jobs.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM project_measurements WHERE status='queued') THEN
                RAISE EXCEPTION 'Cancel or finish queued measurements before downgrade';
            END IF;
        END $$
    """)
    op.execute("DROP INDEX one_active_project_measurement")
    op.execute("""
        CREATE UNIQUE INDEX one_active_project_measurement
        ON project_measurements(project_id) WHERE status='running'
    """)
