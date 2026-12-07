"""The assembled application, its host guard, and its API-only surface."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_provider_settings_service
from app.main import API_PREFIX, TITLE, app, container, lifespan, settings


def test_the_lifespan_closes_every_background_worker():
    class Closer:
        def __init__(self) -> None:
            self.closed = 0
            self.started = 0

        async def startup(self) -> None:
            self.started += 1

        async def close(self) -> None:
            self.closed += 1

    prompt, measurements, search, scheduler = Closer(), Closer(), Closer(), Closer()
    application = SimpleNamespace(
        state=SimpleNamespace(
            settings=SimpleNamespace(config_dir="/tmp/ai-tracker-test"),
            container=SimpleNamespace(
                measurements=measurements, prompt_runtime=prompt, search=search, scheduler=scheduler, search_client=None,
            ),
        ),
    )

    async def run() -> None:
        async with lifespan(application):
            assert prompt.started == 1
            assert measurements.started == 0
            assert measurements.closed == 0
            assert scheduler.started == 1 and scheduler.closed == 0

    asyncio.run(run())
    assert (prompt.closed, measurements.closed, search.closed, scheduler.closed) == (1, 0, 1, 1)


def test_the_module_level_app_is_ready_for_uvicorn():
    assert app.title == TITLE
    assert app.state.settings is settings
    assert app.state.container is container


def test_the_api_lives_under_a_prefix(client):
    assert API_PREFIX == "/api/v1"
    assert client.get("/api/v1/settings/providers").status_code == 200
    assert client.get("/api/settings/providers").status_code == 404
    assert client.get("/form").status_code == 404


def test_openapi_documents_only_v1_paths():
    paths = app.openapi()["paths"]
    assert "/api/v1/config" in paths
    assert "/api/v1/providers" not in paths
    assert all(path.startswith("/api/v1/") for path in paths)


def test_health_reports_that_the_api_is_alive():
    client = TestClient(app, base_url="http://127.0.0.1")

    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize(
    "path",
    ["/api/v1/check", "/api/v1/form", "/api/v1/runs", "/api/v1/search/regions", "/api/v1/providers"],
)
def test_the_retired_routes_are_gone(client, path):
    assert client.get(path).status_code == 404


def test_the_search_settings_routes_survive_the_cleanup(client):
    assert client.get("/api/v1/settings/search").status_code == 200
    assert client.delete("/api/v1/settings/search/credentials").status_code == 200


def test_the_service_exposes_api_routes_only(client):
    assert client.get("/").status_code == 404
    assert client.get("/settings").status_code == 404
    assert client.get("/static/app.js").status_code == 404
    assert client.get("/api/v1/settings/providers").status_code == 200


def test_an_unknown_host_is_rejected():
    client = TestClient(app, base_url="http://evil.example.com")
    assert client.get("/api/v1/settings/providers").status_code == 400


def test_a_loopback_host_is_allowed(client):
    assert client.get("/api/v1/settings/providers").status_code == 200


def test_an_application_error_is_reported_as_one_string(client):
    response = client.put("/api/v1/settings/providers/openai", json={"model": "m"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Введите API-ключ провайдера"}


def test_an_unexpected_error_stays_json_shaped_and_silent(make_client):
    class Broken:
        async def save(self, _provider_id: str, _payload: object) -> dict:
            raise RuntimeError("private traceback")

    client = make_client(client_options={"raise_server_exceptions": False})
    app.dependency_overrides[get_provider_settings_service] = lambda: Broken()

    response = client.put("/api/v1/settings/providers/openai", json={"model": "m"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Внутренняя ошибка сервиса"}
    assert "private traceback" not in response.text
    assert len(response.headers["X-Request-ID"]) == 32


def test_prompt_runtime_is_the_only_worker_started():
    calls = []

    def closer(name):
        async def startup():
            calls.append(name + ':start')
        async def close():
            calls.append(name + ':close')
        return SimpleNamespace(startup=startup, close=close)

    application = SimpleNamespace(state=SimpleNamespace(
        settings=SimpleNamespace(config_dir='/tmp/ai-tracker-test'),
        container=SimpleNamespace(measurements=closer('legacy'), scheduler=closer('scheduler'),
                                  prompt_runtime=closer('prompt'), search=closer('search'), search_client=None),
    ))

    async def run():
        async with lifespan(application):
            assert calls == ['prompt:start', 'scheduler:start']

    asyncio.run(run())
    assert calls == ['prompt:start', 'scheduler:start', 'scheduler:close', 'prompt:close', 'search:close']


def test_failed_cutover_never_starts_scheduler():
    calls = []

    async def fail_start():
        calls.append("prompt:start")
        raise RuntimeError("history not synchronized")

    async def scheduler_start():
        calls.append("scheduler:start")

    async def close():
        pass

    application = SimpleNamespace(state=SimpleNamespace(
        settings=SimpleNamespace(config_dir="/tmp/ai-tracker-test"),
        container=SimpleNamespace(
            prompt_runtime=SimpleNamespace(startup=fail_start, close=close),
            scheduler=SimpleNamespace(startup=scheduler_start, close=close),
            search=SimpleNamespace(close=close), search_client=None,
        ),
    ))

    async def run():
        with pytest.raises(RuntimeError, match="history not synchronized"):
            async with lifespan(application):
                pytest.fail("Unsafe startup")

    asyncio.run(run())
    assert calls == ["prompt:start"]
