"""Pure contract checks, without a database or any provider credentials."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import Mock

import pytest
from pydantic import ValidationError as SchemaError

from app.api.schemas.schedules import SchedulePreview, ScheduleResponse, ScheduleUpdate
from app.core.errors import RunNotFound, ValidationError
from app.domain.schedule_settings import prepare_schedule
from app.service.schedule_settings import ScheduleSettingsService

NOW = datetime(2026, 12, 1, 8, tzinfo=UTC)
RULE = {"enabled": True, "frequency": "weekly", "timezone": "UTC", "time": "09:30", "weekdays": [5, 1, 3]}


def test_absent_schedule():
    repo = Mock()
    repo.get.return_value = None
    service = ScheduleSettingsService(repo, enabled=False)
    assert service.get("p") == {"revision": 0, "schedule": None, "scheduler_enabled": False}
    repo.get.assert_called_once_with("p")


def test_public_saved_schedule():
    repo = Mock()
    row = {**prepare_schedule(RULE, NOW), "revision": 4, "secret": "hidden"}
    repo.save.return_value = row
    clock = lambda: NOW
    service = ScheduleSettingsService(repo, enabled=True, clock=clock)
    result = service.save("p", RULE, 3)
    repo.save.assert_called_once_with("p", RULE, 3, clock=clock)
    response = ScheduleResponse.model_validate(result).model_dump(mode="json")
    assert response["revision"] == 4 and response["scheduler_enabled"] is True
    assert response["schedule"]["weekdays"] == [1, 3, 5]
    assert response["schedule"]["time"] == "09:30"
    assert response["schedule"]["next_run_at"] == "2026-12-02T09:30:00Z"
    assert "secret" not in str(response)


def test_interval_response_serializes_date():
    repo = Mock()
    rule = {"frequency": "interval", "timezone": "UTC", "time": "09:00",
            "interval_days": 2, "anchor_date": "2026-12-01"}
    repo.get.return_value = {**prepare_schedule(rule, NOW), "revision": 1}
    response = ScheduleSettingsService(repo, enabled=False).get("p")
    assert response["schedule"]["anchor_date"] == date(2026, 12, 1)
    result = ScheduleResponse.model_validate(response).model_dump(mode="json")
    assert result["schedule"]["anchor_date"] == "2026-12-01"
    assert result["schedule"]["next_run_at"] is None


def test_preview_disabled_rule_is_read_only():
    repo = Mock()
    service = ScheduleSettingsService(repo, enabled=False, clock=lambda: NOW)
    result = service.preview("p", {"enabled": False, "frequency": "daily", "timezone": "UTC", "time": "09:00"}, 3)
    assert result["occurrences"] == [NOW + timedelta(hours=1, days=i) for i in range(3)]
    assert [call[0] for call in repo.method_calls] == ["get"]


def test_preview_unknown_project():
    repo = Mock()
    repo.get.side_effect = RunNotFound("Проект не найден")
    with pytest.raises(RunNotFound):
        ScheduleSettingsService(repo, enabled=False).preview("p", RULE, 1)


def test_invalid_rule_never_writes():
    repo = Mock()
    with pytest.raises(ValidationError):
        ScheduleSettingsService(repo, enabled=False).save("p", {**RULE, "weekdays": [0]}, 0)
    repo.save.assert_not_called()


@pytest.mark.parametrize("revision", [-1, True, "1", 1.0, None, 2147483648])
def test_update_rejects_non_strict_revision(revision):
    with pytest.raises(SchemaError):
        ScheduleUpdate.model_validate({"schedule": RULE, "expected_revision": revision})


@pytest.mark.parametrize("count", [0, 21, True, "5", 1.0])
def test_preview_count_is_bounded(count):
    with pytest.raises(SchemaError):
        SchedulePreview.model_validate({"schedule": RULE, "count": count})


@pytest.mark.parametrize("changes", [{"enabled": 1}, {"weekdays": [True]}, {"extra": 1}, {"frequency": "yearly"}])
def test_rejects_invalid_input(changes):
    with pytest.raises(SchemaError):
        ScheduleUpdate.model_validate({"schedule": {**RULE, **changes}, "expected_revision": 0})


def test_required_revision_and_preview_default():
    with pytest.raises(SchemaError):
        ScheduleUpdate.model_validate({"schedule": RULE})
    assert SchedulePreview.model_validate({"schedule": RULE}).count == 5


def test_schedule_run_exposes_batch_id_without_removing_legacy_link():
    from app.api.schemas.schedules import ScheduleRun

    row = {"scheduled_for": NOW, "schedule_revision": 1, "decided_at": NOW, "outcome": 'enqueued', "measurement_id": None}
    assert ScheduleRun.model_validate(row).batch_id is None
    batch_id = 'fd4bde0e-cbd7-41e6-b1e7-212ec32a2773'
    assert ScheduleRun.model_validate(row | {'batch_id': batch_id}).model_dump()['batch_id'] == batch_id
    assert ScheduleRun.model_validate(row | {'measurement_id': 'old'}).measurement_id == 'old'
