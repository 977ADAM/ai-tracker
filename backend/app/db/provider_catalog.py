"""One active model per provider, with credentials isolated in Keyring."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path

from app.core.config import DEFAULT_SERVICE_NAME
from app.core.errors import ConfigurationError, StorageError, ValidationError
from app.db.secrets import SecretStore
from app.domain.providers import CatalogProvider, SearchMode

CATALOG_METADATA_FILE = "provider-catalog.json"
CATALOG_CONNECTION_PREFIX = "catalog:"
LOCK_FILE = ".provider-catalog.lock"
READ_ERROR = "Не удалось прочитать настройки каталога нейросетей"
WRITE_ERROR = "Не удалось сохранить настройки каталога нейросетей"


@dataclass(frozen=True, slots=True)
class CatalogEntry:
    provider_id: str
    model: str
    model_name: str
    folder_id: str | None = None
    web_search: bool = False
    search_mode: SearchMode | None = None
    search_reason: str | None = None

    @property
    def connection_id(self) -> str:
        return CATALOG_CONNECTION_PREFIX + self.provider_id


@dataclass(frozen=True, slots=True)
class _Record:
    entry: CatalogEntry
    key_slot: int


class CatalogRepository:
    """Atomically switch metadata and keys using two Keyring slots per provider.

    A new credential is staged in the inactive slot before the metadata
    switches to it. An interruption can leave an inactive credential behind,
    which the next save or disconnect for that provider removes under the lock.
    """

    def __init__(
        self, config_dir: Path, secrets: SecretStore, *, service_name: str = DEFAULT_SERVICE_NAME,
    ) -> None:
        self.config_dir = Path(config_dir)
        self.path = self.config_dir / CATALOG_METADATA_FILE
        self.secrets = secrets
        self.service_name = f"{service_name}-provider-catalog"

    def all(self) -> list[CatalogEntry]:
        return [record.entry for record in self._read().values()]

    def get(self, provider_id: str) -> CatalogEntry | None:
        record = self._read().get(provider_id)
        return record.entry if record else None

    def get_with_key(self, provider_id: str) -> tuple[CatalogEntry | None, str | None]:
        with catalog_lock(self.config_dir):
            record = self._read().get(provider_id)
            if record is None:
                return None, None
            return record.entry, self._get_key(provider_id, record.key_slot)

    def key(self, provider_id: str) -> str | None:
        return self.get_with_key(provider_id)[1]

    def save(
        self, entry: CatalogEntry, api_key: str | None = None, *, expected_key: str | None = None,
    ) -> None:
        self._validate(entry)
        provider_id = entry.provider_id
        api_key = (api_key or "").strip() or None
        with catalog_lock(self.config_dir):
            records = self._read()
            previous = records.get(provider_id)
            active_slot = previous.key_slot if previous else 0
            current_key = self._get_key(provider_id, active_slot) if previous else None
            if expected_key is not None and current_key != expected_key:
                raise ValidationError("Ключ провайдера изменился. Получите список моделей ещё раз.")
            if not (api_key or current_key):
                raise ValidationError("Укажите API-ключ провайдера")

            next_slot = 1 - active_slot if previous else 0
            if previous:
                self._delete_key(provider_id, next_slot)
            if api_key is None or api_key == current_key:
                if previous != _Record(entry, active_slot):
                    records[provider_id] = _Record(entry, active_slot)
                    self._write(records)
                return

            self._set_key(provider_id, next_slot, api_key)
            records[provider_id] = _Record(entry, next_slot)
            try:
                self._write(records)
            except StorageError:
                with suppress(ConfigurationError):
                    self._delete_key(provider_id, next_slot)
                raise
            self._delete_inactive_key(provider_id, 1 - next_slot)

    def delete(self, provider_id: str) -> None:
        self._require_provider(provider_id)
        with catalog_lock(self.config_dir):
            records = self._read()
            previous = records.pop(provider_id, None)
            if previous is None:
                self._delete_key(provider_id, 0)
                self._delete_key(provider_id, 1)
                return
            self._delete_key(provider_id, 1 - previous.key_slot)
            self._write(records)
            self._delete_inactive_key(provider_id, previous.key_slot)

    def _read(self) -> dict[str, _Record]:
        try:
            with self.path.open(encoding="utf-8") as handle:
                raw = json.load(handle)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise StorageError(READ_ERROR) from exc
        if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("providers"), dict):
            raise StorageError(READ_ERROR)

        records: dict[str, _Record] = {}
        for provider_id, item in raw["providers"].items():
            if not isinstance(item, dict):
                raise StorageError(READ_ERROR)
            key_slot = item.get("key_slot")
            if type(key_slot) is not int or key_slot not in (0, 1):
                raise StorageError(READ_ERROR)
            entry = CatalogEntry(
                provider_id=provider_id,
                model=item.get("model"),
                model_name=item.get("model_name"),
                folder_id=item.get("folder_id"),
                web_search=item.get("web_search"),
                search_mode=item.get("search_mode"),
                search_reason=item.get("search_reason"),
            )
            try:
                self._validate(entry)
            except ValidationError as exc:
                raise StorageError(READ_ERROR) from exc
            records[provider_id] = _Record(entry, key_slot)
        return records

    def _write(self, records: dict[str, _Record]) -> None:
        providers = {
            provider_id: {
                "model": record.entry.model,
                "model_name": record.entry.model_name,
                "folder_id": record.entry.folder_id,
                "web_search": record.entry.web_search,
                "search_mode": record.entry.search_mode,
                "search_reason": record.entry.search_reason,
                "key_slot": record.key_slot,
            }
            for provider_id, record in records.items()
        }
        temporary: str | None = None
        try:
            descriptor, temporary = tempfile.mkstemp(prefix=".provider-catalog-", dir=self.config_dir)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump({"version": 1, "providers": providers}, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except (OSError, UnicodeError) as exc:
            raise StorageError(WRITE_ERROR) from exc
        finally:
            if temporary is not None:
                with suppress(OSError):
                    os.unlink(temporary)

    @staticmethod
    def _require_provider(provider_id: str) -> CatalogProvider:
        try:
            return CatalogProvider(provider_id)
        except ValueError:
            raise ValidationError("Неизвестный провайдер нейросети") from None

    @staticmethod
    def _validate(entry: CatalogEntry) -> None:
        spec = CatalogRepository._require_provider(entry.provider_id)
        if not all(isinstance(value, str) and value.strip() for value in (entry.model, entry.model_name)):
            raise ValidationError("Выберите модель провайдера")
        if not isinstance(entry.web_search, bool):
            raise ValidationError("Некорректная настройка интернет-поиска")
        if entry.search_mode not in (None, "optional", "unsupported", "always"):
            raise ValidationError("Недопустимый режим интернет-поиска")
        if entry.search_reason is not None and not isinstance(entry.search_reason, str):
            raise ValidationError("Некорректное описание режима интернет-поиска")
        if (entry.web_search and entry.search_mode == "unsupported") or (
            not entry.web_search and entry.search_mode == "always"
        ):
            raise ValidationError("Выбранный режим интернет-поиска недоступен для этой модели")
        if spec.requires_folder_id:
            if not isinstance(entry.folder_id, str) or not entry.folder_id.strip():
                raise ValidationError("Укажите Folder ID провайдера")
        elif entry.folder_id is not None:
            raise ValidationError("Провайдер не использует Folder ID")

    def _get_key(self, provider_id: str, slot: int) -> str | None:
        try:
            return self.secrets.get_password(self.service_name, f"{provider_id}:{slot}")
        except Exception as exc:
            raise ConfigurationError("Системное хранилище ключей недоступно") from exc

    def _set_key(self, provider_id: str, slot: int, api_key: str) -> None:
        try:
            self.secrets.set_password(self.service_name, f"{provider_id}:{slot}", api_key)
        except Exception as exc:
            raise ConfigurationError("Не удалось сохранить ключ в системном хранилище") from exc

    def _delete_key(self, provider_id: str, slot: int) -> None:
        if self._get_key(provider_id, slot) is None:
            return
        try:
            self.secrets.delete_password(self.service_name, f"{provider_id}:{slot}")
        except Exception as exc:
            raise ConfigurationError("Не удалось удалить ключ из системного хранилища") from exc

    def _delete_inactive_key(self, provider_id: str, slot: int) -> None:
        try:
            self._delete_key(provider_id, slot)
        except ConfigurationError as exc:
            raise ConfigurationError(
                "Настройки сохранены. Повторите операцию, чтобы удалить предыдущий ключ."
            ) from exc


@contextmanager
def catalog_lock(config_dir: Path) -> Iterator[None]:
    """Serialize catalog writes and paired metadata/credential reads across workers."""
    try:
        config_dir.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(config_dir / LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise StorageError("Не удалось заблокировать настройки каталога нейросетей") from exc
    with os.fdopen(descriptor) as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX)
        except OSError as exc:
            raise StorageError("Не удалось заблокировать настройки каталога нейросетей") from exc
        yield
