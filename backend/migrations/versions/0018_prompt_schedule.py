"""Allow scheduled occurrences to reference prompt batches atomically."""
from alembic import op

revision = '0018_prompt_schedule'
down_revision = '0017_legacy_usage_links'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('ALTER TABLE execution_batches ADD CONSTRAINT schedule_batch_project_identity UNIQUE (project_id,id)')
    op.execute('''ALTER TABLE schedule_runs ADD COLUMN batch_id UUID UNIQUE,
        ADD CONSTRAINT schedule_run_batch_project FOREIGN KEY (project_id,batch_id)
            REFERENCES execution_batches(project_id,id) ON DELETE SET NULL (batch_id),
        ADD CONSTRAINT schedule_run_batch_link CHECK (
            batch_id IS NULL OR (outcome='enqueued' AND measurement_id IS NULL))''')


def downgrade():
    op.execute('LOCK TABLE schedule_runs IN ACCESS EXCLUSIVE MODE')
    op.execute('''DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM schedule_runs WHERE batch_id IS NOT NULL) THEN
            RAISE EXCEPTION 'Cannot downgrade with scheduled prompt batch history';
        END IF;
    END $$''')
    op.execute('ALTER TABLE schedule_runs DROP COLUMN batch_id')
    op.execute('ALTER TABLE execution_batches DROP CONSTRAINT schedule_batch_project_identity')
