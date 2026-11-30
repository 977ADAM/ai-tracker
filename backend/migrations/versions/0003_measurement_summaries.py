"""Store rebuildable aggregates for completed project measurements."""

from alembic import op

revision = "0003_measurement_summaries"
down_revision = "0002_drop_legacy_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE measurement_summaries (
            measurement_id TEXT PRIMARY KEY
                REFERENCES project_measurements(id) ON DELETE CASCADE,
            metric_version TEXT NOT NULL,
            aggregates JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE measurement_summaries")
