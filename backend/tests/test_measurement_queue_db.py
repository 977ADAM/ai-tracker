"""Integration checks for persisted queue state and terminal guards."""

import pytest

from app.core.errors import RunConflict
from app.domain.projects import normalize_project
from tests.legacy.measurement_repository import MeasurementRepository
from tests.legacy.project_repository import ProjectRepository
from tests.test_projects_measurements import project, snapshot


def test_queued_is_active_and_can_be_cancelled_before_any_send(legacy_database_dsn):
    projects = ProjectRepository(legacy_database_dsn)
    repo = MeasurementRepository(legacy_database_dsn)
    p = projects.create(normalize_project(project()))
    id = repo.create(p["id"], snapshot(), {}, "queued")
    assert repo.progress(id)["status"] == "queued"
    assert repo.active_project_progress([p["id"]])[p["id"]] == repo.progress(id)
    assert not repo.mark_sent(id, "model", (0, "m1"))
    with pytest.raises(RunConflict):
        repo.create(p["id"], snapshot(), {})
    with pytest.raises(RunConflict):
        repo.delete(id)
    with pytest.raises(RunConflict):
        projects.delete(p["id"])
    assert repo.cancel(id)["status"] == "cancelled"
    assert repo.prepare_recovery(id) is None
    assert id not in repo.recovery_ids()
    repo.delete(id)
    projects.delete(p["id"])


def test_requeue_keeps_sent_markers_and_claim_preserves_fifo(legacy_database_dsn):
    projects = ProjectRepository(legacy_database_dsn)
    repo = MeasurementRepository(legacy_database_dsn)
    ids = [repo.create(projects.create(normalize_project(project()))["id"], snapshot(), {}, status)
           for status in ("running", "queued", "queued")]
    assert repo.mark_sent(ids[0], "model", (0, "m1"))
    lock = repo.acquire_engine_lock()
    try:
        repo.requeue_running()
        assert repo.recovery_ids() == ids
        assert all(repo.progress(id)["status"] == "queued" for id in ids)
        plan = repo.prepare_recovery(ids[0])
        assert plan is not None and not plan.pending_models
        assert repo.progress(ids[0])["status"] == "running"
        assert repo.rows_page(ids[0], "model")["items"][0]["status"] == "error"
        plan = repo.prepare_recovery(ids[1])
        assert plan is not None and plan.pending_models == {(0, "m1")}
    finally:
        lock.close()
