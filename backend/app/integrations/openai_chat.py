"""Adapter for bearer-token Chat Completions APIs."""

from __future__ import annotations

import httpx

from app.core.errors import ProviderError
from app.core.retry_policy import parse_retry_after
from app.domain.api_usage import capture_usage

CONNECT_TIMEOUT = 20
READ_TIMEOUT = 60


class OpenAIChatClient:
    """Sends one user message and returns the assistant text."""

    def __init__(
        self,
        api_key: str,
        endpoint: str,
        model: str,
        *,
        thinking_disabled: bool = False,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.endpoint = endpoint
        self.model = model
        self.thinking_disabled = thinking_disabled
        self.http = httpx.Client(
            transport=transport,
            follow_redirects=False,
            timeout=httpx.Timeout(connect=CONNECT_TIMEOUT, read=READ_TIMEOUT, write=CONNECT_TIMEOUT, pool=CONNECT_TIMEOUT),
        )

    def answer(self, prompt: str) -> str:
        body: dict[str, object] = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
        }
        if self.thinking_disabled:
            body["thinking"] = {"type": "disabled"}
        try:
            response = self.http.post(
                self.endpoint,
                headers={"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"},
                json=body,
            )
        except httpx.RequestError as exc:
            raise ProviderError("Не удалось установить соединение с API модели", kind="timeout" if isinstance(exc, httpx.TimeoutException) else "transport") from exc

        self._check_status(response)
        try:
            payload = response.json()
            capture_usage(payload)
            content = payload["choices"][0]["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("empty answer")
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ProviderError("Некорректный ответ API модели", kind="payload") from exc
        return content

    def close(self) -> None:
        self.http.close()

    @staticmethod
    def _check_status(response: httpx.Response) -> None:
        if response.status_code in (401, 403):
            raise ProviderError("Ошибка авторизации: проверьте ключ API", kind="authorization",
                                status_code=response.status_code)
        if response.status_code == 429:
            raise ProviderError("Превышен лимит запросов API. Повторите позже", kind="rate_limit",
                                status_code=response.status_code,
                                retry_after=parse_retry_after(response.headers.get("Retry-After")))
        if not 200 <= response.status_code < 300:
            raise ProviderError("Сервис модели временно недоступен", kind="unavailable",
                                status_code=response.status_code,
                                retry_after=parse_retry_after(response.headers.get("Retry-After")))
