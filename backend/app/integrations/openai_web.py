"""Native OpenAI Responses web search for measurement answers (no SDK required)."""

from __future__ import annotations

import asyncio
import json

import httpx

from app.core.errors import ProviderError
from app.domain.api_usage import capture_responses_usage
from app.domain.seo_answer import (
    OPENAI_WEB_MODES,
    AnswerMode,
    Citation,
    SearchResult,
    SeoAnswer,
    normalize_sources,
)
from app.integrations.openai_chat import OpenAIChatClient

ENDPOINT = "https://api.openai.com/v1/responses"
TOTAL_TIMEOUT = 120.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
INVALID = "Некорректный ответ OpenAI Responses API"


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def parse_response(payload: object, model: str, mode: AnswerMode) -> SeoAnswer:
    if not isinstance(payload, dict) or not isinstance(payload.get("output"), list):
        capture_responses_usage(payload, None)
        raise ProviderError(INVALID, kind="payload")
    output = payload["output"]
    if any(not isinstance(item, dict) for item in output):
        capture_responses_usage(payload, None)
        raise ProviderError(INVALID, kind="payload")
    calls = [item for item in output if item.get("type") == "web_search_call"]
    # Only search actions incur the documented search-call fee; opening or
    # finding on a page is not a new search. Missing action data means unknown.
    actions = [c.get("action") for c in calls]
    search_count = (sum(a["type"] == "search" for a in actions)
                    if all(isinstance(a, dict) and a.get("type") in ("search", "open_page", "find_in_page")
                           for a in actions) else None)
    capture_responses_usage(payload, search_count if payload.get("status") == "completed" else None)
    if payload.get("status") != "completed":
        raise ProviderError("OpenAI не завершил ответ с веб-поиском", kind="payload")
    if any(call.get("status") != "completed" for call in calls):
        raise ProviderError("Веб-поиск OpenAI завершился ошибкой", kind="payload")
    if search_count is None:
        raise ProviderError("OpenAI не вернул сведения о поисковых действиях", kind="payload")
    searched = search_count > 0
    if mode == "openai_web_required" and not searched:
        raise ProviderError("OpenAI не подтвердил выполнение обязательного веб-поиска", kind="payload")
    queries: list[str] = []
    sources: list[SearchResult] = []
    citations: list[Citation] = []
    texts: list[str] = []
    try:
        for call in calls:
            action = call.get("action") or {}
            raw_queries = action.get("queries") or []
            if not isinstance(raw_queries, list):
                raise TypeError
            for query in [action.get("query"), *raw_queries]:
                if _text(query) and query not in queries:
                    queries.append(query)
            for source in action.get("sources") or []:
                if isinstance(source, dict) and isinstance(source.get("url"), str):
                    sources.append(SearchResult(source["url"], _text(source.get("title"))))
        for item in output:
            if item.get("type") != "message" or item.get("role") != "assistant":
                continue
            for block in item["content"]:
                if block.get("type") != "output_text":
                    continue
                text = block["text"]
                if not isinstance(text, str):
                    raise TypeError
                index = len(texts)
                texts.append(text)
                for ref in block.get("annotations", []):
                    if ref.get("type") != "url_citation":
                        continue
                    start, end = ref.get("start_index"), ref.get("end_index")
                    excerpt = text[start:end] if type(start) is int and type(end) is int and 0 <= start <= end <= len(text) else None
                    if isinstance(ref.get("url"), str):
                        citations.append(Citation(ref["url"], _text(ref.get("title")), excerpt, index, len(citations) + 1))
        text = "\n\n".join(texts)
        if not text.strip():
            raise ValueError
    except (TypeError, KeyError, ValueError, AttributeError) as exc:
        raise ProviderError(INVALID, kind="payload") from exc
    pages, refs = normalize_sources(sources, citations)
    return SeoAnswer(text, mode, "completed" if searched else "not_used", pages, refs,
                     _text(payload.get("model")) or model, search_count, tuple(queries))


class OpenAIWebClient:
    def __init__(self, api_key: str, model: str, mode: AnswerMode, *,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        if mode not in OPENAI_WEB_MODES:
            raise ValueError("Invalid OpenAI search mode")
        self.api_key, self.model, self.mode, self.transport = api_key, model, mode, transport

    def answer(self, prompt: str) -> SeoAnswer:
        return asyncio.run(self._answer(prompt))

    def close(self) -> None:
        pass  # Each request owns its HTTP client.

    async def _answer(self, prompt: str) -> SeoAnswer:
        body = {"model": self.model, "input": prompt, "store": False,
                "tools": [{"type": "web_search"}],
                "tool_choice": "required" if self.mode == "openai_web_required" else "auto",
                "include": ["web_search_call.action.sources"]}
        try:
            async with asyncio.timeout(TOTAL_TIMEOUT), httpx.AsyncClient(
                transport=self.transport, follow_redirects=False, timeout=TOTAL_TIMEOUT,
            ) as client, client.stream("POST", ENDPOINT, headers={
                "Authorization": f"Bearer {self.api_key}", "Accept": "application/json",
            }, json=body) as response:
                if response.status_code in (400, 404):
                    raise ProviderError("Проверьте ID модели и поддержку веб-поиска Responses API",
                                        kind="payload", status_code=response.status_code)
                OpenAIChatClient._check_status(response)
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_RESPONSE_BYTES:
                        raise ProviderError(INVALID, kind="payload")
                payload = json.loads(data)
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise ProviderError("Превышено время ожидания OpenAI", kind="timeout") from exc
        except httpx.RequestError as exc:
            raise ProviderError("Не удалось установить соединение с OpenAI", kind="transport") from exc
        except (ValueError, UnicodeError) as exc:
            raise ProviderError(INVALID, kind="payload") from exc
        return parse_response(payload, self.model, self.mode)
