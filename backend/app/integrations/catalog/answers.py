"""Translate provider-native answers into measurement text, usage and evidence."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import replace
from decimal import Decimal, localcontext
from typing import Any, Literal

import httpx

from app.core.errors import ProviderError
from app.domain.api_usage import capture_responses_usage, capture_usage, observation
from app.domain.seo_answer import Citation, SearchResult, SeoAnswer, normalize_sources
from app.integrations.catalog.http import (
    counter,
    invalid,
    mapping,
    objects,
    request_json,
    string,
)

Parser = Callable[[dict[str, Any], str, bool], SeoAnswer]
NO_SEARCH = "API не подтвердил выполнение обязательного веб-поиска"


class JsonAnswerClient:
    def __init__(
        self, endpoint: str, headers: Mapping[str, str], model: str, search: bool,
        request_data: Callable[[str], dict[str, Any]], parse: Parser,
        transport: httpx.AsyncBaseTransport | None = None,
        *, allow_single_array_result: bool = False, method: Literal["GET", "POST"] = "POST",
    ) -> None:
        self.endpoint, self.headers, self.model, self.search = endpoint, headers, model, search
        self.request_data, self.parse, self.transport = request_data, parse, transport
        self.allow_single_array_result = allow_single_array_result
        self.method = method

    def answer(self, prompt: str) -> SeoAnswer:
        return asyncio.run(self.answer_async(prompt))

    async def answer_async(self, prompt: str) -> SeoAnswer:
        data = self.request_data(prompt)
        async with httpx.AsyncClient(transport=self.transport, follow_redirects=False, timeout=120) as client:
            payload = await request_json(
                client, self.method, self.endpoint, self.headers, timeout=120,
                params=data if self.method == "GET" else None,
                body=data if self.method == "POST" else None,
                allow_single_array_result=self.allow_single_array_result,
            )
        answer = self.parse(payload, self.model, self.search)
        if not self.search and (usage := observation.get()) is not None:
            # Text-only requests pay for tokens and make zero search calls.
            usage.stats = replace(usage.stats, search_calls=0)
        return answer

    def close(self) -> None:
        pass  # Each request owns its HTTP client.


def text_answer(texts: list[str], model: str) -> SeoAnswer:
    text = "\n\n".join(texts)
    if not text.strip():
        raise invalid()
    return SeoAnswer(text, "text", "not_requested", (), (), model, None)


def search_answer(
    texts: list[str], model: str, results: list[SearchResult], citations: list[Citation],
    calls: int | None, queries: list[str],
) -> SeoAnswer:
    answer = text_answer(texts, model)
    pages, refs = normalize_sources(results, citations)
    return SeoAnswer(answer.text, "catalog_web", "completed", pages, refs, model, calls, tuple(dict.fromkeys(queries)))


def google_ai_overviews_answer(payload: dict[str, Any], requested_model: str, _search: bool) -> SeoAnswer:
    data = mapping(payload.get("data"))
    if payload.get("status") != "OK":
        raise invalid()
    capture_responses_usage(payload, 1)
    if data.get("search_returned_ai_overviews") is False:
        raise ProviderError("Google не показал AI Overview для этого запроса", kind="payload")
    if data.get("search_returned_ai_overviews") is not True:
        raise invalid()

    texts: list[str] = []
    for part in objects(data.get("text_parts")):
        if part.get("type") == "list":
            texts.extend(_overview_list_item(item) for item in objects(part.get("list")))
        elif text := string(part.get("text")):
            texts.append(text)

    results: list[SearchResult] = []
    citations: list[Citation] = []
    for ref in objects(data.get("reference_links", [])):
        if url := string(ref.get("link")):
            title = string(ref.get("title"))
            results.append(SearchResult(url, title))
            citations.append(Citation(url, title, None, 0, len(citations) + 1))
    query = string(mapping(payload.get("parameters")).get("q"))
    return search_answer(texts, requested_model, results, citations, 1, [query] if query else [])


def _overview_list_item(item: dict[str, Any]) -> str:
    text = string(item.get("text"))
    if text is None:
        # OpenWeb Ninja normally includes the sub-items in the parent text.
        text = " ".join(
            value for sub_item in objects(item.get("sub_items") or [])
            for field in ("title", "text")
            if (value := string(sub_item.get(field)))
        )
    return " ".join(filter(None, (string(item.get("title")), text)))


def chat_answer(payload: dict[str, Any], requested_model: str, _search: bool) -> SeoAnswer:
    capture_usage(payload)
    choices = objects(payload.get("choices"))
    message = mapping(choices[0].get("message")) if choices else {}
    content = message.get("content")
    if isinstance(content, list):
        texts = [text for item in objects(content) if item.get("type") == "text" if (text := string(item.get("text")))]
    else:
        texts = [content] if isinstance(content, str) else []
    return text_answer(texts, string(payload.get("model")) or requested_model)


def gemini_answer(payload: dict[str, Any], model: str, _search: bool) -> SeoAnswer:
    usage = mapping(payload.get("usageMetadata"))
    output = counter(usage.get("candidatesTokenCount"))
    thinking = counter(usage.get("thoughtsTokenCount"))
    capture_responses_usage({"usage": {
        "input_tokens": usage.get("promptTokenCount"),
        "output_tokens": output + (thinking or 0) if output is not None else None,
        "total_tokens": usage.get("totalTokenCount"),
        "input_tokens_details": {"cached_tokens": usage.get("cachedContentTokenCount")},
        "output_tokens_details": {"reasoning_tokens": thinking},
    }}, None)
    candidates = objects(payload.get("candidates"))
    parts = objects(mapping(candidates[0].get("content")).get("parts")) if candidates else []
    texts = [text for part in parts if part.get("thought") is not True if (text := string(part.get("text")))]
    return text_answer(texts, string(payload.get("modelVersion")) or model)


def _search_results(items: list[dict[str, Any]]) -> list[SearchResult]:
    return [SearchResult(url, string(item.get("title"))) for item in items if (url := string(item.get("url")))]


def gensearch_answer(payload: dict[str, Any], model: str, _search: bool) -> SeoAnswer:
    # GenSearch reports one billable request without token counts or a price.
    capture_responses_usage(payload, 1)
    if payload.get("isAnswerRejected") is True:
        raise ProviderError("Генеративный поиск Яндекса отклонил запрос", kind="payload")
    text = string(mapping(payload.get("message")).get("content"))
    if text is None:
        raise invalid()
    sources = objects(payload.get("sources", []))
    cited = _search_results([source for source in sources if source.get("used") is True])
    citations = [
        Citation(source.url, source.title, None, 1, index)
        for index, source in enumerate(cited, 1)
    ]
    queries = [
        query_text for query in objects(payload.get("searchQueries", []))
        if (query_text := string(query.get("text")))
    ]
    return search_answer([text], model, _search_results(sources), citations, 1, queries)


def claude_answer(payload: dict[str, Any], requested_model: str, search: bool) -> SeoAnswer:
    capture_usage(payload, messages=True)
    model = string(payload.get("model")) or requested_model
    if payload.get("stop_reason") not in ("end_turn", "max_tokens", "stop_sequence"):
        raise invalid()
    texts: list[str] = []
    queries: list[str] = []
    results: list[SearchResult] = []
    citations: list[Citation] = []
    completed = 0
    for block in objects(payload.get("content")):
        kind = block.get("type")
        if kind == "text" and (text := string(block.get("text"))):
            if search:
                for ref in objects(block.get("citations") or []):
                    if url := string(ref.get("url")):
                        citations.append(Citation(url, string(ref.get("title")), string(ref.get("cited_text")),
                                                  len(texts), len(citations) + 1))
            texts.append(text)
        if search and kind == "server_tool_use" and block.get("name") == "web_search":
            query = string(mapping(block.get("input")).get("query"))
            if query:
                queries.append(query)
        if search and kind == "web_search_tool_result" and isinstance(block.get("content"), list):
            pages = objects(block["content"])
            if all(page.get("type") == "web_search_result" for page in pages):
                completed += 1
                results.extend(_search_results(pages))
    if not search:
        return text_answer(texts, model)
    if not completed:
        raise ProviderError(NO_SEARCH, kind="payload")
    calls = counter(mapping(mapping(payload.get("usage")).get("server_tool_use")).get("web_search_requests"))
    return search_answer(texts, model, results, citations, calls if calls is not None else completed, queries)


def responses_answer(
    payload: dict[str, Any], requested_model: str, search: bool, *, provider: str,
) -> SeoAnswer:
    usage = mapping(payload.get("usage"))
    calls = None
    if provider == "deepseek":
        calls = counter(mapping(usage.get("server_tool_use")).get("tool_search"))
    elif provider == "perplexity":
        calls = counter(mapping(mapping(usage.get("tool_calls_details")).get("search_web")).get("invocation"))
    elif provider == "xai":
        # The request declares only web_search, so only this tool can be billed.
        calls = counter(usage.get("num_server_side_tools_used"))
    cost, search_cost = _reported_costs(usage, provider, search)
    capture_responses_usage(payload, calls, reported_cost_usd=cost, reported_search_cost_usd=search_cost)
    if payload.get("status") != "completed":
        raise invalid()

    model = string(payload.get("model")) or requested_model
    texts: list[str] = []
    results: list[SearchResult] = []
    citations: list[Citation] = []
    queries: list[str] = []
    references: dict[str, SearchResult] = {}
    typed_searches = 0
    search_evidence = False
    for item in objects(payload.get("output")):
        kind = item.get("type")
        if not search and (kind in ("web_search_call", "search_results") or calls):
            raise ProviderError("API выполнил поиск при отключённом веб-поиске", kind="payload")
        if search and kind == "web_search_call" and item.get("status") == "completed":
            action = mapping(item.get("action"))
            if action.get("type") in ("search", None):
                search_evidence = True
                typed_searches += int(action.get("type") == "search")
            query = string(action.get("query"))
            if query:
                queries.append(query)
            candidate_queries = action.get("queries")
            if isinstance(candidate_queries, list):
                queries.extend(query for value in candidate_queries if (query := string(value)))
            results.extend(_search_results(objects(action.get("sources") or [])))
            if provider == "deepseek":
                results.extend(_search_results([mapping(item.get("page")), action]))
        if search and provider == "perplexity" and kind == "search_results":
            raw_queries = item.get("queries")
            if isinstance(raw_queries, list):
                queries.extend(query for value in raw_queries if (query := string(value)))
            for page in objects(item.get("results")):
                if url := string(page.get("url")):
                    result = SearchResult(url, string(page.get("title")))
                    results.append(result)
                    if type(page.get("id")) is int or isinstance(page.get("id"), str):
                        references[str(page["id"])] = result
            search_evidence = True
        if kind != "message" or item.get("role") != "assistant":
            continue
        for block in objects(item.get("content")):
            if block.get("type") != "output_text" or not (text := string(block.get("text"))):
                continue
            if search:
                _annotations(text, len(texts), objects(block.get("annotations") or []), citations, provider)
                if provider == "perplexity":
                    for marker in re.finditer(r"\[(\d+)\]", text):
                        if ref := references.get(marker[1]):
                            citations.append(Citation(ref.url, ref.title, None, len(texts), len(citations) + 1))
            texts.append(text)

    if not search:
        return text_answer(texts, model)
    # Yandex documents URL annotations as its successful grounding evidence.
    if provider == "yandex" and citations:
        search_evidence = True
    # xAI reports aggregate count and URL citations for its server-side tools.
    if provider == "xai" and citations:
        search_evidence = True
    if not search_evidence and not (calls and provider in {"deepseek", "perplexity", "xai"}):
        raise ProviderError(NO_SEARCH, kind="payload")
    if calls is None and typed_searches:
        calls = typed_searches
    if calls is not None:
        capture_responses_usage(payload, calls, reported_cost_usd=cost, reported_search_cost_usd=search_cost)
    for citation in citations:
        results.append(SearchResult(citation.url, citation.title))
    return search_answer(texts, model, results, citations, calls, queries)


def _reported_costs(
    usage: dict[str, Any], provider: str, search: bool,
) -> tuple[Decimal | None, Decimal | None]:
    if provider == "xai":
        # Grok returns an integer USD tick, including all server-side tools.
        ticks = usage.get("cost_in_usd_ticks")
        if type(ticks) is int and 0 <= ticks < 10**36:
            with localcontext(prec=48):
                return Decimal(ticks).scaleb(-10), None
    if provider == "perplexity":
        costs = mapping(usage.get("cost"))
        if costs.get("currency", "USD") != "USD":
            return None, None
        total = _usd(costs.get("total_cost"))
        search_cost = _usd(costs.get("tool_calls_cost")) if search else None
        other_tools = mapping(usage.get("tool_calls_details")).items()
        if any(name != "search_web" and counter(mapping(details).get("invocation")) != 0
               for name, details in other_tools):
            search_cost = None
        if total is not None and search_cost is not None and search_cost > total:
            search_cost = None
        # Agent API total_cost already includes tool_calls_cost.
        return total, search_cost
    return None, None


def _usd(value: object) -> Decimal | None:
    if type(value) not in (int, Decimal):
        return None
    amount = Decimal(value)
    if not amount.is_finite() or not 0 <= amount < 10**26:
        return None
    with localcontext(prec=48):
        rounded = amount.quantize(Decimal("0.000000000001"))
    return rounded if rounded == amount else None


def _annotations(
    text: str, block_index: int, refs: list[dict[str, Any]], citations: list[Citation], provider: str,
) -> None:
    for ref in refs:
        if ref.get("type") != "url_citation":
            continue
        raw = mapping(ref.get("url_citation")) or ref
        url = string(raw.get("url"))
        if not url:
            continue
        if provider == "yandex" and "://" not in url:
            url = "https://" + url
        start, end = raw.get("start_index"), raw.get("end_index")
        excerpt = text[start:end] if type(start) is int and type(end) is int and 0 <= start < end <= len(text) else None
        citations.append(Citation(url, string(raw.get("title")), excerpt, block_index, len(citations) + 1))


def openai_search_chat_answer(payload: dict[str, Any], requested_model: str, search: bool) -> SeoAnswer:
    answer = chat_answer(payload, requested_model, search)
    message = payload["choices"][0]["message"]
    citations: list[Citation] = []
    _annotations(answer.text, 0, objects(message.get("annotations") or []), citations, "openai")
    if not citations:
        raise ProviderError(NO_SEARCH, kind="payload")
    return search_answer([answer.text], answer.model,
                         [SearchResult(ref.url, ref.title) for ref in citations], citations, None, [])


def mistral_search_answer(payload: dict[str, Any], requested_model: str, _search: bool) -> SeoAnswer:
    usage = mapping(payload.get("usage"))
    calls = counter(mapping(usage.get("connectors")).get("web_search"))
    responses_usage = {"usage": {
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
    }}
    capture_responses_usage(responses_usage, calls)
    queries: list[str] = []
    citations: list[Citation] = []
    texts: list[str] = []
    model = requested_model
    completed = 0

    for item in objects(payload.get("outputs")):
        if item.get("type") == "tool.execution" and item.get("name") == "web_search":
            info = mapping(item.get("info"))
            if string(item.get("completed_at")) and not info.get("error"):
                completed += 1
                arguments = string(item.get("arguments"))
                if arguments:
                    try:
                        parsed = mapping(json.loads(arguments))
                    except ValueError:
                        parsed = {}
                    if query := string(parsed.get("query")):
                        queries.append(query)
        if item.get("type") != "message.output" or item.get("role", "assistant") != "assistant":
            continue
        model = string(item.get("model")) or model
        content = item.get("content")
        if isinstance(content, str):
            texts.append(content)
            continue
        pieces: list[str] = []
        for part in objects(content):
            if part.get("type") == "text" and isinstance(part.get("text"), str):
                pieces.append(part["text"])
            if (part.get("type") == "tool_reference" and part.get("tool") == "web_search"
                    and (url := string(part.get("url")))):
                citations.append(Citation(url, string(part.get("title")), None, len(texts), len(citations) + 1))
        texts.append("".join(pieces))

    if not (completed or calls or citations):
        raise ProviderError(NO_SEARCH, kind="payload")
    calls = calls if calls is not None else completed or None
    capture_responses_usage(responses_usage, calls)
    return search_answer(texts, model, [SearchResult(ref.url, ref.title) for ref in citations], citations, calls, queries)
