"""Small real-PostgreSQL smoke checks for the opt-in benchmark."""

import asyncio
from types import SimpleNamespace

import pytest

from app.db.projects import ProjectRepository
from tests.engine_benchmark import batch, restart_case
from tests.legacy.measurement_repository import MeasurementRepository


@pytest.mark.parametrize("sequential", [True, False])
def test_batch_benchmark(legacy_database_dsn, sequential):
    args = SimpleNamespace(projects=4, prompts=2, models=2, delay_ms=5, timeout=30)
    result = asyncio.run(batch(legacy_database_dsn, MeasurementRepository(legacy_database_dsn),
                               ProjectRepository(legacy_database_dsn), args, sequential=sequential))
    assert all(result["checks"].values())
    assert result["stored"]["answers"] == 16


def test_restart_benchmark(legacy_database_dsn):
    result = asyncio.run(restart_case(legacy_database_dsn, MeasurementRepository(legacy_database_dsn),
                                      ProjectRepository(legacy_database_dsn)))
    assert all(result["checks"].values())
