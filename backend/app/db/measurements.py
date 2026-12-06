"""Persist individual outcomes; reject writes after a terminal measurement."""

import json
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from typing import cast
from uuid import uuid4

from app.core import database
from app.core.errors import RunConflict, RunNotFound, ValidationError
from app.db.budgets import require_budget
from app.db.project_storage import (
    ProjectStorage,
    cursor_decode,
    cursor_encode,
    encode,
    stamp,
)
from app.domain.measurement_recovery import RecoveryPlan
from app.domain.project_types import (
    Aggregates,
    Estimate,
    MeasurementDraft,
    MeasurementProgress,
    MeasurementReport,
    MeasurementSnapshot,
    ModelReportRow,
    Page,
    RowsPage,
    SearchReportRow,
)
from app.domain.projects import (
    comparison_key,
    mentions_project_brand,
    mentions_project_domain,
)
from app.domain.search import SearchDocument
from app.domain.sentiment import SentimentResult
from app.domain.seo_answer import SeoAnswer, answer_from_dict

# Version of the report calculation, independent of the snapshot comparison key.
# Bump when changing the persisted aggregate structure or formulas.
SUMMARY_METRIC_VERSION = "project-metrics-v2"


class MeasurementRepository(ProjectStorage):
    @staticmethod
    def require(db: database.Connection, id: str) -> database.Row:
        lock = " FOR UPDATE" if db.writing else ""
        row = db.execute(
            "SELECT * FROM project_measurements WHERE id=?" + lock, (id,)
        ).fetchone()
        if row is None:
            raise RunNotFound("Замер не найден")
        return row

    @classmethod
    def active(cls, db: database.Connection, id: str) -> bool:
        return cls.require(db, id)["status"] == "running"

    def create(self, project_id: str, snapshot: MeasurementSnapshot, estimate: Estimate,
               status: str = "running") -> str:
        if status not in ("running", "queued"):
            raise ValidationError("Неизвестное начальное состояние замера")
        id = str(uuid4())
        try:
            with self.connection(True) as db:
                if not db.execute(
                    "SELECT 1 FROM projects WHERE id=? FOR UPDATE", (project_id,)
                ).fetchone():
                    raise RunNotFound("Проект не найден")
                if db.execute(
                    "SELECT 1 FROM project_measurements WHERE project_id=? AND status IN ('queued','running')",
                    (project_id,),
                ).fetchone():
                    raise RunConflict("Замер проекта уже выполняется")
                require_budget(db, project_id)
                self.insert_rows(db, id, project_id, snapshot, estimate, status)
        except database.IntegrityError as exc:
            raise RunConflict("Замер проекта уже выполняется") from exc
        return id

    @staticmethod
    def insert_rows(db: database.Connection, id: str, project_id: str,
                    snapshot: MeasurementSnapshot, estimate: Estimate, status: str) -> None:
        """Insert a measurement and its pending rows in the caller’s transaction."""
        db.execute(
            "INSERT INTO project_measurements VALUES(?,?,?,?,?,?,?,?)",
            (
                id,
                project_id,
                encode(snapshot),
                comparison_key(snapshot),
                encode(estimate),
                status,
                stamp(),
                None,
            ),
        )
        for i, _ in enumerate(snapshot["project"]["queries"]):
            for c in snapshot["connections"]:
                db.execute(
                    "INSERT INTO project_model_rows(measurement_id,query_index,connection_id) VALUES(?,?,?)",
                    (id, i, c["connection_id"]),
                )
            if snapshot["project"]["yandex_enabled"]:
                db.execute(
                    "INSERT INTO project_search_rows(measurement_id,query_index) VALUES(?,?)",
                    (id, i),
                )

    def mark_sent(self, id: str, kind: str, row_key: tuple[int, str] | int) -> bool:
        with self.connection(True) as db:
            if not self.active(db, id):
                return False
            if kind == "model":
                return bool(
                    db.execute(
                        "UPDATE project_model_rows SET status='sent' WHERE measurement_id=? AND query_index=? AND connection_id=? AND status='pending'",
                        (id, *row_key),
                    ).rowcount
                )
            if kind == "sentiment":
                return bool(
                    db.execute(
                        "UPDATE project_model_rows SET sentiment_status='sent' WHERE measurement_id=? AND query_index=? AND connection_id=? AND sentiment_status='pending'",
                        (id, *row_key),
                    ).rowcount
                )
            return bool(
                db.execute(
                    "UPDATE project_search_rows SET status='sent' WHERE measurement_id=? AND query_index=? AND status='pending'",
                    (id, row_key),
                ).rowcount
            )

    def save_answer(
        self,
        id: str,
        row_key: tuple[int, str],
        answer: SeoAnswer | None,
        error: str | None = None,
    ) -> bool:
        with self.connection(True) as db:
            if not self.active(db, id):
                return False
            p = json.loads(self.require(db, id)["snapshot_json"])["project"]
            if answer is not None:
                value = asdict(answer)
                answer_from_dict(value)
                name = mentions_project_brand(answer.text, p)
                host = mentions_project_domain(answer.text, p)
            else:
                value, name, host = None, False, False
            return bool(
                db.execute(
                    """UPDATE project_model_rows SET status=?,evidence_json=?,brand_mentioned=?,domain_mentioned=?,sentiment_status=?,error=?
                WHERE measurement_id=? AND query_index=? AND connection_id=? AND status IN ('pending','sent')""",
                    (
                        "success" if answer is not None else "error",
                        encode(value) if value else None,
                        name,
                        host,
                        "pending" if name else "not_applicable",
                        error,
                        id,
                        *row_key,
                    ),
                ).rowcount
            )

    def save_sentiment(
        self,
        id: str,
        row_key: tuple[int, str],
        result: SentimentResult | None,
        error: str | None = None,
    ) -> bool:
        with self.connection(True) as db:
            if not self.active(db, id):
                return False
            return bool(
                db.execute(
                    """UPDATE project_model_rows SET sentiment_status=?,sentiment_json=?,sentiment_error=?
                WHERE measurement_id=? AND query_index=? AND connection_id=? AND sentiment_status IN ('pending','sent')""",
                    (
                        "completed" if result else "unknown",
                        encode(asdict(result)) if result else None,
                        error,
                        id,
                        *row_key,
                    ),
                ).rowcount
            )

    def save_search_operation(self, id: str, query_index: int, operation_id: str) -> bool:
        with self.connection(True) as db:
            if not self.active(db, id):
                return False
            return bool(
                db.execute(
                    "UPDATE project_search_rows SET status='waiting',operation_id=? WHERE measurement_id=? AND query_index=? AND status='sent'",
                    (operation_id, id, query_index),
                ).rowcount
            )

    def save_search_result(
        self,
        id: str,
        query_index: int,
        documents: Iterable[SearchDocument] | None,
        error: str | None = None,
    ) -> bool:
        with self.connection(True) as db:
            if not self.active(db, id):
                return False
            return bool(
                db.execute(
                    """UPDATE project_search_rows SET status=?,documents_json=?,error=? WHERE measurement_id=? AND query_index=? AND status IN ('pending','sent','waiting')""",
                    (
                        "success" if documents is not None else "error",
                        encode([asdict(d) for d in documents])
                        if documents is not None
                        else None,
                        error,
                        id,
                        query_index,
                    ),
                ).rowcount
            )

    @staticmethod
    def _stop_rows(db: database.Connection, id: str, status: str) -> None:
        db.execute(
            "UPDATE project_model_rows SET status=? WHERE measurement_id=? AND status IN ('pending','sent')",
            (status, id),
        )
        db.execute(
            "UPDATE project_model_rows SET sentiment_status=? WHERE measurement_id=? AND sentiment_status IN ('pending','sent')",
            (status, id),
        )
        db.execute(
            "UPDATE project_search_rows SET status=? WHERE measurement_id=? AND status IN ('pending','sent','waiting')",
            (status, id),
        )

    def finish(self, id: str, status: str) -> None:
        if status not in ("completed", "failed", "cancelled", "interrupted"):
            raise ValidationError("Неизвестное состояние замера")
        with self.connection(True) as db:
            current = self.require(db, id)["status"]
            if current == "running" or (current == "queued" and status != "completed"):
                self._stop_rows(
                    db,
                    id,
                    "interrupted" if status in ("completed", "failed") else status,
                )
                db.execute(
                    "UPDATE project_measurements SET status=?,finished_at=? WHERE id=?",
                    (status, stamp(), id),
                )
                if status == "completed":
                    # The measurement row is locked until both the terminal state
                    # and the derived report are committed together.
                    row = self.require(db, id)
                    self._store_summary(db, row)

    def cancel(self, id: str) -> MeasurementReport:
        self.finish(id, "cancelled")
        return self.get(id)

    def acquire_engine_lock(self) -> database.Connection:
        """One engine per database schema; use a dedicated, unpooled session."""
        db = database.connect(self.dsn, autocommit=True)
        try:
            row = db.execute(
                "SELECT pg_try_advisory_lock(730281, hashtext(current_schema()::text)) AS acquired"
            ).fetchone()
            if row is None or not row["acquired"]:
                raise RunConflict("Другой процесс движка замеров уже запущен")
        except BaseException:
            db.close()
            raise
        return db

    def requeue_running(self) -> None:
        """Called only under exclusive engine ownership, without changing row states."""
        with self.connection(True) as db:
            db.execute("UPDATE project_measurements SET status='queued' WHERE status='running'")

    def recovery_ids(self) -> list[str]:
        with self.connection() as db:
            return [row["id"] for row in db.execute(
                "SELECT id FROM project_measurements WHERE status IN ('queued','running') "
                "ORDER BY CASE WHEN status='running' THEN 0 ELSE 1 END,created_at,id"
            ).fetchall()]

    def prepare_recovery(self, id: str) -> RecoveryPlan | None:
        """Claim queued work and recover; never reset sent work to pending."""
        message = "Результат отправленного запроса неизвестен после перезапуска"
        with self.connection(True) as db:
            row = self.require(db, id)
            if row["status"] not in ("running", "queued"):
                return None
            if row["status"] == "queued":
                db.execute("UPDATE project_measurements SET status='running' WHERE id=?", (id,))
            db.execute(
                "UPDATE project_model_rows SET status='error', error=? "
                "WHERE measurement_id=? AND status='sent'", (message, id),
            )
            db.execute(
                "UPDATE project_model_rows SET sentiment_status='unknown', sentiment_error=? "
                "WHERE measurement_id=? AND sentiment_status='sent'", (message, id),
            )
            db.execute(
                "UPDATE project_search_rows SET status='error', error=? "
                "WHERE measurement_id=? AND (status='sent' OR "
                "(status='waiting' AND (operation_id IS NULL OR operation_id='')))",
                (message, id),
            )
            models = db.execute(
                "SELECT query_index,connection_id,status,sentiment_status,evidence_json "
                "FROM project_model_rows WHERE measurement_id=? AND "
                "(status='pending' OR (status='success' AND sentiment_status='pending'))",
                (id,),
            ).fetchall()
            searches = db.execute(
                "SELECT query_index,status,operation_id FROM project_search_rows "
                "WHERE measurement_id=? AND status IN ('pending','waiting')", (id,),
            ).fetchall()
            return RecoveryPlan(
                snapshot=cast(MeasurementSnapshot, json.loads(row["snapshot_json"])),
                pending_models=frozenset((r["query_index"], r["connection_id"])
                                         for r in models if r["status"] == "pending"),
                pending_sentiments={
                    (r["query_index"], r["connection_id"]):
                    answer_from_dict(json.loads(r["evidence_json"])).text
                    for r in models if r["status"] == "success"
                },
                pending_search={r["query_index"]: r["operation_id"] if r["status"] == "waiting" else None
                                for r in searches},
            )

    @staticmethod
    def model_row(row: database.Row, snapshot: MeasurementSnapshot) -> ModelReportRow:
        evidence = json.loads(row["evidence_json"]) if row["evidence_json"] else None
        if evidence:
            answer_from_dict(evidence)
        query = snapshot["project"]["queries"][row["query_index"]]
        c = next(
            c
            for c in snapshot["connections"]
            if c["connection_id"] == row["connection_id"]
        )
        return {
            "query_index": row["query_index"],
            "connection_id": row["connection_id"],
            "query": query["text"],
            "category": query.get("category"),
            "group": query.get("group"),
            "provider_name": c["name"],
            "status": row["status"],
            "answer": evidence["text"] if evidence else None,
            "evidence": evidence,
            "brand_mentioned": bool(row["brand_mentioned"]),
            "domain_mentioned": bool(row["domain_mentioned"]),
            "sentiment_status": row["sentiment_status"],
            "sentiment": json.loads(row["sentiment_json"])
            if row["sentiment_json"]
            else None,
            "error": row["error"],
            "sentiment_error": row["sentiment_error"],
            "answer_mode": evidence["answer_mode"] if evidence else c["answer_mode"],
            "citations": evidence["citations"] if evidence else [],
            "search_status": evidence["search_status"] if evidence else None,
            "search_calls": evidence["search_calls"] if evidence else None,
            "search_queries": evidence.get("search_queries", []) if evidence else [],
            "search_results": evidence["search_results"] if evidence else [],
        }

    @staticmethod
    def search_row(row: database.Row, snapshot: MeasurementSnapshot) -> SearchReportRow:
        return {
            "query_index": row["query_index"],
            "query": snapshot["project"]["queries"][row["query_index"]]["text"],
            "status": row["status"],
            "documents": json.loads(row["documents_json"])
            if row["documents_json"]
            else [],
            "error": row["error"],
        }

    def _snapshot(self, db: database.Connection, row: database.Row) -> MeasurementDraft:
        if row["status"] == "completed":
            cached = db.execute(
                "SELECT aggregates FROM measurement_summaries WHERE measurement_id=? AND metric_version=?",
                (row["id"], SUMMARY_METRIC_VERSION),
            ).fetchone()
            if cached is not None:
                return self._snapshot_from_aggregates(row, cached["aggregates"])
        return self._compute_snapshot(db, row)

    def _compute_snapshot(self, db: database.Connection, row: database.Row) -> MeasurementDraft:
        models = db.execute(
            "SELECT * FROM project_model_rows WHERE measurement_id=? ORDER BY query_index,connection_id",
            (row["id"],),
        )
        searches = db.execute(
            "SELECT * FROM project_search_rows WHERE measurement_id=? ORDER BY query_index",
            (row["id"],),
        )
        return self._build_snapshot(row, models, searches)

    def _build_snapshot(
        self,
        row: database.Row,
        model_rows: Iterable[database.Row],
        search_rows: Iterable[database.Row],
    ) -> MeasurementDraft:
        from app.domain.measurement_report import build_measurement_report

        snapshot = cast(MeasurementSnapshot, json.loads(row["snapshot_json"]))
        models = [self.model_row(r, snapshot) for r in model_rows]
        searches = [self.search_row(r, snapshot) for r in search_rows]
        aggregates = build_measurement_report(snapshot, models, searches)
        return self._snapshot_from_aggregates(row, aggregates, snapshot)

    @staticmethod
    def _snapshot_from_aggregates(
        row: database.Row,
        aggregates: Aggregates,
        snapshot: MeasurementSnapshot | None = None,
    ) -> MeasurementDraft:
        if snapshot is None:
            snapshot = cast(MeasurementSnapshot, json.loads(row["snapshot_json"]))
        return {
            "id": row["id"],
            "project_id": row["project_id"],
            "series_key": row["comparison_key"],
            "snapshot": snapshot,
            "status": row["status"],
            "created_at": row["created_at"],
            "finished_at": row["finished_at"],
            "estimate": json.loads(row["estimate_json"]),
            "incomplete": aggregates["successful"] != aggregates["planned"]
            or aggregates["search_errors"] > 0,
            "progress": aggregates["progress"],
            "aggregates": aggregates,
            "comparison": None,
        }

    def _store_summary(self, db: database.Connection, row: database.Row) -> None:
        aggregates = self._compute_snapshot(db, row)["aggregates"]
        db.execute(
            """INSERT INTO measurement_summaries (measurement_id,metric_version,aggregates)
               VALUES(?,?,CAST(? AS jsonb))
               ON CONFLICT (measurement_id) DO UPDATE SET
                   metric_version=EXCLUDED.metric_version,
                   aggregates=EXCLUDED.aggregates, created_at=now()""",
            (row["id"], SUMMARY_METRIC_VERSION, encode(aggregates)),
        )

    def backfill_summaries(self, batch_size: int = 20) -> int:
        """Rebuild missing or obsolete summaries from saved rows, in one batch.

        Lock each measurement against deletion while computing its report.
        No external calls, and an unsuccessful batch is rolled back.
        """
        if not 1 <= batch_size <= 100:
            raise ValidationError("Некорректный размер пакета агрегатов")
        with self.connection(True) as db:
            rows = db.execute(
                """SELECT m.* FROM project_measurements m
                   WHERE m.status='completed' AND NOT EXISTS (
                       SELECT 1 FROM measurement_summaries s
                       WHERE s.measurement_id=m.id AND s.metric_version=?
                   ) ORDER BY m.created_at,m.id LIMIT ? FOR UPDATE OF m""",
                (SUMMARY_METRIC_VERSION, batch_size),
            ).fetchall()
            for row in rows:
                self._store_summary(db, row)
            return len(rows)

    def progress(self, id: str) -> MeasurementProgress:
        """Read status and counters in one SQL snapshot, without evidence JSON."""
        with self.connection() as db:
            row = db.execute(
                """SELECT m.id,m.status,
                          models.model_done,models.model_total,
                          models.sentiment_done,models.sentiment_total,
                          searches.search_done,searches.search_total
                   FROM project_measurements m
                   CROSS JOIN LATERAL (
                       SELECT count(*) FILTER (WHERE status IN
                                  ('success','error','cancelled','interrupted')) AS model_done,
                              count(*) AS model_total,
                              count(*) FILTER (WHERE sentiment_status IN
                                  ('completed','unknown')) AS sentiment_done,
                              count(*) FILTER (WHERE status='success' AND
                                  brand_mentioned=1) AS sentiment_total
                       FROM project_model_rows WHERE measurement_id=m.id
                   ) models
                   CROSS JOIN LATERAL (
                       SELECT count(*) FILTER (WHERE status IN
                                  ('success','error','cancelled','interrupted')) AS search_done,
                              count(*) AS search_total
                       FROM project_search_rows WHERE measurement_id=m.id
                   ) searches
                   WHERE m.id=?""",
                (id,),
            ).fetchone()
        if row is None:
            raise RunNotFound("Замер не найден")
        return {
            "id": row["id"],
            "status": row["status"],
            "progress": {
                "model_done": row["model_done"],
                "model_total": row["model_total"],
                "sentiment_done": row["sentiment_done"],
                "sentiment_total": row["sentiment_total"],
                "search_done": row["search_done"],
                "search_total": row["search_total"],
            },
        }

    def get(self, id: str) -> MeasurementReport:
        with self.connection() as db:
            return self._get(db, id)

    def _get(self, db: database.Connection, id: str) -> MeasurementReport:
        """One measurement with its comparison, on the caller's connection.

        The history page builds a whole page of these, so the read takes the
        connection it is given instead of opening one per row.
        """
        row = self.require(db, id)
        result = self._snapshot(db, row)
        previous = db.execute(
            "SELECT * FROM project_measurements WHERE project_id=? AND comparison_key=? AND status='completed' AND (created_at,id)<(?,?) ORDER BY created_at DESC,id DESC LIMIT 1",
            (row["project_id"], row["comparison_key"], row["created_at"], id),
        ).fetchone()
        return self._with_comparison(
            result, self._snapshot(db, previous) if previous else None
        )

    @staticmethod
    def _with_comparison(
        result: MeasurementDraft,
        previous: MeasurementDraft | None,
    ) -> MeasurementReport:
        from app.domain.measurement_report import compare_measurements

        comparison = compare_measurements(result, previous)
        if previous:
            comparison["previous_id"] = previous["id"]
        return {**result, "comparison": comparison}

    def dashboard_measurements(
        self,
        project_ids: Sequence[str],
    ) -> dict[str, dict[str, MeasurementReport]]:
        """Load the latest completed and running reports for a page of projects.

        Preserve the full report contract and comparison identity. The number
        of SQL statements does not grow with the number of projects.
        """
        if not project_ids:
            return {}
        with self.connection() as db:
            selected = db.execute(
                """WITH selected AS (
                    SELECT DISTINCT ON (project_id,status) *
                    FROM project_measurements
                    WHERE project_id=ANY(?) AND status IN ('completed','running','queued')
                    ORDER BY project_id,status,created_at DESC,id DESC
                )
                SELECT selected.*, previous.id AS previous_id, s.aggregates AS cached_aggregates
                FROM selected
                LEFT JOIN measurement_summaries s ON s.measurement_id=selected.id
                    AND s.metric_version=? AND selected.status='completed'
                LEFT JOIN LATERAL (
                    SELECT id FROM project_measurements
                    WHERE project_id=selected.project_id
                      AND comparison_key=selected.comparison_key
                      AND status='completed'
                      AND (created_at,id)<(selected.created_at,selected.id)
                    ORDER BY created_at DESC,id DESC LIMIT 1
                ) previous ON TRUE""",
                (list(project_ids), SUMMARY_METRIC_VERSION),
            ).fetchall()
            reports = self._reports_for_rows(db, selected)
            result: dict[str, dict[str, MeasurementReport]] = {}
            for report in reports:
                result.setdefault(report["project_id"], {})[report["status"]] = report
            return result

    def _reports_for_rows(
        self,
        db: database.Connection,
        selected: Sequence[database.Row],
    ) -> list[MeasurementReport]:
        """Build reports and their comparisons in batches on one connection.

        Each selected row supplies its current-version cache and the ID of its
        preceding compatible completed measurement. Only cache misses require
        reading evidence. The number of statements is independent of page size.
        """
        if not selected:
            return []
        rows = {row["id"]: row for row in selected}
        previous_ids = sorted(
            {
                row["previous_id"]
                for row in selected
                if row["previous_id"] and row["previous_id"] not in rows
            }
        )
        if previous_ids:
            rows.update(
                {
                    row["id"]: row
                    for row in db.execute(
                        """SELECT m.*, s.aggregates AS cached_aggregates
                           FROM project_measurements m
                           LEFT JOIN measurement_summaries s ON s.measurement_id=m.id
                               AND s.metric_version=? AND m.status='completed'
                           WHERE m.id=ANY(?)""",
                        (SUMMARY_METRIC_VERSION, previous_ids),
                    )
                }
            )
        model_rows: dict[str, list[database.Row]] = defaultdict(list)
        search_rows: dict[str, list[database.Row]] = defaultdict(list)
        ids = [id for id, row in rows.items() if row["cached_aggregates"] is None]
        if ids:
            for row in db.execute(
                "SELECT * FROM project_model_rows WHERE measurement_id=ANY(?) ORDER BY measurement_id,query_index,connection_id",
                (ids,),
            ):
                model_rows[row["measurement_id"]].append(row)
            for row in db.execute(
                "SELECT * FROM project_search_rows WHERE measurement_id=ANY(?) ORDER BY measurement_id,query_index",
                (ids,),
            ):
                search_rows[row["measurement_id"]].append(row)
        snapshots = {
            id: self._snapshot_from_aggregates(row, row["cached_aggregates"])
            if row["cached_aggregates"] is not None
            else self._build_snapshot(row, model_rows[id], search_rows[id])
            for id, row in rows.items()
        }
        # Do not attach comparison data to the shared source snapshots.
        return [
            self._with_comparison(
                snapshots[row["id"]], snapshots.get(row["previous_id"])
            )
            for row in selected
        ]

    def list_page(
        self,
        project_id: str,
        cursor: str | None = None,
        limit: int = 20,
    ) -> Page[MeasurementReport]:
        if not 1 <= limit <= 100:
            raise ValidationError("Некорректный размер страницы")
        args = [project_id]
        where = ""
        if cursor:
            value = cursor_decode(cursor)
            if (
                not isinstance(value, list)
                or len(value) != 2
                or any(not isinstance(x, str) for x in value)
            ):
                raise ValidationError("Некорректная страница истории")
            where = "AND (created_at,id)<(?,?)"
            args.extend(value)
        with self.connection() as db:
            rows = db.execute(
                f"""WITH selected AS (
                    SELECT * FROM project_measurements
                    WHERE project_id=? {where}
                    ORDER BY created_at DESC,id DESC LIMIT ?
                )
                SELECT selected.*, previous.id AS previous_id, s.aggregates AS cached_aggregates
                FROM selected
                LEFT JOIN measurement_summaries s ON s.measurement_id=selected.id
                    AND s.metric_version=? AND selected.status='completed'
                LEFT JOIN LATERAL (
                    SELECT id FROM project_measurements
                    WHERE project_id=selected.project_id
                      AND comparison_key=selected.comparison_key
                      AND status='completed'
                      AND (created_at,id)<(selected.created_at,selected.id)
                    ORDER BY created_at DESC,id DESC LIMIT 1
                ) previous ON TRUE
                ORDER BY selected.created_at DESC,selected.id DESC""",
                (*args, limit + 1, SUMMARY_METRIC_VERSION),
            ).fetchall()
            items = self._reports_for_rows(db, rows[:limit])
        return {
            "items": items,
            "cursor": cursor_encode([items[-1]["created_at"], items[-1]["id"]])
            if len(rows) > limit
            else None,
        }

    def rows_page(
        self,
        id: str,
        kind: str,
        cursor: str | None = None,
        limit: int = 50,
    ) -> RowsPage:
        if kind not in ("model", "search") or not 1 <= limit <= 100:
            raise ValidationError("Некорректная детализация замера")
        offset = cursor_decode(cursor) if cursor else 0
        if type(offset) is not int or offset < 0:
            raise ValidationError("Некорректная страница результатов")
        table = "project_model_rows" if kind == "model" else "project_search_rows"
        order = "query_index,connection_id" if kind == "model" else "query_index"
        with self.connection() as db:
            snapshot = cast(MeasurementSnapshot, json.loads(self.require(db, id)["snapshot_json"]))
            rows = db.execute(
                f"SELECT * FROM {table} WHERE measurement_id=? ORDER BY {order} LIMIT ? OFFSET ?",
                (id, limit + 1, offset),
            ).fetchall()
            items: list[ModelReportRow | SearchReportRow] = [
                (self.model_row if kind == "model" else self.search_row)(r, snapshot)
                for r in rows[:limit]
            ]
        return {
            "kind": kind,
            "items": items,
            "cursor": cursor_encode(offset + limit) if len(rows) > limit else None,
        }

    def delete(self, id: str) -> None:
        with self.connection(True) as db:
            if self.require(db, id)["status"] in ("running", "queued"):
                raise RunConflict("Сначала отмените или завершите замер")
            db.execute("DELETE FROM project_measurements WHERE id=?", (id,))
