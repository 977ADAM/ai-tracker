"""Projects and their repeatable measurement collection."""

import base64
import binascii
from typing import Literal

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict

from app.api.deps.dependencies import ContainerDep
from app.api.project_views import public_measurement, public_project
from app.api.schemas.common import ErrorResponse
from app.api.schemas.projects import (
    MeasurementHistoryResponse,
    ProjectListResponse,
    ProjectRequest,
    ProjectResponse,
    ProjectUpdateRequest,
)
from app.core.errors import RunConflict, ValidationError
from app.domain.project_types import Page, ProjectSummary
from app.domain.prompt_import import parse_prompt_file

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=ProjectListResponse)
def list_projects(
    container: ContainerDep,
    cursor: str | None = None,
    limit: int = Query(20, ge=1, le=100),
) -> Page[ProjectSummary]:
    return container.projects.list_page(cursor, limit)


@router.post("", status_code=201, response_model=ProjectResponse)
def create_project(payload: ProjectRequest, container: ContainerDep) -> dict:
    settings = payload.to_settings()
    connections = container.projects.connection_labels(settings["connection_ids"])
    return public_project(container.projects.create(settings), connections)


class PromptImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str
    content: str


@router.post("/import-prompts")
def import_prompts(payload: PromptImportRequest) -> dict:
    if len(payload.content) > 350000 or len(payload.filename) > 255:
        raise ValidationError("Файл слишком большой")
    try:
        data = base64.b64decode(payload.content, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValidationError("Некорректный файл") from exc
    return {"queries": parse_prompt_file(payload.filename, data)}


@router.get("/{id}", response_model=ProjectResponse)
def get_project(id: str, container: ContainerDep) -> dict:
    project = container.projects.get(id)
    return public_project(project, container.projects.connection_labels(project["connection_ids"]))


@router.put(
    "/{id}", response_model=ProjectResponse,
    responses={409: {"model": ErrorResponse, "description": "Project revision conflict"}},
)
def update_project(id: str, payload: ProjectUpdateRequest, container: ContainerDep) -> dict:
    settings = payload.to_settings()
    connections = container.projects.connection_labels(settings["connection_ids"])
    project = container.projects.update(id, settings, expected_revision=payload.expected_revision)
    return public_project(project, connections)


@router.delete("/{id}", status_code=204)
def delete_project(id: str, container: ContainerDep):
    container.projects.delete(id)
    return Response(status_code=204)


@router.get("/{id}/measurements", responses={200: {"model": MeasurementHistoryResponse}})
def measurement_history(
    id: str,
    container: ContainerDep,
    cursor: str | None = None,
    limit: int = Query(20, ge=1, le=100),
) -> dict:
    page = container.measurements.list_page(id, cursor, limit)
    return {"items": [public_measurement(report) for report in page["items"]], "cursor": page["cursor"]}


@router.post("/{id}/measurements", deprecated=True, responses={409: {"model": ErrorResponse}})
async def start_measurement(id: str) -> dict:
    # Keep a clear error for old clients until the legacy routes are removed.
    raise RunConflict("Запуск замеров отключён. Используйте выполнения промптов или групповые запуски")


class GenerationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["description", "queries", "competitors"]
    count: int = 10


@router.post("/{id}/generate")
async def generate_proposal(
    id: str, payload: GenerationRequest, container: ContainerDep
) -> dict:
    try:
        return await container.project_generation.generate(
            id, payload.kind, payload.count
        )
    except TimeoutError:
        from app.core.errors import ProviderError

        raise ProviderError(
            "Генерация превысила 120 секунд. Можно заполнить поля вручную"
        ) from None
