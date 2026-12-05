"""Connection settings use case: validation, persistence, and the public view."""

from __future__ import annotations

from typing import Any

from app.core.config import Settings
from app.core.errors import ConfigurationError, StorageError, ValidationError
from app.db.connections import ConnectionRepository
from app.db.provider_catalog import CATALOG_CONNECTION_PREFIX, CatalogEntry
from app.domain.connections import (
    api_key_from_payload,
    new_custom_connection,
    public_view,
    updated_custom_connection,
    updated_preset,
)
from app.domain.models import Connection
from app.integrations.provider_catalog import PROVIDERS


def catalog_connection(entry: CatalogEntry) -> Connection:
    provider = PROVIDERS[entry.provider_id]
    return Connection(
        id=entry.connection_id, name=f"{provider.name} · {entry.model_name}", kind="catalog",
        model=entry.model, endpoint=provider.endpoint,
        answer_mode="catalog_web" if entry.web_search else "text",
        provider_id=entry.provider_id, folder_id=entry.folder_id,
    )


class ConnectionService:
    """The only way the API touches saved connections."""

    def __init__(self, repository: ConnectionRepository, settings: Settings) -> None:
        self.repository = repository
        self.settings = settings

    def all(self) -> list[Connection]:
        return self.repository.all()

    def find(self, connection_id: str) -> Connection | None:
        return self.repository.find(connection_id)

    def require(self, connection_id: str) -> Connection:
        if connection_id.startswith(CATALOG_CONNECTION_PREFIX):
            connection, key = self.resolve(connection_id)
            if not key:
                raise ConfigurationError("Подключите провайдера в глобальных настройках")
            return connection
        connection = self.find(connection_id)
        if connection is None:
            raise ValidationError("Подключение не найдено")
        return connection

    def api_key(self, connection_id: str) -> str | None:
        return self.repository.key(connection_id)

    def resolve(self, connection_id: str) -> tuple[Connection, str | None]:
        connection, key = self.repository.connection_and_key(connection_id)
        if connection is None:
            raise ConfigurationError("Подключение недоступно. Выберите нейросети заново в настройках проекта")
        return connection, key

    def is_configured(self, connection_id: str) -> bool:
        try:
            return bool(self.repository.key(connection_id))
        except ConfigurationError:
            return False

    def list_public(self) -> list[dict[str, Any]]:
        return [public_view(connection, self.is_configured(connection.id)) for connection in self.all()]

    def save(self, payload: object, connection_id: str | None = None) -> dict[str, Any]:
        """Create a connection, or update an existing one, together with its key."""
        if not isinstance(payload, dict):
            raise ValidationError("Некорректные настройки подключения")
        key = api_key_from_payload(payload)
        try:
            connection = self._build(payload, connection_id)
            if connection_id is not None and self.require(connection_id).endpoint != connection.endpoint and not key:
                raise ValidationError("При изменении адреса API введите ключ заново")
            self.repository.save(connection, key)
        except StorageError as exc:
            raise ConfigurationError(str(exc)) from exc
        return public_view(connection, self.is_configured(connection.id))

    def delete(self, connection_id: str) -> None:
        try:
            self.require(connection_id)
            self.repository.delete(connection_id)
        except StorageError as exc:
            raise ConfigurationError(str(exc)) from exc

    def _build(self, payload: dict[str, Any], connection_id: str | None) -> Connection:
        if connection_id is None:
            return new_custom_connection(payload)
        previous = self.require(connection_id)
        if previous.preset:
            return updated_preset(previous, payload)
        return updated_custom_connection(previous, payload)
