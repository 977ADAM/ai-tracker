"""Integration tests for durable restart states and engine ownership."""

import pytest

from app.core.errors import RunConflict
from app.db.projects import ProjectRepository
from app.domain.projects import normalize_project
from app.domain.seo_answer import SeoAnswer
from tests.legacy.measurement_repository import MeasurementRepository
from tests.test_projects_measurements import project, snapshot


def test_recovery_keeps_saved_answers_and_never_resets_sent(legacy_database_dsn):
    repo = MeasurementRepository(legacy_database_dsn)
    settings = project(queries=[{"text": str(i), "category": None} for i in range(4)],
                       yandex_enabled=True)
    p = ProjectRepository(legacy_database_dsn).create(normalize_project(settings))
    id = repo.create(p["id"], snapshot(settings), {})
    answer = SeoAnswer("Додопицца", "text", "not_requested", (), (), "test", None)
    assert repo.mark_sent(id, "model", (0, "m1"))
    assert repo.save_answer(id, (1, "m1"), answer)
    assert repo.save_answer(id, (2, "m1"), answer)
    assert repo.mark_sent(id, "sentiment", (2, "m1"))
    assert repo.mark_sent(id, "search", 0)
    assert repo.save_search_operation(id, 0, "existing")
    assert repo.mark_sent(id, "search", 1)
    assert repo.save_search_result(id, 2, [])
    assert id in repo.recovery_ids()
    plan = repo.prepare_recovery(id)
    assert plan.pending_models == {(3, "m1")}
    assert plan.pending_sentiments == {(1, "m1"): answer.text}
    assert plan.pending_search == {0: "existing", 3: None}
    assert repo.prepare_recovery(id) == plan
    assert not repo.mark_sent(id, "model", (0, "m1"))
    assert not repo.mark_sent(id, "sentiment", (2, "m1"))
    assert not repo.mark_sent(id, "search", 1)
    rows = repo.rows_page(id, "model")["items"]
    by_index = {r["query_index"]: r for r in rows}
    assert by_index[0]["status"] == "error"
    assert by_index[1]["answer"] == answer.text
    assert by_index[2]["sentiment_status"] == "unknown"
    repo.cancel(id)
    assert id not in repo.recovery_ids()
    assert repo.prepare_recovery(id) is None


def test_engine_lock_rejects_second_session_and_releases_on_close(legacy_database_dsn):
    repo = MeasurementRepository(legacy_database_dsn)
    first = repo.acquire_engine_lock()
    try:
        with pytest.raises(RunConflict):
            repo.acquire_engine_lock()
    finally:
        first.close()
    second = repo.acquire_engine_lock()
    second.close()
