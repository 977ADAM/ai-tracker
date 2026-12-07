"""Independent prompt executions. Legacy history remains readable in both modes."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps.dependencies import ContainerDep
from app.core.errors import ValidationError

router = APIRouter(tags=['prompt-executions'])


class StartPromptExecution(BaseModel):
    model_config = ConfigDict(extra='forbid')
    connection_ids: list[str] | None = Field(default=None, min_length=1, max_length=50)
    include_search: bool = Field(default=True, strict=True)


@router.get('/projects/{project_id}/prompts/{prompt_id}/executions')
def history(project_id: str, prompt_id: UUID, container: ContainerDep,
            cursor: str | None = None, limit: int = Query(20, ge=1, le=100)) -> dict:
    return container.prompt_executions.repository.list_page(project_id, str(prompt_id), cursor, limit)


@router.get('/projects/{project_id}/executions')
def project_history(project_id: str, container: ContainerDep, cursor: str | None = None,
                    limit: int = Query(20, ge=1, le=100)) -> dict:
    return container.prompt_executions.repository.list_page(project_id, None, cursor, limit)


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


class StartBatch(StartPromptExecution):
    prompt_ids: list[UUID] | None = Field(default=None, min_length=1, max_length=500)
    groups: list[str] | None = Field(default=None, min_length=1, max_length=50)


@router.post('/projects/{project_id}/batches', status_code=202)
async def start_batch(project_id: str, payload: StartBatch, container: ContainerDep) -> dict:
    container.prompt_runtime.require_running()
    return await container.prompt_executions.enqueue_batch(
        project_id, [str(p) for p in payload.prompt_ids] if payload.prompt_ids is not None else None,
        payload.groups, payload.connection_ids, include_search=payload.include_search)


@router.get('/projects/{project_id}/batches')
def batch_history(project_id: str, container: ContainerDep, cursor: str | None = None,
                  limit: int = Query(20, ge=1, le=100)) -> dict:
    return container.prompt_executions.repository.list_batches(project_id, cursor, limit)


@router.get('/batches/{batch_id}')
def batch_detail(batch_id: UUID, container: ContainerDep) -> dict:
    return container.prompt_executions.repository.get_batch(str(batch_id))


@router.post('/batches/{batch_id}/cancel')
def cancel_batch(batch_id: UUID, container: ContainerDep) -> dict:
    return container.prompt_executions.cancel_batch(str(batch_id))


class RetryAttempt(BaseModel):
    model_config = ConfigDict(extra='forbid')
    # The original call may already have been billed, including after a timeout.
    accept_possible_charge: bool = Field(strict=True)


@router.post('/executions/{execution_id}/attempts/{kind}/{attempt_id}/retry', status_code=202)
def retry_attempt(execution_id: UUID, kind: Literal['model', 'search'], attempt_id: UUID,
                  payload: RetryAttempt, container: ContainerDep) -> dict:
    container.prompt_runtime.require_running()
    if not payload.accept_possible_charge:
        raise ValidationError('Подтвердите возможную повторную оплату')
    return container.prompt_executions.repository.retry_attempt(str(execution_id), kind, str(attempt_id))
