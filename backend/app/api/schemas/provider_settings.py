"""HTTP shapes for the official provider catalog."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.limits import MAX_API_KEY_LENGTH

SearchMode = Literal["optional", "unsupported", "always"]


class CatalogCredentials(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    api_key: str | None = Field(default=None, max_length=MAX_API_KEY_LENGTH, repr=False)
    folder_id: str | None = Field(default=None, max_length=50)


class CatalogSelection(CatalogCredentials):
    model: str = Field(min_length=1, max_length=512)
    web_search: bool = False


class CatalogModelResponse(BaseModel):
    id: str
    name: str
    search_mode: SearchMode
    search_reason: str | None


class CatalogProviderResponse(BaseModel):
    id: str
    name: str
    configured: bool
    connection_id: str | None
    model: str | None
    model_name: str | None
    folder_id: str | None
    web_search: bool
    search_mode: SearchMode
    search_reason: str | None
    requires_folder_id: bool


class ConnectionTestResponse(BaseModel):
    ok: bool


class DeletedResponse(BaseModel):
    deleted: bool
