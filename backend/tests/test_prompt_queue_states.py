import pytest

from app.domain.prompt_queue import parent_status


@pytest.mark.parametrize('states,started,expected', [
    (['pending'], False, 'queued'),
    (['success', 'pending'], True, 'running'),
    (['sent', 'pending'], True, 'running'),
    (['waiting'], True, 'running'),
    (['success', 'error'], True, 'completed'),
    (['error'], True, 'failed'),
    (['cancelled'], False, 'cancelled'),
    (['success', 'interrupted'], True, 'interrupted'),
    (['interrupted', 'pending'], True, 'running'),
])
def test_parent_state(states, started, expected):
    assert parent_status(states, started=started) == expected


@pytest.mark.parametrize('states', [[], ['unknown'], ['pending', 'unknown']])
def test_invalid_state(states):
    with pytest.raises(ValueError):
        parent_status(states, started=True)


def test_prepare_selected_prompt_without_mutating_project():
    import asyncio
    from copy import deepcopy
    from types import SimpleNamespace

    from app.core.errors import ValidationError
    from app.service.prompt_executions import PromptExecutionService

    project = {'revision': 7, 'queries': [{'id': 'a'}, {'id': 'b'}],
               'connection_ids': ['m1', 'm2'], 'yandex_enabled': True}
    original = deepcopy(project)
    calls = []

    def prepare(selected):
        calls.append(selected)
        return {'project': selected}, {'model_calls': 1}

    def enqueue(*args):
        calls.append(args)
        return 'execution'

    service = PromptExecutionService(SimpleNamespace(enqueue=enqueue),
                                     SimpleNamespace(get=lambda _: project), prepare)
    assert asyncio.run(service.enqueue('p', 'b', ['m2'], include_search=False)) == {
        'id': 'execution', 'estimate': {'model_calls': 1}}
    assert project == original
    assert calls[0]['queries'] == [{'id': 'b'}]
    assert calls[0]['connection_ids'] == ['m2']
    assert not calls[0]['yandex_enabled']
    assert calls[1][:3] == ('p', 7, 'b')
    for invalid in ([], ['m2', 'm2'], ['unknown']):
        with pytest.raises(ValidationError):
            asyncio.run(service.enqueue('p', 'b', invalid))
