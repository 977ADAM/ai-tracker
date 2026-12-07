"""No database or external provider is needed for runtime and service tests."""

import asyncio
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.core.errors import RunConflict
from app.service.prompt_executions import PromptExecutionService
from app.service.prompt_runtime import PromptRuntime


class Worker:
    def __init__(self, *, fail=False):
        self.fail = fail
        self.started = self.closed = False

    async def run(self, stop, *, ready, require_legacy_drained):
        assert require_legacy_drained
        if self.fail:
            raise RunConflict('legacy active')
        self.started = True
        ready.set()
        await stop.wait()
        self.closed = True


def test_runtime_off_by_default():
    async def run():
        worker = Worker()
        runtime = PromptRuntime(worker)
        await runtime.startup()
        assert not worker.started
        with pytest.raises(RunConflict):
            runtime.require_running()
        await runtime.close()
    asyncio.run(run())
    assert not Settings.from_env({}).prompt_execution_enabled
    assert Settings.from_env({'AI_TRACKER_PROMPT_EXECUTION_ENABLED': 'true'}).prompt_execution_enabled


def test_runtime_waits_for_readiness_and_drains():
    async def run():
        worker = Worker()
        runtime = PromptRuntime(worker, enabled=True)
        with pytest.raises(RunConflict):
            runtime.require_running()
        await runtime.startup()
        runtime.require_running()
        assert worker.started
        await runtime.close()
        assert worker.closed
        with pytest.raises(RunConflict):
            runtime.require_running()
    asyncio.run(run())


def test_failed_start_never_admits_work():
    async def run():
        runtime = PromptRuntime(Worker(fail=True), enabled=True)
        with pytest.raises(RunConflict, match='legacy active'):
            await runtime.startup()
        with pytest.raises(RunConflict):
            runtime.require_running()
        await runtime.close()
    asyncio.run(run())


def test_runtime_failure_blocks_admission():
    class FailingWorker:
        async def run(self, stop, *, ready, require_legacy_drained):
            ready.set()
            await fail.wait()
            raise RuntimeError('failed')

    async def run():
        runtime = PromptRuntime(FailingWorker(), enabled=True)
        await runtime.startup()
        fail.set()
        await asyncio.sleep(0)
        with pytest.raises(RunConflict):
            runtime.require_running()
        with pytest.raises(RuntimeError, match='failed'):
            await runtime.close()
    fail = asyncio.Event()
    asyncio.run(run())


def test_rerun_uses_current_prompt_and_previous_selection():
    previous = {'status': 'failed', 'project_id': 'p', 'prompt_id': 'q',
                'model_results': [{'connection_id': 'a'}, {'connection_id': 'a'}], 'search_results': []}
    service = PromptExecutionService(SimpleNamespace(get=lambda _: previous), None, None)
    calls = []

    async def enqueue(*args, **kwargs):
        calls.append((args, kwargs))
        return {'id': 'new'}

    service.enqueue = enqueue
    assert asyncio.run(service.rerun('old')) == {'id': 'new'}
    assert calls == [(('p', 'q', ['a']), {'include_search': False})]
    previous['status'] = 'running'
    with pytest.raises(RunConflict):
        asyncio.run(service.rerun('old'))
    assert len(calls) == 1


def test_cancel_uses_repository_and_rejects_terminal():
    repo = SimpleNamespace(cancel=lambda _: True, get=lambda _: {'status': 'cancelled'})
    service = PromptExecutionService(repo, None, None)
    assert service.cancel('id')['status'] == 'cancelled'
    repo.cancel = lambda _: False
    with pytest.raises(RunConflict):
        service.cancel('id')
