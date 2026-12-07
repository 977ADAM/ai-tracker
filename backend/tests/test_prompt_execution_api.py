"""HTTP contract tests, using a local FastAPI app and fake service."""

from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.api.deps.dependencies import get_container
from app.api.errors import app_error_handler, request_validation_handler
from app.api.routers.prompt_executions import router
from app.core.errors import AppError, RunConflict


def test_execution_routes_and_runtime_gate():
    calls = []
    enabled = False
    identity = str(uuid4())

    def require_running():
        if not enabled:
            raise RunConflict('disabled')

    async def enqueue(*args, **kwargs):
        calls.append((args, kwargs))
        return {'id': identity, 'estimate': {'model_calls': 1}}

    async def rerun(id):
        calls.append(id)
        return {'id': identity, 'estimate': {'model_calls': 1}}

    repo = SimpleNamespace(list_page=lambda *args: {'items': [], 'cursor': None},
                           get=lambda id: {'id': id})
    service = SimpleNamespace(repository=repo, enqueue=enqueue, rerun=rerun,
                              cancel=lambda id: {'id': id, 'status': 'cancelled'})
    container = SimpleNamespace(prompt_executions=service,
                                prompt_runtime=SimpleNamespace(require_running=require_running))
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    app.dependency_overrides[get_container] = lambda: container
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    with TestClient(app) as client:
        path = f'/api/v1/projects/p/prompts/{identity}/executions'
        detail = f'/api/v1/executions/{identity}'
        assert client.get(path).json() == {'items': [], 'cursor': None}
        assert client.get('/api/v1/projects/p/executions').json() == {'items': [], 'cursor': None}
        assert client.get(detail).json() == {'id': identity}
        assert client.post(path, json={}).status_code == 409
        assert client.post(detail+'/rerun').status_code == 409
        assert not calls
        enabled = True
        assert client.post(path, json={'connection_ids': [], 'include_search': False}).status_code == 400
        assert client.post(path, json={'unknown': True}).status_code == 400
        assert client.post(path, json={'connection_ids': ['m'], 'include_search': False}).status_code == 202
        assert calls == [(('p', identity, ['m']), {'include_search': False})]
        assert client.post(detail+'/rerun').status_code == 202
        assert client.post(detail+'/cancel').json()['status'] == 'cancelled'
        assert client.get('/api/v1/executions/not-a-uuid').status_code == 400
