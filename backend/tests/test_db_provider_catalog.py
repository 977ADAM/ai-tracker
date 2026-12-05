"""Persistence and cleanup use private test files and an in-memory keyring."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from app.core.config import Settings
from app.core.errors import ConfigurationError, StorageError, ValidationError
from app.db.connections import ConnectionRepository
from app.db.migrate_legacy_providers import migrate
from app.db.provider_catalog import CatalogEntry, CatalogRepository
from app.service.connections import catalog_connection
from tests.fakes import ENDPOINT, TEST_PRESETS, StrictSecrets


@pytest.fixture
def config_dir(tmp_path):
    return tmp_path / "catalog-test"


@pytest.fixture
def secrets():
    return StrictSecrets()


@pytest.fixture
def settings():
    return Settings(presets=TEST_PRESETS)


def test_catalog_keeps_one_model_and_reuses_the_saved_key(config_dir):
    secrets = StrictSecrets()
    catalog = CatalogRepository(config_dir, secrets)
    entry = CatalogEntry("openai", "gpt-4o", "GPT-4o")
    catalog.save(entry, "first-key")
    updated = replace(
        entry, model="gpt-4.1", model_name="GPT-4.1", web_search=True, search_mode="optional",
    )
    catalog.save(updated, expected_key="first-key")

    reopened = CatalogRepository(config_dir, secrets)
    assert reopened.all() == [updated]
    assert reopened.get_with_key("openai") == (updated, "first-key")
    assert "first-key" not in catalog.path.read_text(encoding="utf-8")
    assert catalog.path.stat().st_mode & 0o777 == 0o600


def test_catalog_rejects_an_unknown_provider_and_requires_a_key_for_first_save(config_dir, secrets):
    catalog = CatalogRepository(config_dir, secrets)
    with pytest.raises(ValidationError):
        catalog.save(CatalogEntry("custom", "model", "Model"), "key")
    with pytest.raises(ValidationError):
        catalog.save(CatalogEntry("openai", "gpt-4o", "GPT-4o"))
    assert catalog.all() == []
    assert secrets.values == {}


def test_catalog_preserves_model_specific_search_limitation(config_dir, secrets):
    catalog = CatalogRepository(config_dir, secrets)
    entry = CatalogEntry(
        "anthropic", "claude-sonnet-4-0", "Claude Sonnet", search_mode="unsupported",
        search_reason="Модель не поддерживает обязательный поиск",
    )

    catalog.save(entry, "key")

    assert CatalogRepository(config_dir, secrets).get("anthropic") == entry
    with pytest.raises(ValidationError):
        catalog.save(replace(entry, web_search=True))


def test_catalog_connection_reader_ignores_legacy_metadata_and_environment(config_dir, secrets, settings):
    legacy = ConnectionRepository(config_dir, secrets, presets=settings.presets, env_api_key=lambda _: "env")
    legacy.save(legacy.find("openai"), "legacy")
    catalog = CatalogRepository(config_dir, secrets)
    runtime = ConnectionRepository(
        config_dir, secrets, presets=settings.presets, catalog=catalog, catalog_connection=catalog_connection,
    )

    assert runtime.all() == []
    assert runtime.connection_and_key("openai") == (None, None)
    assert runtime.key("openai") is None

    entry = CatalogEntry("openai", "gpt-4o", "GPT-4o", web_search=True)
    catalog.save(entry, "catalog-key")
    connection, key = runtime.connection_and_key(entry.connection_id)

    assert key == "catalog-key"
    assert connection is not None
    assert connection.id == "catalog:openai"
    assert connection.provider_id == "openai"
    assert connection.model == "gpt-4o"
    assert connection.answer_mode == "catalog_web"
    assert connection.endpoint.startswith("https://api.openai.com/")
    assert legacy.key("openai") == "legacy"


def test_catalog_keeps_active_key_after_failed_metadata_write(config_dir, secrets, monkeypatch):
    catalog = CatalogRepository(config_dir, secrets)
    entry = CatalogEntry("openai", "gpt-4o", "GPT-4o")
    catalog.save(entry, "old-key")

    def fail_write(*_args):
        raise OSError("disk write failed")

    with monkeypatch.context() as patch:
        patch.setattr("app.db.provider_catalog.os.replace", fail_write)
        with pytest.raises(StorageError):
            catalog.save(replace(entry, model="gpt-4.1"), "new-key")
        with pytest.raises(StorageError):
            catalog.delete("openai")

    assert catalog.get_with_key("openai") == (entry, "old-key")
    assert list(secrets.values.values()) == ["old-key"]


def test_catalog_cannot_commit_a_model_validated_with_a_rotated_key(config_dir, secrets):
    catalog = CatalogRepository(config_dir, secrets)
    entry = CatalogEntry("openai", "gpt-4o", "GPT-4o")
    catalog.save(entry, "original")
    catalog.save(entry, "rotated")

    with pytest.raises(ValidationError):
        catalog.save(replace(entry, model="gpt-4.1"), expected_key="original")

    assert catalog.get_with_key("openai") == (entry, "rotated")
    assert list(secrets.values.values()) == ["rotated"]


def test_catalog_recovers_an_interrupted_rotation(config_dir, secrets, monkeypatch):
    class Interrupted(BaseException):
        pass

    catalog = CatalogRepository(config_dir, secrets)
    entry = CatalogEntry("openai", "gpt-4o", "GPT-4o")
    catalog.save(entry, "current-key")
    replacement = replace(entry, model="gpt-4.1")

    def interrupt(*_args):
        raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(catalog, "_write", interrupt)
        with pytest.raises(Interrupted):
            catalog.save(replacement, "uncommitted-key")

    assert catalog.get_with_key("openai") == (entry, "current-key")

    catalog.save(replacement, expected_key="current-key")

    assert catalog.get_with_key("openai") == (replacement, "current-key")
    assert list(secrets.values.values()) == ["current-key"]


def test_catalog_writes_from_two_repository_instances_keep_both_providers(config_dir, secrets):
    entries = [
        CatalogEntry("openai", "gpt-4o", "GPT-4o"),
        CatalogEntry("deepseek", "deepseek-chat", "DeepSeek Chat"),
    ]

    def save(entry):
        CatalogRepository(config_dir, secrets).save(entry, "test-key")

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(save, entries))

    assert set(CatalogRepository(config_dir, secrets).all()) == set(entries)


def test_catalog_delete_removes_a_key_and_is_idempotent(config_dir):
    secrets = StrictSecrets()
    catalog = CatalogRepository(config_dir, secrets)
    catalog.save(CatalogEntry("openai", "gpt-4o", "GPT-4o"), "key")

    catalog.delete("openai")
    catalog.delete("openai")

    assert catalog.get_with_key("openai") == (None, None)
    assert secrets.values == {}


def test_catalog_retries_key_cleanup_after_disconnect(config_dir, monkeypatch):
    secrets = StrictSecrets()
    catalog = CatalogRepository(config_dir, secrets)
    catalog.save(CatalogEntry("openai", "gpt-4o", "GPT-4o"), "key")

    def fail_delete(*_args):
        raise RuntimeError("keyring unavailable")

    with monkeypatch.context() as patch:
        patch.setattr(secrets, "delete_password", fail_delete)
        with pytest.raises(ConfigurationError):
            catalog.delete("openai")

    assert catalog.get_with_key("openai") == (None, None)

    catalog.delete("openai")

    assert secrets.values == {}


@pytest.mark.parametrize("version", [1, 2])
def test_explicit_migration_removes_only_legacy_settings_and_keys(config_dir, version):
    secrets = StrictSecrets()
    config_dir.mkdir(parents=True, exist_ok=True)
    legacy_file = config_dir / "providers.json"
    legacy_metadata = {
        "id": "catalog:openai",
        "name": "Legacy",
        "endpoint": ENDPOINT,
    }
    if version == 2:
        legacy_metadata["models"] = [{"id": "old-model-id", "model": "legacy", "name": "Legacy"}]
        data = {"version": 2, "groups": [legacy_metadata], "presets": {}}
    else:
        legacy_metadata["model"] = "legacy"
        data = {"custom": [legacy_metadata], "presets": {}}
    legacy_file.write_text(json.dumps(data), encoding="utf-8")
    for account in ("catalog:openai", "deepseek", "yandex-search", "seo-llm"):
        secrets.set_password("ai-tracker", account, "legacy-test-key")
    search_file = config_dir / "search-settings.json"
    search_file.write_text('{"enabled": true}', encoding="utf-8")
    catalog = CatalogRepository(config_dir, secrets)
    new = CatalogEntry("openai", "gpt-4o", "GPT-4o")
    catalog.save(new, "new-catalog-key")

    migrate(config_dir, secrets, apply=False)
    assert legacy_file.is_file()
    assert secrets.get_password("ai-tracker", "catalog:openai") == "legacy-test-key"

    migrate(config_dir, secrets, apply=True)
    migrate(config_dir, secrets, apply=True)

    assert not legacy_file.exists()
    assert search_file.read_text(encoding="utf-8") == '{"enabled": true}'
    assert secrets.get_password("ai-tracker", "catalog:openai") is None
    assert secrets.get_password("ai-tracker", "deepseek") is None
    assert secrets.get_password("ai-tracker", "yandex-search") == "legacy-test-key"
    assert secrets.get_password("ai-tracker", "seo-llm") == "legacy-test-key"
    assert catalog.get_with_key("openai") == (new, "new-catalog-key")


def test_migration_keeps_legacy_file_until_all_keys_are_deleted(config_dir):
    class FailingSecrets(StrictSecrets):
        fail_deletion = True

        def delete_password(self, service, username):
            if username == "second" and self.fail_deletion:
                raise RuntimeError("keyring blocked")
            super().delete_password(service, username)

    secrets = FailingSecrets()
    secrets.set_password("ai-tracker", "first", "legacy-1")
    secrets.set_password("ai-tracker", "second", "legacy-2")
    config_dir.mkdir(parents=True, exist_ok=True)
    legacy_file = config_dir / "providers.json"
    legacy_file.write_text(json.dumps({"custom": [{"id": "first"}, {"id": "second"}]}), encoding="utf-8")

    with pytest.raises(ConfigurationError):
        migrate(config_dir, secrets, apply=True)
    assert legacy_file.is_file()
    assert secrets.get_password("ai-tracker", "first") is None

    secrets.fail_deletion = False
    migrate(config_dir, secrets, apply=True)

    assert not legacy_file.exists()
    assert secrets.values == {}


def test_migration_preserves_invalid_legacy_settings_for_recovery(config_dir, secrets):
    config_dir.mkdir(parents=True, exist_ok=True)
    legacy_file = config_dir / "providers.json"
    legacy_file.write_text("{", encoding="utf-8")
    secrets.set_password("ai-tracker", "openai", "old-key")

    with pytest.raises(StorageError):
        migrate(config_dir, secrets, apply=True)

    assert legacy_file.read_text(encoding="utf-8") == "{"
    assert secrets.get_password("ai-tracker", "openai") == "old-key"


def test_migration_removes_preset_key_without_a_legacy_settings_file(config_dir, secrets):
    secrets.set_password("ai-tracker", "openai", "old-preset-key")

    migrate(config_dir, secrets, apply=True)

    assert secrets.values == {}
