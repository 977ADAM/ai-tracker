"""Provider charges in the PostgreSQL ledger and project budget."""

from decimal import Decimal

from app.core import database
from app.db.api_usage import ApiUsageRepository
from app.db.budgets import BudgetRepository
from app.db.pricing import PricingRepository
from app.domain.api_usage import UsageStats
from tests.conftest import BASE_DSN
from tests.foundation_benchmark import migrate, temporary_schema
from tests.test_migration_legacy_drop import run_alembic
from tests.test_schedule_schema import measurement, project

TARIFF = {
    "input_per_million": Decimal(2),
    "output_per_million": Decimal(4),
    "cached_per_million": None,
    "creation_per_million": None,
    "search_per_thousand": Decimal(3),
}


def test_budgets_and_ledger_account_for_reported_cost_exactly_once(legacy_database_dsn):
    with database.connect(legacy_database_dsn) as db:
        project(db)
        measurement(db)
        db.commit()

    from tests.legacy.usage_repository import (
        ApiUsageRepository as LegacyUsageRepository,
    )

    repo = LegacyUsageRepository(legacy_database_dsn)
    tariff = PricingRepository(legacy_database_dsn).save("api.perplexity.ai", "perplexity/sonar", 0, TARIFF)
    repo.begin("perplexity", "model", "api.perplexity.ai", "perplexity/sonar", "p", "m", 0, "perplexity")
    repo.begin("grok", "model", "api.x.ai", "grok-4", "p", "m", 0, "xai")
    repo.finish("perplexity", "model", "success", 20, UsageStats(
        input_tokens=1_000_000, output_tokens=1_000_000, total_tokens=2_000_000, search_calls=1,
        reported_cost_usd=Decimal("0.007250000001"), reported_search_cost_usd=Decimal("0.002500000001"),
    ))
    repo.finish("grok", "model", "error", 20, UsageStats(
        search_calls=2, reported_cost_usd=Decimal("0.0033456789"),
    ))
    repo.finish("grok", "model", "success", 20, UsageStats(reported_cost_usd=Decimal(5)))

    with database.connect(legacy_database_dsn) as db:
        rows = {r["id"]: r for r in db.execute("SELECT * FROM api_usage").fetchall()}
    assert rows["perplexity"]["pricing_id"] == tariff["id"]
    assert rows["perplexity"]["cost_usd"] == Decimal("0.007250000001")
    assert rows["perplexity"]["search_cost_usd"] == Decimal("0.002500000001")
    assert rows["grok"]["pricing_id"] is None
    assert rows["grok"]["cost_status"] == "calculated"
    assert rows["grok"]["cost_usd"] == Decimal("0.0033456789")
    assert rows["grok"]["search_cost_usd"] is None
    budget = BudgetRepository(legacy_database_dsn).get("p")
    assert budget["spent_usd"] == Decimal("0.010595678901")
    assert budget["unknown_calls"] == 0


def test_tariff_path_persists_known_search_component_and_reports_unknown(database_dsn):
    repo = ApiUsageRepository(database_dsn)
    PricingRepository(database_dsn).save("api.mistral.ai", "mistral-small", 0, TARIFF)
    for id, stats in (
        ("searched", UsageStats(1_000_000, 1_000_000, 2_000_000, search_calls=2)),
        ("plain", UsageStats(1_000_000, 1_000_000, 2_000_000, search_calls=0)),
        ("unknown", UsageStats(1_000_000, 1_000_000, 2_000_000)),
    ):
        repo.begin(id, "connection_test", "api.mistral.ai", "mistral-small", None, None, None, None)
        repo.finish(id, "connection_test", "success", 20, stats)

    with database.connect(database_dsn) as db:
        rows = {r["id"]: r for r in db.execute("SELECT * FROM api_usage").fetchall()}
    assert rows["searched"]["cost_usd"] == Decimal("6.006")
    assert rows["searched"]["search_cost_usd"] == Decimal("0.006")
    assert rows["plain"]["cost_usd"] == Decimal(6)
    assert rows["plain"]["search_cost_usd"] == Decimal(0)
    assert rows["unknown"]["cost_usd"] is None
    assert rows["unknown"]["search_cost_usd"] is None


def test_cost_migration_preserves_old_totals_and_guards_against_data_loss():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", "0008_project_budgets")
        tariff = PricingRepository(dsn).save("api.openai.com", "gpt-4o", 0, TARIFF)
        with database.connect(dsn) as db:
            db.execute("""
                INSERT INTO api_usage (id, operation, provider, model, outcome, finished_at, duration_ms,
                    pricing_id, cost_usd, cost_status)
                VALUES ('old', 'connection_test', 'api.openai.com', 'gpt-4o', 'success', now(), 12, ?, 0.000123, 'calculated')
            """, (tariff["id"],))
            db.commit()

        migrate(dsn, "upgrade", "0018_prompt_schedule")
        migrate(dsn, "upgrade", "0018_prompt_schedule")
        with database.connect(dsn) as db:
            row = db.execute("SELECT * FROM api_usage WHERE id='old'").fetchone()
        assert row["pricing_id"] == tariff["id"] and row["cost_usd"] == Decimal("0.000123")
        assert row["search_cost_usd"] is None

        repo = ApiUsageRepository(dsn)
        repo.begin("native", "connection_test", "api.x.ai", "grok-4", None, None, None, None)
        repo.finish("native", "connection_test", "success", 20, UsageStats(reported_cost_usd=Decimal(1)))
        result = run_alembic(dsn, "downgrade", "0008_project_budgets")
        assert result.returncode != 0
        assert "Export and explicitly clear provider cost data" in result.stderr + result.stdout
        with database.connect(dsn) as db:
            assert db.execute("SELECT cost_usd FROM api_usage WHERE id='native'").fetchone()["cost_usd"] == Decimal(1)
