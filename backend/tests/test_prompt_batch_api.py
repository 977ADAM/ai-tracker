"""HTTP contract for grouped prompt executions, with no paid requests."""
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.api.deps.dependencies import get_container
from app.api.errors import app_error_handler, request_validation_handler
from app.api.routers.prompt_executions import router
from app.core.errors import AppError, RunConflict


def test_batch_routes_and_runtime_gate():
    calls = []
    enabled = False
    identity = str(uuid4())

    def require_running():
        if not enabled:
            raise RunConflict('disabled')

    async def enqueue(*args, **kwargs):
        calls.append((args, kwargs))
        return {'id': identity, 'prompt_count': 1, 'estimate': {'model_calls': 1}}

    repo = SimpleNamespace(list_batches=lambda *args: {'items': [], 'cursor': None},
                           get_batch=lambda id: {'id': id, 'executions': []})
    service = SimpleNamespace(repository=repo, enqueue_batch=enqueue,
                              cancel_batch=lambda id: {'id': id, 'status': 'cancelled'})
    container = SimpleNamespace(prompt_executions=service,
                                prompt_runtime=SimpleNamespace(require_running=require_running))
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    app.dependency_overrides[get_container] = lambda: container
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    with TestClient(app) as client:
        path = '/api/v1/projects/p/batches'
        detail = f'/api/v1/batches/{identity}'
        assert client.get(path).json() == {'items': [], 'cursor': None}
        assert client.get(detail).json() == {'id': identity, 'executions': []}
        assert client.post(path, json={}).status_code == 409
        assert not calls
        enabled = True
        for invalid in ({'prompt_ids': []}, {'prompt_ids': ['not-a-uuid']}, {'groups': []}, {'unknown': True}):
            assert client.post(path, json=invalid).status_code == 400
        assert client.post(path, json={'prompt_ids': [identity], 'connection_ids': ['m'], 'include_search': False}).status_code == 202
        assert calls == [(('p', [identity], None, ['m']), {'include_search': False})]
        assert client.post(path, json={'groups': ['CRM']}).status_code == 202
        assert calls[-1] == (('p', None, ['CRM'], None), {'include_search': True})
        assert client.post(detail+'/cancel').json()['status'] == 'cancelled'
        assert client.get('/api/v1/batches/not-a-uuid').status_code == 400
