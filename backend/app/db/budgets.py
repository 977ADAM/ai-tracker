"""Budget settings and admission under the shared project-row lock."""

from datetime import UTC, datetime
from decimal import Decimal

from app.core.errors import BudgetExceeded, BudgetRevisionConflict, RunNotFound
from app.db.project_storage import ProjectStorage
from app.domain.budget import budget_status, month_bounds


def lock_project(db, project_id):
    return db.execute("SELECT id FROM projects WHERE id=? FOR UPDATE", (project_id,)).fetchone()


def read_budget(db, project_id, now):
    settings = db.execute("SELECT * FROM project_budgets WHERE project_id=?", (project_id,)).fetchone()
    start, end = month_bounds(now)
    row = db.execute("""SELECT COALESCE(SUM(cost_usd),0) AS spent,
        COUNT(*) FILTER (WHERE cost_usd IS NULL) AS unknown
        FROM api_usage WHERE project_id=? AND started_at>=? AND started_at<?""",
        (project_id, start, end)).fetchone()
    limit = settings["monthly_limit_usd"] if settings else None
    reserve = settings["measurement_reserve_usd"] if settings else None
    spent = row["spent"]
    return {"revision": settings["revision"] if settings else 0,
            "monthly_limit_usd": limit, "measurement_reserve_usd": reserve,
            "spent_usd": spent, "remaining_usd": max(Decimal(0), limit - spent) if limit is not None else None,
            "unknown_calls": row["unknown"], "period_start": start, "period_end": end,
            "status": budget_status(limit, reserve, spent, row["unknown"])}


def budget_view(db, project_id, now):
    result = read_budget(db, project_id, now)
    # Historical reference only; never use partial data as a prospective cap.
    last = db.execute("""WITH latest AS (
        SELECT id,legacy_measurement_id FROM execution_batches
        WHERE project_id=? AND status='completed' ORDER BY created_at DESC,id DESC LIMIT 1
    ), charges AS (
        SELECT u.cost_usd FROM api_usage u JOIN latest b ON u.measurement_id=b.legacy_measurement_id
        WHERE u.project_id=?
        UNION ALL
        SELECT u.cost_usd FROM api_usage u JOIN prompt_executions e ON e.id=u.prompt_execution_id
        JOIN latest b ON b.id=e.batch_id WHERE u.project_id=? AND u.measurement_id IS NULL
    ) SELECT CASE WHEN COUNT(*)=COUNT(cost_usd) AND COUNT(*)>0
            THEN SUM(cost_usd) ELSE NULL END AS cost FROM charges""",
        (project_id, project_id, project_id)).fetchone()
    return result | {"last_measurement_cost_usd": last["cost"]}


def require_budget(db, project_id, now=None):
    # Caller already holds the project lock. Avoid a ledger scan for unbudgeted projects.
    settings = db.execute("SELECT monthly_limit_usd FROM project_budgets WHERE project_id=?", (project_id,)).fetchone()
    if settings is None or settings["monthly_limit_usd"] is None:
        return
    state = read_budget(db, project_id, now or datetime.now(UTC))["status"]
    if state == "unknown":
        raise BudgetExceeded("Запуск заблокирован: есть операции с неизвестной стоимостью за текущий месяц")
    if state == "blocked":
        raise BudgetExceeded("Запуск заблокирован: недостаточно месячного бюджета с учётом резерва на запуск")


class BudgetRepository(ProjectStorage):
    def get(self, project_id):
        with self.connection(True) as db:
            if not lock_project(db, project_id):
                raise RunNotFound("Проект не найден")
            return budget_view(db, project_id, datetime.now(UTC))

    def save(self, project_id, expected_revision, limit, reserve):
        with self.connection(True) as db:
            if not lock_project(db, project_id):
                raise RunNotFound("Проект не найден")
            current = db.execute("SELECT * FROM project_budgets WHERE project_id=?", (project_id,)).fetchone()
            revision = current["revision"] if current else 0
            if revision != expected_revision:
                raise BudgetRevisionConflict("Бюджет изменён другим сотрудником. Обновите данные")
            if current is None:
                db.execute("INSERT INTO project_budgets(project_id,monthly_limit_usd,measurement_reserve_usd) VALUES(?,?,?)", (project_id, limit, reserve))
            elif (limit, reserve) != (current["monthly_limit_usd"], current["measurement_reserve_usd"]):
                db.execute("UPDATE project_budgets SET monthly_limit_usd=?,measurement_reserve_usd=?,revision=revision+1 WHERE project_id=?", (limit, reserve, project_id))
            return budget_view(db, project_id, datetime.now(UTC))
