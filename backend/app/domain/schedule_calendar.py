"""Shared calendar calculation for the scheduler; dates are local, instants UTC."""

from collections.abc import Mapping
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo


def next_occurrence(schedule: Mapping, after: datetime) -> datetime:
    """First occurrence strictly after an aware instant; skip nonexistent wall times.

    Ambiguous wall times use their first occurrence (fold=0), once per date.
    Interval schedules are calendar-day intervals anchored to anchor_date.
    """
    if after.tzinfo is None or after.utcoffset() is None:
        raise ValueError("An aware instant is required")
    # Compare instants in UTC, including callers passing an ambiguous wall time.
    after = after.astimezone(UTC)
    zone = ZoneInfo(schedule["timezone"])
    local_day = after.astimezone(zone).date()
    day = local_day
    frequency = schedule["frequency"]
    minute = schedule["minute_of_day"]
    if frequency == "interval":
        anchor = schedule["anchor_date"]
        step = schedule["interval_days"]
        elapsed = max(0, (day - anchor).days)
        day = anchor + timedelta(days=(elapsed // step) * step)
        if day < local_day:
            day += timedelta(days=step)
    else:
        step = 1
    # A skipped DST occurrence can require another full interval.
    for _ in range(370):
        matches = (
            frequency in ("daily", "interval")
            or (frequency == "weekly" and schedule["weekdays_mask"] & (1 << day.weekday()))
            or (frequency == "monthly" and day.day == schedule["month_day"])
        )
        if matches:
            wall = datetime.combine(day, time(minute // 60, minute % 60))
            candidate = wall.replace(tzinfo=zone, fold=0).astimezone(UTC)
            if candidate > after and candidate.astimezone(zone).replace(tzinfo=None) == wall:
                return candidate
        day += timedelta(days=step)
    raise ValueError("No valid next occurrence")
