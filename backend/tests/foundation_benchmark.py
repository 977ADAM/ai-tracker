"""Opt-in Foundation migration and read benchmark. No provider or HTTP calls."""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from app.core import database
from app.db.project_storage import encode
from app.db.projects import ProjectRepository
from app.domain.projects import comparison_key, normalize_project
from app.domain.seo_answer import SeoAnswer
from tests.legacy.explain_read_queries import collect_plans
from tests.legacy.measurement_repository import (
    SUMMARY_METRIC_VERSION,
    MeasurementRepository,
)
from tests.legacy.project_service import ProjectService

ROOT = Path(__file__).resolve().parents[1]
OLD_REVISION = "0002_drop_legacy_runs"


def schema_url(url: str, schema: str) -> str:
    parts = urlsplit(url)
    if parts.scheme not in {"postgresql", "postgres"} or not parts.path.strip("/"):
        raise ValueError("An explicit PostgreSQL test database URL is required")
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    if any(key.lower() in {"options", "service", "dbname"} for key, _ in pairs):
        raise ValueError("Use a direct test database URL without options/service/dbname")
    return urlunsplit(parts._replace(query=urlencode([*pairs, ("options", f"-csearch_path={schema}")])))


@contextmanager
def temporary_schema(url: str) -> Iterator[str]:
    name = f"fnd010_{uuid4().hex}"
    dsn = schema_url(url, name)
    with database.connect(url, autocommit=True) as admin:
        admin.execute(f'CREATE SCHEMA "{name}"')
        try:
            with database.connect(dsn) as db:
                if db.execute("SELECT current_schema()").fetchone()[0] != name:
                    raise RuntimeError("Wrong test schema; refusing to run")
            yield dsn
        finally:
            database.close_pools()
            admin.execute(f'DROP SCHEMA "{name}" CASCADE')


def migrate(dsn: str, direction: str, revision: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", direction, revision],
        cwd=ROOT,
        env={**os.environ, "AI_TRACKER_DATABASE_URL": dsn},
        check=True,
        stdout=sys.stderr,
    )


def seed(dsn: str, projects: int, measurements: int, prompts: int, models: int) -> None:
    ids = [f"m{i}" for i in range(1, models + 1)]
    project = normalize_project({
        "name": "Synthetic project", "brand": "Synthetic Brand",
        "site_url": "https://example.com", "competitors": [],
        "queries": [{"text": f"Synthetic query {i}"} for i in range(prompts)],
        "connection_ids": ids, "yandex_enabled": False,
    })
    snapshot = {
        "project": project,
        "connections": [{"connection_id": i, "name": i, "kind": "openai",
                         "endpoint": "https://example.com/api", "model": i,
                         "answer_mode": "text", "thinking_disabled": False} for i in ids],
        "classifier": {"endpoint": "https://example.com/api", "model": "judge",
                       "prompt_version": "sentiment-v2"},
        "yandex": None, "metric_version": "project-metrics-v1",
    }
    alternative = {**snapshot, "classifier": {**snapshot["classifier"], "model": "judge-other"}}
    estimate = {"model_calls": prompts * models, "sentiment_calls": prompts * models, "search_calls": 0}
    evidence = encode(asdict(SeoAnswer("Synthetic Brand is an example. " * 20,
                                       "text", "not_requested", (), (), "synthetic", None)))
    with database.connect(dsn) as db:
        db.execute("""INSERT INTO projects(id,input_json,created_at,updated_at)
            SELECT 'p'||i, ?, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'
            FROM generate_series(1,?) AS p(i)""", (encode(project), projects))
        db.execute("""INSERT INTO project_measurements
            (id,project_id,snapshot_json,comparison_key,estimate_json,status,created_at,finished_at)
            SELECT p.id||'-'||n, p.id, CASE WHEN n % 2 = 0 THEN ? ELSE ? END,
                CASE WHEN n % 2 = 0 THEN ? ELSE ? END, ?, 'completed',
                to_char(timestamp '2026-01-01' + n * interval '1 day','YYYY-MM-DD')||'T00:00:00+00:00',
                to_char(timestamp '2026-01-01' + n * interval '1 day','YYYY-MM-DD')||'T00:01:00+00:00'
            FROM projects p CROSS JOIN generate_series(1,?) AS g(n)""",
            (encode(snapshot), encode(alternative), comparison_key(snapshot),
             comparison_key(alternative), encode(estimate), measurements))
        db.execute("""INSERT INTO project_model_rows
            (measurement_id,query_index,connection_id,status,evidence_json,brand_mentioned,sentiment_status,sentiment_json)
            SELECT r.id,q,'m'||m,'success',?,1,'completed',?
            FROM project_measurements r CROSS JOIN generate_series(0,?) AS qs(q)
            CROSS JOIN generate_series(1,?) AS ms(m)""",
            (evidence, encode({"label": "neutral", "evidence": "Synthetic Brand"}), prompts - 1, models))
        db.commit()


def source_fingerprints(dsn: str) -> dict:
    # Compare every source row, not just counts. The digest is for regression
    # detection, not a cryptographic proof. No source values leave the test DB.
    tables = {
        "project_measurements": "id",
        "project_model_rows": "measurement_id,query_index,connection_id",
        "project_search_rows": "measurement_id,query_index",
    }
    with database.connect(dsn) as db:
        fingerprints = {table: dict(db.execute(
            f"SELECT count(*) AS rows, md5(coalesce(string_agg(md5(row_to_json(t)::text),'' "
            f"ORDER BY {order}),'')) AS digest FROM {table} t"
        ).fetchone()) for table, order in tables.items()}
        projects = []
        for row in db.execute("SELECT * FROM projects ORDER BY id").fetchall():
            if "input_json" in row:
                project = dict(row)
                project.update(json.loads(project.pop("input_json")))
            elif "queries" not in row:
                project = ProjectRepository(dsn).get(row["id"])
            else:
                project = ProjectRepository.public(row)
            # Prompt identity metadata did not exist in the source schema.
            project["queries"] = [{k: v for k, v in q.items() if k not in ("id", "revision")}
                                  for q in project["queries"]]
            projects.append(project)
        fingerprints["projects"] = {
            "rows": len(projects),
            "digest": sha256(json.dumps(projects, sort_keys=True).encode()).hexdigest(),
        }
        return fingerprints


def backfill(repo: MeasurementRepository) -> int:
    count = 0
    while batch := repo.backfill_summaries(batch_size=100):
        count += batch
    return count


def verify(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def measure_reads(dsn: str, projects: int, measurements: int, users: int, iterations: int) -> dict:
    repo = MeasurementRepository(dsn)
    service = ProjectService(ProjectRepository(dsn), repo, SimpleNamespace(all=list))

    def user(index: int, loops: int) -> dict[str, list[float]]:
        pid = f"p{index % projects + 1}"
        mid = f"{pid}-{measurements}"
        operations = {
            "dashboard": lambda: service.list_page(),
            "history": lambda: repo.list_page(pid),
            "detail": lambda: repo.get(mid),
            "progress": lambda: repo.progress(mid),
        }
        samples = {name: [] for name in operations}
        for _ in range(loops):
            for name, operation in operations.items():
                started = perf_counter()
                operation()
                samples[name].append((perf_counter() - started) * 1000)
        return samples

    user(0, 1)  # Warm-up, excluded from measurements.
    with ThreadPoolExecutor(max_workers=users) as executor:
        results = list(executor.map(lambda i: user(i, iterations), range(users)))
    output = {}
    for name in results[0]:
        values = sorted(v for result in results for v in result[name])
        output[name] = {"samples": len(values), "median_ms": round(median(values), 3),
                        "p95_ms": round(values[math.ceil(0.95 * len(values)) - 1], 3),
                        "max_ms": round(values[-1], 3)}
    return output


def run(dsn: str, projects: int, measurements: int, prompts: int, models: int, users: int, iterations: int) -> dict:
    migrate(dsn, "upgrade", OLD_REVISION)
    seed(dsn, projects, measurements, prompts, models)
    before = source_fingerprints(dsn)
    migrate(dsn, "upgrade", "0018_prompt_schedule")
    verify(before == source_fingerprints(dsn), "Migration changed source rows")
    repo = MeasurementRepository(dsn)
    mid = f"p1-{measurements}"
    uncached = repo.get(mid)
    history = repo.list_page("p1")
    started = perf_counter()
    count = backfill(repo)
    elapsed = perf_counter() - started
    verify(count == projects * measurements, "Unexpected number of summaries")
    verify(backfill(repo) == 0, "Backfill is not idempotent")
    verify(repo.get(mid) == uncached and repo.list_page("p1") == history, "Cached reports differ")
    verify(before == source_fingerprints(dsn), "Backfill changed source rows")
    if measurements >= 3:
        verify(repo.get(mid)["comparison"].get("previous_id") == f"p1-{measurements - 2}",
               "Incorrect previous compatible measurement")
    with database.connect(dsn) as db:
        total = db.execute("SELECT count(*) FROM measurement_summaries WHERE metric_version=?",
                           (SUMMARY_METRIC_VERSION,)).fetchone()[0]
        verify(total == count, "Missing current summaries")
        # The application's compatibility wrapper skips ANALYZE; use the raw cursor.
        for table in (*before, "measurement_summaries"):
            db.raw.execute(f"ANALYZE {table}")
        db.commit()
    with database.connect(dsn) as db:
        plans = collect_plans(db)
    return {"configuration": {"projects": projects, "measurements_per_project": measurements,
                               "prompts": prompts, "models": models, "users": users,
                               "iterations_per_user": iterations},
            "source_rows": {table: item["rows"] for table, item in before.items()},
            "checks": {"migration_preserved_source": True, "backfill_preserved_source": True,
                       "backfill_idempotent": True, "sample_reports_match": True},
            "summaries": count, "backfill_seconds": round(elapsed, 3),
            "repository_reads": measure_reads(dsn, projects, measurements, users, iterations),
            "sql_diagnostics": plans}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name, default, upper in [("projects", 50, 50), ("measurements", 52, 200),
                                 ("prompts", 20, 20), ("models", 3, 5),
                                 ("users", 5, 5), ("iterations", 10, 100)]:
        parser.add_argument(f"--{name}", type=int, default=default, choices=range(1, upper + 1), metavar=f"1..{upper}")
    args = parser.parse_args()
    url = os.environ.get("AI_TRACKER_TEST_DATABASE_URL", "postgresql://adam977@localhost:5432/ai-tracker")
    if not url:
        parser.error("Set AI_TRACKER_TEST_DATABASE_URL to a dedicated test database (no fallback)")
    with temporary_schema(url) as dsn:
        result = run(dsn, **vars(args))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
