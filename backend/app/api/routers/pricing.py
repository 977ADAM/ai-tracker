"""Read and append tariff versions; this endpoint never invokes providers."""

from decimal import Decimal

from fastapi import APIRouter

from app.api.deps.dependencies import ContainerDep
from app.api.schemas.common import ErrorResponse
from app.api.schemas.pricing import PricingRecord, PricingResponse, PricingWrite
from app.domain.pricing import RATE_FIELDS

router = APIRouter(prefix="/pricing", tags=["pricing"])


@router.get("", response_model=PricingResponse)
def read_pricing(container: ContainerDep):
    return {"items": container.pricing.list()}


@router.put("", response_model=PricingRecord,
            responses={409: {"model": ErrorResponse, "description": "Pricing revision conflict"}})
def save_pricing(payload: PricingWrite, container: ContainerDep):
    rates = {name: Decimal(value) if (value := getattr(payload, name)) is not None else None
             for name in RATE_FIELDS}
    return container.pricing.save(payload.provider, payload.model, payload.expected_revision, rates)
