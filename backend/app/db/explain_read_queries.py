"""Read-only FND-007 diagnostics; no application startup or provider calls."""

from __future__ import annotations

import argparse
import json
from typing import Any

from app.core import database
from app.core.config import load_env_file

_EXPLAIN = "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) "


def _explain(db: database.Connection, sql: str, params: tuple[Any, ...]) -> dict:
    # PostgreSQL JSON is decoded by psycopg. Keep plans intact for analysis.
    return db.execute(_EXPLAIN + sql, params).fetchone()[0][0]


def collect_plans(db: database.Connection) -> dict:
    """Explain representative index-sensitive reads from the repositories.

    This must be the first call on a fresh transaction. Queries use real data,
    but only return plans and counts; no answer bodies or provider keys.
    """
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    db.execute("SET LOCAL statement_timeout = '15s'")
    db.execute("SET LOCAL lock_timeout = '2s'")

    indexes = db.execute(
        """SELECT tablename,indexname,indexdef FROM pg_indexes
           WHERE schemaname=current_schema()
             AND tablename IN ('projects','project_measurements',
                 'project_model_rows','project_search_rows','measurement_summaries')
           ORDER BY tablename,indexname"""
    ).fetchall()
    counts = db.execute(
        """SELECT (SELECT count(*) FROM projects) AS projects,
                  (SELECT count(*) FROM project_measurements) AS measurements,
                  (SELECT count(*) FROM project_measurements WHERE status='completed') AS completed"""
    ).fetchone()
    plans = {}
    projects = db.execute(
        "SELECT id,created_at FROM projects ORDER BY created_at DESC,id DESC LIMIT 21"
    ).fetchall()
    plans["projects_first_page"] = _explain(
        db, "SELECT * FROM projects ORDER BY created_at DESC,id DESC LIMIT ?", (21,)
    )
    if projects:
        plans["projects_cursor"] = _explain(
            db,
            "SELECT * FROM projects WHERE (created_at,id)<(?,?) ORDER BY created_at DESC,id DESC LIMIT ?",
            (projects[:20][-1]["created_at"], projects[:20][-1]["id"], 21),
        )
        plans["dashboard_selection"] = _explain(
            db,
            """SELECT DISTINCT ON (project_id,status) * FROM project_measurements
               WHERE project_id=ANY(?) AND status IN ('completed','running','queued')
               ORDER BY project_id,status,created_at DESC,id DESC""",
            ([row["id"] for row in projects[:20]],),
        )
    # Pick a project with a substantial history, not just the newest project.
    sample = db.execute(
        """SELECT project_id FROM project_measurements
           GROUP BY project_id ORDER BY count(*) DESC,project_id LIMIT 1"""
    ).fetchone()
    if sample:
        project_id = sample["project_id"]
        plans["history_first_page"] = _explain(
            db,
            """SELECT * FROM project_measurements WHERE project_id=?
               ORDER BY created_at DESC,id DESC LIMIT ?""",
            (project_id, 21),
        )
        rows = db.execute(
            """SELECT id,created_at FROM project_measurements WHERE project_id=?
               ORDER BY created_at DESC,id DESC LIMIT 21""",
            (project_id,),
        ).fetchall()
        cursor = rows[:20][-1]
        plans["history_cursor"] = _explain(
            db,
            """SELECT * FROM project_measurements WHERE project_id=? AND (created_at,id)<(?,?)
               ORDER BY created_at DESC,id DESC LIMIT ?""",
            (project_id, cursor["created_at"], cursor["id"], 21),
        )
        # Use the latest completed measurement in this project, if available.
        previous_sample = db.execute(
            """SELECT id,project_id,comparison_key,created_at FROM project_measurements
               WHERE project_id=? AND status='completed'
               ORDER BY created_at DESC,id DESC LIMIT 1""",
            (project_id,),
        ).fetchone()
        if previous_sample:
            plans["previous_compatible"] = _explain(
                db,
                """SELECT * FROM project_measurements WHERE project_id=? AND comparison_key=?
                   AND status='completed' AND (created_at,id)<(?,?)
                   ORDER BY created_at DESC,id DESC LIMIT 1""",
                (project_id, previous_sample["comparison_key"],
                 previous_sample["created_at"], previous_sample["id"]),
            )
    return {"counts": counts, "indexes": indexes, "plans": plans}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    load_env_file()
    try:
        with database.connect() as db:
            result = collect_plans(db)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        database.close_pools()


if __name__ == "__main__":
    main()
