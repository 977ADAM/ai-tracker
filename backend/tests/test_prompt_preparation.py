"""Snapshot capture remains independent from the legacy measurement dispatcher."""
from types import SimpleNamespace

import pytest

from app.core.errors import ConfigurationError
from app.service.prompt_preparation import PromptPreparation


def preparation(key='fake-secret'):
    connection = SimpleNamespace(id='m', name='Model', kind='openai', endpoint='https://example.test/v1',
                                 model='model', answer_mode='text', thinking_disabled=False,
                                 provider_id=None, folder_id=None)
    return PromptPreparation(None, SimpleNamespace(resolve=lambda _: (connection, key)),
                             SimpleNamespace(build_client=lambda: SimpleNamespace(endpoint='https://classifier.test', model='c')),
                             None)


def project():
    return {'id':'p', 'revision':1, 'queries':[{'id':'prompt-id', 'revision':2, 'text':'query'}],
            'connection_ids':['m'], 'yandex_enabled':False}


def test_snapshot_contains_prompt_identity_and_no_secret():
    snapshot, estimate = preparation().prepare_start(project())
    assert snapshot['project']['queries'][0]['id'] == 'prompt-id'
    assert snapshot['project']['queries'][0]['revision'] == 2
    assert 'id' not in snapshot['project']
    assert 'fake-secret' not in str(snapshot)
    assert estimate == {'model_calls':1, 'sentiment_calls':1, 'search_calls':0}


def test_missing_key_rejected():
    with pytest.raises(ConfigurationError):
        preparation(None).prepare_start(project())
