"""Independent prompt executions. Legacy history remains readable in both modes."""

from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps.dependencies import ContainerDep

router = APIRouter(tags=['prompt-executions'])


class StartPromptExecution(BaseModel):
    model_config = ConfigDict(extra='forbid')
    connection_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)
    include_search: bool = Field(default=True, strict=True)


@router.get('/projects/{project_id}/prompts/{prompt_id}/executions')
def history(project_id: str, prompt_id: UUID, container: ContainerDep,
            cursor: str | None = None, limit: int = Query(20, ge=1, le=100)) -> dict:
    return container.prompt_executions.repository.list_page(project_id, str(prompt_id), cursor, limit)


@router.post('/projects/{project_id}/prompts/{prompt_id}/executions', status_code=202)
async def start(project_id: str, prompt_id: UUID, payload: StartPromptExecution,
                container: ContainerDep) -> dict:
    container.prompt_runtime.require_running()
    return await container.prompt_executions.enqueue(project_id, str(prompt_id), payload.connection_ids,
                                                      include_search=payload.include_search)


@router.get('/executions/{execution_id}')
def detail(execution_id: UUID, container: ContainerDep) -> dict:
    return container.prompt_executions.repository.get(str(execution_id))


@router.post('/executions/{execution_id}/cancel')
def cancel(execution_id: UUID, container: ContainerDep) -> dict:
    return container.prompt_executions.cancel(str(execution_id))


@router.post('/executions/{execution_id}/rerun', status_code=202)
async def rerun(execution_id: UUID, container: ContainerDep) -> dict:
    container.prompt_runtime.require_running()
    return await container.prompt_executions.rerun(str(execution_id))
