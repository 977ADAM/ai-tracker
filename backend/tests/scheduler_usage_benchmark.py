"""Opt-in SCH-011 benchmark with real PostgreSQL and synthetic external clients."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import perf_counter

from app.domain.api_usage import capture_search_submission, capture_usage
from app.service.api_usage import UsageTracker
from app.service.async_database import run_db
from tests.legacy.scheduler import Scheduler
from tests.engine_benchmark import (
    Synthetic,
    answer_text,
    make_service,
    require,
    restart_case,
    snapshot,
    stored_counts,
    until,
    wait_terminal,
)

CAPS = {
    "parallel": 3,
    "active": 3,
    "global_models": 5,
    "per_connection": 2,
    "sentiment": 3,
    "search": 2,
}
HOST = "example.invalid"
SEARCH_HOST = "searchapi.api.cloud.yandex.net"
# Independent expected amounts, not derived from the production cost calculator.
MODEL_COST = Decimal("0.0038")  # 600*2 + 300*1 + 100*3 + 500*4, per million
JUDGE_COST = Decimal("0.0004")  # 100*2 + 50*4, per million
SEARCH_COST = Decimal("0.005")  # 5 USD per thousand


class MeteredSynthetic(Synthetic):
    def provider(self, saved, key):
        provider = super().provider(saved, key)
        answer = provider.answer

        def metered(prompt):
            result = answer(prompt)
            capture_usage({"usage": {"input_tokens": 600, "output_tokens": 500,
                                      "cache_read_input_tokens": 300,
                                      "cache_creation_input_tokens": 100,
                                      "reasoning_tokens": 200,
                                      "server_tool_use": {"web_search_requests": 0}}}, messages=True)
            return result

        provider.answer = metered
        return provider

    def classifier_client(self):
        client = super().classifier_client()
        complete = client.complete

        async def metered(system, payload):
            result = await complete(system, payload)
            capture_usage({"usage": {"prompt_tokens": 100, "completion_tokens": 50,
                                      "total_tokens": 150}})
            return result

        client.complete = metered
        return client

    async def submit(self, prompt, region):
        result = await super().submit(prompt, region)
        capture_search_submission()
        return result


def expected_totals(projects, prompts, models):
    n = projects * prompts * models
    s = projects * prompts
    return {"attempts": 2 * n + s, "cost_usd": n * (MODEL_COST + JUDGE_COST) + s * SEARCH_COST,
            "input_tokens": 1100 * n, "output_tokens": 550 * n, "total_tokens": 1650 * n,
            "cached_tokens": 300 * n, "cache_creation_tokens": 100 * n,
            "reasoning_tokens": 200 * n, "search_calls": s}


def rates(*, model=True, input_rate="2"):
    return {
        "input_per_million": Decimal(input_rate) if model else None,
        "output_per_million": Decimal(4) if model else None,
        "cached_per_million": Decimal(1) if model else None,
        "creation_per_million": Decimal(3) if model else None,
        "search_per_thousand": Decimal(0 if model else 5),
    }


def install_tariffs(dsn, models):
    from app.db.pricing import PricingRepository

    pricing = PricingRepository(dsn)
    for i in range(models):
        pricing.save(HOST, f"m{i}", 0, rates())
    judge = rates() | {"cached_per_million": None, "creation_per_million": None}
    pricing.save(HOST, "judge", 0, judge)
    pricing.save(SEARCH_HOST, "", 0, rates(model=False))


def clocked_repository(dsn, clock):
    from tests.legacy.schedule_repository import ScheduleRepository

    class ClockedRepository(ScheduleRepository):
        def decide(self, candidate, started_at, project_revision, prepared):
            return super().decide(candidate, started_at, project_revision, prepared, clock=clock)

    return ClockedRepository(dsn)


def scheduled_project(projects, schedules, name, prompts, models, due):
    saved = snapshot(name, prompts, models)
    project = projects.create(saved["project"])
    rule = {"enabled": True, "frequency": "daily", "timezone": "UTC", "time": due.strftime("%H:%M")}
    row = schedules.save(project["id"], rule, 0, clock=lambda: due - timedelta(seconds=1))
    require(row["next_run_at"] == due, "Incorrect initial schedule")
    return project, saved


def occurrences(dsn):
    from app.core import database

    with database.connect(dsn) as db:
        return db.execute("SELECT project_id,scheduled_for,outcome,measurement_id FROM schedule_runs ORDER BY project_id,scheduled_for").fetchall()


def ledger_rows(dsn):
    from app.core import database

    with database.connect(dsn) as db:
        return db.execute("SELECT * FROM api_usage ORDER BY id").fetchall()


def report(dsn, start, end):
    from app.api.schemas.usage import UsageReportQuery
    from app.db.usage_reports import UsageReportRepository

    return UsageReportRepository(dsn).report(UsageReportQuery(start_date=start.isoformat(), end_date=end.isoformat()))


def validate_ledger(rows, expected_keys, expected):
    keys = Counter((r["measurement_id"], r["project_id"], r["operation"], r["query_index"], r["connection_id"]) for r in rows)
    require(keys == expected_keys, "Missing, duplicate or misattributed usage rows")
    for r in rows:
        cost = {"model": MODEL_COST, "sentiment": JUDGE_COST, "search_submit": SEARCH_COST}[r["operation"]]
        require(r["outcome"] == "success" and r["usage_status"] == "reported"
                and r["cost_status"] == "calculated" and r["pricing_id"] is not None
                and r["cost_usd"] == cost, "Wrong per-call accounting")
    for key, value in expected.items():
        if key == "attempts":
            require(len(rows) == value, "Wrong number of ledger attempts")
        else:
            require(sum(r[key] for r in rows if r[key] is not None) == value, f"Wrong ledger sum: {key}")


async def scheduled_batch(dsn, args, *, metered):
    from tests.legacy.usage_repository import ApiUsageRepository
    from tests.legacy.measurement_repository import MeasurementRepository
    from app.db.projects import ProjectRepository

    repo, projects = MeasurementRepository(dsn), ProjectRepository(dsn)
    due = datetime.now(UTC).replace(second=0, microsecond=0)
    schedules = clocked_repository(dsn, lambda: due)
    expected_calls, saved_projects = Counter(), {}
    for i in range(args.projects):
        p, saved = await run_db(scheduled_project, projects, schedules, f"batch-p{i}", args.prompts, args.models, due)
        saved_projects[p["id"]] = saved
        for q in saved["project"]["queries"]:
            text = q["text"]
            expected_calls["search_submit", text] = expected_calls["search_poll", text] = 1
            for connection in saved["project"]["connection_ids"]:
                expected_calls["model", (connection, text)] = 1
                expected_calls["sentiment", answer_text(connection, text)] = 1
    await run_db(install_tariffs, dsn, args.models)
    fixture = MeteredSynthetic(args.delay_ms / 1000)
    service = make_service(repo, projects, fixture, **CAPS,
                           usage=UsageTracker(ApiUsageRepository(dsn) if metered else None))
    scheduler = Scheduler(schedules, service, enabled=True, clock=lambda: due, poll_seconds=0.1)
    day = datetime.now(UTC).date()
    started = perf_counter()
    try:
        await service.startup()
        await scheduler.startup()
        async with asyncio.timeout(args.timeout):
            while await run_db(schedules.due, due):
                await asyncio.sleep(0.05)
        await scheduler.close()
        admitted = perf_counter() - started
        logs = await run_db(occurrences, dsn)
        require(len(logs) == args.projects and {r["project_id"] for r in logs} == set(saved_projects)
                and all(r["outcome"] == "enqueued" and r["scheduled_for"] == due for r in logs),
                "Wrong scheduled admission")
        ids = [r["measurement_id"] for r in logs]
        require(len(set(ids)) == args.projects and None not in ids, "Duplicated scheduled jobs")
        result = await wait_terminal(dsn, ids, args.timeout)
        await until(lambda: not service.tasks, args.timeout)
        elapsed = perf_counter() - started
    finally:
        await scheduler.close()
        await service.close()
    require(all(v == "completed" for v in result.values()), "Scheduled measurement failed")
    require(Counter(service.claimed) == Counter(ids), "Wrong dispatch count")
    require(fixture.calls == expected_calls, "Wrong external calls")
    stats = fixture.stats()
    require(service.peak_active <= CAPS["active"] and stats["peak_model"] <= CAPS["global_models"]
            and stats["peak_per_connection"] <= CAPS["per_connection"] and stats["peak_sentiment"] <= CAPS["sentiment"]
            and stats["peak_search"] <= CAPS["search"], "Capacity exceeded")
    n, s = args.projects * args.prompts * args.models, args.projects * args.prompts
    counts = await run_db(stored_counts, dsn, ids)
    require(
        counts == {
            "model_rows": n,
            "answers": n,
            "sentiments": n,
            "search_rows": s,
            "search_success": s,
            "summaries": args.projects,
        },
        "Stored measurement results differ",
    )
    # Repeated polling at the same occurrence must not produce new work.
    replay = Scheduler(schedules, service, enabled=True, clock=lambda: due, poll_seconds=0.1)
    replay.started_at = due
    await replay.tick()
    require(await run_db(occurrences, dsn) == logs, "Occurrence replayed")
    for p in saved_projects:
        row = await run_db(schedules.get, p)
        require(row["next_run_at"] == due + timedelta(days=1), "Wrong next occurrence")
    rows = await run_db(ledger_rows, dsn)
    checks = {"scheduled_once": True, "all_completed": True, "exact_external_calls": True,
              "stored_results": True, "observed_limits": True, "next_occurrences": True}
    totals, report_elapsed = None, None
    if metered:
        expected = expected_totals(args.projects, args.prompts, args.models)
        keys = Counter()
        for entry in logs:
            job, p = entry["measurement_id"], entry["project_id"]
            for i in range(args.prompts):
                keys[job, p, "search_submit", i, None] = 1
                for c in saved_projects[p]["project"]["connection_ids"]:
                    for op in ("model", "sentiment"):
                        keys[job, p, op, i, c] = 1
        validate_ledger(rows, keys, expected)
        before_report = perf_counter()
        summary = await run_db(report, dsn, day, datetime.now(UTC).date())
        report_elapsed = perf_counter() - before_report
        totals = summary["totals"]
        require(all(totals[k] == v for k, v in expected.items()) and totals["priced_attempts"] == len(rows)
                and not (totals["unknown_cost_attempts"] or totals["unpriced_attempts"] or totals["started_attempts"]),
                "Report differs from independent totals")
        single = expected_totals(1, args.prompts, args.models)
        for name in ("projects", "measurements"):
            groups = summary[name]["items"]
            require(len(groups) == args.projects and all(all(g[k] == v for k, v in single.items()) for g in groups),
                    "Wrong report breakdown: " + name)
        for name in ("daily", "monthly", "models", "operations"):
            groups = summary[name]["items"]
            require(all(sum(g[k] for g in groups if g[k] is not None) == v for k, v in expected.items()),
                    "Wrong report breakdown: " + name)
        checks.update(ledger_exact=True, report_exact=True, report_breakdowns=True)
    else:
        require(not rows, "Baseline unexpectedly wrote usage")
        checks["baseline_no_ledger"] = True
    return {"elapsed_seconds": round(elapsed, 6), "admission_seconds": round(admitted, 6),
            "report_seconds": round(report_elapsed, 6) if report_elapsed is not None else None,
            "peak_active_measurements": service.peak_active, "stored": counts, **stats,
            "ledger_attempts": len(rows), "totals": totals, "checks": checks}


async def policy_case(dsn):
    """Real admission transactions; no workers launched, no network requests."""
    from app.core.errors import (
        BudgetExceeded,
        PricingRevisionConflict,
        ScheduleRevisionConflict,
    )
    from tests.legacy.usage_repository import ApiUsageRepository
    from tests.legacy.budget_repository import BudgetRepository
    from tests.legacy.measurement_repository import MeasurementRepository
    from app.db.pricing import PricingRepository
    from app.db.projects import ProjectRepository

    due = datetime.now(UTC).replace(second=0, microsecond=0)
    schedules = clocked_repository(dsn, lambda: due)
    projects, repo = ProjectRepository(dsn), MeasurementRepository(dsn)
    budgets, ledger, pricing = BudgetRepository(dsn), ApiUsageRepository(dsn), PricingRepository(dsn)
    await run_db(install_tariffs, dsn, 1)
    projects_by_name = {}
    for name in ("allowed", "active", "missed", "unknown", "insufficient"):
        p, _ = await run_db(scheduled_project, projects, schedules, name, 1, 1,
                                due - timedelta(days=1) if name == "missed" else due)
        projects_by_name[name] = p["id"]
    pid = projects_by_name["active"]
    service = make_service(repo, projects, MeteredSynthetic(0), **CAPS, usage=UsageTracker(ledger))
    saved, estimate = service.prepare_start(await run_db(projects.get, pid))
    active = await run_db(repo.create, pid, saved, estimate, "queued")
    unknown, insufficient = projects_by_name["unknown"], projects_by_name["insufficient"]
    await run_db(budgets.save, unknown, 0, Decimal(10), Decimal(1))
    await run_db(budgets.save, insufficient, 0, Decimal(1), Decimal(1))
    await run_db(budgets.save, projects_by_name["allowed"], 0, Decimal(1), Decimal(1))
    tracker = UsageTracker(ledger)
    attempt = await tracker.begin("generation", HOST, "m0", project_id=insufficient)

    async def usage():
        capture_usage({"usage": {"input_tokens": 600, "output_tokens": 500,
                                  "cache_read_input_tokens": 300, "cache_creation_input_tokens": 100}}, messages=True)

    # Leave an unknown attempt (a crash/uncertain result) on another project.
    await tracker.begin("generation", HOST, "m0", project_id=unknown)
    # Change tariff during the first attempt; the old version must be retained.
    await run_db(pricing.save, HOST, "m0", 1, rates(input_rate="4"))
    await attempt.call_async(usage)
    probe = await tracker.begin("connection_test", HOST, "m0")
    await probe.call_async(usage)
    rows = await run_db(ledger_rows, dsn)
    by_id = {r["id"]: r for r in rows}
    require(by_id[attempt.id]["cost_usd"] == MODEL_COST and by_id[probe.id]["cost_usd"] == Decimal("0.005"),
            "Historical tariff changed or new tariff not applied")
    require(by_id[attempt.id]["pricing_id"] != by_id[probe.id]["pricing_id"], "Tariff version not captured")
    for p in (unknown, insufficient):
        try:
            await service.start(p)
        except BudgetExceeded:
            pass
        else:
            raise RuntimeError("Manual budget bypass")
    # Controlled clock is in the same UTC month as the ledger records. If a
    # real midnight/month rollover happened during setup, fail rather than
    # interpreting a new month as a budget bypass.
    require(due.month == datetime.now(UTC).month, "UTC month changed during policy test; rerun")
    scheduler = Scheduler(schedules, service, enabled=True, clock=lambda: due)
    scheduler.started_at = due
    await scheduler.tick()
    logs = await run_db(occurrences, dsn)
    expected = {projects_by_name[k]: v for k, v in {"allowed": "enqueued", "active": "skipped_active",
                "missed": "skipped_missed", "unknown": "skipped_budget", "insufficient": "skipped_budget"}.items()}
    require({r["project_id"]: r["outcome"] for r in logs} == expected and len(logs) == 5,
            "Unexpected scheduler policy outcome")
    queued = await run_db(repo.recovery_ids)
    require(len(queued) == 2 and active in queued, "Unexpected queue after policy check")
    # Start a new scheduler instance with the same clock: no replay, queued jobs remain.
    restarted = Scheduler(schedules, service, enabled=True, clock=lambda: due)
    restarted.started_at = due
    await restarted.tick()
    require(await run_db(occurrences, dsn) == logs, "Restart replayed occurrence")
    try:
        await run_db(pricing.save, HOST, "m0", 1, rates(input_rate="6"))
    except PricingRevisionConflict:
        pass
    else:
        raise RuntimeError("Stale tariff save accepted")
    try:
        await run_db(schedules.save, projects_by_name["allowed"], {"enabled": False, "frequency": "daily", "timezone": "UTC", "time": "00:00"}, 0)
    except ScheduleRevisionConflict:
        pass
    else:
        raise RuntimeError("Stale schedule save accepted")
    totals = (await run_db(report, dsn, due.date(), datetime.now(UTC).date()))["totals"]
    require(totals["cost_usd"] == Decimal("0.0088") and totals["attempts"] == 3
            and totals["priced_attempts"] == 2 and totals["started_attempts"] == 1
            and totals["unknown_cost_attempts"] == 1, "Unknown or historical cost lost in report")
    return {"outcomes": dict(Counter(r["outcome"] for r in logs)), "totals": totals,
            "checks": {"manual_budget": True, "scheduled_budget": True, "unknown_cost_blocked": True,
                       "active_skipped": True, "missed_skipped": True, "restart_no_replay": True,
                       "history_pricing": True, "stale_revisions": True, "unknown_cost_reported": True}}


async def metered_restart(dsn):
    from tests.legacy.usage_repository import ApiUsageRepository
    from tests.legacy.measurement_repository import MeasurementRepository
    from app.db.projects import ProjectRepository

    await run_db(install_tariffs, dsn, 1)
    result = await restart_case(dsn, MeasurementRepository(dsn), ProjectRepository(dsn),
                                fixture_factory=MeteredSynthetic, usage=UsageTracker(ApiUsageRepository(dsn)))
    rows = await run_db(ledger_rows, dsn)
    expected = Counter({("model", 1, "m0"): 1, ("model", 2, "m0"): 1,
                        ("sentiment", 2, "m0"): 1, ("search_submit", 1, None): 1,
                        ("search_submit", 2, None): 1})
    require(Counter((r["operation"], r["query_index"], r["connection_id"]) for r in rows) == expected,
            "Restart duplicated or lost usage rows")
    require(len({r["measurement_id"] for r in rows}) == 1 and None not in {r["measurement_id"] for r in rows}
            and len({r["project_id"] for r in rows}) == 1 and None not in {r["project_id"] for r in rows},
            "Wrong recovered usage ownership")
    cost = sum(r["cost_usd"] for r in rows if r["cost_usd"] is not None)
    require(all(r["cost_status"] == "calculated" and r["outcome"] == "success" for r in rows)
            and cost == 2 * MODEL_COST + JUDGE_COST + 2 * SEARCH_COST,
            "Late or recovered cost missing")
    return result | {"ledger_attempts": len(rows), "cost_usd": cost,
                     "checks": result["checks"] | {"ledger_no_replay": True, "late_cost_preserved": True}}


def execute(url, args, phase):
    from tests.foundation_benchmark import migrate, temporary_schema

    with temporary_schema(url) as dsn:
        migrate(dsn, "upgrade", "0018_prompt_schedule")
        if phase == "policy":
            return asyncio.run(policy_case(dsn))
        if phase == "restart":
            return asyncio.run(metered_restart(dsn))
        return asyncio.run(scheduled_batch(dsn, args, metered=phase == "metered"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name, default, upper in [("projects", 50, 50), ("prompts", 20, 20), ("models", 3, 5),
                                 ("delay-ms", 30, 1000), ("timeout", 900, 3600)]:
        parser.add_argument(f"--{name}", type=int, default=default, choices=range(1, upper + 1), metavar=f"1..{upper}")
    args = parser.parse_args()
    url = os.environ.get("AI_TRACKER_TEST_DATABASE_URL", "postgresql://adam977@localhost:5432/ai-tracker")
    if not url:
        parser.error("Set AI_TRACKER_TEST_DATABASE_URL to a dedicated test database (no fallback)")
    logging.basicConfig(level=logging.WARNING)
    baseline = execute(url, args, "baseline")
    metered = execute(url, args, "metered")
    policy = execute(url, args, "policy")
    restart = execute(url, args, "restart")
    result = {"configuration": {**vars(args), "synthetic_providers": True, "limits": CAPS},
              "baseline": baseline, "metered": metered, "policy": policy, "restart": restart,
              "ledger_overhead_percent": round(100 * (metered["elapsed_seconds"] / baseline["elapsed_seconds"] - 1), 3),
              "paid_api_calls": 0}
    print(json.dumps(result, default=lambda v: format(v, "f") if isinstance(v, Decimal) else str(v), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
