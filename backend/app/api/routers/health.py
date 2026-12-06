"""HTTP liveness check."""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]


@router.get("/health", summary="Check API liveness")
async def read_health() -> HealthResponse:
    return HealthResponse(status="ok")
