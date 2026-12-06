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
        migrate(dsn, "upgrade", "head")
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
        assert ProjectRepository(dsn).get("p")["queries"] == prompts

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
    assert project["queries"] == [first, second]
    path = f"{collection}/{project['id']}"
    updated = client.put(path, json={**payload, "queries": [second, first], "expected_revision": 1})
    assert updated.status_code == 200 and updated.json()["queries"] == [second, first]
    rejected = client.put(path, json={**payload, "queries": [], "expected_revision": 1})
    assert rejected.status_code == 409
    assert client.get(path).json()["queries"] == [second, first]
    assert client.delete(path).status_code == 204
    with database.connect(database_dsn) as db:
        assert db.execute("SELECT count(*) FROM project_prompts WHERE project_id=?", (project["id"],)).fetchone()[0] == 0
