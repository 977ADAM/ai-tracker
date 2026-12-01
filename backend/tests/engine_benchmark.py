"""Opt-in engine benchmark: real PostgreSQL, synthetic providers, no paid calls."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import threading
from collections import Counter
from contextlib import contextmanager
from dataclasses import asdict
from time import perf_counter, sleep
from types import SimpleNamespace

from app.domain.projects import normalize_project
from app.domain.search import SearchDocument
from app.domain.sentiment import PROMPT_VERSION, SentimentResult
from app.domain.seo_answer import SeoAnswer, SeoConnectionSnapshot
from app.service.async_database import run_db
from app.service.measurement_limits import MeasurementLimits
from app.service.measurements import MeasurementService

ENDPOINT = "https://example.invalid/api"
BRAND = "Synthetic Brand"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def answer_text(connection, prompt):
    return f"{BRAND} | {connection} | {prompt}"


class Synthetic:
    """Record actual invocation boundaries (not admission or task counts)."""

    def __init__(self, delay, gate_prompt=None):
        self.delay = delay
        self.calls = Counter()
        self.active = Counter()
        self.peaks = Counter()
        self.lock = threading.Lock()
        self.gate_prompt = gate_prompt
        self.entered = threading.Event()
        self.release = threading.Event()

    @contextmanager
    def call(self, kind, key, connection=None):
        buckets = [kind] + ([f"model:{connection}"] if connection else [])
        if kind.startswith("search_"):
            buckets.append("search")
        with self.lock:
            self.calls[kind, key] += 1
            for bucket in buckets:
                self.active[bucket] += 1
                self.peaks[bucket] = max(self.peaks[bucket], self.active[bucket])
        try:
            yield
        finally:
            with self.lock:
                for bucket in buckets:
                    self.active[bucket] -= 1

    def provider(self, saved, _key):
        fixture = self
        connection = saved.connection_id

        class Provider:
            def answer(self, prompt):
                with fixture.call("model", (connection, prompt), connection):
                    if prompt == fixture.gate_prompt:
                        fixture.entered.set()
                        require(fixture.release.wait(60), "Synthetic gate expired")
                    sleep(fixture.delay)
                    return SeoAnswer(answer_text(connection, prompt), "text", "not_requested",
                                     (), (), connection, None)

            def close(self):
                pass

        return Provider()

    def classifier_client(self):
        async def complete(_system, payload):
            answer = json.loads(payload)["answer"]
            with self.call("sentiment", answer):
                await asyncio.sleep(self.delay / 4)
                return json.dumps({"label": "neutral", "evidence": BRAND})

        return SimpleNamespace(endpoint=ENDPOINT, model="judge", complete=complete)

    async def submit(self, prompt, _region):
        with self.call("search_submit", prompt):
            await asyncio.sleep(self.delay / 4)
            return prompt

    async def result(self, operation):
        with self.call("search_poll", operation):
            await asyncio.sleep(self.delay / 4)
            return (SearchDocument("https://example.com", "Synthetic result"),)

    def stats(self):
        require(not any(self.active.values()), "External call still active")
        require(all(count == 1 for count in self.calls.values()), "Duplicate external call")
        return {
            "calls": dict(Counter(kind for kind, _ in self.calls)),
            "peak_model": self.peaks["model"],
            "peak_per_connection": max((value for key, value in self.peaks.items()
                                        if key.startswith("model:")), default=0),
            "peak_sentiment": self.peaks["sentiment"],
            "peak_search": self.peaks["search"],
            "peak_search_submit": self.peaks["search_submit"],
            "peak_search_poll": self.peaks["search_poll"],
        }


class ObservedService(MeasurementService):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.claimed = []
        self.peak_active = 0

    def _schedule(self, id, providers, classifier, gateway, *, recovery=None):
        super()._schedule(id, providers, classifier, gateway, recovery=recovery)
        self.claimed.append(id)
        self.peak_active = max(self.peak_active, len(self.tasks))


def make_service(repo, projects, fixture, *, parallel, active, global_models, per_connection,
                 sentiment, search, usage=None):
    connections = SimpleNamespace(
        require=lambda id: SimpleNamespace(id=id, name=id, kind="openai", endpoint=ENDPOINT,
                                          model=id, answer_mode="text", thinking_disabled=False),
        api_key=lambda _id: "synthetic-not-a-secret",
    )
    seo = SimpleNamespace(build_client=fixture.classifier_client)
    search_settings = SimpleNamespace(public=dict, gateway_snapshot=lambda: fixture,
                                      enabled=lambda: True)
    return ObservedService(repo, projects, connections, seo, search_settings, fixture.provider,
                           parallel_models=parallel, max_active=active, usage=usage,
                           limits=MeasurementLimits(models=global_models, per_connection=per_connection,
                                                    sentiment=sentiment, search=search))


def snapshot(prefix, prompts, models):
    connections = [f"m{i}" for i in range(models)]
    project = normalize_project({"name": prefix, "brand": BRAND, "site_url": "https://example.com",
                                 "queries": [{"text": f"{prefix}-q{i}"} for i in range(prompts)],
                                 "connection_ids": connections, "yandex_enabled": True})
    return {"project": project,
            "connections": [asdict(SeoConnectionSnapshot(id, id, "openai", ENDPOINT, id, "text", False))
                            for id in connections],
            "classifier": {"endpoint": ENDPOINT, "model": "judge", "prompt_version": PROMPT_VERSION},
            "yandex": {"region": project["yandex_region"], "mode": "async"},
            "metric_version": "project-metrics-v2"}


def seed(repo, projects, prefix, prompts, models, count):
    ids, expected = [], Counter()
    for i in range(count):
        saved = snapshot(f"{prefix}-p{i}", prompts, models)
        project = projects.create(saved["project"])
        ids.append(repo.create(project["id"], saved,
                               {"model_calls": prompts * models, "sentiment_calls": prompts * models,
                                "search_calls": prompts}, "queued"))
        for query in saved["project"]["queries"]:
            text = query["text"]
            expected["search_submit", text] = expected["search_poll", text] = 1
            for connection in saved["project"]["connection_ids"]:
                expected["model", (connection, text)] = 1
                expected["sentiment", answer_text(connection, text)] = 1
    return ids, expected


def states(dsn, ids):
    from app.core import database

    with database.connect(dsn) as db:
        return {row["id"]: row["status"] for row in db.execute(
            "SELECT id,status FROM project_measurements WHERE id=ANY(?)", (ids,)).fetchall()}


def stored_counts(dsn, ids):
    from app.core import database

    with database.connect(dsn) as db:
        model = db.execute("""SELECT count(*) AS total,
            count(*) FILTER (WHERE status='success') AS answers,
            count(*) FILTER (WHERE sentiment_status='completed') AS sentiments
            FROM project_model_rows WHERE measurement_id=ANY(?)""", (ids,)).fetchone()
        search = db.execute("""SELECT count(*) AS total,
            count(*) FILTER (WHERE status='success') AS successful
            FROM project_search_rows WHERE measurement_id=ANY(?)""", (ids,)).fetchone()
        summaries = db.execute("SELECT count(*) FROM measurement_summaries WHERE measurement_id=ANY(?)",
                               (ids,)).fetchone()[0]
    return {"model_rows": model["total"], "answers": model["answers"],
            "sentiments": model["sentiments"], "search_rows": search["total"],
            "search_success": search["successful"], "summaries": summaries}


async def until(predicate, timeout):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.005)


async def wait_terminal(dsn, ids, timeout):
    async with asyncio.timeout(timeout):
        while True:
            result = await run_db(states, dsn, ids)
            if len(result) == len(ids) and all(status not in ("queued", "running") for status in result.values()):
                return result
            await asyncio.sleep(0.05)


async def batch(dsn, repo, projects, args, *, sequential):
    name = "sequential" if sequential else "parallel"
    caps = {
        "parallel": 1,
        "active": 1,
        "global_models": 1,
        "per_connection": 1,
        "sentiment": 1,
        "search": 1,
    } if sequential else {
        "parallel": 3,
        "active": 3,
        "global_models": 5,
        "per_connection": 2,
        "sentiment": 3,
        "search": 2,
    }
    ids, expected = await run_db(seed, repo, projects, name, args.prompts, args.models, args.projects)
    fifo = await run_db(repo.recovery_ids)
    fixture = Synthetic(args.delay_ms / 1000)
    service = make_service(repo, projects, fixture, **caps)
    started = perf_counter()
    try:
        await service.startup()
        result = await wait_terminal(dsn, ids, args.timeout)
        await until(lambda: not service.tasks, args.timeout)
        elapsed = perf_counter() - started
    finally:
        await service.close()
    require(all(status == "completed" for status in result.values()), f"{name}: failed measurement")
    require(service.claimed == fifo, f"{name}: FIFO violation")
    require(fixture.calls == expected, f"{name}: unexpected or missing external calls")
    counts = await run_db(stored_counts, dsn, ids)
    model_count, search_count = args.projects * args.prompts * args.models, args.projects * args.prompts
    require(
        counts == {
            "model_rows": model_count,
            "answers": model_count,
            "sentiments": model_count,
            "search_rows": search_count,
            "search_success": search_count,
            "summaries": args.projects,
        },
        f"{name}: incorrect stored results",
    )
    stats = fixture.stats()
    require(service.peak_active <= caps["active"] and stats["peak_model"] <= caps["global_models"]
            and stats["peak_per_connection"] <= caps["per_connection"]
            and stats["peak_sentiment"] <= caps["sentiment"]
            and stats["peak_search"] <= caps["search"],
            f"{name}: capacity exceeded")
    return {"elapsed_seconds": round(elapsed, 6), "limits": caps,
            "peak_active_measurements": service.peak_active, "stored": counts, **stats,
            "checks": {"fifo": True, "all_completed": True, "exact_external_calls": True,
                       "stored_results": True, "observed_limits": True}}


async def restart_case(dsn, repo, projects, *, fixture_factory=Synthetic, usage=None):
    """Graceful restart during a real synthetic thread; one queued job cancelled."""
    saved = snapshot("restart", 3, 1)
    project = await run_db(projects.create, saved["project"])
    estimate = {"model_calls": 3, "sentiment_calls": 3, "search_calls": 3}
    id = await run_db(repo.create, project["id"], saved, estimate, "running")
    first_answer = SeoAnswer(answer_text("m0", "restart-q0"), "text", "not_requested", (), (), "m0", None)
    require(await run_db(repo.mark_sent, id, "model", (0, "m0")), "Seed model marker")
    require(await run_db(repo.save_answer, id, (0, "m0"), first_answer), "Seed answer")
    require(await run_db(repo.mark_sent, id, "sentiment", (0, "m0")), "Seed sentiment marker")
    require(await run_db(repo.save_sentiment, id, (0, "m0"), SentimentResult("neutral", BRAND)), "Seed sentiment")
    require(await run_db(repo.mark_sent, id, "search", 0), "Seed search marker")
    require(await run_db(repo.save_search_operation, id, 0, "restart-q0"), "Seed waiting operation")
    cancelled = snapshot("cancelled", 1, 1)
    cp = await run_db(projects.create, cancelled["project"])
    cid = await run_db(repo.create, cp["id"], cancelled,
                       {"model_calls": 1, "sentiment_calls": 1, "search_calls": 1}, "queued")
    fixture = fixture_factory(0.005, gate_prompt="restart-q1")
    caps = {
        "parallel": 1,
        "active": 1,
        "global_models": 1,
        "per_connection": 1,
        "sentiment": 1,
        "search": 1,
    }
    first = make_service(repo, projects, fixture, **caps, usage=usage)
    closing = None
    try:
        await first.startup()
        await until(fixture.entered.is_set, 10)
        require((await run_db(states, dsn, [cid]))[cid] == "queued", "Cancellation target not queued")
        await first.cancel(cid)
        closing = asyncio.create_task(first.close())
        await until(lambda: bool(first.worker._deferred_tasks), 10)
        require(not closing.done(), "Shutdown did not wait for active thread")
    finally:
        fixture.release.set()
        if closing is None:
            await first.close()
        else:
            await closing
    require(await run_db(states, dsn, [id, cid]) == {id: "running", cid: "cancelled"}, "Unexpected restart states")
    second = make_service(repo, projects, fixture, **caps, usage=usage)
    try:
        await second.startup()
        result = await wait_terminal(dsn, [id, cid], 30)
        require(result == {id: "completed", cid: "cancelled"}, "Incorrect recovered states")
        await until(lambda: not second.tasks, 10)
    finally:
        await second.close()
    expected = Counter({("model", ("m0", "restart-q1")): 1,
                        ("model", ("m0", "restart-q2")): 1,
                        ("sentiment", answer_text("m0", "restart-q2")): 1,
                        ("search_poll", "restart-q0"): 1,
                        **{(kind, f"restart-q{i}"): 1 for kind in ("search_submit", "search_poll") for i in (1, 2)}})
    require(fixture.calls == expected, "Restart duplicated or omitted external calls")
    rows = (await run_db(repo.rows_page, id, "model"))["items"]
    by_index = {row["query_index"]: row for row in rows}
    require(by_index[0]["answer"] == first_answer.text and by_index[0]["sentiment_status"] == "completed"
            and by_index[1]["status"] == "error" and by_index[2]["status"] == "success",
            "Saved results or unknown send marker not preserved")
    counts = await run_db(stored_counts, dsn, [id])
    require(
        counts == {
            "model_rows": 3,
            "answers": 2,
            "sentiments": 2,
            "search_rows": 3,
            "search_success": 3,
            "summaries": 1,
        },
        "Recovered stored totals are incorrect",
    )
    return {"checks": {"waited_for_thread": True, "queued_cancelled": True,
                       "saved_answer_preserved": True, "sent_not_replayed": True,
                       "existing_search_polled": True, "pending_resumed": True},
            "stored": counts, **fixture.stats()}


def execute_phase(url, args, phase):
    from app.db.measurements import MeasurementRepository
    from app.db.projects import ProjectRepository
    from tests.foundation_benchmark import migrate, temporary_schema

    # Fresh migrated schema per mode: neither mode inherits the other's history.
    with temporary_schema(url) as dsn:
        migrate(dsn, "upgrade", "head")
        repo, projects = MeasurementRepository(dsn), ProjectRepository(dsn)
        if phase == "restart":
            return asyncio.run(restart_case(dsn, repo, projects))
        return asyncio.run(batch(dsn, repo, projects, args, sequential=phase == "sequential"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name, default, upper in [("projects", 50, 50), ("prompts", 20, 20), ("models", 3, 5),
                                 ("delay-ms", 30, 1000), ("timeout", 900, 3600)]:
        parser.add_argument(f"--{name}", type=int, default=default, choices=range(1, upper + 1),
                            metavar=f"1..{upper}")
    args = parser.parse_args()
    url = os.environ.get("AI_TRACKER_TEST_DATABASE_URL", "postgresql://adam977@localhost:5432/ai-tracker")
    if not url:
        parser.error("Set AI_TRACKER_TEST_DATABASE_URL to a dedicated test database (no fallback)")
    logging.basicConfig(level=logging.WARNING)
    sequential = execute_phase(url, args, "sequential")
    parallel = execute_phase(url, args, "parallel")
    restart = execute_phase(url, args, "restart")
    report = {"configuration": {**vars(args), "synthetic_providers": True},
              "sequential": sequential, "parallel": parallel,
              "speedup": round(sequential["elapsed_seconds"] / parallel["elapsed_seconds"], 3),
              "restart": restart, "paid_api_calls": 0}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
