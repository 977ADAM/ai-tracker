"""Read the prompt results for both periods in one read-only snapshot."""
from dataclasses import asdict
from datetime import UTC, datetime, time, timedelta

from app.core.errors import RunNotFound, ValidationError
from app.db.project_storage import ProjectStorage
from app.domain.prompt_analytics import dashboard, observation
from app.domain.prompt_analytics_details import details

MAX_RESULTS = 100_000

# A successful model answer is immutable; only the latest terminal attempt as
# of the period end counts. Failed attempts before a later retry can therefore
# appear in an earlier period, but cannot inflate the same period's counts.
# Native rows use actual finish time; historical rows only know creation time.
_RESULT_TIME = "CASE WHEN r.legacy_imported THEN e.created_at ELSE r.finished_at END"
_LATER_TIME = "CASE WHEN later.legacy_imported THEN e.created_at ELSE later.finished_at END"
_SQL = f"""SELECT e.id AS execution_id,e.prompt_id,e.prompt_revision,e.snapshot,r.connection_id,r.status,
    r.brand_mentioned,r.evidence,r.legacy_imported,r.sentiment_status,r.sentiment,
    ({_RESULT_TIME} AT TIME ZONE 'UTC')::date AS day
    FROM prompt_model_results r JOIN prompt_executions e ON e.id=r.execution_id
    WHERE e.project_id=? AND r.status IN ('success','error','cancelled','interrupted')
    AND ({_RESULT_TIME}) >= ? AND ({_RESULT_TIME}) < ?
    AND NOT EXISTS (SELECT 1 FROM prompt_model_results later
        WHERE later.execution_id=r.execution_id AND later.connection_id=r.connection_id
        AND later.attempt>r.attempt AND later.status IN ('success','error','cancelled','interrupted')
        AND ({_LATER_TIME}) < ?)"""
# 'complete' is stricter than parent completed (partial success is completed).
# It describes the execution as known at read time, not a reconstruction of
# the parent status on an earlier day. Missing imported rows do not pass it.
_COMPLETE = """ AND e.status='completed'
    AND (SELECT count(DISTINCT m.connection_id) FROM prompt_model_results m
         WHERE m.execution_id=e.id AND m.status='success') = jsonb_array_length(e.snapshot->'connections')
    AND (e.snapshot->'yandex' IS NULL OR e.snapshot->'yandex'='null'::jsonb OR EXISTS (
         SELECT 1 FROM prompt_search_results s WHERE s.execution_id=e.id AND s.status='success'))"""

_SEARCH_SQL = f"""SELECT e.id AS execution_id,e.snapshot,r.search_key,r.status,r.documents,r.legacy_imported,
    ({_RESULT_TIME} AT TIME ZONE 'UTC')::date AS day
    FROM prompt_search_results r JOIN prompt_executions e ON e.id=r.execution_id
    WHERE e.project_id=? AND r.status IN ('success','error','cancelled','interrupted')
    AND ({_RESULT_TIME}) >= ? AND ({_RESULT_TIME}) < ?
    AND NOT EXISTS (SELECT 1 FROM prompt_search_results later
        WHERE later.execution_id=r.execution_id AND later.search_key=r.search_key
        AND later.attempt>r.attempt AND later.status IN ('success','error','cancelled','interrupted')
        AND ({_LATER_TIME}) < ?)"""


class PromptAnalyticsRepository(ProjectStorage):
    def dashboard(self, project_id, start, end, sample, *, complete_only):
        duration = end - start + timedelta(days=1)
        if not 1 <= duration.days <= 366 or (start - datetime.min.date()).days < duration.days:
            raise ValidationError('Некорректный период аналитики')
        with self.connection() as db:
            db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            if db.execute('SELECT 1 FROM projects WHERE id=?', (project_id,)).fetchone() is None:
                raise RunNotFound('Проект не найден')
            current = self._period(db, project_id, start, end, complete_only)
            previous = self._period(db, project_id, start-duration, start-timedelta(days=1), complete_only)
        result = dashboard(current, previous, start, end, sample)
        return dict(project_id=project_id, complete_only=complete_only, **result)

    def details(self, project_id, start, end, sample, *, complete_only):
        if not 1 <= (end-start).days+1 <= 366 or end == datetime.max.date():
            raise ValidationError('Некорректный период аналитики')
        with self.connection() as db:
            db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            if db.execute('SELECT 1 FROM projects WHERE id=?', (project_id,)).fetchone() is None:
                raise RunNotFound('Проект не найден')
            models = self._raw_period(db, project_id, start, end, complete_only)
            searches = self._search_period(db, project_id, start, end, complete_only)
        return dict(project_id=project_id, analytics_version='prompt-analytics-v1', complete_only=complete_only,
                    period=dict(start_date=start, end_date=end, timezone='UTC'), filters=asdict(sample),
                    **details(models, searches, sample))

    @classmethod
    def _period(cls, db, project_id, start, end, complete_only):
        return [observation(row) for row in cls._raw_period(db, project_id, start, end, complete_only)]

    @staticmethod
    def _raw_period(db, project_id, start, end, complete_only):
        lower = datetime.combine(start, time.min, UTC)
        upper = datetime.combine(end + timedelta(days=1), time.min, UTC)
        sql = _SQL + (_COMPLETE if complete_only else '') + ' ORDER BY day,r.id LIMIT ?'
        rows = db.execute(sql, (project_id, lower, upper, upper, MAX_RESULTS+1)).fetchall()
        if len(rows) > MAX_RESULTS:
            raise ValidationError('Слишком много результатов: сократите период аналитики')
        return rows

    @staticmethod
    def _search_period(db, project_id, start, end, complete_only):
        lower = datetime.combine(start, time.min, UTC)
        upper = datetime.combine(end + timedelta(days=1), time.min, UTC)
        sql = _SEARCH_SQL + (_COMPLETE if complete_only else '') + ' ORDER BY day,r.id LIMIT ?'
        rows = db.execute(sql, (project_id, lower, upper, upper, MAX_RESULTS+1)).fetchall()
        if len(rows) > MAX_RESULTS:
            raise ValidationError('Слишком много поисковых результатов: сократите период аналитики')
        return rows
