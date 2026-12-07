"""HTTP and repository integration against a migrated PostgreSQL schema."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest

from app.core import database
from app.core.errors import ScheduleRevisionConflict
from app.db.projects import ProjectRepository
from app.db.schedules import ScheduleRepository
from app.domain.projects import normalize_project
from tests.test_projects_measurements import project

NOW = datetime(2026, 12, 1, 8, tzinfo=UTC)
RULE = {"enabled": True, "frequency": "daily", "timezone": "UTC", "time": "09:00"}


def create(dsn):
    return ProjectRepository(dsn).create(normalize_project(project()))


def path(p):
    return f"/api/v1/projects/{p['id']}/schedule"


def test_http_create_update_conflict_disable(client, database_dsn):
    p = create(database_dsn)
    url = path(p)
    assert client.get(url).json() == {"revision": 0, "schedule": None, "scheduler_enabled": False}
    response = client.put(url, json={"expected_revision": 0, "schedule": RULE})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["revision"] == 1 and result["schedule"]["enabled"] is True
    assert result["schedule"]["next_run_at"] is not None
    assert client.put(url, json={"expected_revision": 0, "schedule": RULE}).status_code == 409
    assert client.put(url, json={"expected_revision": 1, "schedule": RULE}).json() == result
    disabled = client.put(url, json={"expected_revision": 1, "schedule": {**RULE, "enabled": False}})
    assert disabled.status_code == 200, disabled.text
    assert disabled.json()["revision"] == 2 and disabled.json()["schedule"]["next_run_at"] is None
    assert client.get(url).json() == disabled.json()
    assert ProjectRepository(database_dsn).get(p["id"])["revision"] == p["revision"]
    with database.connect(database_dsn) as db:
        assert db.execute("SELECT count(*) FROM execution_batches").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM prompt_executions").fetchone()[0] == 0


def test_preview_and_validation_no_writes(client, database_dsn):
    url = path(create(database_dsn))
    preview = client.post(url + "/preview", json={"schedule": RULE, "count": 3})
    assert preview.status_code == 200, preview.text
    dates = [datetime.fromisoformat(x) for x in preview.json()["occurrences"]]
    assert len(dates) == 3 and dates[1] - dates[0] == timedelta(days=1)
    assert client.get(url).json()["schedule"] is None
    assert client.put(url, json={"schedule": RULE}).status_code == 400
    assert client.put(url, json={"expected_revision": 0, "schedule": {**RULE, "time": "25:00"}}).status_code == 400
    assert client.post(url + "/preview", json={"schedule": RULE, "count": 21}).status_code == 400
    assert client.get(url).json()["schedule"] is None


@pytest.mark.parametrize("method,suffix,body", [("GET", "", None), ("PUT", "", {"expected_revision": 0, "schedule": RULE}),
                                                  ("POST", "/preview", {"schedule": RULE}), ("GET", "/runs", None)])
def test_missing_project(client, method, suffix, body):
    response = client.request(method, "/api/v1/projects/missing/schedule" + suffix, json=body)
    assert response.status_code == 404


@pytest.mark.parametrize("existing", [False, True])
def test_concurrent_editors_only_one_wins(database_dsn, existing):
    p = create(database_dsn)
    repo = ScheduleRepository(database_dsn)
    if existing:
        repo.save(p["id"], RULE, 0, clock=lambda: NOW)
    barrier = Barrier(2)

    def edit(time):
        barrier.wait(timeout=5)
        try:
            return repo.save(p["id"], {**RULE, "time": time}, int(existing), clock=lambda: NOW)["revision"]
        except ScheduleRevisionConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(edit, "10:00"), pool.submit(edit, "11:00")
        assert {a.result(timeout=10), b.result(timeout=10)} == {1 + int(existing), "conflict"}


def test_identical_save_preserves_due_cursor_and_edit_invalidates_candidate(database_dsn):
    p = create(database_dsn)
    repo = ScheduleRepository(database_dsn)
    first = repo.save(p["id"], RULE, 0, clock=lambda: NOW)
    later = NOW + timedelta(hours=2)
    assert repo.save(p["id"], RULE, 1, clock=lambda: later) == first
    candidate = repo.due(later)[0]
    changed = repo.save(p["id"], {**RULE, "time": "11:00"}, 1, clock=lambda: later)
    assert changed["next_run_at"] == NOW + timedelta(hours=3)
    assert repo.decide_prompt(candidate, NOW, p["revision"], None, clock=lambda: later) is None
    assert repo.runs(p["id"])["items"] == []


def test_history_pagination_and_project_scope(client, database_dsn):
    p, other = create(database_dsn), create(database_dsn)
    with database.connect(database_dsn) as db:
        for pid, n in [(p["id"], 3), (other["id"], 1)]:
            for i in range(n):
                db.execute("INSERT INTO schedule_runs(project_id,scheduled_for,schedule_revision,outcome) VALUES(?,?,?,?)",
                           (pid, NOW + timedelta(days=i), 1, "skipped_missed"))
        db.commit()
    url = path(p) + "/runs"
    response = client.get(url, params={"limit": 2})
    assert response.status_code == 200, response.text
    first = response.json()
    second = client.get(url, params={"limit": 2, "cursor": first["cursor"]}).json()
    assert len(first["items"]) == 2 and len(second["items"]) == 1 and second["cursor"] is None
    dates = [datetime.fromisoformat(row["scheduled_for"]) for row in first["items"] + second["items"]]
    assert dates == [NOW + timedelta(days=i) for i in (2, 1, 0)]
    assert client.get(url, params={"cursor": "bad"}).status_code == 400
    assert client.get(url, params={"limit": 101}).status_code == 400
