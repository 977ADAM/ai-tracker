"""Runtime configuration: paths, host guard, presets, and environment fallbacks."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from dotenv import load_dotenv

from app.core.measurement_rate_config import MeasurementRateConfig

# The application's single PostgreSQL database. The default addresses the local
# Postgres.app server (`postgresql://adam977@localhost:5432/ai-tracker`); a
# deployment sets `AI_TRACKER_DATABASE_URL`, and `docker compose` points the
# backend at its own `postgres` service.
DATABASE_URL_VARIABLE = "AI_TRACKER_DATABASE_URL"
DEFAULT_DATABASE_URL = "postgresql://adam977@localhost:5432/ai-tracker"

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "ai-tracker"
DEFAULT_SERVICE_NAME = "ai-tracker"
DEFAULT_ALLOWED_HOSTS = ("localhost", "127.0.0.1")

# The host guard of the API. The default keeps the app reachable only from the
# machine it runs on; a deployment lists every name it is reached by, comma
# separated: `AI_TRACKER_ALLOWED_HOSTS=localhost,127.0.0.1,backend`.
ALLOWED_HOSTS_VARIABLE = "AI_TRACKER_ALLOWED_HOSTS"

# `.env` lives in the repository root, one level above `backend/`.
ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"

# Yandex search credentials. The prefixed names are the documented ones; the
# short legacy names keep working for an existing local `.env`.
YANDEX_SEARCH_API_KEY_VARIABLES = ("YANDEX_SEARCH_API_KEY", "API_KEY")
YANDEX_SEARCH_FOLDER_ID_VARIABLES = ("YANDEX_SEARCH_FOLDER_ID", "FOLDER_ID")

# The service LLM (measurement answer modes, sentiment, and generation).
# These are only fallbacks: a value saved in the settings
# screen always wins over the environment.
SEO_LLM_ENDPOINT_VARIABLES = ("SEO_LLM_ENDPOINT",)
SEO_LLM_MODEL_VARIABLES = ("SEO_LLM_MODEL",)
SEO_LLM_API_KEY_VARIABLES = ("SEO_LLM_API_KEY",)

# Environment variable that may hold a key per saved connection ID. It is only a
# fallback: a key saved in the settings screen always wins.
DEFAULT_ENV_API_KEYS = {
    "deepseek": "DEEPSEEK_API_KEY",
}


def load_env_file(path: Path = ROOT_ENV_FILE) -> None:
    """Read the root `.env` without overriding variables already in the environment."""
    load_dotenv(path, override=False)


def first_value(source: Mapping[str, str], names: Iterable[str]) -> str | None:
    """Return the first non-empty value among `names`, ignoring blank entries."""
    for name in names:
        value = source.get(name)
        if value and value.strip():
            return value.strip()
    return None


def parse_allowed_hosts(value: str | None) -> tuple[str, ...]:
    """Split the comma-separated host guard; a blank value keeps the default.

    `TrustedHostMiddleware` compares the host without its port, so `backend`
    covers a call to `http://backend:8000` made from another container.
    """
    if value is None:
        return DEFAULT_ALLOWED_HOSTS
    hosts = tuple(part.strip() for part in value.split(",") if part.strip())
    return hosts or DEFAULT_ALLOWED_HOSTS


def parse_parallel_models(value: str | None) -> int:
    """Per-measurement model pipeline cap; invalid values use the safe default."""
    try:
        count = int(value) if value is not None else 3
    except (ValueError, TypeError):
        return 3
    return count if 1 <= count <= 5 else 3


def parse_measurement_limit(value: str | None, default: int) -> int:
    """Bound process-local concurrency; malformed values use the default."""
    try:
        count = int(value) if value is not None else default
    except (ValueError, TypeError):
        return default
    return count if 1 <= count <= 16 else default


def parse_measurement_timeout(value: str | None) -> int:
    """External operation deadline in seconds; invalid values use the default."""
    try:
        seconds = int(value) if value is not None else 120
    except (ValueError, TypeError):
        return 120
    return seconds if 1 <= seconds <= 3600 else 120


# Built-in connection templates. Empty means the app ships no preconfigured
# connections and every connection is created by the user in the settings
# screen. Fill this tuple to ship templates again; the preset code paths stay
# covered by the test suite, which injects its own Settings.
BUILTIN_PRESETS: tuple[ConnectionPreset, ...] = ()


@dataclass(frozen=True)
class ConnectionPreset:
    """A connection template that ships with the app instead of being created by the user."""

    id: str
    name: str
    kind: str
    model: str
    endpoint: str | None = None
    thinking_disabled: bool = False


@dataclass(frozen=True)
class Settings:
    """Everything the app needs from its environment, resolved once at startup."""

    config_dir: Path = DEFAULT_CONFIG_DIR
    database_url: str = DEFAULT_DATABASE_URL
    service_name: str = DEFAULT_SERVICE_NAME
    allowed_hosts: tuple[str, ...] = DEFAULT_ALLOWED_HOSTS
    env_api_keys: Mapping[str, str] = field(default_factory=lambda: dict(DEFAULT_ENV_API_KEYS))
    presets: tuple[ConnectionPreset, ...] = BUILTIN_PRESETS
    yandex_search_api_key: str | None = None
    yandex_search_folder_id: str | None = None
    seo_llm_endpoint: str | None = None
    seo_llm_model: str | None = None
    seo_llm_api_key: str | None = None
    scheduler_enabled: bool = False
    measurement_max_active: int = 3
    measurement_parallel_models: int = 3
    measurement_global_models: int = 5
    measurement_per_connection: int = 2
    measurement_global_sentiment: int = 3
    measurement_global_search: int = 2
    measurement_model_timeout: int = 120
    measurement_sentiment_timeout: int = 120
    measurement_search_timeout: int = 120
    measurement_rates: MeasurementRateConfig = field(default_factory=MeasurementRateConfig)
    prompt_execution_enabled: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        source = os.environ if env is None else env
        return cls(
            config_dir=Path(source.get("AI_TRACKER_CONFIG_DIR") or DEFAULT_CONFIG_DIR),
            database_url=(source.get(DATABASE_URL_VARIABLE) or "").strip() or DEFAULT_DATABASE_URL,
            allowed_hosts=parse_allowed_hosts(source.get(ALLOWED_HOSTS_VARIABLE)),
            yandex_search_api_key=first_value(source, YANDEX_SEARCH_API_KEY_VARIABLES),
            yandex_search_folder_id=first_value(source, YANDEX_SEARCH_FOLDER_ID_VARIABLES),
            seo_llm_endpoint=first_value(source, SEO_LLM_ENDPOINT_VARIABLES),
            seo_llm_model=first_value(source, SEO_LLM_MODEL_VARIABLES),
            seo_llm_api_key=first_value(source, SEO_LLM_API_KEY_VARIABLES),
            scheduler_enabled=source.get("AI_TRACKER_SCHEDULER_ENABLED", "").strip().lower() in ("1", "true"),
            measurement_max_active=parse_measurement_limit(
                source.get("AI_TRACKER_MEASUREMENT_MAX_ACTIVE"), 3
            ),
            measurement_parallel_models=parse_parallel_models(
                source.get("AI_TRACKER_MEASUREMENT_PARALLEL_MODELS")
            ),
            measurement_global_models=parse_measurement_limit(
                source.get("AI_TRACKER_MEASUREMENT_GLOBAL_MODELS"), 5
            ),
            measurement_per_connection=parse_measurement_limit(
                source.get("AI_TRACKER_MEASUREMENT_PER_CONNECTION"), 2
            ),
            measurement_global_sentiment=parse_measurement_limit(
                source.get("AI_TRACKER_MEASUREMENT_GLOBAL_SENTIMENT"), 3
            ),
            measurement_global_search=parse_measurement_limit(
                source.get("AI_TRACKER_MEASUREMENT_GLOBAL_SEARCH"), 2
            ),
            measurement_model_timeout=parse_measurement_timeout(
                source.get("AI_TRACKER_MEASUREMENT_MODEL_TIMEOUT_SECONDS")
            ),
            measurement_sentiment_timeout=parse_measurement_timeout(
                source.get("AI_TRACKER_MEASUREMENT_SENTIMENT_TIMEOUT_SECONDS")
            ),
            measurement_search_timeout=parse_measurement_timeout(
                source.get("AI_TRACKER_MEASUREMENT_SEARCH_TIMEOUT_SECONDS")
            ),
            measurement_rates=MeasurementRateConfig.from_env(source),
            prompt_execution_enabled=source.get("AI_TRACKER_PROMPT_EXECUTION_ENABLED", "").strip().lower() in ("1", "true"),
        )

    @property
    def has_yandex_search_credentials(self) -> bool:
        """Both halves of the Yandex Search API credentials are present."""
        return bool(self.yandex_search_api_key and self.yandex_search_folder_id)

    @property
    def has_seo_llm_credentials(self) -> bool:
        """The SEO service LLM can be configured from the environment alone."""
        return bool(self.seo_llm_endpoint and self.seo_llm_model and self.seo_llm_api_key)

    def with_presets(self, presets: Iterable[ConnectionPreset]) -> Settings:
        return replace(self, presets=tuple(presets))

    def preset(self, connection_id: str) -> ConnectionPreset | None:
        return next((preset for preset in self.presets if preset.id == connection_id), None)

    def env_api_key(self, connection_id: str) -> str | None:
        variable = self.env_api_keys.get(connection_id)
        if not variable:
            return None
        return os.getenv(variable) or None
