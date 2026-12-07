"""Real PostgreSQL smoke tests for the SCH-011 benchmark."""

import asyncio
from types import SimpleNamespace

import pytest

from tests.scheduler_usage_benchmark import (
    metered_restart,
    policy_case,
    scheduled_batch,
)


@pytest.mark.parametrize("metered", [False, True])
def test_scheduled_batch(legacy_database_dsn, metered):
    args = SimpleNamespace(projects=4, prompts=2, models=2, delay_ms=5, timeout=30)
    result = asyncio.run(scheduled_batch(legacy_database_dsn, args, metered=metered))
    assert all(result["checks"].values())
    assert result["ledger_attempts"] == (40 if metered else 0)


def test_policy_case(legacy_database_dsn):
    assert all(asyncio.run(policy_case(legacy_database_dsn))["checks"].values())


def test_metered_restart(legacy_database_dsn):
    assert all(asyncio.run(metered_restart(legacy_database_dsn))["checks"].values())
