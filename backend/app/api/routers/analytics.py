"""Project analytics endpoints; no provider calls or mutations."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.api.deps.dependencies import ContainerDep
from app.api.schemas.analytics import (
    AnalyticsCompetitors,
    AnalyticsDashboardReport,
    AnalyticsExportQuery,
    AnalyticsExportReport,
    AnalyticsModels,
    AnalyticsOverview,
    AnalyticsPrompts,
    AnalyticsQuery,
    AnalyticsSearchResponse,
    AnalyticsSeriesResponse,
    AnalyticsSources,
    AnalyticsTimeline,
)
from app.api.schemas.common import ErrorResponse
from app.api.schemas.prompt_analytics import PromptDashboard, PromptDetails
from app.core.errors import ValidationError
from app.db.analytics import AnalyticsFilter
from app.domain.analytics import SampleFilter
from app.domain.prompt_analytics_export import prompt_export_tables
from app.domain.analytics_export import (
    CSV_TYPE,
    XLSX_TYPE,
    csv_bytes,
    export_tables,
    xlsx_bytes,
)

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


def read_report(id: str, container: ContainerDep, filters: AnalyticsQuery,
                response: Response, *, sources: bool = False) -> dict:
    start, end = filters.dates()
    response.headers["Cache-Control"] = "no-store"
    return container.analytics.report(
        id, AnalyticsFilter(start, end, filters.series_key, filters.complete_only),
        sample=SampleFilter(filters.connection_id, filters.model_key, filters.group, filters.category,
                            tuple(filters.model_keys), tuple(filters.groups)),
        include_sources=sources,
    )


@router.get("/series", response_model=AnalyticsSeriesResponse)
def series(id: ProjectId, container: ContainerDep, request: Request, response: Response):
    if request.query_params:
        raise ValidationError("Список серий не принимает фильтры")
    response.headers["Cache-Control"] = "no-store"
    return {"project_id": id, "items": container.analytics.list_series(id)}


@router.get("/dashboard", response_model=AnalyticsDashboardReport)
def dashboard(id: ProjectId, container: ContainerDep, filters: Filters, response: Response):
    start, end = filters.dates()
    response.headers["Cache-Control"] = "no-store"
    return container.analytics.dashboard(
        id, AnalyticsFilter(start, end, filters.series_key, filters.complete_only),
        sample=SampleFilter(filters.connection_id, filters.model_key, filters.group, filters.category,
                            tuple(filters.model_keys), tuple(filters.groups)),
    )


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


def checked_export_query(request: Request, query: Annotated[AnalyticsExportQuery, Query()]) -> AnalyticsExportQuery:
    if any(len(request.query_params.getlist(key)) > 1 for key in request.query_params
           if key not in ("model_keys", "groups")):
        raise ValidationError("Повторяющийся фильтр аналитики")
    return query


@router.get("/export", response_class=Response, responses={200: {"content": {
    CSV_TYPE: {"schema": {"type": "string", "format": "binary"}},
    XLSX_TYPE: {"schema": {"type": "string", "format": "binary"}},
}}})
def export(id: ProjectId, container: ContainerDep,
           filters: Annotated[AnalyticsExportQuery, Depends(checked_export_query)], response: Response):
    raw = read_report(id, container, filters, response, sources=True)
    report = AnalyticsExportReport.model_validate(raw).model_dump(mode="json")
    if report['project_id'] != id:
        raise ValidationError('Некорректный проект аналитики')
    tables = export_tables(report)
    content = csv_bytes(tables) if filters.format == 'csv' else xlsx_bytes(tables)
    filename = f"analytics-{id}-{report['period']['start_date']}-{report['period']['end_date']}.{filters.format}"
    return Response(content, media_type=CSV_TYPE if filters.format == 'csv' else XLSX_TYPE,
                    headers={'Content-Disposition': f'attachment; filename="{filename}"',
                             'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})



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
