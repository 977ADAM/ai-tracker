"""Project budget settings, no external calls."""

from decimal import Decimal

from fastapi import APIRouter

from app.api.deps.dependencies import ContainerDep
from app.api.schemas.budgets import BudgetResponse, BudgetWrite

router = APIRouter(prefix="/projects", tags=["budgets"])


@router.get("/{id}/budget", response_model=BudgetResponse)
def read_budget(id: str, container: ContainerDep):
    return container.budgets.get(id)


@router.put("/{id}/budget", response_model=BudgetResponse)
def save_budget(id: str, payload: BudgetWrite, container: ContainerDep):
    limit = Decimal(payload.monthly_limit_usd) if payload.monthly_limit_usd is not None else None
    reserve = Decimal(payload.measurement_reserve_usd) if payload.measurement_reserve_usd is not None else None
    return container.budgets.save(id, payload.expected_revision, limit, reserve)
