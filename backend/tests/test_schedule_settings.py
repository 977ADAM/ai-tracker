"""Schedule contract and preview, without PostgreSQL or paid providers."""

from datetime import UTC, date, datetime, timedelta, tzinfo
from zoneinfo import ZoneInfo

import pytest

from app.core.errors import ValidationError
from app.domain.schedule_calendar import next_occurrence
from app.domain.schedule_settings import (
    normalize_schedule,
    prepare_schedule,
    preview_occurrences,
)

NOW = datetime(2026, 11, 30, 9, tzinfo=UTC)  # Monday


def payload(**changes):
    return {"frequency": "daily", "timezone": "UTC", "time": "09:00"} | changes


@pytest.mark.parametrize("changes,expected", [
    ({}, NOW + timedelta(days=1)),
    ({"time": "09:01"}, NOW + timedelta(minutes=1)),
    ({"frequency": "weekly", "weekdays": [1]}, NOW + timedelta(days=7)),
    ({"frequency": "weekly", "weekdays": [5, 1, 3]}, NOW + timedelta(days=2)),
    ({"frequency": "monthly", "month_day": 1}, NOW + timedelta(days=1)),
    ({"frequency": "monthly", "month_day": 28}, datetime(2026, 12, 28, 9, tzinfo=UTC)),
    ({"frequency": "interval", "interval_days": 14, "anchor_date": "2026-11-23"}, NOW + timedelta(days=7)),
    ({"frequency": "interval", "interval_days": 14, "anchor_date": "2027-01-01"}, datetime(2027, 1, 1, 9, tzinfo=UTC)),
    ({"timezone": "Europe/Moscow"}, datetime(2026, 12, 1, 6, tzinfo=UTC)),
])
def test_prepare_enabled(changes, expected):
    settings = prepare_schedule(payload(enabled=True, **changes), NOW)
    assert settings["enabled"] == 1
    assert settings["next_run_at"] == expected


def test_disabled_rule_preview_does_not_create_cursor():
    settings = prepare_schedule(payload(), NOW)
    assert settings["enabled"] == 0 and settings["next_run_at"] is None
    assert preview_occurrences(settings, NOW, 2) == [NOW + timedelta(days=1), NOW + timedelta(days=2)]


def test_weekdays_are_iso_and_order_independent():
    rule = normalize_schedule(payload(frequency="weekly", weekdays=[7, 1, 3]))
    assert rule["weekdays_mask"] == 0b1000101
    assert preview_occurrences(rule, NOW, 4) == [NOW + timedelta(days=n) for n in (2, 6, 7, 9)]
    assert rule == normalize_schedule(payload(frequency="weekly", weekdays=[1, 3, 7]))


def test_storage_fields_are_explicit_and_nullable():
    rule = normalize_schedule(payload(frequency="interval", interval_days=365, anchor_date="2024-02-29"))
    assert rule == {
        "enabled": 0,
        "frequency": "interval",
        "timezone": "UTC",
        "minute_of_day": 540,
        "weekdays_mask": None,
        "month_day": None,
        "interval_days": 365,
        "anchor_date": date(2024, 2, 29),
    }
    assert normalize_schedule(payload(month_day=None, weekdays=None)) == normalize_schedule(payload())


@pytest.mark.parametrize("changes", [
    {"enabled": 1}, {"enabled": "true"}, {"enabled": None},
    {"frequency": "hourly"}, {"frequency": []}, {"frequency": None},
    {"timezone": "Mars/Olympus"}, {"timezone": ""}, {"timezone": " UTC"},
    {"timezone": "/etc/localtime"}, {"timezone": "../UTC"}, {"timezone": "localtime"},
    {"timezone": "right/UTC"}, {"timezone": "Factory"}, {"timezone": 5},
    {"time": "24:00"}, {"time": "9:00"}, {"time": "09:60"}, {"time": "09:00:00"},
    {"time": "０９:００"}, {"time": 540}, {"time": None},
    {"frequency": "weekly"}, {"frequency": "weekly", "weekdays": []},
    {"frequency": "weekly", "weekdays": [0]}, {"frequency": "weekly", "weekdays": [8]},
    {"frequency": "weekly", "weekdays": [True]}, {"frequency": "weekly", "weekdays": [1, 1]},
    {"frequency": "weekly", "weekdays": ["1"]}, {"frequency": "weekly", "weekdays": [[1]]},
    {"frequency": "monthly", "month_day": 29}, {"frequency": "monthly", "month_day": True},
    {"frequency": "monthly", "month_day": 0}, {"frequency": "monthly"},
    {"frequency": "interval", "interval_days": 0, "anchor_date": "2026-01-01"},
    {"frequency": "interval", "interval_days": 366, "anchor_date": "2026-01-01"},
    {"frequency": "interval", "interval_days": 1, "anchor_date": "2026-02-29"},
    {"frequency": "interval", "interval_days": 1, "anchor_date": "20260101"},
    {"frequency": "interval", "interval_days": 1},
    {"month_day": 1}, {"weekdays": []}, {"next_run_at": "2026-01-01"}, {"revision": 1},
])
def test_invalid_settings(changes):
    with pytest.raises(ValidationError):
        normalize_schedule(payload(**changes))


@pytest.mark.parametrize("value", [None, [], "daily", {}, {"frequency": "daily"}])
def test_invalid_payload(value):
    with pytest.raises(ValidationError):
        normalize_schedule(value)


@pytest.mark.parametrize("count", [0, 21, True, 2.5, "5"])
def test_preview_bounded(count):
    with pytest.raises(ValidationError):
        preview_occurrences(normalize_schedule(payload()), NOW, count)


def test_preview_max_count_and_strict_order():
    rule = normalize_schedule(payload(time="00:00"))
    values = preview_occurrences(rule, NOW, 20)
    assert len(values) == 20 and all(t.tzinfo is UTC for t in values)
    assert values == sorted(set(values)) and values[0] > NOW
    assert values[0] == next_occurrence(rule, NOW)


def test_interval_calendar_days_not_fixed_hours_across_dst():
    rule = normalize_schedule(payload(frequency="interval", interval_days=2,
                                      anchor_date="2026-03-28", timezone="Europe/Paris"))
    start = datetime(2026, 3, 27, tzinfo=UTC)
    first, second = preview_occurrences(rule, start, 2)
    assert first == datetime(2026, 3, 28, 8, tzinfo=UTC)
    assert second == datetime(2026, 3, 30, 7, tzinfo=UTC)
    assert second - first == timedelta(hours=47)


def test_dst_nonexistent_date_and_repeated_time():
    rule = normalize_schedule(payload(timezone="Europe/Paris", time="02:30"))
    assert preview_occurrences(rule, datetime(2026, 3, 29, tzinfo=UTC), 2) == [
        datetime(2026, 3, 30, 0, 30, tzinfo=UTC), datetime(2026, 3, 31, 0, 30, tzinfo=UTC),
    ]
    for fold in (0, 1):
        after = datetime(2026, 10, 25, 2, 30, tzinfo=ZoneInfo("Europe/Paris"), fold=fold)
        assert preview_occurrences(rule, after, 1) == [datetime(2026, 10, 26, 1, 30, tzinfo=UTC)]


class NoOffset(tzinfo):
    def utcoffset(self, dt):
        return None


@pytest.mark.parametrize("after", [NOW.replace(tzinfo=None), NOW.replace(tzinfo=NoOffset())])
def test_naive_clock_rejected(after):
    with pytest.raises(ValidationError):
        prepare_schedule(payload(enabled=True), after)


def test_calendar_overflow_is_validation_error():
    with pytest.raises(ValidationError):
        preview_occurrences(normalize_schedule(payload()), datetime.max.replace(tzinfo=UTC), 1)
