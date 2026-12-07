"""Retired HTTP routes stay unavailable; history remains accessible to migration tools."""

import pytest


@pytest.mark.parametrize('method,path', [
    ('GET', '/projects/p/measurements'), ('POST', '/projects/p/measurements'),
    ('GET', '/measurements/m'), ('DELETE', '/measurements/m'),
    ('GET', '/measurements/m/progress'), ('GET', '/measurements/m/rows'),
    ('POST', '/measurements/m/cancel'),
    *[('GET', '/projects/p/analytics/'+name) for name in (
        'series','overview','timeline','models','competitors','prompts','sources','search','dashboard','export')],
])
def test_legacy_http_routes_are_gone(client, method, path):
    assert client.request(method, '/api/v1'+path).status_code == 404


def test_prompt_routes_remain_in_openapi(client):
    paths = client.get('/openapi.json').json()['paths']
    for name in ('prompt-dashboard', 'prompt-details', 'prompt-export'):
        assert '/api/v1/projects/{id}/analytics/'+name in paths
    assert '/api/v1/projects/{project_id}/executions' in paths
