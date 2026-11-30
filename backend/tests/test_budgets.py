"""Budget policy and API contract without a database or paid requests."""

from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.api.schemas.budgets import BudgetResponse, BudgetWrite
from app.domain.budget import budget_status, month_bounds


@pytest.mark.parametrize("limit,reserve,spent,unknown,expected", [
    (None, None, '100', 5, 'disabled'),
    ('100', '10', '0', 0, 'available'),
    ('100', '10', '69.999999', 0, 'available'),
    ('100', '10', '70', 0, 'warning'),
    ('100', '10', '90', 0, 'warning'),
    ('100', '10', '90.000000000001', 0, 'blocked'),
    ('100', '10', '100', 0, 'blocked'),
    ('100', '10', '0', 1, 'unknown'),
    ('100', '10', '150', 1, 'unknown'),
    ('100', None, '0', 0, 'blocked'),
])
def test_admission_policy(limit, reserve, spent, unknown, expected):
    assert budget_status(Decimal(limit) if limit else None, Decimal(reserve) if reserve else None,
                         Decimal(spent), unknown) == expected


@pytest.mark.parametrize('instant,start,end', [
    (datetime(2026, 12, 31, 23, 59, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
    (datetime(2027, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=2))), datetime(2026, 12, 1, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
    (datetime(2028, 2, 29, tzinfo=UTC), datetime(2028, 2, 1, tzinfo=UTC), datetime(2028, 3, 1, tzinfo=UTC)),
])
def test_month_bounds(instant, start, end):
    assert month_bounds(instant) == (start, end)


BASE = {'expected_revision': 0, 'monthly_limit_usd': '100', 'measurement_reserve_usd': '10'}


@pytest.mark.parametrize('changes', [
    {'monthly_limit_usd': None}, {'measurement_reserve_usd': None},
    {'monthly_limit_usd': '0'}, {'measurement_reserve_usd': '0'},
    {'measurement_reserve_usd': '100.000001'}, {'monthly_limit_usd': '1000001'},
    {'monthly_limit_usd': 100}, {'monthly_limit_usd': '1e2'},
    {'measurement_reserve_usd': '-1'}, {'monthly_limit_usd': '1.0000001'},
    {'expected_revision': True}, {'expected_revision': -1}, {'currency': 'EUR'},
])
def test_invalid_budget(changes):
    with pytest.raises(ValidationError):
        BudgetWrite.model_validate(BASE | changes)


def test_valid_budget_and_exact_serialization():
    assert BudgetWrite.model_validate(BASE).monthly_limit_usd == '100'
    assert BudgetWrite.model_validate(BASE | {'monthly_limit_usd': None, 'measurement_reserve_usd': None}).monthly_limit_usd is None
    response = BudgetResponse(revision=1, monthly_limit_usd=Decimal('100.000000'),
                              measurement_reserve_usd=Decimal('10'), spent_usd=Decimal('0.000000000001'),
                              remaining_usd=Decimal('99.999999999999'), last_measurement_cost_usd=None, unknown_calls=0,
                              period_start=datetime(2026, 11, 1, tzinfo=UTC),
                              period_end=datetime(2026, 12, 1, tzinfo=UTC), status='available')
    assert response.model_dump(mode='json')['spent_usd'] == '0.000000000001'
    assert response.model_dump(mode='json')['remaining_usd'] == '99.999999999999'
