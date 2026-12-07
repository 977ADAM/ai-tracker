"""Retry endpoint requires an explicit confirmation of possible extra charges."""
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient

from app.api.deps.dependencies import get_container
from app.api.errors import app_error_handler, request_validation_handler
from app.api.routers.prompt_executions import router
from app.core.errors import AppError, RunConflict


def test_retry_confirmation_and_runtime_gate():
    calls = []
    enabled = False
    execution, attempt = str(uuid4()), str(uuid4())
    def require_running():
        if not enabled:
            raise RunConflict('disabled')
    def retry(*args):
        calls.append(args)
        return {'attempt': 2}
    repo = SimpleNamespace(retry_attempt=retry)
    container = SimpleNamespace(prompt_executions=SimpleNamespace(repository=repo),
                                prompt_runtime=SimpleNamespace(require_running=require_running))
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    app.dependency_overrides[get_container] = lambda: container
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    with TestClient(app) as client:
        url = f'/api/v1/executions/{execution}/attempts/model/{attempt}/retry'
        assert client.post(url, json={'accept_possible_charge': True}).status_code == 409
        enabled = True
        for body in ({}, {'accept_possible_charge': False}, {'accept_possible_charge': 'true'}):
            assert client.post(url, json=body).status_code == 400
        assert not calls
        assert client.post(url, json={'accept_possible_charge': True}).status_code == 202
        assert calls == [(execution,'model',attempt)]
