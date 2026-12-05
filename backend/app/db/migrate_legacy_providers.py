"""Explicit, resumable removal of legacy model settings and their Keyring keys."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from app.core.config import DEFAULT_SERVICE_NAME, Settings, load_env_file
from app.core.errors import AppError, ConfigurationError, StorageError
from app.db.connections import (
    CURRENT_VERSION,
    CUSTOM_KEY,
    GROUPS_KEY,
    METADATA_FILE,
    PRESET_OVERRIDES_KEY,
)
from app.db.provider_catalog import catalog_lock
from app.db.search_settings import KEYRING_ACCOUNT as SEARCH_KEYRING_ACCOUNT
from app.db.secrets import KeyringSecrets, SecretStore
from app.db.seo_settings import KEYRING_ACCOUNT as SEO_KEYRING_ACCOUNT

MARKER_FILE = ".legacy-providers-cleaned"
LEGACY_PRESETS = frozenset({"openai", "deepseek"})
RESERVED_ACCOUNTS = frozenset({SEARCH_KEYRING_ACCOUNT, SEO_KEYRING_ACCOUNT})
LEGACY_READ_ERROR = "Не удалось прочитать старые настройки нейросетей. Файл оставлен без изменений."


@dataclass(frozen=True, slots=True)
class MigrationResult:
    completed: bool
    has_metadata: bool = False
    account_count: int = 0
    deleted_count: int = 0


def migrate(
    config_dir: Path,
    secrets: SecretStore,
    *,
    apply: bool,
    service_name: str = DEFAULT_SERVICE_NAME,
    preset_ids: tuple[str, ...] = (),
) -> MigrationResult:
    path = config_dir / METADATA_FILE
    marker = config_dir / MARKER_FILE
    if not apply:
        if marker.is_file():
            return MigrationResult(True)
        has_metadata, accounts = _legacy_accounts(path, preset_ids)
        return MigrationResult(False, has_metadata, len(accounts))

    with catalog_lock(config_dir):
        if marker.is_file():
            return MigrationResult(True)
        has_metadata, accounts = _legacy_accounts(path, preset_ids)
        deleted_count = 0
        try:
            for account in sorted(accounts):
                if secrets.get_password(service_name, account) is not None:
                    secrets.delete_password(service_name, account)
                    deleted_count += 1
        except Exception as exc:
            raise ConfigurationError(
                "Не удалось удалить старые ключи нейросетей. Повторите миграцию после восстановления доступа к Keyring."
            ) from exc
        try:
            path.unlink(missing_ok=True)
            marker.touch(mode=0o600)
        except OSError as exc:
            raise StorageError("Не удалось завершить очистку старых настроек. Повторите миграцию.") from exc
        return MigrationResult(True, has_metadata, len(accounts), deleted_count)


def _legacy_accounts(path: Path, preset_ids: tuple[str, ...]) -> tuple[bool, set[str]]:
    accounts = set(LEGACY_PRESETS).union(preset_ids)
    try:
        with path.open(encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        # A preset key can exist without a corresponding row in providers.json.
        return False, {account for account in accounts if account.casefold() not in RESERVED_ACCOUNTS}
    except (OSError, ValueError) as exc:
        raise StorageError(LEGACY_READ_ERROR) from exc

    if not isinstance(raw, dict) or raw.get("version") not in (None, 1, CURRENT_VERSION):
        raise StorageError(LEGACY_READ_ERROR)
    versioned = raw.get("version") == CURRENT_VERSION
    rows = raw.get(GROUPS_KEY) if versioned else raw.get(CUSTOM_KEY, [])
    overrides = raw.get(PRESET_OVERRIDES_KEY, {})
    if not isinstance(rows, list) or not isinstance(overrides, dict):
        raise StorageError(LEGACY_READ_ERROR)
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"].strip():
            raise StorageError(LEGACY_READ_ERROR)
        # Schema v2 stored a single credential on the group, with none on its models.
        accounts.add(row["id"])
    accounts.update(account for account in overrides if account.strip())
    return True, {account for account in accounts if account.casefold() not in RESERVED_ACCOUNTS}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Очистить старые подключения нейросетей и их ключи.")
    parser.add_argument("--apply", action="store_true", help="выполнить очистку (без флага — предварительный просмотр)")
    args = parser.parse_args(argv)
    load_env_file()
    settings = Settings.from_env()
    try:
        result = migrate(
            settings.config_dir, KeyringSecrets(), apply=args.apply, service_name=settings.service_name,
            preset_ids=tuple(preset.id for preset in settings.presets),
        )
    except AppError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.apply:
        print(f"Очистка завершена. Удалено старых ключей: {result.deleted_count}.")
    elif result.completed:
        print("Очистка старых подключений уже выполнена.")
    else:
        print(f"Старый файл настроек: {'найден' if result.has_metadata else 'отсутствует'}.")
        print(f"Учётных записей Keyring для проверки: {result.account_count}. Для очистки добавьте --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
