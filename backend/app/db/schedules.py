"""Atomic occurrence decisions and admission into the prompt queue."""

from datetime import UTC, datetime

from app.core.errors import (
    BudgetExceeded,
    RunNotFound,
    ScheduleRevisionConflict,
    ValidationError,
)
from app.db.budgets import require_budget
from app.db.prompt_executions import PromptExecutionRepository
from app.db.project_storage import ProjectStorage, cursor_decode, cursor_encode
from app.domain.schedule_calendar import next_occurrence
from app.domain.schedule_policy import missed
from app.domain.schedule_settings import prepare_schedule


class ScheduleRepository(ProjectStorage):
    @staticmethod
    def _require_project(db, project_id: str, *, lock: bool = False) -> None:
        sql = "SELECT id FROM projects WHERE id=?" + (" FOR UPDATE" if lock else "")
        if db.execute(sql, (project_id,)).fetchone() is None:
            raise RunNotFound("Проект не найден")

    def get(self, project_id: str):
        with self.connection() as db:
            self._require_project(db, project_id)
            return db.execute("SELECT * FROM project_schedules WHERE project_id=?", (project_id,)).fetchone()

    def save(self, project_id: str, payload: dict, expected_revision: int,
             *, clock=lambda: datetime.now(UTC)):
        with self.connection(True) as db:
            # Same order as decide(), manual enqueue and project deletion.
            self._require_project(db, project_id, lock=True)
            current = db.execute("SELECT * FROM project_schedules WHERE project_id=? FOR UPDATE",
                                 (project_id,)).fetchone()
            revision = current["revision"] if current is not None else 0
            if expected_revision != revision:
                raise ScheduleRevisionConflict("Расписание уже изменено. Обновите страницу")
            now = clock()
            settings = prepare_schedule(payload, now)
            fields = ("enabled", "frequency", "timezone", "minute_of_day", "weekdays_mask",
                      "month_day", "interval_days", "anchor_date", "next_run_at")
            # Identical saves do not discard a due event or increment the revision.
            if current is not None and all(current[k] == settings[k] for k in fields[:-1]):
                return current
            values = tuple(settings[k] for k in fields)
            if current is None:
                return db.execute(
                    "INSERT INTO project_schedules(project_id,enabled,frequency,timezone,minute_of_day,"
                    "weekdays_mask,month_day,interval_days,anchor_date,next_run_at,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) RETURNING *", (project_id, *values, now, now),
                ).fetchone()
            return db.execute(
                "UPDATE project_schedules SET enabled=?,frequency=?,timezone=?,minute_of_day=?,"
                "weekdays_mask=?,month_day=?,interval_days=?,anchor_date=?,next_run_at=?,"
                "revision=revision+1,updated_at=? WHERE project_id=? RETURNING *",
                (*values, now, project_id),
            ).fetchone()

    def runs(self, project_id: str, cursor: str | None = None, limit: int = 20) -> dict:
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ValidationError("Некорректный размер страницы")
        args = [project_id]
        where = "s.project_id=?"
        if cursor is not None:
            value = cursor_decode(cursor)
            try:
                if not isinstance(value, str):
                    raise TypeError
                instant = datetime.fromisoformat(value)
                if instant.utcoffset() is None:
                    raise ValueError
                instant = instant.astimezone(UTC)
            except (ValueError, TypeError, OverflowError):
                raise ValidationError("Некорректная страница истории запусков") from None
            where += " AND s.scheduled_for<?"
            args.append(instant)
        with self.connection() as db:
            self._require_project(db, project_id)
            rows = db.execute(
                f"SELECT s.scheduled_for,s.schedule_revision,s.decided_at,s.outcome,b.legacy_measurement_id AS measurement_id,s.batch_id::text AS batch_id "
                f"FROM schedule_runs s LEFT JOIN execution_batches b ON b.id=s.batch_id WHERE {where} ORDER BY s.scheduled_for DESC LIMIT ?",
                (*args, limit + 1),
            ).fetchall()
        items = rows[:limit]
        return {"items": items, "cursor": cursor_encode(items[-1]["scheduled_for"].isoformat())
                if len(rows) > limit else None}

    def due(self, now: datetime) -> list:
        with self.connection() as db:
            return db.execute(
                "SELECT * FROM project_schedules WHERE enabled=1 AND next_run_at<=? "
                "ORDER BY next_run_at,project_id", (now,)
            ).fetchall()

    def decide_prompt(self, candidate, started_at: datetime, project_revision: int | None,
               prepared, *, clock=lambda: datetime.now(UTC)) -> str | None:
        """Commit queue rows, occurrence and cursor together; stale candidates do nothing.

        prepared is (snapshot, estimate), or None for a configuration failure.
        A missed span is represented by its oldest outstanding occurrence, not
        an unbounded row for every missed date. No missed work is enqueued.
        """
        project_id = candidate["project_id"]
        scheduled_for = candidate["next_run_at"]
        with self.connection(True) as db:
            # Prompt admission/retry always takes the queue lock before the project lock.
            PromptExecutionRepository._lock(db)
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
                "SELECT 1 FROM prompt_executions WHERE project_id=? AND status IN ('queued','running')",
                (project_id,),
            ).fetchone():
                outcome = "skipped_active"
            elif prepared is None:
                outcome = "failed"
            else:
                try:
                    require_budget(db, project_id, now)
                except BudgetExceeded:
                    outcome = "skipped_budget"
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
                batch_id = None
                if outcome == "enqueued":
                    snapshot, _estimate = prepared
                    batch_id = PromptExecutionRepository.insert_batch_rows(
                        db, project_id, snapshot, trigger_type="scheduled")
                db.execute(
                    "INSERT INTO schedule_runs(project_id,scheduled_for,schedule_revision,outcome,batch_id) "
                    "VALUES(?,?,?,?,CAST(? AS UUID))",
                    (project_id, scheduled_for, current["revision"], outcome, batch_id),
                )
            db.execute("UPDATE project_schedules SET next_run_at=?,updated_at=? WHERE project_id=?",
                       (next_run, now, project_id))
            return outcome
