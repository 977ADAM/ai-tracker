"""Small, dependency-free timing diagnostics; no request payloads or SQL values."""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

request_id: ContextVar[str] = ContextVar("request_id", default="-")


def _threshold(source: Mapping[str, str], name: str, default: float) -> float:
    try:
        value = float(source.get(name, str(default)))
    except (ValueError, TypeError):
        return default
    return value if math.isfinite(value) and value > 0 else default


@dataclass(frozen=True)
class TimingSettings:
    http_ms: float = 300
    sql_ms: float = 100
    pool_ms: float = 100

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> TimingSettings:
        source = os.environ if env is None else env
        return cls(
            http_ms=_threshold(source, "AI_TRACKER_SLOW_HTTP_MS", 300),
            sql_ms=_threshold(source, "AI_TRACKER_SLOW_SQL_MS", 100),
            pool_ms=_threshold(source, "AI_TRACKER_SLOW_POOL_MS", 100),
        )


settings = TimingSettings.from_env()


def configure_from_env() -> None:
    """Called after the application has loaded its root .env file."""
    global settings
    settings = TimingSettings.from_env()


def elapsed_ms(started: float) -> float:
    return (perf_counter() - started) * 1000


def sql_operation(sql: str) -> str:
    """Only a fixed verb, never a statement, comment, or parameter."""
    words = sql.lstrip().split(None, 1)
    verb = words[0].upper() if words else ""
    return verb if verb in {
        "SELECT", "WITH", "INSERT", "UPDATE", "DELETE", "CREATE", "ALTER",
        "DROP", "TRUNCATE", "SET", "SHOW", "EXPLAIN",
    } else "OTHER"


def log_sql(logger: logging.Logger, sql: str, started: float, *, failed: bool) -> None:
    duration = elapsed_ms(started)
    if failed or duration >= settings.sql_ms:
        logger.warning(
            "sql_execute request_id=%s operation=%s duration_ms=%.3f failed=%s",
            request_id.get(), sql_operation(sql), duration, failed,
        )
