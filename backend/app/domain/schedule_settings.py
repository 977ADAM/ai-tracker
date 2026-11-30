"""Validate user schedule settings and prepare the durable scheduler fields.

The external contract uses ISO weekdays (Monday=1), a local HH:MM and an
IANA zone. The calendar and repository share the existing storage format.
"""

import re
from datetime import date, datetime
from typing import Literal, TypedDict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.errors import ValidationError
from app.domain.schedule_calendar import next_occurrence


class ScheduleRule(TypedDict):
    enabled: int
    frequency: Literal["daily", "weekly", "monthly", "interval"]
    timezone: str
    minute_of_day: int
    weekdays_mask: int | None
    month_day: int | None
    interval_days: int | None
    anchor_date: date | None


class ScheduleSettings(ScheduleRule):
    next_run_at: datetime | None


_FIELDS = {
    "enabled", "frequency", "timezone", "time", "weekdays", "month_day",
    "interval_days", "anchor_date",
}
_MODE_FIELDS = {
    "daily": set(),
    "weekly": {"weekdays"},
    "monthly": {"month_day"},
    "interval": {"interval_days", "anchor_date"},
}
_OPTIONAL_FIELDS = {"weekdays", "month_day", "interval_days", "anchor_date"}
MAX_PREVIEW_COUNT = 20


def _integer(value: object, minimum: int, maximum: int, label: str) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValidationError(f"{label}: целое число от {minimum} до {maximum}")
    return value


def normalize_schedule(payload: object) -> ScheduleRule:
    """Strict full settings, with disabled as the safe default.

    Null inactive mode fields are accepted for form serialization; non-null
    inactive fields are rejected, rather than silently changing the rule.
    """
    if not isinstance(payload, dict) or set(payload) - _FIELDS:
        raise ValidationError("Некорректные настройки расписания")
    enabled = payload.get("enabled", False)
    if type(enabled) is not bool:
        raise ValidationError("Некорректное состояние расписания")
    frequency = payload.get("frequency")
    if not isinstance(frequency, str) or frequency not in _MODE_FIELDS:
        raise ValidationError("Неизвестная периодичность расписания")
    if any(payload.get(key) is not None for key in _OPTIONAL_FIELDS - _MODE_FIELDS[frequency]):
        raise ValidationError("Лишние параметры выбранной периодичности")

    timezone = payload.get("timezone")
    if (
        not isinstance(timezone, str)
        or not 1 <= len(timezone) <= 128
        or timezone in {"localtime", "posixrules", "Factory"}
        or timezone.startswith(("posix/", "right/"))
    ):
        raise ValidationError("Укажите часовой пояс IANA")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValidationError("Неизвестный часовой пояс IANA") from None

    wall_time = payload.get("time")
    if not isinstance(wall_time, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", wall_time):
        raise ValidationError("Укажите время в формате ЧЧ:ММ (00:00–23:59)")

    weekdays_mask = month_day = interval_days = anchor_date = None
    if frequency == "weekly":
        weekdays = payload.get("weekdays")
        if not isinstance(weekdays, list) or not 1 <= len(weekdays) <= 7:
            raise ValidationError("Выберите от одного до семи дней недели")
        weekdays_mask = 0
        for value in weekdays:
            day = _integer(value, 1, 7, "День недели")
            bit = 1 << (day - 1)
            if weekdays_mask & bit:
                raise ValidationError("Дни недели не должны повторяться")
            weekdays_mask |= bit
    elif frequency == "monthly":
        month_day = _integer(payload.get("month_day"), 1, 28, "День месяца")
    elif frequency == "interval":
        interval_days = _integer(payload.get("interval_days"), 1, 365, "Интервал в днях")
        raw_date = payload.get("anchor_date")
        if not isinstance(raw_date, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw_date):
            raise ValidationError("Укажите опорную дату в формате ГГГГ-ММ-ДД")
        try:
            anchor_date = date.fromisoformat(raw_date)
        except ValueError:
            raise ValidationError("Некорректная опорная дата") from None

    return {
        "enabled": int(enabled),
        "frequency": frequency,
        "timezone": timezone,
        "minute_of_day": int(wall_time[:2]) * 60 + int(wall_time[3:]),
        "weekdays_mask": weekdays_mask,
        "month_day": month_day,
        "interval_days": interval_days,
        "anchor_date": anchor_date,
    }


def preview_occurrences(rule: ScheduleRule, after: datetime, count: int = 5) -> list[datetime]:
    """Preview hypothetical UTC instants, even when scheduling is disabled.

    The rule must come from normalize_schedule. No writes or external calls.
    """
    _integer(count, 1, MAX_PREVIEW_COUNT, "Количество дат")
    result = []
    try:
        for _ in range(count):
            after = next_occurrence(rule, after)
            result.append(after)
    except (ValueError, OverflowError):
        raise ValidationError("Невозможно рассчитать даты расписания") from None
    return result


def prepare_schedule(payload: object, now: datetime) -> ScheduleSettings:
    """Return fields for an atomic save; never enqueue historical occurrences.

    Validate calendar calculability even when disabled so an invalid dormant
    rule cannot later be enabled. Only enabled rules get a durable cursor.
    """
    rule = normalize_schedule(payload)
    first = preview_occurrences(rule, now, 1)[0]
    return {**rule, "next_run_at": first if rule["enabled"] else None}
