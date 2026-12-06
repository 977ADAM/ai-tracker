"""Fixtures for isolated and read-only browser checks.

Tests marked isolated start their own services. Read-only smoke tests use a
running instance and report when it is unavailable:

    make backend     # Python API on 127.0.0.1:8000
    make frontend    # SvelteKit on 127.0.0.1:5173
"""

from __future__ import annotations

import os
import socket
import subprocess
import time
import warnings
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import urlopen
from uuid import uuid4

import pytest
from playwright.sync_api import Page

from app import Application, configured_application, missing_services
from pages.settings import SettingsPage

# The browser window is visible by default; set QA_HEADLESS=1 for a headless run.
HEADLESS_VARIABLE = "QA_HEADLESS"
ROOT = Path(__file__).resolve().parents[1]

SERVICES_DOWN_MESSAGE = (
    "Сервисы не подняты: {missing}. Ожидались {base_url} и {api_url}. "
    "Запустите `make backend` и `make frontend` — или укажите свои адреса "
    "через QA_BASE_URL и QA_API_URL."
)


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict) -> dict:
    """Show the browser window unless the run asks for headless.

    The plugin's own fixture is requested by name and merged back, so
    `--browser-channel` and `--slowmo` keep working. An explicit `--headed`
    still wins over `QA_HEADLESS=1`.
    """
    headless = os.getenv(HEADLESS_VARIABLE) == "1"
    if browser_type_launch_args.get("headless") is False:
        headless = False
    return {**browser_type_launch_args, "headless": headless}


@pytest.fixture(scope="session")
def application() -> Application:
    return configured_application()


@pytest.fixture(autouse=True)
def require_running_services(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("isolated_projects"):
        return
    application = request.getfixturevalue("application")
    """Warn and skip when there is nothing to check, rather than test nothing quietly."""
    missing = missing_services(application)
    if not missing:
        return
    message = SERVICES_DOWN_MESSAGE.format(
        missing=", ".join(missing),
        base_url=application.base_url,
        api_url=application.api_url,
    )
    warnings.warn(message, UserWarning, stacklevel=1)
    pytest.skip(message)


@pytest.fixture
def settings_page(page: Page, application: Application) -> SettingsPage:
    settings = SettingsPage(page, application.base_url)
    settings.open()
    return settings


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(params=["", "/tracker"], ids=["root", "deploy-prefix"])
def project_instance(tmp_path, request):
    base_path = request.param
    api_port, ui_port = port(), port()
    env = {
        **os.environ,
        "AI_TRACKER_CONFIG_DIR": str(tmp_path / "data"),
        "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring",
        "AI_TRACKER_API_URL": f"http://127.0.0.1:{api_port}",
        "AI_TRACKER_BASE_PATH": base_path,
        "HOST": "127.0.0.1",
        "PORT": str(ui_port),
        "ORIGIN": f"http://127.0.0.1:{ui_port}",
    }
    # A throwaway PostgreSQL schema replaces the old temporary SQLite file.
    schema = "qa_" + uuid4().hex[:12]
    base_dsn = os.environ.get("AI_TRACKER_TEST_DATABASE_URL", "postgresql://adam977@localhost:5432/ai-tracker")
    parsed = urlsplit(base_dsn)
    options = dict(parse_qsl(parsed.query))
    options["options"] = "-csearch_path=" + schema
    env["AI_TRACKER_DATABASE_URL"] = urlunsplit(parsed._replace(query=urlencode(options)))
    def schema_command(statement):
        subprocess.run(
            [str(ROOT / "backend/.venv/bin/python"), "-c",
             "import sys, psycopg; c=psycopg.connect(sys.argv[1],autocommit=True); c.execute(sys.argv[2]); c.close()",
             base_dsn, statement], check=True, capture_output=True,
        )
    schema_command("CREATE SCHEMA " + schema)
    logs = []
    processes = []
    try:
        subprocess.run(
            [str(ROOT / "backend/.venv/bin/python"), "-m", "alembic", "upgrade", "head"],
            cwd=ROOT / "backend", env=env, check=True, capture_output=True,
        )
        for name, args, cwd in [
            (
                "api",
                [
                    str(ROOT / "backend/.venv/bin/python"),
                    "-m",
                    "uvicorn",
                    "project_test_server:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api_port),
                ],
                ROOT / "qa",
            ),
            (
                "ui",
                ["node", "build/index.js"]
                if os.environ.get("QA_PROJECT_PRODUCTION") == "1"
                else [
                    str(ROOT / "frontend/node_modules/.bin/vite"),
                    "dev",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(ui_port),
                    "--strictPort",
                ],
                ROOT / "frontend",
            ),
        ]:
            log = open(tmp_path / f"{name}.log", "w")
            logs.append(log)
            processes.append(
                subprocess.Popen(
                    args, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT
                )
            )
        for endpoint in [
            f"http://127.0.0.1:{api_port}/api/v1/projects",
            f"http://127.0.0.1:{ui_port}{base_path}/",
        ]:
            deadline = time.monotonic() + 30
            while True:
                try:
                    with urlopen(endpoint, timeout=1) as response:
                        assert response.status == 200
                    break
                except Exception:
                    if time.monotonic() > deadline:
                        pytest.fail(
                            "Isolated services failed: "
                            + "".join(p.read_text() for p in tmp_path.glob("*.log"))
                        )
                    time.sleep(0.1)
        yield f"http://127.0.0.1:{ui_port}{base_path}"
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        for log in logs:
            log.close()
        schema_command("DROP SCHEMA " + schema + " CASCADE")
