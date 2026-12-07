"""Minimum regression checks for project snapshots and repeatable paid work."""

import asyncio
from itertools import pairwise
from types import SimpleNamespace

import pytest

from app.core import database
from app.core.errors import RunConflict, ValidationError
from app.db.measurements import MeasurementRepository
from app.db.projects import ProjectRepository
from app.domain.measurement_report import build_measurement_report, compare_measurements
from app.domain.projects import comparison_key, normalize_project
from app.domain.search import SearchDocument
from app.domain.seo_answer import SeoAnswer
from app.service.measurement_worker import MeasurementWorker
from app.service.projects import ProjectService


def project(**changes):
    return {
        "name": "Пицца",
        "brand": "Додопицца",
        "site_url": "https://example.ru",
        "competitors": [],
        "queries": [{"text": "Где заказать пиццу?", "category": None}],
        "connection_ids": ["m1"],
        "yandex_enabled": False,
        **changes,
    }


def snapshot(p=None):
    return {
        "project": p or project(),
        "connections": [
            {
                "connection_id": "m1",
                "name": "Модель",
                "kind": "openai",
                "endpoint": "https://api.example.com/chat/completions",
                "model": "test",
                "answer_mode": "text",
                "thinking_disabled": False,
            }
        ],
        "classifier": {
            "endpoint": "https://api.example.com/chat/completions",
            "model": "judge",
            "prompt_version": "sentiment-v1",
        },
        "yandex": None,
        "metric_version": "project-metrics-v1",
    }


def test_validation_and_comparison_identity():
    p = normalize_project(project())
    assert p["queries"][0]["text"] == "Где заказать пиццу?"
    for changes in (
        {"queries": [{"text": "x"}] * 21},
        {"site_url": "http://localhost"},
        {"connection_ids": ["m"] * 6},
    ):
        with pytest.raises(ValidationError):
            normalize_project(project(**changes))
    left = snapshot(
        project(
            queries=[{"text": "a", "category": None}, {"text": "b", "category": None}]
        )
    )
    right = snapshot(
        project(name="Иное имя", queries=list(reversed(left["project"]["queries"])))
    )
    assert comparison_key(left) == comparison_key(right)
    right["classifier"]["model"] = "other"
    assert comparison_key(left) != comparison_key(right)


def test_storage_snapshot_cancel_and_measurement_isolation(database_dsn):
    projects = ProjectRepository(database_dsn)
    runs = MeasurementRepository(database_dsn)
    p = projects.create(normalize_project(project()))
    run = runs.create(
        p["id"], snapshot(), {"model_calls": 1, "sentiment_calls": 1, "search_calls": 0}
    )
    with pytest.raises(RunConflict):
        runs.create(p["id"], snapshot(), {})
    projects.update(p["id"], normalize_project(project(brand="Другой")))
    assert runs.get(run)["snapshot"]["project"]["brand"] == "Додопицца"
    with pytest.raises(RunConflict):
        projects.delete(p["id"])
    runs.cancel(run)
    assert not runs.save_answer(
        run,
        (0, "m1"),
        SeoAnswer("Додопицца", "text", "not_requested", (), (), "test", None),
    )
    runs.finish(run, "completed")
    assert runs.get(run)["status"] == "cancelled"

    # A second repository object over the same database reads the same rows.
    second = MeasurementRepository(database_dsn)
    stored = second.get(run)
    assert stored["status"] == "cancelled"
    assert stored["project_id"] == p["id"]


def test_the_history_page_reads_a_whole_page_on_one_connection(database_dsn):
    """A page of measurements must not borrow one connection per row."""
    projects = ProjectRepository(database_dsn)
    runs = MeasurementRepository(database_dsn)
    p = projects.create(normalize_project(project()))
    created = []
    for _ in range(3):
        run = runs.create(p["id"], snapshot(), {})
        runs.finish(run, "completed")
        created.append(run)

    pool = database.pool(database_dsn)
    before = pool.get_stats()["requests_num"]
    page = runs.list_page(p["id"])
    borrowed = pool.get_stats()["requests_num"] - before

    assert {item["id"] for item in page["items"]} == set(created)
    assert borrowed == 1


def test_history_batches_cached_reports_and_preserves_cursor(database_dsn, monkeypatch):
    runs = MeasurementRepository(database_dsn)
    p = ProjectRepository(database_dsn).create(normalize_project(project()))
    created = []
    for i in range(5):
        run = runs.create(p["id"], snapshot(), {})
        runs.save_answer(
            run,
            (0, "m1"),
            SeoAnswer(
                "Додопицца" if i % 2 else "Другой бренд",
                "text", "not_requested", (), (), "test", None,
            ),
        )
        runs.finish(run, "completed")
        created.append(run)

    # Force timestamp ties to verify the ID tie-breaker in both the cursor
    # and the preceding-measurement lookup.
    with runs.connection(True) as db:
        db.execute(
            "UPDATE project_measurements SET created_at=? WHERE project_id=?",
            ("2026-01-01T00:00:00+00:00", p["id"]),
        )
    ordered = sorted(created, reverse=True)
    expected = [runs.get(id) for id in ordered]
    for current, previous in pairwise(expected):
        assert current["comparison"]["previous_id"] == previous["id"]
    assert "previous_id" not in expected[-1]["comparison"]

    statements = []
    execute = database.Connection.execute

    def counted(self, sql, params=()):
        statements.append(sql)
        return execute(self, sql, params)

    monkeypatch.setattr(database.Connection, "execute", counted)
    first = runs.list_page(p["id"], limit=2)
    assert first["items"] == expected[:2]
    assert len(statements) == 2  # Page plus the previous report outside it.
    statements.clear()
    second = runs.list_page(p["id"], cursor=first["cursor"], limit=2)
    assert second["items"] == expected[2:4]
    assert len(statements) == 2
    statements.clear()
    third = runs.list_page(p["id"], cursor=second["cursor"], limit=2)
    assert third == {"items": expected[4:], "cursor": None}
    assert len(statements) == 1
    statements.clear()
    assert runs.list_page(p["id"], limit=100) == {"items": expected, "cursor": None}
    assert len(statements) == 1


def test_history_batches_cache_misses_and_incompatible_measurements(database_dsn, monkeypatch):
    runs = MeasurementRepository(database_dsn)
    p = ProjectRepository(database_dsn).create(normalize_project(project()))

    def create(saved_snapshot, status, day):
        run = runs.create(p["id"], saved_snapshot, {})
        runs.save_answer(
            run, (0, "m1"),
            SeoAnswer("Додопицца", "text", "not_requested", (), (), "test", None),
        )
        if status != "running":
            runs.finish(run, status)
        with runs.connection(True) as db:
            db.execute(
                "UPDATE project_measurements SET created_at=? WHERE id=?",
                (f"2026-01-{day:02d}T00:00:00+00:00", run),
            )
        return run

    first = create(snapshot(), "completed", 1)
    different = snapshot()
    different["classifier"]["model"] = "other"
    incompatible = create(different, "completed", 2)
    last = create(snapshot(), "completed", 3)
    cancelled = create(snapshot(), "cancelled", 4)
    active = create(snapshot(), "running", 5)
    with runs.connection(True) as db:
        db.execute("DELETE FROM measurement_summaries WHERE measurement_id=?", (last,))
        db.execute(
            "UPDATE measurement_summaries SET metric_version='obsolete',aggregates='{}'::jsonb WHERE measurement_id=?",
            (first,),
        )
    ids = [active, cancelled, last, incompatible, first]
    expected = [runs.get(id) for id in ids]
    assert expected[2]["comparison"]["previous_id"] == first

    statements = []
    execute = database.Connection.execute

    def counted(self, sql, params=()):
        statements.append((sql, params))
        return execute(self, sql, params)

    monkeypatch.setattr(database.Connection, "execute", counted)
    page = runs.list_page(p["id"], limit=2)
    assert page["items"] == expected[:2]
    assert len(statements) == 4  # Includes previous outside the page and cache misses.
    statements.clear()
    rest = runs.list_page(p["id"], cursor=page["cursor"], limit=3)
    assert rest == {"items": expected[2:], "cursor": None}
    assert len(statements) == 3
    statements.clear()
    assert runs.list_page(p["id"]) == {"items": expected, "cursor": None}
    assert len(statements) == 3
    for sql, params in statements[1:]:
        assert set(params[0]) == {active, cancelled, last, first}
        assert incompatible not in params[0]  # Its valid cache is sufficient.

    runs.delete(first)
    assert runs.list_page(p["id"])["items"][2] == runs.get(last)
    assert "previous_id" not in runs.get(last)["comparison"]


def test_project_list_batches_active_progress_without_reading_reports(database_dsn, monkeypatch):
    projects = ProjectRepository(database_dsn)
    runs = MeasurementRepository(database_dsn)
    settings = project(yandex_enabled=True)
    p = projects.create(normalize_project(settings))
    other = projects.create(normalize_project(project()))
    empty = projects.create(normalize_project(project(connection_ids=[])))

    def completed(project_id, saved_snapshot, answer):
        run = runs.create(project_id, saved_snapshot, {})
        assert runs.save_answer(
            run,
            (0, "m1"),
            SeoAnswer(answer, "text", "not_requested", (), (), "test", None),
        )
        if saved_snapshot["project"]["yandex_enabled"]:
            assert runs.save_search_result(
                run, 0, (SearchDocument("https://example.ru"),)
            )
        runs.finish(run, "completed")
        return run

    completed(p["id"], snapshot(settings), "Другой бренд")
    completed(p["id"], snapshot(settings), "Додопицца")
    active = runs.create(p["id"], snapshot(settings), {})
    ignored = runs.create(other["id"], snapshot(), {})
    runs.cancel(ignored)
    completed(other["id"], snapshot(), "Додопицца")
    queued = runs.create(other["id"], snapshot(), {}, status="queued")
    expected_active = runs.progress(active)
    expected_queued = runs.progress(queued)

    class Connections:
        calls = 0

        def all(self):
            self.calls += 1
            return [SimpleNamespace(id="m1", name="Текущая модель")]

    connections = Connections()
    service = ProjectService(projects, runs, connections)
    statements = []
    execute = database.Connection.execute

    def counted(self, sql, params=()):
        statements.append((sql, params))
        return execute(self, sql, params)

    monkeypatch.setattr(database.Connection, "execute", counted)
    page = service.list_page(limit=100)
    assert len(statements) == 2
    progress_query, params = statements[1]
    assert "evidence_json" not in progress_query and "snapshot_json" not in progress_query
    assert set(params[0]) == {p["id"], other["id"], empty["id"]}
    assert connections.calls == 1
    by_id = {item["id"]: item for item in page["items"]}
    assert set(by_id[p["id"]]) == {"id", "name", "brand", "site_url", "connections", "active_measurement"}
    assert by_id[p["id"]]["active_measurement"] == expected_active
    assert by_id[p["id"]]["connections"] == [
        {"connection_id": "m1", "name": "Текущая модель"}
    ]
    assert by_id[other["id"]]["active_measurement"] == expected_queued
    assert by_id[empty["id"]]["active_measurement"] is None

    # The next page contains only the requested projects, and an empty page
    # never queries measurements. Existing cursor ordering is unchanged.
    first = service.list_page(limit=1)
    second = service.list_page(cursor=first["cursor"], limit=2)
    assert first["items"] + second["items"] == page["items"]
    assert second["cursor"] is None
    statements.clear()
    assert runs.active_project_progress([]) == {}
    assert statements == []


def test_history_skips_incompatible_comparisons(database_dsn):
    projects = ProjectRepository(database_dsn)
    runs = MeasurementRepository(database_dsn)
    p = projects.create(normalize_project(project()))
    first = runs.create(p["id"], snapshot(), {})
    runs.finish(first, "completed")
    different = snapshot()
    different["classifier"]["model"] = "other"
    middle = runs.create(p["id"], different, {})
    runs.finish(middle, "completed")
    last = runs.create(p["id"], snapshot(), {})
    runs.finish(last, "completed")
    assert (
        runs.list_page(p["id"])["items"][0] == runs.get(last)
    )
    assert runs.get(last)["comparison"]["previous_id"] == first
    runs.delete(first)
    assert (
        runs.list_page(p["id"])["items"][0] == runs.get(last)
    )
    assert "previous_id" not in runs.get(last)["comparison"]


def test_report_denominators_unknown_and_comparison():
    rows = [
        {
            "query_index": 0,
            "connection_id": "m1",
            "status": "success",
            "answer": "Додопицца хороша",
            "brand_mentioned": True,
            "domain_mentioned": False,
            "sentiment_status": "unknown",
            "sentiment": None,
            "evidence": None,
        },
        {"query_index": 1, "connection_id": "m1", "status": "error", "answer": None},
    ]
    s = snapshot(
        project(
            queries=[{"text": "a", "category": None}, {"text": "b", "category": None}]
        )
    )
    report = build_measurement_report(s, rows, [])
    assert report["visibility"] == 1
    assert report["successful"] == 1 and report["planned"] == 2
    assert report["sentiment"]["unknown"] == 1 and report["sentiment"]["neutral"] == 0
    current = {"snapshot": s, "status": "completed", "aggregates": report}
    assert compare_measurements(current, current)["visibility_delta"] is None


def test_worker_checks_cartesian_pairs_and_preserves_sentiment_failures(database_dsn):
    projects = ProjectRepository(database_dsn)
    runs = MeasurementRepository(database_dsn)
    queries = [{"text": f"Запрос {i}", "category": None} for i in range(15)]
    p = project(queries=queries, connection_ids=[f"m{i}" for i in range(5)])
    saved = projects.create(normalize_project(p))
    s = snapshot(p)
    base = s["connections"][0]
    s["connections"] = [{**base, "connection_id": f"m{i}"} for i in range(5)]
    run = runs.create(
        saved["id"], s, {"model_calls": 75, "sentiment_calls": 75, "search_calls": 0}
    )

    class Provider:
        def answer(self, prompt):
            return SeoAnswer(
                f"Додопицца: {prompt}", "text", "not_requested", (), (), "test", None
            )

        def close(self):
            pass

    class Classifier:
        async def classify(self, brand, answer):
            raise ValidationError("Ошибка оценки")

    asyncio.run(
        MeasurementWorker(runs).run(
            run, asyncio.Event(), {f"m{i}": Provider() for i in range(5)}, Classifier()
        )
    )
    result = runs.get(run)
    assert result["status"] == "completed"
    assert result["aggregates"]["successful"] == 75
    assert result["aggregates"]["sentiment"]["unknown"] == 75
    assert result["aggregates"]["sentiment"]["neutral"] == 0


def test_project_api_keeps_history_and_refuses_unconfigured_start(client, settings, secrets):
    from app.db.provider_catalog import CatalogEntry, CatalogRepository

    catalog = CatalogRepository(settings.config_dir, secrets, service_name=settings.service_name)
    catalog.save(CatalogEntry("mistral", "mistral-small-latest", "Mistral Small"), "fake-key")
    payload = project()
    payload.pop("yandex_enabled")
    payload.pop("connection_ids")
    payload["connections"] = [{"connection_id": "catalog:mistral", "name": "Имя от клиента"}]
    created = client.post("/api/v1/projects", json=payload)
    assert created.status_code == 201
    id = created.json()["id"]
    expected_connections = [{"connection_id": "catalog:mistral", "name": "Mistral AI · Mistral Small"}]
    assert created.json()["connections"] == expected_connections
    listed = client.get("/api/v1/projects").json()["items"][0]
    assert listed["id"] == id and listed["connections"] == expected_connections
    details = client.get(f"/api/v1/projects/{id}").json()
    assert details["connections"] == expected_connections
    assert "connection_ids" not in created.json() and "connection_ids" not in listed and "connection_ids" not in details
    updated = client.put(f"/api/v1/projects/{id}", json={**payload, "connections": details["connections"]})
    assert updated.status_code == 200 and updated.json()["connections"] == expected_connections
    legacy = client.put(f"/api/v1/projects/{id}", json={**payload, "connection_ids": ["catalog:mistral"]})
    assert legacy.status_code == 400
    assert client.get(f"/api/v1/projects/{id}/measurements").json()["items"] == []
    assert client.post(f"/api/v1/projects/{id}/measurements").status_code == 409
    assert client.get(f"/api/v1/projects/{id}/measurements").json()["items"] == []
    assert client.delete(f"/api/v1/projects/{id}").status_code == 204


def test_create_brand_and_site_only(client):
    response = client.post(
        "/api/v1/projects", json={"brand": "Додопицца", "site_url": "https://example.ru"}
    )
    assert response.status_code == 201
    p = response.json()
    assert p["name"] == "Додопицца"
    assert p["queries"] == [] and p["connections"] == []
    assert "connection_ids" not in p
    assert client.post(f"/api/v1/projects/{p['id']}/measurements").status_code == 409


def test_cancelled_deleted_measurement_closes_unstarted_clients(database_dsn):
    projects = ProjectRepository(database_dsn)
    runs = MeasurementRepository(database_dsn)
    p = projects.create(normalize_project(project()))
    id = runs.create(p["id"], snapshot(), {})
    runs.cancel(id)
    runs.delete(id)

    class Provider:
        closed = False

        def close(self):
            self.closed = True

        def answer(self, prompt):
            raise AssertionError("No paid call after cancellation")

    provider = Provider()

    async def run():
        event = asyncio.Event()
        event.set()
        await MeasurementWorker(runs).run(id, event, {"m1": provider}, None)

    asyncio.run(run())
    assert provider.closed


def test_project_alias_is_counted_in_measurement(database_dsn):
    projects = ProjectRepository(database_dsn)
    runs = MeasurementRepository(database_dsn)
    p = normalize_project(
        project(brand_description="Сеть пиццерий", brand_aliases=["Додошка", "dodo"])
    )
    saved = projects.create(p)
    s = snapshot(p)
    id = runs.create(saved["id"], s, {})
    runs.save_answer(
        id,
        (0, "m1"),
        SeoAnswer(
            "Додошка — хороший выбор", "text", "not_requested", (), (), "test", None
        ),
    )
    row = runs.rows_page(id, "model")["items"][0]
    assert row["brand_mentioned"]
    assert runs.get(id)["aggregates"]["mentioned"] == 1


def test_generation_proposes_fields_without_saving_or_starting(database_dsn):
    from app.service.project_generation import ProjectGenerationService

    projects = ProjectRepository(database_dsn)
    p = projects.create(normalize_project(project()))

    class Client:
        async def complete_with_search(self, system, user):
            from app.domain.seo_answer import SeoAnswer
            return SeoAnswer('{"brand_description":"Сеть пиццерий","brand_aliases":["Додошка","dodo"]}', "deepseek_web", "completed", (), (), "test", 1)

    class Settings:
        def build_search_client(self):
            return Client()

    value = asyncio.run(
        ProjectGenerationService(projects, Settings()).generate(p["id"], "description")
    )
    assert value["proposal"]["brand_aliases"] == ["Додошка", "dodo"]
    assert projects.get(p["id"])["brand_description"] == ""
    assert value["kind"] == "description"


def test_completed_summary_matches_raw_report_and_skips_recalculation(database_dsn, monkeypatch):
    from app.domain import measurement_report

    runs = MeasurementRepository(database_dsn)
    p = ProjectRepository(database_dsn).create(normalize_project(project()))
    id = runs.create(p["id"], snapshot(), {})
    runs.save_answer(id, (0, "m1"), SeoAnswer("Додопицца", "text", "not_requested", (), (), "test", None))
    runs.finish(id, "completed")
    with runs.connection() as db:
        raw = runs._compute_snapshot(db, runs.require(db, id))
        saved = db.execute("SELECT aggregates FROM measurement_summaries WHERE measurement_id=?", (id,)).fetchone()
        assert saved["aggregates"] == raw["aggregates"]

    def unexpected(*args):
        pytest.fail("completed report must not be recomputed")

    monkeypatch.setattr(measurement_report, "build_measurement_report", unexpected)
    assert runs.get(id)["aggregates"] == raw["aggregates"]
    assert runs.list_page(p["id"])["items"][0] == runs.get(id)
    runs.delete(id)
    with runs.connection() as db:
        assert db.execute("SELECT 1 FROM measurement_summaries WHERE measurement_id=?", (id,)).fetchone() is None


def test_summary_backfill_missing_and_stale(database_dsn):
    runs = MeasurementRepository(database_dsn)
    p = ProjectRepository(database_dsn).create(normalize_project(project()))
    first = runs.create(p["id"], snapshot(), {})
    runs.finish(first, "completed")
    second = runs.create(p["id"], snapshot(), {})
    runs.finish(second, "completed")
    active = runs.create(p["id"], snapshot(), {})
    expected = [runs.get(id) for id in (first, second)]
    with runs.connection(True) as db:
        db.execute("DELETE FROM measurement_summaries WHERE measurement_id=?", (first,))
        db.execute("UPDATE measurement_summaries SET metric_version='obsolete',aggregates='{}'::jsonb WHERE measurement_id=?", (second,))
    assert [runs.get(id) for id in (first, second)] == expected
    assert runs.backfill_summaries(batch_size=1) == 1
    assert runs.backfill_summaries(batch_size=1) == 1
    assert runs.backfill_summaries(batch_size=1) == 0
    assert [runs.get(id) for id in (first, second)] == expected
    runs.cancel(active)
    with runs.connection() as db:
        assert db.execute("SELECT 1 FROM measurement_summaries WHERE measurement_id=?", (active,)).fetchone() is None


@pytest.mark.parametrize("terminal", ["completed", "cancelled", "failed", "interrupted"])
def test_progress_matches_full_report_without_loading_evidence(client, database_dsn, monkeypatch, terminal):
    runs = MeasurementRepository(database_dsn)
    p = normalize_project(project(
        queries=[{"text": "a"}, {"text": "b"}, {"text": "c"}],
        brand_aliases=["Пиццерия"], yandex_enabled=True,
    ))
    pid = ProjectRepository(database_dsn).create(p)["id"]
    mid = runs.create(pid, snapshot(p), {})
    path = f"/api/v1/measurements/{mid}/progress"

    def check():
        full = runs.get(mid)
        expected = {key: full[key] for key in ("id", "status", "progress")}
        with monkeypatch.context() as patch:
            def forbidden(*args, **kwargs):
                pytest.fail("Progress must not compute the full report")
            patch.setattr(MeasurementRepository, "_snapshot", forbidden)
            patch.setattr(MeasurementRepository, "_compute_snapshot", forbidden)
            response = client.get(path)
            assert response.status_code == 200
            assert response.json() == expected

    check()
    runs.save_answer(mid, (0, "m1"), SeoAnswer(
        "Пиццерия", "text", "not_requested", (), (), "test", None,
    ))
    runs.save_answer(mid, (1, "m1"), None, "error")
    runs.save_sentiment(mid, (0, "m1"), None, "error")
    runs.save_search_result(mid, 0, [])
    runs.mark_sent(mid, "search", 1)
    runs.save_search_operation(mid, 1, "operation")
    check()
    runs.finish(mid, terminal)
    check()
    runs.delete(mid)
    assert client.get(path).status_code == 404



def test_project_update_revision_contract(client):
    payload = project(connection_ids=[])
    payload.pop("yandex_enabled")
    payload.pop("connection_ids")
    created = client.post("/api/v1/projects", json=payload).json()
    path = f"/api/v1/projects/{created['id']}"
    revision = created["revision"]
    first = client.put(path, json={**payload, "name": "Первый", "expected_revision": revision})
    assert first.status_code == 200
    assert first.json()["revision"] == revision + 1
    assert "expected_revision" not in first.json()
    stale = client.put(path, json={**payload, "name": "Второй", "expected_revision": revision})
    assert stale.status_code == 409
    assert "Проект уже изменён" in stale.json()["detail"]
    assert client.get(path).json() == first.json()
    for invalid in (0, -1, True, "1", 1.5):
        assert client.put(path, json={**payload, "expected_revision": invalid}).status_code == 400
    # The creation contract is unchanged; old PUT clients still work.
    assert client.post("/api/v1/projects", json={**payload, "expected_revision": 1}).status_code == 400
    legacy = client.put(path, json=payload)
    assert legacy.status_code == 200
    assert legacy.json()["revision"] == revision + 2
    assert client.delete(path).status_code == 204
    assert client.put(path, json={**payload, "expected_revision": revision}).status_code == 404


def test_search_engines_round_trip_through_project_and_measurement_routes(client, database_dsn):
    collection = "/api/v1/projects"
    payload = {"brand": "Ромашка", "site_url": "https://example.com"}
    legacy_fields = {"yandex_enabled", "yandex_region", "yandex_depth"}
    engine = {"provider": "yandex", "region": 225, "depth": 50}
    assert client.put(
        "/api/v1/settings/search", json={"api_key": "test-key", "folder_id": "test-folder"},
    ).status_code == 200
    created = client.post(collection, json={**payload, "search_engines": [engine]})
    assert created.status_code == 201
    record = created.json()
    assert record["search_engines"] == [engine]
    assert not legacy_fields & record.keys()
    path = f"{collection}/{record['id']}"
    assert client.get(path).json() == record
    listed = client.get(collection).json()["items"][0]
    assert set(listed) == {"id", "name", "brand", "site_url", "connections", "active_measurement"}

    updated = client.put(path, json={**payload, "search_engines": []})
    assert updated.status_code == 200
    assert updated.json()["search_engines"] == []

    # Historical settings and snapshots predate the HTTP schema and stay readable.
    old_settings = normalize_project(project(yandex_enabled=True, yandex_region=225))
    old_settings.pop("yandex_depth")
    old_record = ProjectRepository(database_dsn).create(old_settings)
    old_snapshot = snapshot(old_settings)
    old_snapshot["yandex"] = {"region": 225, "mode": "async"}
    run_id = MeasurementRepository(database_dsn).create(old_record["id"], old_snapshot, {})
    historical_engine = {**engine, "depth": 10}
    assert client.get(f"{collection}/{old_record['id']}").json()["search_engines"] == [historical_engine]
    active = next(item for item in client.get(collection).json()["items"] if item["id"] == old_record["id"])
    run_path = f"/api/v1/measurements/{run_id}"
    assert active["active_measurement"] == client.get(run_path + "/progress").json()
    for report in (
        client.get(f"{collection}/{old_record['id']}/measurements").json()["items"][0],
        client.get(run_path).json(),
        client.post(run_path + "/cancel").json(),
    ):
        saved = report["snapshot"]
        assert saved["search_engines"] == [{**historical_engine, "mode": "async"}]
        assert saved["project"]["search_engines"] == [historical_engine]
        assert "yandex" not in saved and not legacy_fields & saved["project"].keys()
        assert "connection_ids" not in saved["project"]
        assert saved["connections"][0]["connection_id"] == "m1"

    for invalid in (
        {"yandex_enabled": True},
        {"search_engines": [{**engine, "provider": "unsupported"}]},
        {"search_engines": [engine, engine]},
        {"search_engines": [{**engine, "depth": "50"}]},
        {"search_engines": [{**engine, "depth": 11}]},
        {"search_engines": [{**engine, "region": 999999}]},
    ):
        assert client.post(collection, json={**payload, **invalid}).status_code == 400
        assert client.put(path, json={**payload, **invalid}).status_code == 400
