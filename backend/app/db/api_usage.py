"""Short, independent transactions for the append-only API attempt ledger."""

from app.core.errors import RunNotFound
from app.db.budgets import lock_project
from app.db.pricing import current_tariff
from app.db.project_storage import ProjectStorage
from app.domain.pricing import calculate_cost, calculate_search_cost


class ApiUsageRepository(ProjectStorage):
    def begin(self, id, operation, provider, model, project_id, measurement_id, query_index, connection_id):
        with self.connection(True) as db:
            if measurement_id is not None:
                row = db.execute("SELECT project_id FROM project_measurements WHERE id=?", (measurement_id,)).fetchone()
                if row is None:
                    raise RunNotFound("Замер не найден")
                project_id = row["project_id"]
            if project_id is not None:
                lock_project(db, project_id)
            tariff = current_tariff(db, provider, model) if model or operation == "search_submit" else None
            pricing_id = tariff["id"] if tariff else None
            db.execute("""INSERT INTO api_usage
                (id, operation, provider, model, project_id, measurement_id, query_index, connection_id, pricing_id, cost_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (id, operation, provider, model, project_id, measurement_id, query_index, connection_id,
                 pricing_id, "unknown" if pricing_id else "unpriced"))

    def finish(self, id, operation, outcome, duration_ms, stats):
        with self.connection(True) as db:
            owner = db.execute("SELECT project_id FROM api_usage WHERE id=?", (id,)).fetchone()
            if owner is not None and owner["project_id"] is not None:
                lock_project(db, owner["project_id"])
            row = db.execute("""SELECT operation, pricing_id FROM api_usage
                WHERE id=? AND outcome='started' FOR UPDATE""", (id,)).fetchone()
            if row is None:
                return
            tariff = db.execute("SELECT * FROM model_pricing WHERE id=?", (row["pricing_id"],)).fetchone() if row["pricing_id"] else None
            cost = calculate_cost(row["operation"], stats, tariff)
            search_cost = calculate_search_cost(stats, tariff)
            status = "calculated" if cost is not None else "unknown" if tariff else "unpriced"
            db.execute("""UPDATE api_usage SET outcome=?, finished_at=now(), duration_ms=?, usage_status=?,
                input_tokens=?, output_tokens=?, total_tokens=?, cached_tokens=?, cache_creation_tokens=?,
                reasoning_tokens=?, search_calls=?, cost_usd=?, search_cost_usd=?, cost_status=?
                WHERE id=? AND outcome='started'""",
                (outcome, duration_ms, stats.status(operation), stats.input_tokens, stats.output_tokens,
                 stats.total_tokens, stats.cached_tokens, stats.cache_creation_tokens,
                 stats.reasoning_tokens, stats.search_calls, cost, search_cost, status, id))
