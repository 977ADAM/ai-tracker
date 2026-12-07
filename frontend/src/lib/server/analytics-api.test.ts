import { afterEach, describe, expect, it, vi } from 'vitest';
import { proxyProjects } from './projects-api';

const path = '/api/v1/projects/p/analytics';
const base = {
  project_id: 'p',
  metric_version: 'project-metrics-v2',
  analytics_version: 'analytics-v1',
  series_key: 's',
  period: { start_date: '2026-11-01', end_date: '2026-11-30', timezone: 'UTC' },
  filters: {
    complete_only: true,
    connection_id: null,
    model_key: null,
    group: null,
    category: null,
    include_sources: false,
  },
  measurements: { total: 0, included: 0, excluded: 0, excluded_incomplete: 0, excluded_sample: 0 },
  warnings: ['no_measurements'],
};
const share = { successes: 0, denominator: 0, share: null };
const visibility = {
  planned_answers: 0,
  successful_answers: 0,
  brand_mentions: 0,
  visibility: null,
  coverage: null,
  sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 0 },
  positive_sentiment: null,
};
const detailed = {
  ...visibility,
  citation_rate: null,
  citation: share,
  position: { first: share, early: share, late: share, absent: share, ahead: share },
};
const metrics = { ...detailed, share_of_voice: null, share_of_voice_denominator: 0 };
const cost = {
  status: 'partial',
  known_cost_usd: '0.000000000000000000012345678901',
  cost_usd: null,
  cost_per_mention_usd: null,
  attempts: 1,
  priced_attempts: 1,
  unknown_attempts: 0,
  unpriced_attempts: 0,
  started_attempts: 0,
  missing_measurements: 1,
  missing_success_records: 1,
};
const model = {
  ...detailed,
  model_key: 'k',
  connection_id: 'a',
  name: 'A',
  kind: 'openai',
  model: 'm',
  answer_mode: 'text',
};
const competitor = {
  brand: 'Rival',
  site_url: 'https://rival.example',
  successful_answers: 0,
  brand_mentions: 0,
  visibility: null,
  share_of_voice: null,
  competitive_gap_pp: null,
};
const point = {
  measurement_id: 'm',
  created_at: '2026-11-30T12:00:00Z',
  status: 'completed',
  complete: true,
  metrics,
  models: [model],
  competitors: [competitor],
  cost,
  previous_id: null,
  visibility_delta_pp: null,
  citation_delta_pp: null,
  positive_sentiment_delta_pp: null,
  comparison_reason: 'first_measurement_in_period',
};
const request = (suffix: string, method = 'GET') =>
  new Request('http://localhost' + path + suffix, { method });
function upstream(value: unknown, status = 200) {
  const fetcher = vi.fn(async () => new Response(JSON.stringify(value), { status }));
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}
afterEach(() => vi.unstubAllGlobals());

describe('analytics BFF', () => {
  it.each([
    ['overview', { metrics, cost }],
    ['timeline', { timeline: [point] }],
    ['models', { models: [model] }],
    ['competitors', { competitors: [competitor] }],
    [
      'prompts',
      {
        prompts: [{ ...visibility, text: 'query', group: null, category: null }],
        groups: [{ ...visibility, name: 'group' }],
      },
    ],
    ['sources', { sources: [{ domain: 'example.com', answers: 1, citations: 2 }] }],
    [
      'search',
      {
        search: [
          {
            brand: 'Brand',
            site_url: 'https://brand.example',
            is_project_site: true,
            successful: 0,
            found: 0,
            visibility: null,
            average_position: null,
          },
        ],
      },
    ],
  ] as const)('projects %s', async (endpoint, payload) => {
    const expected = { ...base, ...payload };
    const fetcher = upstream({ ...expected, secret: 'private' });
    const suffix = `/${endpoint}?group=sales&complete_only=true`;
    const result = await proxyProjects(request(suffix), path + suffix, 'GET');
    expect(result.status).toBe(200);
    expect(result.headers.get('cache-control')).toBe('no-store');
    expect(await result.json()).toEqual(expected);
    expect(fetcher).toHaveBeenCalledWith(
      expect.stringContaining(path + suffix),
      expect.objectContaining({ method: 'GET', redirect: 'error' }),
    );
  });

  it('projects series without private fields', async () => {
    const item = {
      series_key: 's',
      measurement_count: 1,
      completed_count: 0,
      first_created_at: '2026-11-30',
      last_created_at: '2026-11-30',
      last_completed_at: null,
    };
    upstream({ project_id: 'p', items: [{ ...item, secret: 'private' }] });
    const result = await proxyProjects(request('/series'), path + '/series', 'GET');
    expect(await result.json()).toEqual({ project_id: 'p', items: [item] });
  });

  it('strips nested fields and preserves exact nullable money', async () => {
    upstream({
      ...base,
      metrics: { ...metrics, citation: { ...share, secret: 'private' } },
      cost: { ...cost, secret: 'private' },
    });
    const result = await proxyProjects(request('/overview'), path + '/overview', 'GET');
    expect(await result.json()).toEqual({ ...base, metrics, cost });
  });

  it.each([
    ['/overview', 'POST'],
    ['/overview', 'DELETE'],
    ['/overview?limit=1', 'GET'],
    ['/overview?group=a&group=b', 'GET'],
    ['/overview?groups=a&groups=a', 'GET'],
    ['/overview?group=a&groups=b', 'GET'],
    ['/overview?model_keys=bad', 'GET'],
    ['/overview?complete_only=1', 'GET'],
    ['/overview?group=%20', 'GET'],
    ['/series?group=x', 'GET'],
    ['/private', 'GET'],
    ['/../analytics/overview', 'GET'],
    ['/overview#fragment', 'GET'],
  ])('rejects %s %s without fetching', async (suffix, method) => {
    const fetcher = upstream({});
    expect((await proxyProjects(request(suffix, method), path + suffix, method)).status).toBe(400);
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([400, 404, 503])('preserves public API error %s', async (status) => {
    upstream({ detail: 'Ошибка', private: 'secret' }, status);
    const result = await proxyProjects(request('/overview'), path + '/overview', 'GET');
    expect(result.status).toBe(status);
    expect(await result.json()).toEqual({ detail: 'Ошибка' });
  });

  it.each([
    { ...base, project_id: 'other', metrics, cost },
    { ...base, metrics, cost: { ...cost, known_cost_usd: 0.1 } },
    { ...base, metrics: { ...metrics, visibility: '0.2' }, cost },
  ])('rejects malformed or cross-project upstream data', async (payload) => {
    upstream(payload);
    expect((await proxyProjects(request('/overview'), path + '/overview', 'GET')).status).toBe(502);
  });
});

it('projects dashboard data, keeps exact money and strips private nested fields', async () => {
  const expected = {
    ...base,
    filters: { ...base.filters, include_sources: true },
    metrics,
    cost,
    timeline: [],
    models: [model],
    competitors: [competitor],
    prompts: [],
    groups: [],
    sources: [],
    search: [],
    series: [],
    option_models: [model],
    option_prompts: [],
    option_error: null,
    sample_signature: 'sample',
    average_mention_paragraph: 2.5,
    mention_paragraph_count: 2,
    mention_paragraph_timeline: [2, 3],
  };
  const fetcher = upstream({
    ...expected,
    private: 'secret',
    option_models: [{ ...model, private: 'secret' }],
  });
  const result = await proxyProjects(request('/dashboard'), path + '/dashboard', 'GET');
  expect(result.status).toBe(200);
  expect(result.headers.get('cache-control')).toBe('no-store');
  expect(await result.json()).toEqual(expected);
  expect(fetcher).toHaveBeenCalledWith(
    expect.stringContaining('/dashboard'),
    expect.objectContaining({ method: 'GET' }),
  );
});

it('rejects invalid dashboard parameters and cross-project data', async () => {
  const fetcher = upstream({ ...base, project_id: 'other' });
  expect(
    (
      await proxyProjects(
        request('/dashboard?group=a&group=b'),
        path + '/dashboard?group=a&group=b',
        'GET',
      )
    ).status,
  ).toBe(400);
  expect(fetcher).not.toHaveBeenCalled();
  expect((await proxyProjects(request('/dashboard'), path + '/dashboard', 'GET')).status).toBe(502);
});
