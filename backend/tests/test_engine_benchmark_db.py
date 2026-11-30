"""Small real-PostgreSQL smoke checks for the opt-in benchmark."""

import asyncio
from types import SimpleNamespace

import pytest

from app.db.measurements import MeasurementRepository
from app.db.projects import ProjectRepository
from tests.engine_benchmark import batch, restart_case


@pytest.mark.parametrize("sequential", [True, False])
def test_batch_benchmark(database_dsn, sequential):
    args = SimpleNamespace(projects=4, prompts=2, models=2, delay_ms=5, timeout=30)
    result = asyncio.run(batch(database_dsn, MeasurementRepository(database_dsn),
                               ProjectRepository(database_dsn), args, sequential=sequential))
    assert all(result["checks"].values())
    assert result["stored"]["answers"] == 16


def test_restart_benchmark(database_dsn):
    result = asyncio.run(restart_case(database_dsn, MeasurementRepository(database_dsn),
                                      ProjectRepository(database_dsn)))
    assert all(result["checks"].values())
