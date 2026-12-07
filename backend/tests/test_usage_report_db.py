"""Run the actual GROUPING SETS statement on PostgreSQL, including UTC edges."""

from app.core import database
from tests.test_pricing import BASE

PATH = '/api/v1/usage/report'
PERIOD = {"start_date": "2026-11-30", "end_date": "2026-12-01"}


def report(client, **filters):
    response = client.post(PATH, json=PERIOD | filters)
    assert response.status_code == 200, response.text
    return response.json()


def test_empty_and_invalid_reports(client):
    result = report(client)
    assert result['totals']['attempts'] == 0
    assert result['totals']['cost_usd'] is None
    assert result['totals']['input_tokens'] is None
    assert result['daily'] == {"items": [], "total_groups": 0}
    assert client.post(PATH, json=PERIOD | {"scope": "project"}).status_code == 400


def test_report_utc_boundaries_historical_cost_and_unassigned(client, database_dsn):
    tariff = client.put('/api/v1/pricing', json=BASE).json()['id']
    with database.connect(database_dsn) as db:
        db.execute("INSERT INTO projects(id,brand,created_at,updated_at) VALUES(?,?,?,?)", ('p', 'Brand', 'now', 'now'))
        db.execute("INSERT INTO projects(id,brand,created_at,updated_at) VALUES(?,?,?,?)", ('other', 'Other brand', 'now', 'now'))
        # A calculated model, a partial generation, an unpriced global probe,
        # a started search for another project and a calculated free call.
        rows = [
            ('a', 'p', 'm', 0, 'model', '2026-11-30T00:00:00Z', 'success', 'reported', tariff, 'calculated', '0.000000000001', 10, 4),
            ('b', 'p', None, None, 'generation', '2026-11-30T23:59:59Z', 'error', 'partial', tariff, 'unknown', None, 7, None),
            ('c', None, None, None, 'connection_test', '2026-12-01T00:00:00Z', 'error', 'unknown', None, 'unpriced', None, None, None),
            ('d', 'other', 'old', 0, 'search_submit', '2026-12-01T23:59:59Z', 'started', 'unknown', None, 'unpriced', None, None, None),
            ('e', 'p', 'm', 1, 'model', '2026-12-01T12:00:00Z', 'success', 'reported', tariff, 'calculated', '0', 0, 0),
            ('outside1', None, None, None, 'connection_test', '2026-11-29T23:59:59Z', 'started', 'unknown', None, 'unpriced', None, None, None),
            ('outside2', None, None, None, 'connection_test', '2026-12-02T00:00:00Z', 'started', 'unknown', None, 'unpriced', None, None, None),
        ]
        for id, project, measurement, index, op, started, outcome, status, pricing, cost_status, cost, inp, out in rows:
            db.execute("""INSERT INTO api_usage(id, project_id, measurement_id, query_index, operation,
                provider, model, started_at, finished_at, duration_ms, outcome, usage_status, pricing_id,
                cost_status, cost_usd, input_tokens, output_tokens, total_tokens)
                VALUES (?, ?, ?, ?, ?, 'api.example.com', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (id, project, measurement, index, op, None if op == 'search_submit' else 'model', started,
                 None if outcome == 'started' else started, None if outcome == 'started' else 1,
                 outcome, status, pricing, cost_status, cost, inp, out,
                 inp + out if inp is not None and out is not None else None))
        db.commit()
    result = report(client)
    total = result['totals']
    assert total['attempts'] == 5
    assert total['priced_attempts'] == 2 and total['unknown_cost_attempts'] == 1 and total['unpriced_attempts'] == 2
    assert total['cost_usd'] == '0.000000000001'
    assert total['input_tokens'] == '17' and total['output_tokens'] == '4' and total['total_tokens'] == '14'
    assert total['started_attempts'] == 1
    assert [r['period'] for r in result['daily']['items']] == ['2026-11-30', '2026-12-01']
    assert [r['period'] for r in result['monthly']['items']] == ['2026-11-01', '2026-12-01']
    projects = {r['project_id']: r for r in result['projects']['items']}
    assert projects['p']['project_name'] == 'Brand'
    assert projects['other']['project_name'] == 'Other brand'
    assert projects[None]['attempts'] == 1 and projects[None]['cost_usd'] is None
    assert report(client, scope='unassigned')['totals']['attempts'] == 1
    assert report(client, scope='project', project_id='other')['totals']['attempts'] == 1
    assert report(client, scope='project', project_id='p', measurement_id='m')['totals']['attempts'] == 2
    assert result['measurements']['total_groups'] == 2
    assert result['models']['total_groups'] == 2
    assert sum(r['attempts'] for r in result['operations']['items']) == 5
    # Updating a tariff does not rewrite the report.
    assert client.put('/api/v1/pricing', json=BASE | {'expected_revision': 1, 'input_per_million': '3'}).status_code == 200
    assert report(client)['totals'] == total


def test_group_cap_does_not_limit_totals(client, database_dsn):
    with database.connect(database_dsn) as db:
        db.execute("""INSERT INTO api_usage(id, operation, provider, model, started_at)
            SELECT 'id' || i, 'connection_test', 'api.example.com', 'm' || i, '2026-11-30T00:00:00Z'
            FROM generate_series(1, 105) i""")
        db.commit()
    result = report(client)
    assert result['totals']['attempts'] == 105
    assert result['models']['total_groups'] == 105
    assert len(result['models']['items']) == 100
    assert result['measurements']['total_groups'] == 0
