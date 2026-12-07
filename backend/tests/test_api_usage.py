"""Usage normalization and external-call boundaries, without PostgreSQL or real API calls."""

import asyncio
import threading
from types import SimpleNamespace

import httpx
import pytest

from app.core.errors import ProviderError, StorageError, ValidationError
from app.domain.api_usage import (
    UsageStats,
    capture_search_submission,
    capture_usage,
    observation,
    parse_usage,
    provider_host,
)
from app.integrations.deepseek_web import DeepSeekWebClient
from app.integrations.openai_chat import OpenAIChatClient
from app.integrations.seo_llm import SeoLlmClient
from app.integrations.yandex_search import YandexSearchGateway
from app.service.api_usage import UsageTracker
from tests.legacy.measurement_worker import MeasurementWorker
from app.service.project_generation import ProjectGenerationService
from tests.test_measurement_recovery import recovery_plan
from tests.test_parallel_measurements import Repository, wait_thread


class Ledger:
    def __init__(self):
        self.rows = {}
        self.fail_begin = False
        self.fail_finish = False

    def begin(self, id, operation, provider, model, project, measurement, query, connection):
        if self.fail_begin:
            raise StorageError("database unavailable")
        self.rows[id] = {
            "operation": operation,
            "provider": provider,
            "model": model,
            "project": project,
            "measurement": measurement,
            "query": query,
            "connection": connection,
            "outcome": "started",
        }

    def finish(self, id, operation, outcome, duration_ms, stats):
        if self.fail_finish:
            raise StorageError("database unavailable")
        assert self.rows[id]["outcome"] == "started"
        self.rows[id].update(outcome=outcome, duration_ms=duration_ms, stats=stats)


def chat_usage(n):
    return {"usage": {"prompt_tokens": n, "completion_tokens": 5, "total_tokens": n + 5}}


@pytest.mark.parametrize("payload, expected", [
    ({}, UsageStats()),
    ({"usage": None}, UsageStats()),
    ({"usage": {"prompt_tokens": True, "completion_tokens": -1, "total_tokens": "4"}}, UsageStats()),
    ({"usage": {"prompt_tokens": 0, "completion_tokens": 0}}, UsageStats(0, 0, 0)),
    ({"usage": {"prompt_tokens": 12}}, UsageStats(input_tokens=12)),
    ({"usage": {"total_tokens": 13}}, UsageStats(total_tokens=13)),
    ({"usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 19}}, UsageStats(12, 3)),
    ({"usage": {"prompt_tokens": 10**13, "completion_tokens": 1}}, UsageStats(output_tokens=1)),
    ({"usage": {"prompt_tokens": 12, "completion_tokens": 3, "prompt_cache_hit_tokens": 4}}, UsageStats(12, 3, 15, 4)),
    ({"usage": {"prompt_tokens": 12, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 5},
                 "completion_tokens_details": {"reasoning_tokens": 2}}}, UsageStats(12, 3, 15, 5, None, 2)),
    ({"usage": {"prompt_tokens": 12, "completion_tokens": 3, "prompt_tokens_details": {"cached_tokens": 13},
                 "completion_tokens_details": {"reasoning_tokens": 4}}}, UsageStats(12, 3, 15)),
])
def test_chat_normalization(payload, expected):
    assert parse_usage(payload) == expected


def test_messages_usage_adds_cache_and_never_adds_reasoning_twice():
    payload = {"usage": {"input_tokens": 20, "output_tokens": 9, "cache_read_input_tokens": 15,
                         "cache_creation_input_tokens": 5, "reasoning_tokens": 3,
                         "server_tool_use": {"web_search_requests": 1}}}
    assert parse_usage(payload, messages=True) == UsageStats(40, 9, 49, 15, 5, 3, 1)
    payload["usage"]["cache_read_input_tokens"] = -1
    assert parse_usage(payload, messages=True).input_tokens is None


def test_unknown_partial_reported_and_host():
    assert UsageStats().status("model") == "unknown"
    assert UsageStats(input_tokens=1).status("model") == "partial"
    assert UsageStats(0, 0, 0).status("model") == "reported"
    assert UsageStats(search_calls=1).status("search_submit") == "reported"
    assert provider_host("https://user:secret@example.com:443/path?key=hidden") == "example.com"


@pytest.mark.parametrize("valid", [True, False])
def test_sync_adapter_captures_usage_even_when_answer_is_invalid(valid):
    async def scenario():
        ledger = Ledger()
        attempt = await UsageTracker(ledger).begin("model", "example.com", "m", measurement_id="m1", query_index=0)
        body = {**chat_usage(12), "choices": [{"message": {"content": "ok"}}] if valid else []}
        provider = OpenAIChatClient("secret", "https://example.com", "m", transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json=body)))
        try:
            if valid:
                assert await asyncio.to_thread(attempt.call_sync, provider.answer, "private") == "ok"
            else:
                with pytest.raises(ProviderError):
                    await asyncio.to_thread(attempt.call_sync, provider.answer, "private")
        finally:
            provider.close()
        row = ledger.rows[attempt.id]
        assert row["outcome"] == ("success" if valid else "error")
        assert row["stats"] == UsageStats(12, 5, 17)
        assert "private" not in str(row) and "secret" not in str(row)
        assert observation.get() is None
    asyncio.run(scenario())


def test_async_shared_client_isolates_usage_and_keeps_unknown_errors():
    async def scenario():
        ledger = Ledger()
        tracker = UsageTracker(ledger)
        async def handler(request):
            import json
            user = json.loads(request.content)["messages"][1]["content"]
            await asyncio.sleep(0 if user == "12" else 0.01)
            if user == "error":
                return httpx.Response(429, text="secret")
            return httpx.Response(200, json={**chat_usage(int(user)), "choices": [{"message": {"content": "ok"}}]})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            client = SeoLlmClient("https://example.com", "secret", "judge", http)
            async def invoke(user):
                attempt = await tracker.begin("connection_test", "example.com", "judge")
                return await attempt.call_async(client.complete, "system", user)
            results = await asyncio.gather(*(invoke(v) for v in ("12", "24", "error")), return_exceptions=True)
        assert results[:2] == ["ok", "ok"] and isinstance(results[2], ProviderError)
        rows = list(ledger.rows.values())
        assert sorted(r["stats"].input_tokens for r in rows if r["outcome"] == "success") == [12, 24]
        assert next(r for r in rows if r["outcome"] == "error")["stats"] == UsageStats()
        assert observation.get() is None
    asyncio.run(scenario())


def test_cancellation_and_unavailable_ledger():
    async def scenario():
        ledger = Ledger()
        tracker = UsageTracker(ledger)
        ledger.fail_begin = True
        with pytest.raises(StorageError):
            await tracker.begin("connection_test", "example.com")
        assert not ledger.rows
        ledger.fail_begin = False
        attempt = await tracker.begin("connection_test", "example.com")
        entered = asyncio.Event()
        async def hang():
            entered.set()
            await asyncio.Event().wait()
        task = asyncio.create_task(attempt.call_async(hang))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert ledger.rows[attempt.id]["outcome"] == "cancelled"
        assert ledger.rows[attempt.id]["stats"] == UsageStats()
        attempt = await tracker.begin("connection_test", "example.com")
        ledger.fail_finish = True
        async def ok():
            capture_usage(chat_usage(9))
            return "ok"
        assert await attempt.call_async(ok) == "ok"
        assert ledger.rows[attempt.id]["outcome"] == "started"
    asyncio.run(scenario())


def test_deepseek_generation_counts_invalid_proposal_and_reported_search():
    async def scenario():
        ledger = Ledger()
        body = {"model": "model", "stop_reason": "end_turn", "content": [
            {"type": "server_tool_use", "name": "web_search", "id": "s1"},
            {"type": "web_search_tool_result", "content": []},
            {"type": "text", "text": '{"invalid":true}'},
        ], "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 7,
                       "server_tool_use": {"web_search_requests": 1}}}
        client = DeepSeekWebClient("secret", "model", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body)))
        service = ProjectGenerationService(SimpleNamespace(get=lambda _: {"brand": "Brand", "site_url": "https://brand.example"}),
                                           SimpleNamespace(build_search_client=lambda: client), UsageTracker(ledger))
        with pytest.raises(ValidationError):
            await service.generate("p1", "queries")
        row, = ledger.rows.values()
        assert row["operation"] == "generation" and row["project"] == "p1"
        assert row["stats"] == UsageStats(17, 5, 22, 7, None, None, 1)
    asyncio.run(scenario())


def test_yandex_submission_is_recorded_but_poll_is_not_a_new_search():
    async def scenario():
        ledger = Ledger()
        def handler(request):
            return httpx.Response(200, json={"id": "op1", "done": False})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            gateway = YandexSearchGateway("secret", "folder", http)
            attempt = await UsageTracker(ledger).begin("search_submit", "yandex", measurement_id="m", query_index=0)
            assert await attempt.call_async(gateway.submit, "query", 213) == "op1"
            assert await gateway.result("op1") is None
        row, = ledger.rows.values()
        assert row["stats"] == UsageStats(search_calls=1)
    asyncio.run(scenario())


def test_worker_recovery_tracks_only_new_external_calls():
    async def scenario():
        ledger = Ledger()
        repo = Repository(3)
        plan = recovery_plan(models=[(2, "p")], sentiments={(1, "p"): "saved"}, search={0: "existing", 2: None})
        class Provider:
            def answer(self, text):
                capture_usage(chat_usage(10))
                return SimpleNamespace(text="new")
            def close(self):
                pass
        class Classifier:
            async def classify(self, brand, text):
                capture_usage(chat_usage(20))
                return object()
        class Gateway:
            async def submit(self, text, region):
                capture_search_submission()
                return "new-op"
            async def result(self, operation):
                return []
        await MeasurementWorker(repo, usage=UsageTracker(ledger)).run("m", asyncio.Event(), {"p": Provider()},
                                                                       Classifier(), Gateway(), recovery=plan)
        rows = list(ledger.rows.values())
        assert [(r["operation"], r["query"]) for r in rows] == [("sentiment", 1), ("model", 2), ("sentiment", 2), ("search_submit", 2)]
        assert all(r["measurement"] == "m" and r["outcome"] == "success" for r in rows)
        assert rows[1]["provider"] == "example.com" and rows[1]["model"] == "model"
    asyncio.run(scenario())


def test_late_usage_is_recorded_after_model_timeout_without_replay():
    async def scenario():
        ledger = Ledger()
        entered, release = threading.Event(), threading.Event()
        repo = Repository(1)
        class Provider:
            def answer(self, text):
                entered.set()
                assert release.wait(5)
                capture_usage(chat_usage(30))
                return SimpleNamespace(text="late")
            def close(self):
                pass
        worker = MeasurementWorker(repo, usage=UsageTracker(ledger), model_timeout=0.1)
        task = asyncio.create_task(worker.run("m", asyncio.Event(), {"p": Provider()}, None))
        try:
            await wait_thread(entered)
            await task
            row, = ledger.rows.values()
            assert row["outcome"] == "started"
            assert ("answer", (0, "p"), False) in repo.events
        finally:
            release.set()
            await worker.drain()
        assert row["stats"] == UsageStats(30, 5, 35) and row["outcome"] == "success"
        assert len(ledger.rows) == 1
    asyncio.run(scenario())


def test_worker_does_not_dispatch_if_usage_reservation_fails():
    async def scenario():
        ledger = Ledger()
        ledger.fail_begin = True
        repo = Repository(1)
        calls = []
        provider = SimpleNamespace(answer=lambda text: calls.append(text), close=lambda: None)
        await MeasurementWorker(repo, usage=UsageTracker(ledger)).run("m", asyncio.Event(), {"p": provider}, None)
        assert not calls and not ledger.rows
        assert repo.events[-1] == ("finish", "failed")
    asyncio.run(scenario())


def test_manual_service_connection_probe_is_global_usage():
    from app.service.seo_settings import SeoSettingsService

    async def scenario():
        ledger = Ledger()
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json={
            **chat_usage(8), "choices": [{"message": {"content": "OK"}}],
        }))
        async with httpx.AsyncClient(transport=transport) as http:
            settings = SimpleNamespace(configured=True, api_key="secret", endpoint="https://example.com/chat", model="judge")
            service = SeoSettingsService(SimpleNamespace(load=lambda: settings), http, UsageTracker(ledger))
            assert await service.test() == {"ok": True, "model": "judge"}
        row, = ledger.rows.values()
        assert row["operation"] == "connection_test" and row["project"] is None
        assert row["model"] == "judge" and row["stats"] == UsageStats(8, 5, 13)
    asyncio.run(scenario())
