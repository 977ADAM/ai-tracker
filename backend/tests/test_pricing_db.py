"""Integration checks against the migrated PostgreSQL test schema."""

from decimal import Decimal

from app.core import database
from app.db.api_usage import ApiUsageRepository
from app.domain.api_usage import UsageStats
from tests.test_pricing import BASE


def test_versions_and_inflight_cost(client, database_dsn):
    repo = ApiUsageRepository(database_dsn)
    assert client.get('/api/v1/pricing').json() == {"items": []}
    repo.begin("before", "connection_test", BASE["provider"], BASE["model"], None, None, None, None)
    first = client.put('/api/v1/pricing', json=BASE)
    assert first.status_code == 200, first.text
    v1 = first.json()
    assert v1["revision"] == 1
    assert client.put('/api/v1/pricing', json=BASE).status_code == 409
    assert client.put('/api/v1/pricing', json=BASE | {"expected_revision": 1}).json()["id"] == v1["id"]
    repo.begin("inflight", "connection_test", BASE["provider"], BASE["model"], None, None, None, None)
    v2 = client.put('/api/v1/pricing', json=BASE | {"expected_revision": 1, "input_per_million": "3"}).json()
    assert v2["revision"] == 2 and v2["id"] != v1["id"]
    assert client.get('/api/v1/pricing').json() == {"items": [v2]}
    repo.begin("after", "connection_test", BASE["provider"], BASE["model"], None, None, None, None)
    repo.begin("unknown", "connection_test", BASE["provider"], BASE["model"], None, None, None, None)
    for key in ("before", "inflight", "after"):
        repo.finish(key, "connection_test", "success", 12, UsageStats(1000000, 500000, 1500000))
    repo.finish("unknown", "connection_test", "error", 1, UsageStats())
    repo.finish("after", "connection_test", "error", 12, UsageStats())
    with database.connect(database_dsn) as db:
        rows = {r["id"]: r for r in db.execute("SELECT * FROM api_usage").fetchall()}
        assert rows["before"]["cost_status"] == "unpriced" and rows["before"]["cost_usd"] is None
        assert rows["inflight"]["cost_usd"] == Decimal("2.5") and rows["inflight"]["pricing_id"] == v1["id"]
        assert rows["after"]["cost_usd"] == Decimal(4) and rows["after"]["pricing_id"] == v2["id"]
        assert rows["after"]["cost_status"] == "calculated"
        assert rows["unknown"]["cost_status"] == "unknown" and rows["unknown"]["cost_usd"] is None


def test_pricing_migration_preserves_usage_and_guards_downgrade():
    from app.db.pricing import PricingRepository
    from tests.conftest import BASE_DSN
    from tests.foundation_benchmark import migrate, temporary_schema
    from tests.test_migration_legacy_drop import run_alembic

    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0006_api_usage")
        with database.connect(dsn) as db:
            db.execute("INSERT INTO api_usage (id, operation, provider) VALUES ('old', 'connection_test', 'example.com')")
            db.commit()
        migrate(dsn, "upgrade", "0007_model_pricing")
        with database.connect(dsn) as db:
            row = db.execute("SELECT * FROM api_usage WHERE id='old'").fetchone()
            assert row["outcome"] == "started" and row["cost_status"] == "unpriced"
            assert row["cost_usd"] is None
        PricingRepository(dsn).save("example.com", "m", 0, {"input_per_million": Decimal(1),
            "output_per_million": Decimal(1), "cached_per_million": None,
            "creation_per_million": None, "search_per_thousand": Decimal(0)})
        result = run_alembic(dsn, "downgrade", "0006_api_usage")
        assert result.returncode != 0 and "Export and explicitly clear pricing data" in result.stderr + result.stdout
        with database.connect(dsn) as db:
            db.execute("DELETE FROM model_pricing")
            db.commit()
        migrate(dsn, "downgrade", "0006_api_usage")
        with database.connect(dsn) as db:
            assert db.execute("SELECT count(*) FROM api_usage").fetchone()[0] == 1
