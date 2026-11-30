"""Aggregate the ledger in one PostgreSQL statement, with a consistent snapshot."""

from datetime import UTC, date, datetime, time, timedelta

from app.db.project_storage import ProjectStorage

GROUPS = {
    "day": "daily", "month": "monthly", "project": "projects", "model": "models",
    "operation": "operations", "measurement": "measurements",
}
GROUP_LIMIT = 100

# SUM intentionally remains NULL when every value is unknown. No historical
# estimates, joins to live tariffs, or double counting of cached/reasoning tokens.
REPORT_SQL = """
WITH filtered AS (
    SELECT *, (started_at AT TIME ZONE 'UTC')::date AS day,
        date_trunc('month', started_at AT TIME ZONE 'UTC')::date AS month
    FROM api_usage WHERE started_at >= ? AND started_at < ? {filters}
), aggregated AS (
    SELECT CASE
        WHEN GROUPING(day)=0 THEN 'day'
        WHEN GROUPING(month)=0 THEN 'month'
        WHEN GROUPING(measurement_id)=0 THEN 'measurement'
        WHEN GROUPING(project_id)=0 THEN 'project'
        WHEN GROUPING(provider)=0 THEN 'model'
        WHEN GROUPING(operation)=0 THEN 'operation'
        ELSE 'total' END AS kind,
        day, month, project_id, provider, model, operation, measurement_id,
        count(*) AS attempts,
        count(*) FILTER (WHERE cost_status='calculated') AS priced_attempts,
        count(*) FILTER (WHERE cost_status='unknown') AS unknown_cost_attempts,
        count(*) FILTER (WHERE cost_status='unpriced') AS unpriced_attempts,
        count(*) FILTER (WHERE outcome='started') AS started_attempts,
        count(*) FILTER (WHERE usage_status='reported') AS reported_attempts,
        count(*) FILTER (WHERE usage_status='partial') AS partial_attempts,
        count(*) FILTER (WHERE usage_status='unknown') AS unknown_usage_attempts,
        sum(cost_usd) AS cost_usd,
        sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens,
        sum(total_tokens) AS total_tokens, sum(cached_tokens) AS cached_tokens,
        sum(cache_creation_tokens) AS cache_creation_tokens,
        sum(reasoning_tokens) AS reasoning_tokens, sum(search_calls) AS search_calls
    FROM filtered GROUP BY GROUPING SETS (
        (), (day), (month), (project_id), (provider, model), (operation),
        (project_id, measurement_id)
    )
), ranked AS (
    SELECT *, count(*) OVER (PARTITION BY kind) AS group_count,
        row_number() OVER (PARTITION BY kind ORDER BY cost_usd DESC NULLS LAST,
            attempts DESC, day, month, project_id, provider, model, operation, measurement_id) AS rank
    FROM aggregated WHERE kind <> 'measurement' OR measurement_id IS NOT NULL
)
SELECT ranked.*, p.input_json::jsonb ->> 'brand' AS project_name
FROM ranked LEFT JOIN projects p ON ranked.project_id=p.id
WHERE kind IN ('total','day','month') OR rank <= ?
ORDER BY kind, day, month, rank
"""


def report_parameters(query):
    start = datetime.combine(date.fromisoformat(query.start_date), time.min, tzinfo=UTC)
    end = datetime.combine(date.fromisoformat(query.end_date) + timedelta(days=1), time.min, tzinfo=UTC)
    params = [start, end]
    filters = []
    if query.scope == "project":
        filters.append("project_id = ?")
        params.append(query.project_id)
    elif query.scope == "unassigned":
        filters.append("project_id IS NULL")
    if query.measurement_id is not None:
        filters.append("measurement_id = ?")
        params.append(query.measurement_id)
    params.append(GROUP_LIMIT)
    return REPORT_SQL.format(filters="".join(" AND " + item for item in filters)), tuple(params)


def assemble_report(query, rows):
    result = {"query": query, **{name: {"items": [], "total_groups": 0} for name in GROUPS.values()}}
    for raw in rows:
        row = dict(raw)
        kind = row.pop("kind")
        count = row.pop("group_count")
        row.pop("rank")
        day, month = row.pop("day"), row.pop("month")
        if kind == "total":
            result["totals"] = row
            continue
        row["period"] = day or month
        target = result[GROUPS[kind]]
        target["items"].append(row)
        target["total_groups"] = count
    return result


class UsageReportRepository(ProjectStorage):
    def report(self, query):
        sql, params = report_parameters(query)
        with self.connection() as db:
            rows = db.execute(sql, params).fetchall()
        return assemble_report(query, rows)
