"""Durable project schedules and an idempotent log of scheduled occurrences."""

from alembic import op

revision = "0005_project_schedules"
down_revision = "0004_measurement_queue"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Absence of a row means scheduling is disabled. Never enable existing projects.
    op.execute("""
        CREATE TABLE project_schedules (
            project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
            enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0,1)),
            revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
            frequency TEXT NOT NULL CHECK (frequency IN ('daily','weekly','monthly','interval')),
            timezone TEXT NOT NULL CHECK (length(btrim(timezone)) > 0),
            minute_of_day INTEGER NOT NULL CHECK (minute_of_day BETWEEN 0 AND 1439),
            weekdays_mask INTEGER,
            month_day INTEGER,
            interval_days INTEGER,
            anchor_date DATE,
            next_run_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT schedule_frequency_fields CHECK (
                (frequency = 'daily' AND weekdays_mask IS NULL AND month_day IS NULL
                    AND interval_days IS NULL AND anchor_date IS NULL)
                OR (frequency = 'weekly' AND weekdays_mask IS NOT NULL
                    AND weekdays_mask BETWEEN 1 AND 127 AND month_day IS NULL
                    AND interval_days IS NULL AND anchor_date IS NULL)
                OR (frequency = 'monthly' AND weekdays_mask IS NULL
                    AND month_day IS NOT NULL AND month_day BETWEEN 1 AND 28
                    AND interval_days IS NULL AND anchor_date IS NULL)
                OR (frequency = 'interval' AND weekdays_mask IS NULL AND month_day IS NULL
                    AND interval_days IS NOT NULL AND interval_days BETWEEN 1 AND 365
                    AND anchor_date IS NOT NULL AND isfinite(anchor_date))
            ),
            CONSTRAINT schedule_next_run CHECK (
                (enabled = 0 AND next_run_at IS NULL)
                OR (enabled = 1 AND next_run_at IS NOT NULL AND isfinite(next_run_at))
            )
        )
    """)
    op.execute("""
        CREATE INDEX project_schedules_due
        ON project_schedules(next_run_at, project_id) WHERE enabled = 1
    """)
    # The composite FK below prevents linking an occurrence to another project's
    # measurement. PostgreSQL requires a matching unique key on the parent.
    op.execute("""
        ALTER TABLE project_measurements ADD CONSTRAINT measurement_project_identity
        UNIQUE (project_id, id)
    """)
    op.execute("""
        CREATE TABLE schedule_runs (
            project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            scheduled_for TIMESTAMPTZ NOT NULL CHECK (isfinite(scheduled_for)),
            schedule_revision INTEGER NOT NULL CHECK (schedule_revision > 0),
            decided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            outcome TEXT NOT NULL CHECK (outcome IN (
                'enqueued','skipped_active','skipped_missed','skipped_budget','skipped_disabled','failed'
            )),
            measurement_id TEXT UNIQUE,
            PRIMARY KEY (project_id, scheduled_for),
            CONSTRAINT schedule_run_measurement_project FOREIGN KEY (project_id, measurement_id)
                REFERENCES project_measurements(project_id, id) ON DELETE SET NULL (measurement_id),
            CONSTRAINT schedule_run_link CHECK (outcome = 'enqueued' OR measurement_id IS NULL)
        )
    """)


def downgrade() -> None:
    # A downgrade must not silently erase user schedules or occurrence history.
    op.execute("LOCK TABLE project_schedules, schedule_runs IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM project_schedules) OR EXISTS (SELECT 1 FROM schedule_runs) THEN
                RAISE EXCEPTION 'Export and explicitly clear schedule data before downgrade';
            END IF;
        END $$
    """)
    op.execute("DROP TABLE schedule_runs")
    op.execute("DROP TABLE project_schedules")
    op.execute("ALTER TABLE project_measurements DROP CONSTRAINT measurement_project_identity")
