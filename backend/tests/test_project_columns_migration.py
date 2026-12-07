"""Verify that replacing the project JSON document preserves stored settings."""

import json

from app.core import database
from app.db.projects import ProjectRepository
from app.domain.projects import normalize_project
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema
from tests.test_migration_legacy_drop import run_alembic


def test_project_columns_preserve_settings_on_upgrade_and_downgrade():
    settings = normalize_project({
        "name": "Проект",
        "brand": "Ромашка",
        "site_url": "https://example.com",
        "include_subdomains": False,
        "brand_description": "Описание",
        "brand_aliases": ["Ромашка Плюс", "РМШ"],
        "competitors": [{"brand": "Другой бренд", "site_url": ""}],
        "queries": [{"text": "Где купить?", "group": "Розница"}],
        "connection_ids": ["catalog:openai", "catalog:mistral"],
        "yandex_enabled": False,
        "yandex_region": 225,
        "yandex_depth": 50,
    })
    metadata = {"id": "p1", "revision": 7, "created_at": "old-created", "updated_at": "old-updated"}
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0009_provider_costs")
        with database.connect(dsn) as db:
            db.execute(
                "INSERT INTO projects(id,input_json,revision,created_at,updated_at) VALUES (?,?,?,?,?)",
                ("p1", json.dumps(settings), 7, "old-created", "old-updated"),
            )
            db.execute(
                "INSERT INTO projects(id,input_json,created_at,updated_at) VALUES (?,?,?,?)",
                ("partial", '{"brand":"Старый проект"}', "created", "updated"),
            )
            db.commit()
        migrate(dsn, "upgrade", "0010_project_columns")
        with database.connect(dsn) as db:
            row = db.execute("SELECT * FROM projects WHERE id=?", ("p1",)).fetchone()
            assert "input_json" not in row
            assert row["brand"] == settings["brand"]
            assert row["queries"] == settings["queries"]
            assert row["connection_ids"] == settings["connection_ids"]
        migrate(dsn, "upgrade", "0018_prompt_schedule")
        repository = ProjectRepository(dsn)
        stored = repository.get("p1")
        assert {**stored, "queries": [{k: q[k] for k in ("text", "category", "group")} for q in stored["queries"]]} == settings | metadata
        assert repository.get("partial")["name"] == "Старый проект"
        assert repository.get("partial")["queries"] == []

        updated = repository.update("p1", settings | {"brand": "Новая Ромашка"}, expected_revision=7)
        migrate(dsn, "downgrade", "0009_provider_costs")
        with database.connect(dsn) as db:
            row = db.execute("SELECT * FROM projects WHERE id=?", ("p1",)).fetchone()
            assert json.loads(row["input_json"]) == settings | {"brand": "Новая Ромашка"}
            assert row["revision"] == updated["revision"] == 8
        migrate(dsn, "upgrade", "0018_prompt_schedule")
        restored = repository.get("p1")
        # Downgrading below 0013 preserves active content but discards identities.
        assert {**restored, "queries": settings["queries"]} == {**updated, "queries": settings["queries"]}
        assert [{k: q[k] for k in ("text", "category", "group")} for q in restored["queries"]] == settings["queries"]


def test_project_columns_migration_rolls_back_if_a_field_would_be_lost():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0009_provider_costs")
        with database.connect(dsn) as db:
            db.execute(
                "INSERT INTO projects(id,input_json,created_at,updated_at) VALUES (?,?,?,?)",
                ("p1", '{"brand":"Ромашка","unmapped":"preserve"}', "created", "updated"),
            )
            db.commit()
        result = run_alembic(dsn, "upgrade", "head")
        assert result.returncode != 0
        assert "Project fields could not be preserved during migration" in result.stderr
        with database.connect(dsn) as db:
            row = db.execute("SELECT * FROM projects WHERE id=?", ("p1",)).fetchone()
            assert json.loads(row["input_json"])["unmapped"] == "preserve"
            assert "search_settings" not in row
