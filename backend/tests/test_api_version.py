"""The application version comes from the backend project file."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.core import database
from app.main import VERSION
from app.version import application_version

BACKEND = Path(__file__).resolve().parents[1]
PROJECT = BACKEND / "pyproject.toml"
RELEASE = "0.2.0-alpha.5"
SCHEMA_HEAD = "0019_drop_measurement_storage"


def test_the_version_endpoint_reads_pyproject(client):
    with PROJECT.open("rb") as handle:
        expected = tomllib.load(handle)["project"]["version"]

    response = client.get("/api/v1/version")

    assert response.status_code == 200
    assert response.json() == {"version": expected}
    assert application_version() == expected == VERSION == RELEASE
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    assert openapi.json()["info"]["version"] == expected


def test_release_package_metadata_matches_api_version():
    with PROJECT.open("rb") as handle:
        project = tomllib.load(handle)["project"]
    with (BACKEND / "uv.lock").open("rb") as handle:
        lock = tomllib.load(handle)
    root_package = next(item for item in lock["package"] if item["name"] == project["name"])
    assert project["version"] == RELEASE
    assert root_package["version"] == "0.2.0a5"
    assert root_package["source"] == {"virtual": "."}

    frontend = BACKEND.parent / "frontend"
    manifest = json.loads((frontend / "package.json").read_text(encoding="utf-8"))
    npm_lock = json.loads((frontend / "package-lock.json").read_text(encoding="utf-8"))
    assert manifest["version"] == npm_lock["version"] == npm_lock["packages"][""]["version"] == RELEASE
    assert manifest["name"] == npm_lock["name"] == npm_lock["packages"][""]["name"]


def test_release_keeps_the_existing_migration_head(database_dsn):
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "migrations"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == [SCHEMA_HEAD]
    with database.connect(database_dsn) as connection:
        rows = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    assert [row["version_num"] for row in rows] == [SCHEMA_HEAD]
