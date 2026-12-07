"""Short, independent transactions for the append-only API attempt ledger."""

from app.core.errors import RunNotFound, ValidationError
from app.db.budgets import lock_project
from app.db.pricing import current_tariff
from app.db.project_storage import ProjectStorage
from app.domain.pricing import calculate_cost, calculate_search_cost


class ApiUsageRepository(ProjectStorage):
    def begin(self, id, operation, provider, model, project_id, measurement_id, query_index, connection_id,
              prompt_execution_id=None, prompt_model_result_id=None, prompt_search_result_id=None):
        with self.connection(True) as db:
            if any(value is not None for value in (prompt_execution_id, prompt_model_result_id, prompt_search_result_id)):
                if prompt_execution_id is None or measurement_id is not None or query_index is not None or project_id is None:
                    raise ValidationError('Некорректная привязка расхода к выполнению')
                if not lock_project(db, project_id):
                    raise RunNotFound('Проект не найден')
                if operation in ('model', 'sentiment') and prompt_model_result_id is not None and prompt_search_result_id is None:
                    owner = db.execute("""SELECT r.connection_id FROM prompt_model_results r
                        JOIN prompt_executions e ON e.id=r.execution_id
                        WHERE r.id=CAST(? AS UUID) AND e.id=CAST(? AS UUID) AND e.project_id=?
                        AND NOT e.legacy_imported AND NOT r.legacy_imported""",
                        (prompt_model_result_id, prompt_execution_id, project_id)).fetchone()
                    if owner is None or owner['connection_id'] != connection_id:
                        raise ValidationError('Попытка модели не принадлежит выполнению')
                elif operation == 'search_submit' and prompt_search_result_id is not None and prompt_model_result_id is None:
                    owner = db.execute("""SELECT 1 FROM prompt_search_results r JOIN prompt_executions e ON e.id=r.execution_id
                        WHERE r.id=CAST(? AS UUID) AND e.id=CAST(? AS UUID) AND e.project_id=?
                        AND NOT e.legacy_imported AND NOT r.legacy_imported""",
                        (prompt_search_result_id, prompt_execution_id, project_id)).fetchone()
                    if owner is None:
                        raise ValidationError('Попытка поиска не принадлежит выполнению')
                else:
                    raise ValidationError('Некорректный тип расхода выполнения')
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
                (id, operation, provider, model, project_id, measurement_id, query_index, connection_id, pricing_id, cost_status,
                 prompt_execution_id,prompt_model_result_id,prompt_search_result_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CAST(? AS UUID),CAST(? AS UUID),CAST(? AS UUID))""",
                (id, operation, provider, model, project_id, measurement_id, query_index, connection_id,
                 pricing_id, "unknown" if pricing_id else "unpriced",
                 prompt_execution_id, prompt_model_result_id, prompt_search_result_id))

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
