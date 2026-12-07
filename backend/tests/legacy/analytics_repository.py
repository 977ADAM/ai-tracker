"""Project-scoped, read-only access to historical measurements (ANL-002).

Dates are inclusive UTC calendar dates, based on measurement creation time.
Stored timestamps are UTC ISO strings (project_storage.stamp); range predicates
intentionally do not cast the indexed created_at column. Only terminal runs are
eligible. All reads in one operation see the same PostgreSQL snapshot.
"""

import json
from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TypedDict

from app.core import database
from app.core.errors import RunNotFound, ValidationError
from app.db.project_storage import ProjectStorage, cursor_decode, cursor_encode
from app.domain.analytics import MeasurementCost
from app.domain.project_types import MeasurementDraft, ModelReportRow, SearchReportRow
from tests.legacy.measurement_repository import (
    SUMMARY_METRIC_VERSION,
    MeasurementRepository,
)

MAX_PAGE_SIZE = 100
TERMINAL_SQL = "('completed','failed','cancelled','interrupted')"

# The cache is valid only for completed measurements at the current metric
# version. Completeness must match MeasurementRepository._snapshot_from_aggregates.
SUMMARY_JOIN = """LEFT JOIN measurement_summaries s ON s.measurement_id=m.id
    AND s.metric_version=? AND m.status='completed'"""
COMPLETE_SQL = """m.status='completed' AND CASE WHEN s.measurement_id IS NOT NULL THEN
    (s.aggregates->>'successful')::integer = (s.aggregates->>'planned')::integer
    AND (s.aggregates->>'search_errors')::integer = 0
    ELSE (SELECT count(*) FROM project_model_rows r
          WHERE r.measurement_id=m.id AND r.status='success') =
        jsonb_array_length(m.snapshot_json::jsonb->'project'->'queries') *
        jsonb_array_length(m.snapshot_json::jsonb->'connections')
    AND NOT EXISTS (SELECT 1 FROM project_search_rows r WHERE r.measurement_id=m.id
                    AND r.status IN ('error','cancelled','interrupted')) END"""


@dataclass(frozen=True)
class AnalyticsFilter:
    start_date: date
    end_date: date
    series_key: str | None = None
    complete_only: bool = True

    def __post_init__(self) -> None:
        if (type(self.start_date) is not date or type(self.end_date) is not date
                or self.start_date > self.end_date or self.end_date == date.max):
            raise ValidationError("Некорректный период аналитики")
        if type(self.complete_only) is not bool:
            raise ValidationError("Некорректный фильтр полноты")
        if self.series_key is not None and (
            not isinstance(self.series_key, str) or not self.series_key.strip()
        ):
            raise ValidationError("Некорректная серия замеров")

    def scope(self, project_id: str) -> list:
        return [project_id, self.start_date.isoformat(), self.end_date.isoformat(),
                self.series_key, self.complete_only]


class AnalyticsSeries(TypedDict):
    series_key: str
    measurement_count: int
    completed_count: int
    first_created_at: str
    last_created_at: str
    last_completed_at: str | None


class AnalyticsMeasurement(TypedDict):
    series_key: str
    report: MeasurementDraft
    summary_cached: bool


class AnalyticsPage(TypedDict):
    items: list[AnalyticsMeasurement]
    cursor: str | None


class AnalyticsEvidence(TypedDict):
    models: dict[str, list[ModelReportRow]]
    searches: dict[str, list[SearchReportRow]]


def _page_query(project_id: str, filters: AnalyticsFilter, cursor: str | None,
                limit: int) -> tuple[str, tuple]:
    if type(limit) is not int or not 1 <= limit <= MAX_PAGE_SIZE:
        raise ValidationError("Некорректный размер страницы аналитики")
    conditions = ["m.project_id=?", "m.created_at>=?", "m.created_at<?",
                  f"m.status IN {TERMINAL_SQL}"]
    params = [SUMMARY_METRIC_VERSION, project_id, filters.start_date.isoformat(),
              (filters.end_date + timedelta(days=1)).isoformat()]
    if filters.series_key is not None:
        conditions.append("m.comparison_key=?")
        params.append(filters.series_key)
    if filters.complete_only:
        conditions.append(COMPLETE_SQL)
    if cursor is not None:
        value = cursor_decode(cursor)
        if (not isinstance(value, list) or len(value) != 7
                or value[:5] != filters.scope(project_id)
                or any(not isinstance(x, str) or not x for x in value[5:])):
            raise ValidationError("Некорректная страница аналитики")
        conditions.append("(m.created_at,m.id)<(?,?)")
        params.extend(value[5:])
    return (f"""SELECT m.*, s.aggregates AS cached_aggregates
        FROM project_measurements m {SUMMARY_JOIN}
        WHERE {' AND '.join(conditions)}
        ORDER BY m.created_at DESC,m.id DESC LIMIT ?""", (*params, limit + 1))


class AnalyticsRepository(ProjectStorage):
    """Read models for analytics; no summary writes, provider calls or schema changes."""

    def __init__(self, dsn: str):
        super().__init__(dsn)
        self._snapshot_db: database.Connection | None = None
        self._snapshot_project: str | None = None

    @contextmanager
    def snapshot(self, project_id: str) -> Iterator["AnalyticsRepository"]:
        """A request-local reader; never change the shared repository or pool state."""
        with self._read(project_id) as db:
            reader = AnalyticsRepository(self.dsn)
            reader._snapshot_db = db
            reader._snapshot_project = project_id
            try:
                yield reader
            finally:
                reader._snapshot_db = None
                reader._snapshot_project = None

    @contextmanager
    def _read(self, project_id: str) -> Iterator[database.Connection]:
        if self._snapshot_db is not None:
            if self._snapshot_project != project_id:
                raise RunNotFound("Проект не найден")
            yield self._snapshot_db
        else:
            with self.connection() as db:
                self._begin_read(db, project_id)
                yield db

    @staticmethod
    def _begin_read(db: database.Connection, project_id: str) -> None:
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        if db.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone() is None:
            raise RunNotFound("Проект не найден")

    def list_series(self, project_id: str) -> list[AnalyticsSeries]:
        """All terminal series; latest completed series first (not necessarily full)."""
        with self._read(project_id) as db:
            rows = db.execute(f"""SELECT comparison_key AS series_key,
                count(*) AS measurement_count,
                count(*) FILTER (WHERE status='completed') AS completed_count,
                min(created_at) AS first_created_at, max(created_at) AS last_created_at,
                max(created_at) FILTER (WHERE status='completed') AS last_completed_at
                FROM project_measurements WHERE project_id=? AND status IN {TERMINAL_SQL}
                GROUP BY comparison_key
                ORDER BY last_completed_at DESC NULLS LAST,last_created_at DESC,series_key""",
                (project_id,)).fetchall()
        return [AnalyticsSeries(**dict(row)) for row in rows]

    def read_page(self, project_id: str, filters: AnalyticsFilter,
                  cursor: str | None = None, limit: int = MAX_PAGE_SIZE) -> AnalyticsPage:
        """Read whole-measurement aggregates, newest first, with keyset pagination.

        Missing/stale caches are recomputed from stored outcomes in memory using
        the existing report builder. The maintenance backfill command remains the
        only way to persist repaired caches outside normal measurement completion.
        Filters on individual model/prompt rows belong to read_evidence, not here.
        """
        sql, params = _page_query(project_id, filters, cursor, limit)
        reports = MeasurementRepository(self.dsn)
        with self._read(project_id) as db:
            rows = db.execute(sql, params).fetchall()
            selected = rows[:limit]
            missing = [row['id'] for row in selected if row['cached_aggregates'] is None]
            models, searches = self._raw_rows(db, project_id, missing)
            items: list[AnalyticsMeasurement] = []
            for row in selected:
                cached = row['cached_aggregates']
                report = (reports._snapshot_from_aggregates(row, cached) if cached is not None
                          else reports._build_snapshot(row, models[row['id']], searches[row['id']]))
                items.append({'series_key': row['comparison_key'], 'report': report,
                              'summary_cached': cached is not None})
        next_cursor = None
        if len(rows) > limit:
            last = selected[-1]
            next_cursor = cursor_encode([*filters.scope(project_id), last['created_at'], last['id']])
        return {'items': items, 'cursor': next_cursor}

    @staticmethod
    def _raw_rows(db: database.Connection, project_id: str, ids: list[str],
                  connection_id: str | None = None, group: str | None = None,
                  category: str | None = None, *, include_searches: bool = True) -> tuple[dict[str, list[database.Row]],
                                                       dict[str, list[database.Row]]]:
        models: dict[str, list[database.Row]] = defaultdict(list)
        searches: dict[str, list[database.Row]] = defaultdict(list)
        if not ids:
            return models, searches
        # All predicates use the saved snapshot and the original query index,
        # never current project settings (which may have changed since the run).
        base = f"m.project_id=? AND m.id=ANY(?) AND m.status IN {TERMINAL_SQL}"
        params = [project_id, ids]
        if group is not None:
            base += " AND COALESCE(NULLIF(m.snapshot_json::jsonb->'project'->'queries'->r.query_index->>'group', ''), 'Без группы')=?"
            params.append(group)
        if category is not None:
            base += " AND (m.snapshot_json::jsonb->'project'->'queries'->r.query_index->>'category')=?"
            params.append(category)
        model_filter = " AND r.connection_id=?" if connection_id is not None else ""
        model_params = (*params, connection_id) if connection_id is not None else tuple(params)
        for row in db.execute(f"""SELECT r.* FROM project_model_rows r
                JOIN project_measurements m ON m.id=r.measurement_id
                WHERE {base}{model_filter}
                ORDER BY r.measurement_id,r.query_index,r.connection_id""", model_params):
            models[row['measurement_id']].append(row)
        # Yandex search rows have no connection_id; model selection does not
        # change the search sample. Prompt filters apply to both kinds of rows.
        if not include_searches:
            return models, searches
        for row in db.execute(f"""SELECT r.* FROM project_search_rows r
                JOIN project_measurements m ON m.id=r.measurement_id
                WHERE {base} ORDER BY r.measurement_id,r.query_index""", tuple(params)):
            searches[row['measurement_id']].append(row)
        return models, searches

    def read_evidence(self, project_id: str, measurement_ids: Sequence[str], *,
                      connection_id: str | None = None, group: str | None = None,
                      category: str | None = None, include_searches: bool = True) -> AnalyticsEvidence:
        """Batch raw rows (including errors and every citation) for at most 100 runs.

        Missing, foreign or active IDs are rejected as not found. Connection IDs
        are exact snapshot IDs, not inferred provider identities; the service
        must decide how to compare renamed/replaced connections across runs.
        """
        if (isinstance(measurement_ids, (str, bytes)) or len(measurement_ids) > MAX_PAGE_SIZE
                or any(not isinstance(id, str) or not id for id in measurement_ids)):
            raise ValidationError("Некорректный пакет замеров аналитики")
        if any(value is not None and not isinstance(value, str)
               for value in (connection_id, group, category)):
            raise ValidationError("Некорректный фильтр строк аналитики")
        ids = list(dict.fromkeys(measurement_ids))
        with self._read(project_id) as db:
            if not ids:
                return {'models': {}, 'searches': {}}
            snapshots = {row['id']: json.loads(row['snapshot_json']) for row in db.execute(
                f"""SELECT id,snapshot_json FROM project_measurements
                WHERE project_id=? AND id=ANY(?) AND status IN {TERMINAL_SQL}""",
                (project_id, ids))}
            if len(snapshots) != len(ids):
                raise RunNotFound("Замер не найден")
            models, searches = self._raw_rows(db, project_id, ids, connection_id, group, category,
                                               include_searches=include_searches)
            return {
                'models': {id: [MeasurementRepository.model_row(row, snapshots[id])
                                for row in models[id]] for id in ids},
                'searches': {id: [MeasurementRepository.search_row(row, snapshots[id])
                                  for row in searches[id]] for id in ids},
            }

    def read_costs(self, project_id: str, measurement_ids: Sequence[str]) -> dict[str, MeasurementCost]:
        """Ledger totals by measurement, not by attempt date or live tariff.

        Return zero attempts and NULL cost for historical runs without ledger
        rows. Like read_evidence, reject unknown/foreign/active measurement IDs.
        """
        if (isinstance(measurement_ids, (str, bytes)) or len(measurement_ids) > MAX_PAGE_SIZE
                or any(not isinstance(id, str) or not id for id in measurement_ids)):
            raise ValidationError("Некорректный пакет замеров аналитики")
        ids = list(dict.fromkeys(measurement_ids))
        with self._read(project_id) as db:
            if not ids:
                return {}
            rows = db.execute(f"""SELECT m.id AS measurement_id,
                    count(u.id) AS attempts,
                    count(u.id) FILTER (WHERE u.cost_status='calculated') AS priced_attempts,
                    count(u.id) FILTER (WHERE u.cost_status='unknown') AS unknown_attempts,
                    count(u.id) FILTER (WHERE u.cost_status='unpriced') AS unpriced_attempts,
                    count(u.id) FILTER (WHERE u.outcome='started') AS started_attempts,
                    sum(u.cost_usd) AS known_cost_usd,
                    count(DISTINCT (mr.query_index,mr.connection_id)) FILTER (
                        WHERE u.operation='model' AND u.outcome='success' AND mr.status='success'
                    ) AS recorded_model_successes,
                    count(DISTINCT (mr.query_index,mr.connection_id)) FILTER (
                        WHERE u.operation='sentiment' AND u.outcome='success'
                        AND mr.status='success' AND mr.sentiment_status='completed'
                    ) AS recorded_sentiment_successes,
                    count(DISTINCT sr.query_index) FILTER (
                        WHERE u.operation='search_submit' AND u.outcome='success' AND sr.status='success'
                    ) AS recorded_search_successes
                FROM project_measurements m LEFT JOIN api_usage u
                    ON u.measurement_id=m.id AND u.project_id=m.project_id
                LEFT JOIN project_model_rows mr ON mr.measurement_id=m.id
                    AND mr.query_index=u.query_index AND mr.connection_id=u.connection_id
                LEFT JOIN project_search_rows sr ON sr.measurement_id=m.id
                    AND sr.query_index=u.query_index
                WHERE m.project_id=? AND m.id=ANY(?) AND m.status IN {TERMINAL_SQL}
                GROUP BY m.id""", (project_id, ids)).fetchall()
            if len(rows) != len(ids):
                raise RunNotFound("Замер не найден")
            result = {}
            for row in rows:
                value = dict(row)
                result[value.pop('measurement_id')] = value
            return result
