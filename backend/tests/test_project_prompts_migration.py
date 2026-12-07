"""Verify that project prompts move to their own table and back in order."""

import json

from app.core import database
from app.db.projects import ProjectRepository
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema


def test_project_prompts_replaces_queries_column_and_preserves_order():
    prompts = [
        {"text": "Второй по алфавиту", "category": None, "group": "Розница"},
        {"text": "Альтернатива", "category": "comparative", "group": None},
    ]
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0010_project_columns")
        with database.connect(dsn) as db:
            db.execute(
                "INSERT INTO projects(id,name,queries,created_at,updated_at) VALUES (?,?,CAST(? AS JSONB),?,?)",
                ("p", "Проект", json.dumps(prompts), "created", "updated"),
            )
            db.commit()
        migrate(dsn, "upgrade", "0018_prompt_schedule")
        with database.connect(dsn) as db:
            project = db.execute("SELECT * FROM projects WHERE id=?", ("p",)).fetchone()
            assert "queries" not in project
            rows = db.execute(
                "SELECT position,text,category,group_name FROM project_prompts WHERE project_id=? ORDER BY position",
                ("p",),
            ).fetchall()
            assert rows == [
                {"position": 0, "text": prompts[0]["text"], "category": None, "group_name": "Розница"},
                {"position": 1, "text": prompts[1]["text"], "category": "comparative", "group_name": None},
            ]
        stored = ProjectRepository(dsn).get("p")["queries"]
        assert [{k: q[k] for k in ("text", "category", "group")} for q in stored] == prompts
        assert len({q["id"] for q in stored}) == 2
        assert all(q["revision"] == 1 for q in stored)
        with database.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM prompt_revisions").fetchone()[0] == 2

        migrate(dsn, "downgrade", "0010_project_columns")
        with database.connect(dsn) as db:
            assert db.execute("SELECT queries FROM projects WHERE id=?", ("p",)).fetchone()[0] == prompts
            assert db.execute("SELECT to_regclass('project_prompts')").fetchone()[0] is None


def test_project_api_replaces_ordered_prompts_and_rejects_stale_updates(client, database_dsn):
    collection = "/api/v1/projects"
    first = {"text": "Первый", "category": "informational", "group": "Розница"}
    second = {"text": "Второй", "category": None, "group": None}
    payload = {"brand": "Ромашка", "site_url": "https://example.com", "queries": [first, second]}
    created = client.post(collection, json=payload)
    assert created.status_code == 201
    project = created.json()
    a, b = project["queries"]
    assert a == {**first, "id": a["id"], "revision": 1}
    assert b == {**second, "id": b["id"], "revision": 1}
    path = f"{collection}/{project['id']}"
    updated = client.put(path, json={**payload, "queries": [second, first], "expected_revision": 1})
    assert updated.status_code == 200 and updated.json()["queries"] == [b, a]
    rejected = client.put(path, json={**payload, "queries": [], "expected_revision": 1})
    assert rejected.status_code == 409
    assert client.get(path).json()["queries"] == [b, a]
    assert client.delete(path).status_code == 204
    with database.connect(database_dsn) as db:
        assert db.execute("SELECT count(*) FROM project_prompts WHERE project_id=?", (project["id"],)).fetchone()[0] == 0


def test_prompt_identity_revision_archive_and_rollback(client, database_dsn):
    payload = {"brand": "Brand", "site_url": "https://example.com", "queries": [{"text": "A"}, {"text": "B"}]}
    project = client.post("/api/v1/projects", json=payload).json()
    path = f"/api/v1/projects/{project['id']}"
    a, b = project["queries"]
    changed = client.put(path, json={**payload, "queries": [b, {**a, "text": "Edited", "group": "G"}], "expected_revision": 1})
    assert changed.status_code == 200
    b2, a2 = changed.json()["queries"]
    assert b2 == b
    assert a2 == {**a, "text": "Edited", "group": "G", "revision": 2}
    removed = client.put(path, json={**payload, "queries": [a2], "expected_revision": 2})
    assert removed.status_code == 200
    assert removed.json()["queries"] == [a2]
    rejected = client.put(path, json={**payload, "queries": [b], "expected_revision": 3})
    assert rejected.status_code == 400
    assert client.get(path).json()["revision"] == 3
    assert client.get(path).json()["queries"] == [a2]
    other = client.post("/api/v1/projects", json=payload).json()
    foreign = client.put(path, json={**payload, "queries": [other["queries"][0]], "expected_revision": 3})
    assert foreign.status_code == 400
    assert client.get(path).json()["revision"] == 3
    added = client.put(path, json={**payload, "queries": [a2, {"text": "B"}], "expected_revision": 3})
    assert added.status_code == 200
    assert added.json()["queries"][1]["id"] != b["id"]
    with database.connect(database_dsn) as db:
        history = db.execute("SELECT revision,text FROM prompt_revisions WHERE prompt_id=CAST(? AS UUID) ORDER BY revision", (a["id"],)).fetchall()
        assert history == [{"revision": 1, "text": "A"}, {"revision": 2, "text": "Edited"}]
        archived = db.execute("SELECT position,archived_at FROM project_prompts WHERE id=CAST(? AS UUID)", (b["id"],)).fetchone()
        assert archived["position"] is None and archived["archived_at"] is not None
