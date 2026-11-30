"""Project analytics endpoints; no provider calls or mutations."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.api.deps.dependencies import ContainerDep
from app.api.schemas.analytics import (
    AnalyticsCompetitors, AnalyticsModels, AnalyticsOverview, AnalyticsPrompts,
    AnalyticsQuery, AnalyticsSearchResponse, AnalyticsSeriesResponse, AnalyticsSources,
    AnalyticsTimeline,
)
from app.api.schemas.common import ErrorResponse
from app.core.errors import ValidationError
from app.db.analytics import AnalyticsFilter
from app.domain.analytics import SampleFilter

router = APIRouter(
    prefix="/projects/{id}/analytics", tags=["analytics"],
    responses={code: {"model": ErrorResponse} for code in (400, 404, 503)},
)
ProjectId = Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]


def checked_query(request: Request, query: Annotated[AnalyticsQuery, Query()]) -> AnalyticsQuery:
    if len(request.query_params.multi_items()) != len(request.query_params):
        raise ValidationError("Повторяющийся фильтр аналитики")
    return query


Filters = Annotated[AnalyticsQuery, Depends(checked_query)]


def read_report(id: str, container: ContainerDep, filters: AnalyticsQuery,
                response: Response, *, sources: bool = False) -> dict:
    start, end = filters.dates()
    response.headers["Cache-Control"] = "no-store"
    return container.analytics.report(
        id, AnalyticsFilter(start, end, filters.series_key, filters.complete_only),
        sample=SampleFilter(filters.connection_id, filters.model_key, filters.group, filters.category),
        include_sources=sources,
    )


@router.get("/series", response_model=AnalyticsSeriesResponse)
def series(id: ProjectId, container: ContainerDep, request: Request, response: Response):
    if request.query_params:
        raise ValidationError("Список серий не принимает фильтры")
    response.headers["Cache-Control"] = "no-store"
    return {"project_id": id, "items": container.analytics.list_series(id)}


@router.get("/overview", response_model=AnalyticsOverview)
def overview(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_report(id, container, filters, response)


@router.get("/timeline", response_model=AnalyticsTimeline)
def timeline(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_report(id, container, filters, response)


@router.get("/models", response_model=AnalyticsModels)
def models(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_report(id, container, filters, response)


@router.get("/competitors", response_model=AnalyticsCompetitors)
def competitors(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_report(id, container, filters, response)


@router.get("/prompts", response_model=AnalyticsPrompts)
def prompts(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_report(id, container, filters, response)


@router.get("/sources", response_model=AnalyticsSources)
def sources(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_report(id, container, filters, response, sources=True)


@router.get("/search", response_model=AnalyticsSearchResponse)
def search(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_report(id, container, filters, response)
