"""Fixed official API registry for model discovery and measurement execution."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, Literal, TypedDict

import httpx

from app.core.errors import ProviderError, ValidationError
from app.domain.providers import CatalogProvider, SearchMode
from app.domain.seo_answer import SeoAnswer, SeoAnswerProvider
from app.integrations.catalog.answers import (
    JsonAnswerClient,
    chat_answer,
    claude_answer,
    gemini_answer,
    gensearch_answer,
    google_ai_overviews_answer,
    mistral_search_answer,
    openai_search_chat_answer,
    responses_answer,
)
from app.integrations.catalog.http import (
    invalid,
    mapping,
    objects,
    request_json,
    string,
)
from app.integrations.openai_web import ENDPOINT as OPENAI_RESPONSES
from app.integrations.openai_web import OpenAIWebClient

Auth = Literal["bearer", "anthropic", "google", "yandex", "yandex-search", "openwebninja"]
Protocol = Literal["chat", "claude", "gemini", "responses", "gensearch", "google-ai-overviews"]
Pagination = Literal["none", "claude", "gemini"]
SearchPolicy = Callable[[str], tuple[SearchMode, str | None]]

CHAT = "/chat/completions"
RESPONSES = "/responses"
MODELS = "/models"
OPENAI_BASE = OPENAI_RESPONSES.removesuffix(RESPONSES)
GOOGLE_BASE = "https://generativelanguage.googleapis.com/v1beta"
GOOGLE_AI_OVERVIEWS_ENDPOINT = "https://api.openwebninja.com/ai-overviews/ai-overviews"
DEEPSEEK_BASE = "https://api.deepseek.com"
ANTHROPIC_BASE = "https://api.anthropic.com/v1"
XAI_BASE = "https://api.x.ai/v1"
PERPLEXITY_BASE = "https://api.perplexity.ai/v1"
YANDEX_BASE = "https://ai.api.cloud.yandex.net/v1"
YANDEX_GENSEARCH_ENDPOINT = "https://searchapi.api.cloud.yandex.net/v2/gen/search"
MISTRAL_BASE = "https://api.mistral.ai/v1"
NO_REQUIRED_SEARCH = "Для этой модели API не поддерживает обязательный веб-поиск"
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
NON_TEXT = re.compile(r"(?:^|[-_/:])(?:embed(?:ding|dings)?|moderation|realtime|tts|stt|"
                      r"transcrib(?:e|er)|transcription|whisper|audio|speech|image|dall-e|sora|"
                      r"imagen|veo|lyria|live|rerank|guard)(?:$|[-_/:])")
SONAR = re.compile(r"perplexity/sonar(?:-[a-z0-9]+)*")


class CatalogModel(TypedDict):
    id: str
    name: str
    search_mode: SearchMode
    search_reason: str | None


@dataclass(frozen=True)
class ProviderSpec:
    id: CatalogProvider
    name: str
    endpoint: str
    models_endpoint: str | None
    protocol: Protocol
    search_policy: SearchPolicy
    auth: Auth = "bearer"
    pagination: Pagination = "none"
    search_endpoint: str | None = None
    fixed_model: tuple[str, str] | None = None

    @property
    def requires_folder_id(self) -> bool:
        return self.id.requires_folder_id


def _unsupported(_model: str, reason: str = NO_REQUIRED_SEARCH) -> tuple[SearchMode, str | None]:
    return "unsupported", reason


def _openai_search(model: str) -> tuple[SearchMode, str | None]:
    if re.fullmatch(r"gpt-(?:4o(?:-mini)?-search-preview|5-search-api)(?:-\d{4}-\d{2}-\d{2})?", model):
        return "always", "Поисковая модель OpenAI всегда использует веб-поиск"
    if re.match(r"^(?:gpt-(?:4\.1|4o|5|6)(?:$|[.-])|o3(?:$|-pro|-\d)|o4-mini(?:$|-))", model):
        return "optional", None
    return _unsupported(model)


def _deepseek_search(model: str) -> tuple[SearchMode, str | None]:
    if model == "deepseek-v4-pro":
        return "optional", None
    return _unsupported(model, "Обязательный веб-поиск DeepSeek Responses доступен для deepseek-v4-pro")


def _claude_search(model: str) -> tuple[SearchMode, str | None]:
    # The latest Claude lines reject a forced tool choice. Only offer the
    # documented versions that support both forced choice and the basic tool.
    if (model in {"claude-opus-5", "claude-sonnet-5", "claude-haiku-5-5"}
            or re.match(r"^claude-(?:3-7-sonnet|(?:sonnet|haiku|opus)-4)(?:$|-)", model)):
        return "optional", None
    return _unsupported(model)


def _xai_search(model: str) -> tuple[SearchMode, str | None]:
    if re.match(r"^grok-4(?:$|[.-])", model):
        return "optional", None
    return _unsupported(model)


def _perplexity_search(model: str) -> tuple[SearchMode, str | None]:
    if SONAR.fullmatch(model):
        return "optional", None
    return _unsupported(model)


def _yandex_search(model: str) -> tuple[SearchMode, str | None]:
    if re.match(r"^gpt://[^/]+/(?:aliceai-llm|yandexgpt(?:-[\d.]+)?)(?:$|/|@)", model):
        return "optional", None
    return _unsupported(model)


def _gensearch_policy(_model: str) -> tuple[SearchMode, str | None]:
    return "always", "Генеративный ответ всегда использует поиск Яндекса"


def _mistral_search(_model: str) -> tuple[SearchMode, str | None]:
    return "optional", None


PROVIDERS: Mapping[str, ProviderSpec] = {spec.id: spec for spec in (
    ProviderSpec(CatalogProvider.OPENAI, "OpenAI / ChatGPT", OPENAI_BASE + CHAT, OPENAI_BASE + MODELS,
                 "chat", _openai_search, search_endpoint=OPENAI_RESPONSES),
    ProviderSpec(CatalogProvider.GOOGLE, "Google Gemini", GOOGLE_BASE, GOOGLE_BASE + MODELS, "gemini",
                 partial(_unsupported, reason="Google Search Grounding запускается по решению модели"),
                 auth="google", pagination="gemini"),
    ProviderSpec(CatalogProvider.GOOGLE_AI_OVERVIEWS, "Google Search AI Overviews",
                 GOOGLE_AI_OVERVIEWS_ENDPOINT, None, "google-ai-overviews",
                 lambda _model: ("always", "AI Overviews всегда использует поиск Google"),
                 auth="openwebninja", fixed_model=("ai-overviews", "AI Overviews")),
    ProviderSpec(CatalogProvider.DEEPSEEK, "DeepSeek", DEEPSEEK_BASE + CHAT, DEEPSEEK_BASE + MODELS,
                 "chat", _deepseek_search, search_endpoint=DEEPSEEK_BASE + RESPONSES),
    ProviderSpec(CatalogProvider.ANTHROPIC, "Anthropic Claude", ANTHROPIC_BASE + "/messages", ANTHROPIC_BASE + MODELS,
                 "claude", _claude_search, auth="anthropic", pagination="claude"),
    ProviderSpec(CatalogProvider.XAI, "xAI Grok", XAI_BASE + RESPONSES, XAI_BASE + "/language-models",
                 "responses", _xai_search, search_endpoint=XAI_BASE + RESPONSES),
    ProviderSpec(CatalogProvider.PERPLEXITY, "Perplexity", PERPLEXITY_BASE + "/agent", PERPLEXITY_BASE + MODELS,
                 "responses", _perplexity_search, search_endpoint=PERPLEXITY_BASE + "/agent"),
    ProviderSpec(CatalogProvider.YANDEX, "Алиса AI в Чате", YANDEX_BASE + CHAT, YANDEX_BASE + MODELS,
                 "chat", _yandex_search, auth="yandex",
                 search_endpoint=YANDEX_BASE + RESPONSES),
    ProviderSpec(CatalogProvider.YANDEX_GENSEARCH, "Алиса AI в Поиске", YANDEX_GENSEARCH_ENDPOINT, None,
                 "gensearch", _gensearch_policy, auth="yandex-search",
                 fixed_model=("gensearch", "Генеративный поиск")),
    ProviderSpec(CatalogProvider.MISTRAL, "Mistral AI", MISTRAL_BASE + CHAT, MISTRAL_BASE + MODELS,
                 "chat", _mistral_search, search_endpoint=MISTRAL_BASE + "/conversations"),
)}


def _provider(provider_id: str) -> ProviderSpec:
    spec = PROVIDERS.get(provider_id)
    if spec is None:
        raise ValidationError("Неизвестный провайдер нейросети")
    return spec


def _headers(spec: ProviderSpec, key: str, folder_id: str | None) -> dict[str, str]:
    if not key or any(not 33 <= ord(char) <= 126 for char in key):
        raise ValidationError("Укажите корректный API-ключ")
    headers = {"Accept": "application/json"}
    if spec.auth == "google":
        return {**headers, "x-goog-api-key": key}
    if spec.auth == "anthropic":
        return {**headers, "x-api-key": key, "anthropic-version": "2023-06-01"}
    if spec.auth == "openwebninja":
        return {**headers, "x-api-key": key}
    if spec.auth in ("yandex", "yandex-search"):
        if not folder_id or not MODEL_NAME.fullmatch(folder_id):
            raise ValidationError("Укажите корректный Folder ID Яндекс Облака")
        headers["Authorization"] = f"Api-Key {key}"
        if spec.auth == "yandex":
            headers["OpenAI-Project"] = folder_id
        return headers
    return {**headers, "Authorization": f"Bearer {key}"}


def catalog_model_search(provider_id: str, model: str) -> tuple[SearchMode, str | None]:
    return _provider(provider_id).search_policy(model.lower())


def _text_model(spec: ProviderSpec, row: dict[str, Any], model: str, folder_id: str | None) -> bool:
    if spec.id == "perplexity":
        # The Agent API also lists hosted third-party models, including some
        # under perplexity/. This catalog connects the native Sonar family.
        return bool(SONAR.fullmatch(model))
    if spec.id == "google":
        methods = row.get("supportedGenerationMethods")
        if not isinstance(methods, list) or "generateContent" not in methods or not _gemini_model(model):
            return False
    if spec.id == "yandex":
        return model.startswith(f"gpt://{folder_id}/") and not NON_TEXT.search(model.lower())

    capabilities = mapping(row.get("capabilities"))
    if capabilities.get("completion_chat") is False:
        return False
    modalities = row.get("output_modalities")
    if isinstance(modalities, list) and modalities:
        return "text" in modalities
    if capabilities.get("completion_chat") is True:
        return True
    # Several official model endpoints omit modalities. Keep unknown IDs
    # unless their documented product-family markers indicate non-text output.
    return not NON_TEXT.search(model.lower()) and not model.lower().startswith(("babbage-", "davinci-", "voxtral-"))


def _gemini_model(model: str) -> str | None:
    name = model.removeprefix("models/")
    return name if model.startswith("models/") and MODEL_NAME.fullmatch(name) else None


async def list_catalog_models(
    provider_id: str, key: str, folder_id: str | None,
    *, transport: httpx.AsyncBaseTransport | None = None,
) -> list[CatalogModel]:
    spec = _provider(provider_id)
    headers = _headers(spec, key, folder_id)
    if spec.fixed_model:
        model, name = spec.fixed_model
        mode, reason = spec.search_policy(model)
        return [{"id": model, "name": name, "search_mode": mode, "search_reason": reason}]
    assert spec.models_endpoint is not None
    params: dict[str, str] = {"pageSize": "100"} if spec.pagination == "gemini" else {}
    if spec.pagination == "claude":
        params["limit"] = "100"
    models: dict[str, CatalogModel] = {}
    seen: set[str] = set()
    try:
        async with asyncio.timeout(30), httpx.AsyncClient(
            transport=transport, follow_redirects=False, timeout=15,
        ) as client:
            for _ in range(100):
                payload = await request_json(client, "GET", spec.models_endpoint, headers, params=params, timeout=15)
                rows = objects(payload.get("models" if spec.pagination == "gemini" else "data"))
                for row in rows:
                    model = string(row.get("name" if spec.pagination == "gemini" else "id"))
                    if model is None or model in models or not _text_model(spec, row, model, folder_id):
                        continue
                    mode, reason = catalog_model_search(provider_id, model)
                    if provider_id == "anthropic" and mode == "optional":
                        tools = mapping(mapping(row.get("capabilities")).get("server_tools"))
                        if mapping(tools.get("web_search")).get("supported") is False:
                            mode, reason = _unsupported(model)
                    name = string(row.get("displayName")) or string(row.get("display_name")) or model
                    models[model] = {"id": model, "name": name, "search_mode": mode, "search_reason": reason}
                cursor = _next_page(spec, payload)
                if cursor is None:
                    return sorted(models.values(), key=lambda item: (item["name"].casefold(), item["id"]))
                param, value = cursor
                if value in seen:
                    raise invalid()
                seen.add(value)
                params[param] = value
    except TimeoutError:
        raise ProviderError("Превышено время ожидания списка моделей", kind="timeout") from None
    raise ProviderError("Не удалось получить все страницы списка моделей", kind="payload")


def _next_page(spec: ProviderSpec, payload: dict[str, Any]) -> tuple[str, str] | None:
    if spec.pagination == "gemini" and payload.get("nextPageToken"):
        value = string(payload["nextPageToken"])
        if value is None:
            raise invalid()
        return "pageToken", value
    if spec.pagination == "claude" and payload.get("has_more") is True:
        value = string(payload.get("last_id"))
        if value is None:
            raise invalid()
        return "after_id", value
    return None


class CatalogOpenAIWebClient(OpenAIWebClient):
    async def answer_async(self, prompt: str) -> SeoAnswer:
        return replace(await self._answer(prompt), answer_mode="catalog_web")

    def answer(self, prompt: str) -> SeoAnswer:
        return asyncio.run(self.answer_async(prompt))


def build_catalog_answer_provider(
    provider_id: str, model: str, key: str, folder_id: str | None, web_search: bool,
    *, transport: httpx.AsyncBaseTransport | None = None,
) -> SeoAnswerProvider:
    spec = _provider(provider_id)
    headers = _headers(spec, key, folder_id)
    mode, search_reason = catalog_model_search(provider_id, model)
    if web_search and mode == "unsupported":
        raise ValidationError(search_reason or NO_REQUIRED_SEARCH)
    if mode == "always" and not web_search:
        raise ValidationError(search_reason or "Выбранная модель требует веб-поиска")
    if provider_id == "perplexity" and not SONAR.fullmatch(model):
        raise ValidationError("Доступны только собственные модели Perplexity Sonar")
    if provider_id == "yandex" and not model.startswith(f"gpt://{folder_id}/"):
        raise ValidationError("Модель Яндекс AI Studio должна принадлежать указанному Folder ID")
    if spec.fixed_model and model != spec.fixed_model[0]:
        raise ValidationError(f"Доступен только вариант «{spec.fixed_model[1]}»")
    if spec.protocol == "gensearch":
        return JsonAnswerClient(
            spec.endpoint, headers, model, True,
            lambda prompt: {
                "folderId": folder_id,
                "messages": [{"role": "ROLE_USER", "content": prompt}],
                "enableRichStructuredAnswer": True,
            },
            gensearch_answer, transport, allow_single_array_result=True,
        )
    if spec.protocol == "google-ai-overviews":
        return JsonAnswerClient(spec.endpoint, headers, model, True, lambda prompt: {"q": prompt},
                                google_ai_overviews_answer, transport, method="GET")
    if spec.protocol == "gemini":
        if not _gemini_model(model):
            raise ValidationError("Некорректный идентификатор модели Gemini")
        return JsonAnswerClient(spec.endpoint + "/" + model + ":generateContent", headers, model, False,
                                lambda prompt: {"contents": [{"role": "user", "parts": [{"text": prompt}]}]},
                                gemini_answer, transport)
    if spec.protocol == "claude":
        def claude_body(prompt: str) -> dict[str, Any]:
            body = _chat_body(model, prompt) | {"max_tokens": 4096}
            if web_search:
                body.update(tools=[{"type": "web_search_20250305", "name": "web_search"}],
                            tool_choice={"type": "tool", "name": "web_search"})
            return body

        return JsonAnswerClient(spec.endpoint, headers, model, web_search, claude_body, claude_answer, transport)
    if provider_id == "openai" and mode == "always":
        return JsonAnswerClient(spec.endpoint, headers, model, True,
                                lambda prompt: _chat_body(model, prompt) | {"web_search_options": {}},
                                openai_search_chat_answer, transport)
    if provider_id == "openai" and web_search:
        return CatalogOpenAIWebClient(key, model, "openai_web_required", transport=transport)
    if provider_id == "mistral" and web_search and spec.search_endpoint:
        return JsonAnswerClient(spec.search_endpoint, headers, model, True,
                                lambda prompt: {"model": model, "inputs": prompt, "store": False,
                                                "tools": [{"type": "web_search"}],
                                                "completion_args": {"tool_choice": "required"}},
                                mistral_search_answer, transport)
    openai_responses_only = provider_id == "openai" and "-codex" in model.lower()
    if spec.protocol == "responses" or openai_responses_only or (web_search and spec.search_endpoint):
        endpoint = spec.search_endpoint if (web_search or openai_responses_only) and spec.search_endpoint else spec.endpoint

        def response_body(prompt: str) -> dict[str, Any]:
            body: dict[str, Any] = {"model": model, "input": prompt}
            if provider_id != "deepseek":  # Its Responses API is always stateless.
                body["store"] = False
            if web_search:
                body.update(tools=[{"type": "web_search"}], tool_choice="required")
            elif provider_id == "perplexity":
                body.update(tools=[], tool_choice="none")
            return body

        return JsonAnswerClient(endpoint, headers, model, web_search, response_body,
                                partial(responses_answer, provider=provider_id), transport)
    return JsonAnswerClient(spec.endpoint, headers, model, False,
                            lambda prompt: _chat_body(model, prompt), chat_answer, transport)


def _chat_body(model: str, prompt: str) -> dict[str, Any]:
    return {"model": model, "messages": [{"role": "user", "content": prompt}]}
