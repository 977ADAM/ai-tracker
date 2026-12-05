"""Normalize provider-reported counters without estimating absent usage.

A ContextVar scopes observation to one call (including asyncio.to_thread).
Adapters retain their existing answer contracts, even on invalid content.
"""

from contextvars import ContextVar
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlsplit

MAX_COUNTER = 10**12


@dataclass(frozen=True)
class UsageStats:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_tokens: int | None = None
    cache_creation_tokens: int | None = None
    reasoning_tokens: int | None = None
    search_calls: int | None = None
    reported_cost_usd: Decimal | None = None
    reported_search_cost_usd: Decimal | None = None

    def status(self, operation: str) -> str:
        if operation == "search_submit":
            return "reported" if self.search_calls is not None else "unknown"
        if self.input_tokens is not None and self.output_tokens is not None and self.total_tokens is not None:
            return "reported"
        return "partial" if any(v is not None for v in vars(self).values()) else "unknown"


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _count(value):
    return value if type(value) is int and 0 <= value <= MAX_COUNTER else None


def _subset(value, parent):
    return value if value is not None and (parent is None or value <= parent) else None


def parse_usage(payload: object, *, messages: bool = False) -> UsageStats:
    usage = _mapping(_mapping(payload).get("usage"))
    if messages:
        # Messages API input_tokens excludes cache reads and cache creation.
        inputs = _count(usage.get("input_tokens"))
        cached = _count(usage.get("cache_read_input_tokens"))
        creation = _count(usage.get("cache_creation_input_tokens"))
        if inputs is not None:
            # Missing optional fields mean no *reported* extra cache tokens.
            # A present malformed field makes the normalized input unknown.
            for field, value in (("cache_read_input_tokens", cached), ("cache_creation_input_tokens", creation)):
                if field in usage and value is None:
                    inputs = None
                    break
            if inputs is not None:
                inputs = _count(inputs + (cached or 0) + (creation or 0))
        outputs = _count(usage.get("output_tokens"))
        reasoning = _count(usage.get("reasoning_tokens"))
    else:
        inputs = _count(usage.get("prompt_tokens"))
        outputs = _count(usage.get("completion_tokens"))
        cached = _count(_mapping(usage.get("prompt_tokens_details")).get("cached_tokens"))
        if cached is None:
            cached = _count(usage.get("prompt_cache_hit_tokens"))
        creation = None
        reasoning = _count(_mapping(usage.get("completion_tokens_details")).get("reasoning_tokens"))
    total = _count(usage.get("total_tokens"))
    if inputs is not None and outputs is not None:
        calculated = _count(inputs + outputs)
        total = calculated if "total_tokens" not in usage else total if total == calculated else None
    return UsageStats(
        inputs, outputs, total, _subset(cached, inputs), _subset(creation, inputs),
        _subset(reasoning, outputs),
        _count(_mapping(usage.get("server_tool_use")).get("web_search_requests")),
    )


@dataclass
class UsageObservation:
    stats: UsageStats = UsageStats()


observation: ContextVar[UsageObservation | None] = ContextVar("api_usage_observation", default=None)


def capture_usage(payload: object, *, messages: bool = False) -> None:
    target = observation.get()
    if target is not None:
        target.stats = parse_usage(payload, messages=messages)


def capture_responses_usage(
    payload: object,
    search_calls: int | None,
    *,
    reported_cost_usd: Decimal | None = None,
    reported_search_cost_usd: Decimal | None = None,
) -> None:
    """Responses counters are not Anthropic Messages counters."""
    usage = _mapping(_mapping(payload).get("usage"))
    inputs = _count(usage.get("input_tokens"))
    outputs = _count(usage.get("output_tokens"))
    total = _count(usage.get("total_tokens"))
    if inputs is not None and outputs is not None and total != inputs + outputs:
        total = None
    target = observation.get()
    if target is not None:
        target.stats = UsageStats(
            input_tokens=inputs, output_tokens=outputs, total_tokens=total,
            cached_tokens=_subset(_count(_mapping(usage.get("input_tokens_details")).get("cached_tokens")), inputs),
            reasoning_tokens=_subset(_count(_mapping(usage.get("output_tokens_details")).get("reasoning_tokens")), outputs),
            search_calls=_count(search_calls),
            reported_cost_usd=reported_cost_usd,
            reported_search_cost_usd=reported_search_cost_usd,
        )


def capture_search_submission() -> None:
    target = observation.get()
    if target is not None:
        target.stats = UsageStats(search_calls=1)


def provider_host(endpoint: str) -> str:
    # Never persist URLs, credentials, query strings or upstream bodies.
    try:
        return (urlsplit(endpoint).hostname or "unknown")[:255]
    except (ValueError, TypeError):
        return "unknown"
