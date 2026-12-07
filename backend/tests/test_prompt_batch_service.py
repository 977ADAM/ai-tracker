"""Pure service tests; no database or provider calls."""

import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.core.errors import RunConflict, RunNotFound, ValidationError
from app.service.prompt_executions import PromptExecutionService


def _service():
    project = {'revision': 7, 'queries': [{'id': 'a', 'group': 'x'},
                {'id': 'b', 'group': 'y'}, {'id': 'c', 'group': 'x'}],
               'connection_ids': ['m1', 'm2'], 'yandex_enabled': True}
    calls = []

    def prepare(selected):
        calls.append(selected)
        n = len(selected['queries']) * len(selected['connection_ids'])
        return {'project': selected}, {'model_calls': n}

    def enqueue(*args):
        calls.append(args)
        return 'batch'

    service = PromptExecutionService(SimpleNamespace(enqueue_batch=enqueue),
                                     SimpleNamespace(get=lambda _: project), prepare)
    return service, project, calls


@pytest.mark.parametrize('ids,groups,expected', [(None, None, ['a','b','c']),
    (['c','a'], None, ['a','c']), (None, ['y'], ['b']), (None, ['x','y'], ['a','b','c'])])
def test_prepare_batch(ids, groups, expected):
    service, project, calls = _service()
    original = deepcopy(project)
    result = asyncio.run(service.enqueue_batch('p', ids, groups, ['m2'], include_search=False))
    assert result == {'id': 'batch', 'estimate': {'model_calls': len(expected)}, 'prompt_count': len(expected)}
    assert project == original
    assert [q['id'] for q in calls[0]['queries']] == expected
    assert calls[0]['connection_ids'] == ['m2']
    assert calls[0]['yandex_enabled'] is False
    assert calls[1][:2] == ('p', 7)
    assert len(calls) == 2  # one snapshot, one atomic repository call


@pytest.mark.parametrize('ids,groups,models,error', [
    (['a'], ['x'], None, ValidationError), ([], None, None, ValidationError),
    (['a','a'], None, None, ValidationError), (['unknown'], None, None, RunNotFound),
    (None, [], None, ValidationError), (None, ['x','x'], None, ValidationError),
    (None, ['x','missing'], None, ValidationError), (None, None, [], ValidationError),
    (None, None, ['m1','m1'], ValidationError), (None, None, ['missing'], ValidationError),
])
def test_invalid_batch_is_not_enqueued(ids, groups, models, error):
    service, _, calls = _service()
    with pytest.raises(error):
        asyncio.run(service.enqueue_batch('p', ids, groups, models))
    assert calls == []


def test_empty_project_is_rejected():
    service, project, calls = _service()
    project['queries'] = []
    with pytest.raises(ValidationError):
        asyncio.run(service.enqueue_batch('p'))
    assert calls == []


def test_cancel_batch_distinguishes_not_found_and_terminal():
    service, _, _ = _service()
    service.repository.cancel_batch = lambda _: False
    service.repository.get_batch = lambda _: {'status': 'completed'}
    with pytest.raises(RunConflict):
        service.cancel_batch('batch')
    def missing(_):
        raise RunNotFound('missing')
    service.repository.get_batch = missing
    with pytest.raises(RunNotFound):
        service.cancel_batch('batch')
    service.repository.cancel_batch = lambda _: True
    service.repository.get_batch = lambda _: {'status': 'cancelled'}
    assert service.cancel_batch('batch') == {'status': 'cancelled'}
