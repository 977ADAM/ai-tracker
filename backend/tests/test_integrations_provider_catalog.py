from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.core.errors import ProviderError, ValidationError
from app.domain.api_usage import UsageObservation, observation
from app.integrations.provider_catalog import (
    PROVIDERS,
    build_catalog_answer_provider,
    catalog_model_search,
    list_catalog_models,
)

FOLDER = "b1example"
YANDEX_MODEL = f"gpt://{FOLDER}/aliceai-llm/latest"
VISIBLE = "https://example.com/doc"


def models(provider: str, respond, folder: str | None = None):
    return asyncio.run(list_catalog_models(provider, "secret", folder, transport=httpx.MockTransport(respond)))


def execute(provider: str, model: str, respond, *, folder=None, search=False):
    client = build_catalog_answer_provider(
        provider, model, "secret", folder, search, transport=httpx.MockTransport(respond),
    )
    usage = UsageObservation()
    token = observation.set(usage)
    try:
        return client.answer("Prompt"), usage.stats
    finally:
        client.close()
        observation.reset(token)


def test_registry_contains_only_requested_providers():
    assert list(PROVIDERS) == [
        "openai", "google", "google-ai-overviews", "deepseek", "anthropic",
        "xai", "perplexity", "yandex", "yandex-gensearch", "mistral",
    ]
    with pytest.raises(ValidationError):
        build_catalog_answer_provider("https://override.invalid", "text", "secret", None, False)


def test_google_ai_overviews_sends_search_query_and_keeps_text_and_sources():
    def no_discovery_request(_request):
        pytest.fail("AI Overviews exposes a single fixed option")

    [option] = models("google-ai-overviews", no_discovery_request)
    assert (option["id"], option["search_mode"]) == ("ai-overviews", "always")
    with pytest.raises(ValidationError):
        build_catalog_answer_provider("google-ai-overviews", "ai-overviews", "secret", None, False)

    def respond(request):
        assert request.method == "GET"
        assert str(request.url) == "https://api.openwebninja.com/ai-overviews/ai-overviews?q=Prompt"
        assert request.headers["x-api-key"] == "secret"
        assert not request.content
        return httpx.Response(200, json={
            "status": "OK",
            "parameters": {"q": "Prompt"},
            "data": {
                "search_returned_ai_overviews": True,
                "text_parts": [
                    {"type": "paragraph", "text": "Рекомендации."},
                    {"type": "list", "list": [
                        {"title": "Первый вариант", "text": "Описание.", "sub_items": [{"text": "Описание."}]},
                        {"title": "Второй вариант", "sub_items": [{"text": "Подробности."}]},
                    ]},
                ],
                "reference_links": [{"link": VISIBLE, "title": "Источник", "snippet": "Описание страницы."}],
            },
        })

    answer, usage = execute("google-ai-overviews", "ai-overviews", respond, search=True)
    assert answer.text == "Рекомендации.\n\nПервый вариант Описание.\n\nВторой вариант Подробности."
    assert (answer.answer_mode, answer.search_status) == ("catalog_web", "completed")
    assert [citation.url for citation in answer.citations] == [VISIBLE]
    assert answer.citations[0].cited_text is None
    assert [result.url for result in answer.search_results] == [VISIBLE]
    assert answer.search_queries == ("Prompt",)
    assert usage.search_calls == 1 and usage.input_tokens is None


def test_google_ai_overviews_reports_absent_block_as_a_failed_answer():
    def respond(_request):
        return httpx.Response(200, json={
            "status": "OK",
            "data": {"search_returned_ai_overviews": False, "text_parts": [], "reference_links": []},
        })

    with pytest.raises(ProviderError, match="Google не показал AI Overview") as error:
        execute("google-ai-overviews", "ai-overviews", respond, search=True)
    assert error.value.kind == "payload"


def test_alice_in_search_uses_gensearch_and_keeps_cited_sources():
    def no_discovery_request(_request):
        pytest.fail("GenSearch exposes a single fixed option and has no model discovery endpoint")

    [option] = models("yandex-gensearch", no_discovery_request, FOLDER)
    assert option["id"] == "gensearch"
    assert option["search_mode"] == "always"

    def respond(request):
        assert request.method == "POST"
        assert str(request.url) == "https://searchapi.api.cloud.yandex.net/v2/gen/search"
        assert request.headers["authorization"] == "Api-Key secret"
        assert json.loads(request.content) == {
            "folderId": FOLDER,
            "messages": [{"role": "ROLE_USER", "content": "Prompt"}],
            "enableRichStructuredAnswer": True,
        }
        return httpx.Response(200, json=[{
            "message": {"role": "ROLE_ASSISTANT", "content": "Ответ со ссылками"},
            "sources": [
                {"url": VISIBLE, "title": "Источник", "used": True},
                {"url": "https://example.org/other", "title": "Дополнительный источник", "used": False},
            ],
            "searchQueries": [{"text": "уточнённый запрос", "reqId": "id"}],
        }])

    answer, usage = execute("yandex-gensearch", "gensearch", respond, folder=FOLDER, search=True)
    assert answer.text == "Ответ со ссылками"
    assert (answer.answer_mode, answer.search_status, answer.model) == ("catalog_web", "completed", "gensearch")
    assert [citation.url for citation in answer.citations] == [VISIBLE]
    assert [result.url for result in answer.search_results] == [VISIBLE, "https://example.org/other"]
    assert answer.search_queries == ("уточнённый запрос",)
    assert usage.search_calls == 1 and usage.input_tokens is None


@pytest.mark.parametrize(("provider", "path", "data", "expected"), [
    ("openai", "/v1/models", [{"id": "future-assistant"}, {"id": "text-embedding-3-small"}], "future-assistant"),
    ("deepseek", "/models", [{"id": "deepseek-future"}], "deepseek-future"),
    ("xai", "/v1/language-models", [{"id": "grok-future"}], "grok-future"),
    ("perplexity", "/v1/models", [{"id": "anthropic/claude"}, {"id": "perplexity/nemotron"},
                                 {"id": "perplexity/sonar"}], "perplexity/sonar"),
    ("yandex", "/v1/models", [{"id": YANDEX_MODEL}, {"id": "gpt://another/foreign"},
                             {"id": f"emb://{FOLDER}/text-embedding"}], YANDEX_MODEL),
    ("mistral", "/v1/models", [{"id": "future-mistral", "capabilities": {"completion_chat": True}},
                              {"id": "unknown-vector", "capabilities": {"completion_chat": False}}],
     "future-mistral"),
])
def test_model_list_uses_official_api_and_filters_non_text(provider, path, data, expected):
    def respond(request):
        assert request.method == "GET"
        assert request.url.path == path
        assert request.headers["authorization"] == ("Api-Key secret" if provider == "yandex" else "Bearer secret")
        if provider == "yandex":
            assert request.headers["openai-project"] == FOLDER
        return httpx.Response(200, json={"data": data + [data[0]]})

    assert [row["id"] for row in models(provider, respond, FOLDER if provider == "yandex" else None)] == [expected]


def test_claude_discovery_follows_cursor_and_uses_api_key_header():
    requests = []

    def respond(request):
        assert request.headers["x-api-key"] == "secret"
        assert request.headers["anthropic-version"] == "2023-06-01"
        requests.append(request.url.params.get("after_id"))
        if len(requests) == 1:
            return httpx.Response(200, json={"data": [{"id": "claude-sonnet-4-6", "display_name": "Sonnet"}],
                                             "last_id": "claude-sonnet-4-6", "has_more": True})
        return httpx.Response(200, json={"data": [{"id": "claude-future"}], "has_more": False})

    rows = models("anthropic", respond)
    assert requests == [None, "claude-sonnet-4-6"]
    assert {row["name"] for row in rows} == {"Sonnet", "claude-future"}
    assert {row["search_mode"] for row in rows} == {"optional", "unsupported"}


def test_gemini_discovery_follows_page_token_and_filters_generation_modes():
    future = {"name": "models/gemini-future", "displayName": "Future",
              "supportedGenerationMethods": ["generateContent"]}
    requests = []

    def respond(request):
        assert request.headers["x-goog-api-key"] == "secret"
        assert "secret" not in str(request.url)
        requests.append(request.url.params.get("pageToken"))
        if len(requests) == 1:
            return httpx.Response(200, json={"models": [
                future, {"name": "models/embedding", "supportedGenerationMethods": ["embedContent"]},
                {"name": "models/imagen-future", "supportedGenerationMethods": ["generateContent"]},
            ], "nextPageToken": "opaque+token"})
        return httpx.Response(200, json={"models": [future]})

    rows = models("google", respond)
    assert requests == [None, "opaque+token"]
    assert [(row["id"], row["search_mode"]) for row in rows] == [(future["name"], "unsupported")]


@pytest.mark.parametrize(("status", "kind"), [
    (401, "authorization"), (403, "authorization"), (429, "rate_limit"), (500, "unavailable"),
])
def test_discovery_errors_are_safe(status, kind):
    with pytest.raises(ProviderError) as error:
        models("openai", lambda _: httpx.Response(status, json={"secret": "upstream-body"},
                                                 headers={"Retry-After": "19"}))
    assert error.value.kind == kind
    assert error.value.status_code == status
    assert "secret" not in str(error.value)
    assert "upstream-body" not in str(error.value)
    if status == 429:
        assert error.value.retry_after == 19


def test_discovery_does_not_follow_redirects_or_expose_timeout_details():
    requests = []

    def redirect(request):
        requests.append(request.url.host)
        return httpx.Response(302, headers={"location": "https://unrelated.invalid/api"})

    with pytest.raises(ProviderError, match="временно"):
        models("openai", redirect)
    assert requests == ["api.openai.com"]

    def timeout(request):
        raise httpx.ReadTimeout("upstream included secret", request=request)

    with pytest.raises(ProviderError) as error:
        models("openai", timeout)
    assert error.value.kind == "timeout"
    assert "secret" not in str(error.value)


def responses_body(*extra, **usage):
    return {"status": "completed", "model": "actual-version", "output": [
        *extra, {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK [1]"}]},
    ], "usage": {"input_tokens": 11, "output_tokens": 5, "total_tokens": 16, **usage}}


CHAT_BODY = {"model": "actual-version", "choices": [{"message": {"content": "OK"}}],
             "usage": {"prompt_tokens": 11, "completion_tokens": 5, "total_tokens": 16}}


@pytest.mark.parametrize(("provider", "model", "path", "payload"), [
    ("openai", "gpt-4o", "/v1/chat/completions", CHAT_BODY),
    ("google", "models/gemini", "/v1beta/models/gemini:generateContent",
     {"modelVersion": "actual-version", "candidates": [{"content": {"parts": [{"text": "reasoning", "thought": True},
                                                                               {"text": "OK"}]}}],
      "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 2, "thoughtsTokenCount": 3,
                        "totalTokenCount": 16}}),
    ("deepseek", "deepseek-v4-pro", "/chat/completions", CHAT_BODY),
    ("anthropic", "claude-sonnet-4-6", "/v1/messages",
     {"model": "actual-version", "stop_reason": "end_turn", "content": [{"type": "text", "text": "OK"}],
      "usage": {"input_tokens": 10, "cache_read_input_tokens": 1, "output_tokens": 5}}),
    ("xai", "grok-4", "/v1/responses", responses_body()),
    ("perplexity", "perplexity/sonar", "/v1/agent", responses_body()),
    ("yandex", YANDEX_MODEL, "/v1/chat/completions", CHAT_BODY),
    ("mistral", "future-mistral", "/v1/chat/completions", CHAT_BODY),
])
def test_plain_answer_from_every_provider(provider, model, path, payload):
    def respond(request):
        assert request.method == "POST"
        assert request.url.path == path
        body = json.loads(request.content)
        assert not body.get("tools")
        assert "Prompt" in str(body)
        if provider == "yandex":
            assert request.url.host == "ai.api.cloud.yandex.net"
            assert request.headers["authorization"] == "Api-Key secret"
            assert request.headers["openai-project"] == FOLDER
            assert body == {"model": YANDEX_MODEL, "messages": [{"role": "user", "content": "Prompt"}]}
        if provider == "perplexity":
            assert body["tool_choice"] == "none"
        return httpx.Response(200, json=payload)

    answer, usage = execute(provider, model, respond, folder=FOLDER if provider == "yandex" else None)
    assert answer.text.startswith("OK")
    assert answer.answer_mode == "text"
    assert answer.model == "actual-version"
    assert answer.search_status == "not_requested"
    assert (usage.input_tokens, usage.output_tokens, usage.total_tokens, usage.search_calls) == (11, 5, 16, 0)


def test_openai_responses_search_preserves_structured_evidence():
    payload = responses_body({"type": "web_search_call", "status": "completed", "action": {
        "type": "search", "query": "structured query", "sources": [{"url": VISIBLE, "title": "Source"}],
    }})
    payload["output"][1]["content"][0]["annotations"] = [
        {"type": "url_citation", "url": VISIBLE, "start_index": 0, "end_index": 2},
    ]

    def respond(request):
        assert request.url.path == "/v1/responses"
        assert json.loads(request.content)["tool_choice"] == "required"
        return httpx.Response(200, json=payload)

    answer, usage = execute("openai", "gpt-4o", respond, search=True)
    assert answer.answer_mode == "catalog_web"
    assert answer.search_status == "completed"
    assert answer.search_queries == ("structured query",)
    assert answer.citations[0].cited_text == "OK"
    assert answer.search_results[0].url == VISIBLE
    assert answer.search_calls == usage.search_calls == 1


def test_perplexity_keeps_search_queries_source_numbers_and_usage():
    payload = responses_body({"type": "search_results", "queries": ["product comparison"],
                              "results": [{"id": 1, "url": VISIBLE, "title": "Doc"}]},
                             tool_calls_details={"search_web": {"invocation": 2}})
    answer, usage = execute("perplexity", "perplexity/sonar", lambda request: httpx.Response(200, json=payload),
                            search=True)
    assert answer.search_queries == ("product comparison",)
    assert answer.citations[0].url == VISIBLE
    assert answer.search_calls == usage.search_calls == 2


def test_deepseek_keeps_opened_page_urls_as_sources():
    page_url = "https://example.com/article"
    payload = responses_body(
        {"type": "web_search_call", "status": "completed", "action": {"type": "search"}},
        {"type": "web_search_call", "status": "completed", "action": {"type": "open_page", "url": VISIBLE}},
        {"type": "web_search_call", "status": "completed", "action": {"type": "open_page", "url": page_url},
         "page": {"url": page_url, "title": "Opened article"}},
        {"type": "web_search_call", "status": "failed", "action": {"type": "open_page", "url": "https://example.com/failed"}},
        server_tool_use={"tool_search": 1},
    )
    answer, _ = execute("deepseek", "deepseek-v4-pro", lambda request: httpx.Response(200, json=payload), search=True)

    assert [(source.url, source.title) for source in answer.search_results] == [
        (VISIBLE, None), (page_url, "Opened article"),
    ]
    assert answer.citations == ()


@pytest.mark.parametrize(("provider", "model", "payload", "expected_calls"), [
    ("deepseek", "deepseek-v4-pro", responses_body(
        {"type": "web_search_call", "status": "completed", "action": {"type": "search", "query": "q"}},
        server_tool_use={"tool_search": 1},
    ), 1),
    ("xai", "grok-4", responses_body(num_server_side_tools_used=2), 2),
    ("yandex", YANDEX_MODEL, responses_body({"type": "web_search_call", "status": "completed",
                                             "action": {"type": "search"}}), 1),
    ("anthropic", "claude-sonnet-4-6", {
        "stop_reason": "end_turn", "content": [
            {"type": "server_tool_use", "name": "web_search", "input": {"query": "q"}},
            {"type": "web_search_tool_result", "content": [{"type": "web_search_result", "url": VISIBLE}]},
            {"type": "text", "text": "OK"},
        ], "usage": {"server_tool_use": {"web_search_requests": 1}},
    }, 1),
    ("mistral", "mistral-medium-latest", {"outputs": [
        {"type": "tool.execution", "name": "web_search", "completed_at": "valid",
         "arguments": '{"query":"q"}'},
        {"type": "message.output", "content": [{"type": "text", "text": "OK"},
                                               {"type": "tool_reference", "tool": "web_search", "url": VISIBLE}]},
    ], "usage": {"connectors": {"web_search": 1}}}, 1),
])
def test_native_search_requires_tool_and_parses_provider_evidence(provider, model, payload, expected_calls):
    def respond(request):
        body = json.loads(request.content)
        if provider == "anthropic":
            assert body["tool_choice"] == {"type": "tool", "name": "web_search"}
        elif provider == "mistral":
            assert body["completion_args"] == {"tool_choice": "required"}
            assert request.url.path == "/v1/conversations"
        else:
            assert body["tool_choice"] == "required"
        assert len(body["tools"]) == 1
        assert "Prompt" in str(body)
        return httpx.Response(200, json=payload)

    answer, usage = execute(provider, model, respond, folder=FOLDER if provider == "yandex" else None, search=True)
    assert answer.search_status == "completed"
    assert answer.search_calls == usage.search_calls == expected_calls


def test_always_search_models_and_unsupported_modes():
    assert catalog_model_search("openai", "gpt-4o-search-preview")[0] == "always"
    with pytest.raises(ValidationError, match="всегда"):
        build_catalog_answer_provider("openai", "gpt-4o-search-preview", "secret", None, False)
    with pytest.raises(ValidationError, match="решению"):
        build_catalog_answer_provider("google", "models/gemini", "secret", None, True)
    with pytest.raises(ValidationError, match="deepseek-v4-pro"):
        build_catalog_answer_provider("deepseek", "deepseek-flash", "secret", None, True)
    with pytest.raises(ValidationError):
        build_catalog_answer_provider("google", "models/../outside", "secret", None, False)


@pytest.mark.parametrize(("provider", "model"), [
    ("openai", "gpt-4o"), ("deepseek", "deepseek-v4-pro"), ("perplexity", "perplexity/sonar"), ("xai", "grok-4"),
])
def test_required_search_fails_closed_for_plain_api_answers(provider, model):
    with pytest.raises(ProviderError, match="не подтвердил"):
        execute(provider, model, lambda _: httpx.Response(200, json=responses_body()), search=True)


def test_openai_always_search_endpoint_preserves_native_chat_citations():
    payload = {"model": "gpt-4o-search-preview-2025-03-11", "choices": [{"message": {
        "content": "OK",
        "annotations": [{"type": "url_citation", "url_citation": {
            "url": VISIBLE, "title": "Doc", "start_index": 0, "end_index": 2,
        }}],
    }}]}

    def respond(request):
        assert request.url.path == "/v1/chat/completions"
        assert json.loads(request.content)["web_search_options"] == {}
        return httpx.Response(200, json=payload)

    answer, usage = execute("openai", "gpt-4o-search-preview", respond, search=True)
    assert answer.citations[0].url == VISIBLE
    assert answer.search_status == "completed"
    assert answer.search_calls is None
    assert usage.search_calls is None


def test_plain_perplexity_rejects_an_unexpected_search():
    payload = responses_body({"type": "search_results", "results": [{"id": 1, "url": VISIBLE}]})
    with pytest.raises(ProviderError, match="при отключённом"):
        execute("perplexity", "perplexity/sonar", lambda _: httpx.Response(200, json=payload))
