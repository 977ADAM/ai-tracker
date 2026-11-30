"""Conservative admission policy; amounts are USD, not provider spending caps."""

from datetime import UTC, datetime
from decimal import Decimal


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, end


def budget_status(limit: Decimal | None, reserve: Decimal | None,
                  spent: Decimal, unknown: int) -> str:
    if limit is None:
        return "disabled"
    if unknown:
        return "unknown"
    if spent >= limit or reserve is None or spent + reserve > limit:
        return "blocked"
    if spent + reserve >= limit * Decimal("0.8"):
        return "warning"
    return "available"
