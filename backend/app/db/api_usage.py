"""Short, independent transactions for the append-only API attempt ledger."""

from app.core.errors import RunNotFound
from app.db.project_storage import ProjectStorage


class ApiUsageRepository(ProjectStorage):
    def begin(self, id, operation, provider, model, project_id, measurement_id, query_index, connection_id):
        with self.connection(True) as db:
            if measurement_id is not None:
                row = db.execute("SELECT project_id FROM project_measurements WHERE id=?", (measurement_id,)).fetchone()
                if row is None:
                    raise RunNotFound("Замер не найден")
                project_id = row["project_id"]
            db.execute("""INSERT INTO api_usage
                (id, operation, provider, model, project_id, measurement_id, query_index, connection_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (id, operation, provider, model, project_id, measurement_id, query_index, connection_id))

    def finish(self, id, operation, outcome, duration_ms, stats):
        with self.connection(True) as db:
            db.execute("""UPDATE api_usage SET outcome=?, finished_at=now(), duration_ms=?, usage_status=?,
                input_tokens=?, output_tokens=?, total_tokens=?, cached_tokens=?, cache_creation_tokens=?,
                reasoning_tokens=?, search_calls=? WHERE id=? AND outcome='started'""",
                (outcome, duration_ms, stats.status(operation), stats.input_tokens, stats.output_tokens,
                 stats.total_tokens, stats.cached_tokens, stats.cache_creation_tokens,
                 stats.reasoning_tokens, stats.search_calls, id))
