"""Read-only aggregate report. POST carries a bounded filter, not an update."""

from fastapi import APIRouter

from app.api.deps.dependencies import ContainerDep
from app.api.schemas.usage import UsageReport, UsageReportQuery

router = APIRouter(prefix="/usage", tags=["usage"])


@router.post("/report", response_model=UsageReport)
def usage_report(payload: UsageReportQuery, container: ContainerDep):
    return container.usage_reports.report(payload)
