"""Read-only view of configured model connections for projects."""

from typing import Any

from fastapi import APIRouter

from app.api.deps import ConnectionServiceDep
from app.api.schemas import ErrorResponse, ProviderResponse

router = APIRouter(tags=["providers"])


@router.get(
    "/providers",
    response_model=list[ProviderResponse],
    summary="Список подключений",
    responses={503: {"model": ErrorResponse, "description": "Хранилище настроек недоступно"}},
)
def list_providers(connections: ConnectionServiceDep) -> list[dict[str, Any]]:
    return connections.list_public()
