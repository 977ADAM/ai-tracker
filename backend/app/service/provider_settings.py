"""Configure one official model connection per provider."""

from __future__ import annotations

import asyncio
from typing import Any

from app.core.errors import ConfigurationError, ProviderError, ValidationError
from app.db.provider_catalog import CatalogEntry, CatalogRepository
from app.domain.api_usage import provider_host
from app.domain.connections import api_key_from_payload
from app.domain.providers import CatalogProvider
from app.integrations.provider_catalog import (
    PROVIDERS,
    CatalogModel,
    ProviderSpec,
    build_catalog_answer_provider,
    catalog_model_search,
    list_catalog_models,
)
from app.service.api_usage import UsageTracker


class ProviderSettingsService:
    def __init__(self, repository: CatalogRepository, usage: UsageTracker) -> None:
        self.repository = repository
        self.usage = usage
        self._write_locks = {provider_id: asyncio.Lock() for provider_id in PROVIDERS}

    @staticmethod
    def _provider(provider_id: str) -> ProviderSpec:
        provider = PROVIDERS.get(provider_id)
        if provider is None:
            raise ValidationError("Неизвестный провайдер")
        return provider

    def _public(self, provider_id: str, entry: CatalogEntry | None, has_key: bool) -> dict[str, Any]:
        provider = self._provider(provider_id)
        if entry is None:
            mode, reason = "unsupported", "Сначала выберите модель"
        elif entry.search_mode is not None:
            mode, reason = entry.search_mode, entry.search_reason
        else:
            mode, reason = catalog_model_search(provider_id, entry.model)
        return {
            "id": provider_id,
            "name": provider.name,
            "configured": bool(entry and has_key),
            "connection_id": entry.connection_id if entry else None,
            "model": entry.model if entry else None,
            "model_name": entry.model_name if entry else None,
            "folder_id": entry.folder_id if entry else None,
            "web_search": entry.web_search if entry else False,
            "search_mode": mode,
            "search_reason": reason,
            "requires_folder_id": provider.requires_folder_id,
        }

    def list_public(self) -> list[dict[str, Any]]:
        entries = {entry.provider_id: entry for entry in self.repository.all()}
        result = []
        for provider_id in PROVIDERS:
            entry, key = self.repository.get_with_key(provider_id) if provider_id in entries else (None, None)
            result.append(self._public(provider_id, entry, bool(key)))
        return result

    def _credentials(
        self, provider_id: str, payload: dict[str, Any],
    ) -> tuple[str, str | None, str | None]:
        provider = self._provider(provider_id)
        raw_key = api_key_from_payload(payload)
        if raw_key is not None and not raw_key.isascii():
            raise ValidationError("Некорректный API-ключ")
        if raw_key is not None and any(not 33 <= ord(char) <= 126 for char in raw_key):
            raise ValidationError("Некорректный API-ключ")
        entry, saved_key = (self.repository.get(provider_id), None) if raw_key else self.repository.get_with_key(provider_id)
        key = raw_key or saved_key
        if not key:
            raise ConfigurationError("Введите API-ключ провайдера")
        folder = payload.get("folder_id")
        if provider.requires_folder_id:
            folder = folder if folder is not None else (entry.folder_id if entry else None)
            if not isinstance(folder, str) or not folder.strip():
                raise ValidationError("Введите Folder ID Яндекс Облака")
            folder = folder.strip()
            if not folder.isascii() or not folder.isalnum():
                raise ValidationError("Некорректный Folder ID Яндекс Облака")
        elif folder is not None:
            raise ValidationError("Folder ID используется только для Яндекс Облака")
        return key, folder, raw_key

    async def models(self, provider_id: str, payload: dict[str, Any]) -> list[CatalogModel]:
        key, folder, _ = await asyncio.to_thread(self._credentials, provider_id, payload)
        return await list_catalog_models(provider_id, key, folder)

    @staticmethod
    def _entry(
        provider_id: str, payload: dict[str, Any], models: list[CatalogModel], folder: str | None,
    ) -> CatalogEntry:
        selected = next((model for model in models if model["id"] == payload["model"]), None)
        if selected is None:
            raise ValidationError("Модель недоступна с текущими учётными данными")
        mode, reason = selected["search_mode"], selected["search_reason"]
        web_search = payload["web_search"]
        if (web_search and mode == "unsupported") or (not web_search and mode == "always"):
            raise ValidationError(reason or "Режим интернет-поиска недоступен для этой модели")
        return CatalogEntry(
            provider_id, selected["id"], selected["name"], folder, web_search,
            search_mode=mode, search_reason=reason,
        )

    async def save(self, provider_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        self._provider(provider_id)
        async with self._write_locks[provider_id]:
            key, folder, raw_key = await asyncio.to_thread(self._credentials, provider_id, payload)
            models = await list_catalog_models(provider_id, key, folder)
            entry = self._entry(provider_id, payload, models, folder)
            await asyncio.to_thread(
                self.repository.save, entry, raw_key, expected_key=key if raw_key is None else None,
            )
        return self._public(provider_id, entry, True)

    async def test(self, provider_id: str, payload: dict[str, Any]) -> dict[str, bool]:
        key, folder, _ = await asyncio.to_thread(self._credentials, provider_id, payload)
        models = await list_catalog_models(provider_id, key, folder)
        entry = self._entry(provider_id, payload, models, folder)
        attempt = await self.usage.begin("connection_test", provider_host(self._provider(provider_id).endpoint), entry.model)
        await asyncio.to_thread(attempt.call_sync, self._test_answer, entry, key)
        return {"ok": True}

    @staticmethod
    def _test_answer(entry: CatalogEntry, key: str) -> None:
        provider = build_catalog_answer_provider(
            entry.provider_id, entry.model, key, entry.folder_id, entry.web_search,
        )
        try:
            prompt = "Какой сегодня день по UTC?" if entry.web_search else "Ответь одним словом: ОК."
            if entry.provider_id == CatalogProvider.GOOGLE_AI_OVERVIEWS:
                # This query triggers an overview in the OpenWeb Ninja API example.
                prompt = "how does a heat pump work"
            answer = provider.answer(prompt)
            if entry.web_search and answer.search_status != "completed":
                raise ProviderError("API не подтвердил выполнение интернет-поиска", kind="payload")
        finally:
            provider.close()

    async def delete(self, provider_id: str) -> None:
        self._provider(provider_id)
        async with self._write_locks[provider_id]:
            await asyncio.to_thread(self.repository.delete, provider_id)
