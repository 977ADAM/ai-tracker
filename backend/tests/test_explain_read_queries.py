"""The FND-007 diagnostics explain actual reads without modifying history."""

from app.core import database
from tests.legacy.explain_read_queries import collect_plans


def test_read_plans_empty_database(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        result = collect_plans(db)
        assert db.execute("SHOW transaction_read_only").fetchone()[0] == "on"
    assert result["counts"]["projects"] == 0
    assert "Plan" in result["plans"]["projects_first_page"]
    assert "project_measurement_history" in {i["indexname"] for i in result["indexes"]}


def test_read_plans_with_history(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        db.execute("INSERT INTO projects(id,created_at,updated_at) VALUES(?,?,?)", ("p", "2026-01-01", "2026-01-01"))
        for id, date in (("m1", "2026-01-01"), ("m2", "2026-01-02")):
            db.execute(
                """INSERT INTO project_measurements
                   (id,project_id,snapshot_json,comparison_key,estimate_json,status,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (id, "p", "{}", "key", "{}", "completed", date),
            )
        db.commit()
    with database.connect(legacy_database_dsn) as db:
        result = collect_plans(db)
    assert result["counts"]["completed"] == 2
    assert set(result["plans"]) == {
        "projects_first_page", "projects_cursor", "dashboard_selection",
        "history_first_page", "history_cursor", "previous_compatible",
    }
    assert result["plans"]["previous_compatible"]["Plan"]["Actual Rows"] == 1
    with database.connect(legacy_database_dsn) as db:
        assert db.execute("SELECT count(*) FROM project_measurements").fetchone()[0] == 2
