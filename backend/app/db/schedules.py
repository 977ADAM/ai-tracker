"""Atomic occurrence decisions and admission into the existing measurement queue."""

from datetime import UTC, datetime
from uuid import uuid4

from app.db.measurements import MeasurementRepository
from app.db.project_storage import ProjectStorage
from app.domain.schedule_calendar import next_occurrence
from app.domain.schedule_policy import missed


class ScheduleRepository(ProjectStorage):
    def due(self, now: datetime) -> list:
        with self.connection() as db:
            return db.execute(
                "SELECT * FROM project_schedules WHERE enabled=1 AND next_run_at<=? "
                "ORDER BY next_run_at,project_id", (now,)
            ).fetchall()

    def decide(self, candidate, started_at: datetime, project_revision: int | None,
               prepared, *, clock=lambda: datetime.now(UTC)) -> str | None:
        """Commit queue rows, occurrence and cursor together; stale candidates do nothing.

        prepared is (snapshot, estimate), or None for a configuration failure.
        A missed span is represented by its oldest outstanding occurrence, not
        an unbounded row for every missed date. No missed work is enqueued.
        """
        project_id = candidate["project_id"]
        scheduled_for = candidate["next_run_at"]
        with self.connection(True) as db:
            # Same lock order as manual admission and project deletion.
            project = db.execute("SELECT revision FROM projects WHERE id=? FOR UPDATE",
                                 (project_id,)).fetchone()
            if project is None:
                return None
            current = db.execute("SELECT * FROM project_schedules WHERE project_id=? FOR UPDATE",
                                 (project_id,)).fetchone()
            if (current is None or not current["enabled"]
                    or current["revision"] != candidate["revision"]
                    or current["next_run_at"] != scheduled_for):
                return None
            now = clock()
            if scheduled_for > now:
                return None
            is_missed = missed(scheduled_for, started_at, now)
            if not is_missed and project_revision != project["revision"]:
                # Configuration changed while snapshot was built. Retry next tick.
                return None
            if is_missed:
                # Skip all occurrences already in the past, including after downtime.
                outcome = "skipped_missed"
            elif db.execute(
                "SELECT 1 FROM project_measurements WHERE project_id=? AND status IN ('queued','running')",
                (project_id,),
            ).fetchone():
                outcome = "skipped_active"
            elif prepared is None:
                outcome = "failed"
            else:
                outcome = "enqueued"
            next_run = next_occurrence(current, now)
            existing = db.execute(
                "SELECT 1 FROM schedule_runs WHERE project_id=? AND scheduled_for=?",
                (project_id, scheduled_for),
            ).fetchone()
            if existing:
                outcome = None
            else:
                measurement_id = None
                if outcome == "enqueued":
                    measurement_id = str(uuid4())
                    snapshot, estimate = prepared
                    MeasurementRepository.insert_rows(db, measurement_id, project_id,
                                                      snapshot, estimate, "queued")
                db.execute(
                    "INSERT INTO schedule_runs(project_id,scheduled_for,schedule_revision,outcome,measurement_id) "
                    "VALUES(?,?,?,?,?)",
                    (project_id, scheduled_for, current["revision"], outcome, measurement_id),
                )
            db.execute("UPDATE project_schedules SET next_run_at=?,updated_at=? WHERE project_id=?",
                       (next_run, now, project_id))
            return outcome
