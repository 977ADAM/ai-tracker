"""Request IDs and safe timing records, without a database or external APIs."""

from __future__ import annotations

import asyncio
import logging
import re
from time import perf_counter

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.diagnostics import RequestDiagnosticsMiddleware
from app.api.errors import unhandled_error_handler
from app.core import diagnostics
from app.service.measurement_worker import MeasurementWorker


def test_thresholds_are_configurable_and_invalid_values_use_defaults():
    settings = diagnostics.TimingSettings.from_env({
        "AI_TRACKER_SLOW_HTTP_MS": "42.5",
        "AI_TRACKER_SLOW_SQL_MS": "12",
        "AI_TRACKER_SLOW_POOL_MS": "50",
    })
    assert settings == diagnostics.TimingSettings(42.5, 12, 50)
    for value in ("", "abc", "0", "-1", "inf", "nan"):
        assert diagnostics.TimingSettings.from_env({
            "AI_TRACKER_SLOW_HTTP_MS": value,
            "AI_TRACKER_SLOW_SQL_MS": value,
            "AI_TRACKER_SLOW_POOL_MS": value,
        }) == diagnostics.TimingSettings()


def sample_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["testserver"])
    app.add_middleware(RequestDiagnosticsMiddleware)
    app.add_exception_handler(Exception, unhandled_error_handler)

    @app.get("/items/{item_id}")
    def item(item_id: str):
        return {"id": diagnostics.request_id.get()}

    @app.get("/broken")
    async def broken():
        raise RuntimeError("private-exception")

    @app.get("/overlap")
    async def overlap():
        before = diagnostics.request_id.get()
        await asyncio.sleep(0.001)
        return {"before": before, "after": diagnostics.request_id.get()}

    return app


def test_request_logs_template_and_generated_id_not_client_values(caplog, monkeypatch):
    monkeypatch.setattr(diagnostics, "settings", diagnostics.TimingSettings(http_ms=1_000_000))
    with caplog.at_level(logging.INFO, logger="ai_tracker.diagnostics"):
        with TestClient(sample_app()) as client:
            response = client.get("/items/private-path?token=private-query", headers={
                "X-Request-ID": "private-client-id", "Authorization": "Bearer private-key",
            })
    assert response.status_code == 200
    request_id = response.headers["X-Request-ID"]
    assert re.fullmatch(r"[0-9a-f]{32}", request_id)
    assert response.json()["id"] == request_id  # Sync endpoint receives the context.
    records = [r for r in caplog.records if r.name == "ai_tracker.diagnostics"]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    assert f"request_id={request_id}" in records[0].getMessage()
    assert "route=/items/{item_id} status=200" in records[0].getMessage()
    assert "private-" not in records[0].getMessage()
    assert diagnostics.request_id.get() == "-"


def test_request_errors_keep_response_contract_and_do_not_log_private_paths(caplog):
    with caplog.at_level(logging.INFO, logger="ai_tracker"):
        with TestClient(sample_app(), raise_server_exceptions=False) as client:
            missing = client.get("/private-missing")
            bad_host = client.get("/private-host", headers={"host": "private-host"})
            broken = client.get("/broken")
    assert [r.status_code for r in (missing, bad_host, broken)] == [404, 400, 500]
    assert len({r.headers["X-Request-ID"] for r in (missing, bad_host, broken)}) == 3
    assert broken.json() == {"detail": "Внутренняя ошибка сервиса"}
    records = [r.getMessage() for r in caplog.records if r.name.startswith("ai_tracker")]
    assert not any("private-" in line for line in records)
    assert any("route=unmatched status=404" in line for line in records)
    assert any("route=unmatched status=400" in line for line in records)
    assert any("unhandled_error" in line and broken.headers["X-Request-ID"] in line for line in records)


def test_concurrent_requests_have_distinct_contexts():
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=sample_app()), base_url="http://testserver") as client:
            responses = await asyncio.gather(*(client.get("/overlap") for _ in range(8)))
        assert len({r.headers["X-Request-ID"] for r in responses}) == 8
        for response in responses:
            id = response.headers["X-Request-ID"]
            assert response.json() == {"before": id, "after": id}
        assert diagnostics.request_id.get() == "-"
    asyncio.run(run())


def test_slow_http_and_sql_are_warnings_and_do_not_log_sql_text(caplog, monkeypatch):
    monkeypatch.setattr(diagnostics, "elapsed_ms", lambda _: 501.0)
    with caplog.at_level(logging.INFO, logger="ai_tracker.diagnostics"):
        with TestClient(sample_app()) as client:
            assert client.get("/items/one").status_code == 200
        diagnostics.log_sql(logging.getLogger("ai_tracker.diagnostics"), "SELECT 'private-sql'", perf_counter(), failed=False)
    records = [r for r in caplog.records if r.name == "ai_tracker.diagnostics"]
    assert len(records) == 2
    assert all(r.levelno == logging.WARNING for r in records)
    assert "operation=SELECT duration_ms=501.000" in records[1].getMessage()
    assert "private-sql" not in caplog.text
    assert diagnostics.sql_operation("private-verb") == "OTHER"


def test_fast_sql_is_quiet_but_failure_is_logged(caplog, monkeypatch):
    monkeypatch.setattr(diagnostics, "elapsed_ms", lambda _: 0.1)
    logger = logging.getLogger("ai_tracker.diagnostics")
    with caplog.at_level(logging.INFO, logger=logger.name):
        diagnostics.log_sql(logger, "SELECT 1", perf_counter(), failed=False)
        diagnostics.log_sql(logger, "UPDATE private-table", perf_counter(), failed=True)
    assert len(caplog.records) == 1
    assert "operation=UPDATE" in caplog.text
    assert "failed=True" in caplog.text
    assert "private-table" not in caplog.text


def test_worker_logs_duration_even_when_already_cancelled(caplog):
    async def run():
        event = asyncio.Event()
        event.set()
        await MeasurementWorker(None).run("test-measurement", event, {}, None)
    with caplog.at_level(logging.INFO, logger="app.service.measurement_worker"):
        asyncio.run(run())
    assert "measurement_worker measurement_id=test-measurement" in caplog.text
    assert "duration_ms=" in caplog.text
