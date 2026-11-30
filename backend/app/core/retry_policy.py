"""Conservative retry policy: never replay a potentially paid submission."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from app.core.errors import ProviderError

DEFAULT_COOLDOWN_SECONDS = 30.0
POLL_RETRIES = 2
POLL_BACKOFF_SECONDS = 1.0


def parse_retry_after(value: str | None, *, now: datetime | None = None) -> float | None:
    """Accept delay-seconds or HTTP-date; discard malformed upstream metadata."""
    if not value or len(value) > 128:
        return None
    value = value.strip()
    if value.isascii() and value.isdecimal():
        return float(int(value))
    try:
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            return None
        return max(0.0, (date - (now or datetime.now(timezone.utc))).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def cooldown_seconds(error: Exception) -> float:
    if not isinstance(error, ProviderError):
        return 0.0
    limited = error.kind == "rate_limit" or error.status_code == 429
    if not limited and error.status_code != 503:
        return 0.0
    delay = error.retry_after
    if delay is not None and math.isfinite(delay) and delay >= 0:
        return delay
    return DEFAULT_COOLDOWN_SECONDS if limited else 0.0


def can_retry_poll(error: Exception) -> bool:
    """Only for a GET of an existing operation, never POST or a local timeout."""
    return isinstance(error, ProviderError) and (
        error.kind in {"transport", "timeout", "rate_limit"}
        or error.status_code in {429, 500, 502, 503, 504}
    )


def poll_backoff(attempt: int) -> float:
    return POLL_BACKOFF_SECONDS * 2 ** attempt
