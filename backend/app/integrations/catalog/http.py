"""Bounded JSON requests with safe, provider-independent errors."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from decimal import Decimal, DecimalException
from typing import Any

import httpx

from app.core.errors import ProviderError
from app.core.retry_policy import parse_retry_after

INVALID = "Некорректный ответ API нейросети"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


def invalid() -> ProviderError:
    return ProviderError(INVALID, kind="payload")


def mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def objects(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise invalid()
    return value


def string(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def counter(value: object) -> int | None:
    return value if type(value) is int and 0 <= value <= 10**12 else None


async def request_json(
    client: httpx.AsyncClient, method: str, url: str, headers: Mapping[str, str],
    *, timeout: float, params: Mapping[str, str] | None = None,
    body: dict[str, Any] | None = None, allow_single_array_result: bool = False,
) -> dict[str, Any]:
    try:
        async with asyncio.timeout(timeout), client.stream(
            method, url, headers=headers, params=params, json=body,
        ) as response:
            status = response.status_code
            if status in (401, 403):
                raise ProviderError("Ошибка авторизации: проверьте API-ключ и права доступа",
                                    kind="authorization", status_code=status)
            if status == 429:
                raise ProviderError("Превышен лимит запросов API. Повторите позже", kind="rate_limit",
                                    status_code=status, retry_after=parse_retry_after(response.headers.get("Retry-After")))
            if status in (400, 404, 422):
                raise ProviderError("API отклонил запрос. Проверьте модель и параметры подключения",
                                    kind="rejected", status_code=status)
            if not 200 <= status < 300:
                raise ProviderError("API нейросети временно недоступен", kind="unavailable", status_code=status,
                                    retry_after=parse_retry_after(response.headers.get("Retry-After")))
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise invalid()
            payload = json.loads(data, parse_float=Decimal)
            if allow_single_array_result and isinstance(payload, list) and len(payload) == 1:
                payload = payload[0]
            if not isinstance(payload, dict):
                raise invalid()
            return payload
    except (TimeoutError, httpx.TimeoutException):
        raise ProviderError("Превышено время ожидания API нейросети", kind="timeout") from None
    except httpx.RequestError:
        raise ProviderError("Не удалось установить соединение с API нейросети", kind="transport") from None
    except (ValueError, UnicodeError, DecimalException):
        raise invalid() from None
