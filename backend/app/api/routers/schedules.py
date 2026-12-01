"""Read and edit individual project schedules; no provider calls."""

from fastapi import APIRouter, Query

from app.api.deps.dependencies import ContainerDep
from app.api.schemas.common import ErrorResponse
from app.api.schemas.schedules import (
    PreviewResponse,
    SchedulePreview,
    ScheduleResponse,
    ScheduleRunsResponse,
    ScheduleUpdate,
)

router = APIRouter(prefix="/projects/{id}/schedule", tags=["schedules"])


@router.get("", response_model=ScheduleResponse)
def get_schedule(id: str, container: ContainerDep) -> dict:
    return container.schedules.get(id)


@router.put("", response_model=ScheduleResponse,
            responses={409: {"model": ErrorResponse, "description": "Schedule revision conflict"}})
def save_schedule(id: str, payload: ScheduleUpdate, container: ContainerDep) -> dict:
    return container.schedules.save(id, payload.schedule.model_dump(), payload.expected_revision)


@router.post("/preview", response_model=PreviewResponse)
def preview_schedule(id: str, payload: SchedulePreview, container: ContainerDep) -> dict:
    return container.schedules.preview(id, payload.schedule.model_dump(), payload.count)


@router.get("/runs", response_model=ScheduleRunsResponse)
def schedule_runs(id: str, container: ContainerDep, cursor: str | None = None,
                  limit: int = Query(20, ge=1, le=100)) -> dict:
    return container.schedules.runs(id, cursor, limit)
