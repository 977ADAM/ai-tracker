"""Regression: upgrade and downgrade only derived data in a separate schema."""

from tests.conftest import BASE_DSN
from tests.foundation_benchmark import (
    OLD_REVISION,
    backfill,
    migrate,
    seed,
    source_fingerprints,
    temporary_schema,
)
from tests.legacy.measurement_repository import MeasurementRepository


def test_upgrade_backfill_downgrade_preserves_history():
    with temporary_schema(BASE_DSN) as dsn:
        migrate(dsn, "upgrade", OLD_REVISION)
        seed(dsn, projects=2, measurements=3, prompts=2, models=2)
        source = source_fingerprints(dsn)
        migrate(dsn, "upgrade", "0014_prompt_executions")
        repo = MeasurementRepository(dsn)
        before = repo.get("p1-3")
        assert source_fingerprints(dsn) == source
        assert backfill(repo) == 6
        assert backfill(repo) == 0
        assert repo.get("p1-3") == before
        assert before["comparison"]["previous_id"] == "p1-1"
        migrate(dsn, "downgrade", OLD_REVISION)
        assert source_fingerprints(dsn) == source
        migrate(dsn, "upgrade", "0014_prompt_executions")
        assert backfill(repo) == 6
        assert repo.get("p1-3") == before
        assert source_fingerprints(dsn) == source
