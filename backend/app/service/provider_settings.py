"""Settings use case for custom provider groups."""

from __future__ import annotations

from typing import Any

from app.core.errors import ConfigurationError, StorageError, ValidationError
from app.db.connections import ConnectionRepository
from app.domain.connections import api_key_from_payload
from app.domain.provider_groups import ProviderGroup, build_group


class ProviderSettingsService:
    def __init__(self, repository: ConnectionRepository) -> None:
        self.repository = repository

    def _groups(self) -> list[ProviderGroup]:
        try:
            return self.repository.groups()
        except StorageError as exc:
            raise ConfigurationError(str(exc)) from exc

    def _public(self, group: ProviderGroup) -> dict[str, Any]:
        return {**group.metadata(), "configured": bool(self.repository.group_key(group.id))}

    def list_public(self) -> list[dict[str, Any]]:
        return [self._public(group) for group in self._groups()]

    def save(self, payload: object, group_id: str | None = None) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValidationError("Некорректные настройки провайдера")
        groups = self._groups()
        previous = next((group for group in groups if group.id == group_id), None)
        if group_id is not None and previous is None:
            raise ValidationError("Провайдер не найден")
        reserved = {model.id for group in groups if group.id != group_id for model in group.models}
        group = build_group(payload, previous, reserved)
        key = api_key_from_payload(payload)
        if previous and previous.endpoint != group.endpoint and not key:
            raise ValidationError("При изменении адреса API введите ключ заново")
        try:
            self.repository.save_group(group, key)
        except StorageError as exc:
            raise ConfigurationError(str(exc)) from exc
        return self._public(group)

    def delete(self, group_id: str) -> None:
        if not any(group.id == group_id for group in self._groups()):
            raise ValidationError("Провайдер не найден")
        try:
            self.repository.delete_group(group_id)
        except StorageError as exc:
            raise ConfigurationError(str(exc)) from exc
