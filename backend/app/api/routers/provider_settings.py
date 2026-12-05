"""HTTP routes for the official provider catalog."""

from typing import Any

from fastapi import APIRouter

from app.api.deps import ProviderSettingsServiceDep
from app.api.schemas.provider_settings import (
    CatalogCredentials,
    CatalogModelResponse,
    CatalogProviderResponse,
    CatalogSelection,
    ConnectionTestResponse,
)
from app.api.schemas.providers import DeletedResponse
from app.integrations.provider_catalog import CatalogModel

router = APIRouter(prefix="/settings/providers", tags=["provider settings"])


@router.get("", response_model=list[CatalogProviderResponse])
def list_settings_providers(settings: ProviderSettingsServiceDep) -> list[dict[str, Any]]:
    return settings.list_public()


@router.post("/{provider_id}/models", response_model=list[CatalogModelResponse])
async def list_provider_models(
    provider_id: str, settings: ProviderSettingsServiceDep, payload: CatalogCredentials,
) -> list[CatalogModel]:
    return await settings.models(provider_id, payload.model_dump())


@router.post("/{provider_id}/test", response_model=ConnectionTestResponse)
async def test_provider(
    provider_id: str, settings: ProviderSettingsServiceDep, payload: CatalogSelection,
) -> dict[str, bool]:
    return await settings.test(provider_id, payload.model_dump())


@router.put("/{provider_id}", response_model=CatalogProviderResponse)
async def save_provider(
    provider_id: str, settings: ProviderSettingsServiceDep, payload: CatalogSelection,
) -> dict[str, Any]:
    return await settings.save(provider_id, payload.model_dump())


@router.delete("/{provider_id}", response_model=DeletedResponse)
async def delete_provider(provider_id: str, settings: ProviderSettingsServiceDep) -> dict[str, bool]:
    await settings.delete(provider_id)
    return {"deleted": True}
