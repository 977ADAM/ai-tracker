"""Project analytics endpoints; no provider calls or mutations."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.api.deps.dependencies import ContainerDep
from app.api.schemas.analytics import (
    AnalyticsExportQuery,
    AnalyticsQuery,
)
from app.api.schemas.common import ErrorResponse
from app.api.schemas.prompt_analytics import PromptDashboard, PromptDetails
from app.core.errors import ValidationError
from app.domain.analytics import SampleFilter
from app.domain.analytics_export import (
    CSV_TYPE,
    XLSX_TYPE,
    csv_bytes,
    xlsx_bytes,
)
from app.domain.prompt_analytics_export import prompt_export_tables

router = APIRouter(
    prefix="/projects/{id}/analytics", tags=["analytics"],
    responses={code: {"model": ErrorResponse} for code in (400, 404, 503)},
)
ProjectId = Annotated[str, Path(pattern=r"^[a-zA-Z0-9_-]{1,100}$")]


def checked_query(request: Request, query: Annotated[AnalyticsQuery, Query()]) -> AnalyticsQuery:
    if any(len(request.query_params.getlist(key)) > 1 for key in request.query_params
           if key not in ("model_keys", "groups")):
        raise ValidationError("Повторяющийся фильтр аналитики")
    return query


Filters = Annotated[AnalyticsQuery, Depends(checked_query)]


@router.get("/prompt-dashboard", response_model=PromptDashboard)
def prompt_dashboard(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    if filters.series_key is not None:
        raise ValidationError('Аналитика промптов не поддерживает фильтр серии замеров')
    start, end = filters.dates()
    response.headers["Cache-Control"] = "no-store"
    return container.prompt_analytics.dashboard(
        id, start, end,
        SampleFilter(filters.connection_id, filters.model_key, filters.group, filters.category,
                     tuple(filters.model_keys), tuple(filters.groups)),
        complete_only=filters.complete_only,
    )


def checked_export_query(request: Request, query: Annotated[AnalyticsExportQuery, Query()]) -> AnalyticsExportQuery:
    if any(len(request.query_params.getlist(key)) > 1 for key in request.query_params
           if key not in ("model_keys", "groups")):
        raise ValidationError("Повторяющийся фильтр аналитики")
    return query


def read_prompt_details(id, container, filters, response):
    if filters.series_key is not None:
        raise ValidationError('Аналитика промптов не поддерживает фильтр серии замеров')
    start, end = filters.dates()
    response.headers['Cache-Control'] = 'no-store'
    return container.prompt_analytics.details(
        id, start, end,
        SampleFilter(filters.connection_id, filters.model_key, filters.group, filters.category,
                     tuple(filters.model_keys), tuple(filters.groups)),
        complete_only=filters.complete_only,
    )


@router.get('/prompt-details', response_model=PromptDetails)
def prompt_details(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    return read_prompt_details(id, container, filters, response)


@router.get('/prompt-export', response_class=Response, responses={200: {'content': {
    CSV_TYPE: {'schema': {'type': 'string', 'format': 'binary'}},
    XLSX_TYPE: {'schema': {'type': 'string', 'format': 'binary'}},
}}})
def prompt_export(id: ProjectId, container: ContainerDep,
                  filters: Annotated[AnalyticsExportQuery, Depends(checked_export_query)], response: Response):
    report = PromptDetails.model_validate(read_prompt_details(id, container, filters, response)).model_dump(mode='json')
    if report['project_id'] != id:
        raise ValidationError('Некорректный проект аналитики')
    tables = prompt_export_tables(report)
    content = csv_bytes(tables) if filters.format == 'csv' else xlsx_bytes(tables)
    filename = f"prompt-analytics-{id}-{report['period']['start_date']}-{report['period']['end_date']}.{filters.format}"
    return Response(content, media_type=CSV_TYPE if filters.format == 'csv' else XLSX_TYPE,
                    headers={'Content-Disposition': f'attachment; filename="{filename}"',
                             'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
