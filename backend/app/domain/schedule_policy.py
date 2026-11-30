"""No catch-up after startup; bounded tolerance for normal polling."""

from datetime import datetime, timedelta

# Allows the normal polling delay, but never overrides the startup cutoff.
MISFIRE_GRACE = timedelta(seconds=60)


def missed(scheduled_for: datetime, started_at: datetime, now: datetime) -> bool:
    return scheduled_for < started_at or now - scheduled_for > MISFIRE_GRACE
