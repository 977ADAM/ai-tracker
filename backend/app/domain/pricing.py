"""USD tariff arithmetic. Missing billable counters are never treated as zero."""

from decimal import Decimal, ROUND_HALF_UP, localcontext

from app.domain.api_usage import UsageStats

RATE_FIELDS = ("input_per_million", "output_per_million", "cached_per_million",
               "creation_per_million", "search_per_thousand")


def calculate_cost(operation: str, stats: UsageStats, tariff) -> Decimal | None:
    if tariff is None:
        return None
    search_rate = tariff["search_per_thousand"]
    with localcontext() as ctx:
        ctx.prec = 48
        if search_rate == 0:
            search = Decimal(0)
        elif stats.search_calls == 0:
            search = Decimal(0)
        elif search_rate is None or stats.search_calls is None:
            return None
        else:
            search = search_rate * stats.search_calls / 1000
        if operation == "search_submit":
            if stats.search_calls is None:
                return None
            return search.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP)
        base, output = tariff["input_per_million"], tariff["output_per_million"]
        if base is None or output is None or stats.status(operation) != "reported":
            return None
        cached, creation = tariff["cached_per_million"], tariff["creation_per_million"]
        if cached is None:
            cached = base
        if creation is None:
            creation = base
        if (cached != base and stats.cached_tokens is None
                or creation != base and stats.cache_creation_tokens is None):
            return None
        c, w = stats.cached_tokens or 0, stats.cache_creation_tokens or 0
        if c + w > stats.input_tokens or stats.total_tokens != stats.input_tokens + stats.output_tokens:
            return None
        # Reasoning is already part of output; cache read/write are subsets of input.
        cost = (base * (stats.input_tokens - c - w) + cached * c + creation * w
                + output * stats.output_tokens) / 1_000_000 + search
        return cost.quantize(Decimal("0.000000000001"), rounding=ROUND_HALF_UP)
