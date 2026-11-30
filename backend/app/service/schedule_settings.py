"""Project schedule management, separate from the automatic scheduler."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from app.domain.schedule_settings import normalize_schedule, preview_occurrences

if TYPE_CHECKING:
    from app.db.schedules import ScheduleRepository


def public_schedule(row) -> dict | None:
    if row is None:
        return None
    minute = row["minute_of_day"]
    mask = row["weekdays_mask"]
    return {
        "enabled": bool(row["enabled"]),
        "frequency": row["frequency"],
        "timezone": row["timezone"],
        "time": f"{minute // 60:02d}:{minute % 60:02d}",
        "weekdays": [day for day in range(1, 8) if mask & (1 << (day - 1))] if mask else None,
        "month_day": row["month_day"],
        "interval_days": row["interval_days"],
        "anchor_date": row["anchor_date"],
        "next_run_at": row["next_run_at"],
    }


class ScheduleSettingsService:
    def __init__(self, repository: ScheduleRepository, *, enabled: bool,
                 clock=lambda: datetime.now(UTC)) -> None:
        self.repository = repository
        self.enabled = enabled
        self.clock = clock

    def _response(self, row) -> dict:
        return {
            "revision": row["revision"] if row is not None else 0,
            "schedule": public_schedule(row),
            "scheduler_enabled": self.enabled,
        }

    def get(self, project_id: str) -> dict:
        return self._response(self.repository.get(project_id))

    def save(self, project_id: str, payload: dict, expected_revision: int) -> dict:
        # Validate before acquiring database locks. Recalculate the cursor under
        # the lock in the repository so it is strictly future at admission.
        normalize_schedule(payload)
        return self._response(self.repository.save(project_id, payload, expected_revision, clock=self.clock))

    def preview(self, project_id: str, payload: dict, count: int) -> dict:
        self.repository.get(project_id)  # Unknown projects must return 404.
        rule = normalize_schedule(payload)
        return {"occurrences": preview_occurrences(rule, self.clock(), count)}

    def runs(self, project_id: str, cursor: str | None, limit: int) -> dict:
        return self.repository.runs(project_id, cursor, limit)
