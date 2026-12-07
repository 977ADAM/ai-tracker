import { describe, expect, it } from 'vitest';
import { publicProject, projectPath } from './projects-api';

describe('project public boundary', () => {
  it('keeps known project fields and strips keys', () => {
    const p = publicProject({
      id: 'p1',
      name: 'Pizza',
      brand: 'Dodo',
      site_url: 'https://example.ru',
      competitors: [],
      queries: [{ text: 'Pizza?', category: null, id: 'prompt-id', revision: 2 }],
      connections: [{ connection_id: 'm1', name: 'Model' }],
      search_engines: [],
      revision: 1,
      created_at: 'now',
      updated_at: 'now',
      api_key: 'secret',
    });
    expect(p.name).toBe('Pizza');
    expect(p.queries[0]).toMatchObject({ id: 'prompt-id', revision: 2 });
    expect(JSON.stringify(p)).not.toContain('secret');
  });
  it('rejects an injected path and malformed project', () => {
    expect(() => projectPath('../config')).toThrow();
    expect(() => publicProject({ id: 'p1', queries: 'wrong' })).toThrow();
  });
});

it('preserves prompt groups in the public answer details', async () => {
  const { proxyProjects } = await import('./projects-api');
  const { vi } = await import('vitest');
  vi.stubGlobal(
    'fetch',
    async () =>
      new Response(
        JSON.stringify({
          kind: 'model',
          cursor: null,
          items: [
            {
              query_index: 0,
              connection_id: 'm1',
              query: 'Pizza?',
              category: null,
              group: 'Delivery',
              provider_name: 'Model',
              status: 'success',
              answer: 'Pizza',
              brand_mentioned: false,
              domain_mentioned: false,
              sentiment_status: 'not_applicable',
              sentiment: null,
              error: null,
              sentiment_error: null,
              answer_mode: 'text',
              citations: [],
            },
          ],
        }),
      ),
  );
  try {
    const response = await proxyProjects(
      new Request('http://localhost/api/v1/measurements/m1/rows?kind=model'),
      '/api/v1/measurements/m1/rows?kind=model',
      'GET',
    );
    expect(response.status).toBe(200);
    expect((await response.json()).items[0].group).toBe('Delivery');
  } finally {
    vi.unstubAllGlobals();
  }
});

it('projects only progress fields and rejects other methods and query parameters', async () => {
  const { proxyProjects } = await import('./projects-api');
  const { vi } = await import('vitest');
  const path = '/api/v1/measurements/m1/progress';
  const progress = {
    model_done: 1,
    model_total: 3,
    sentiment_done: 0,
    sentiment_total: 1,
    search_done: 0,
    search_total: 3,
  };
  const fetcher = vi.fn(
    async () =>
      new Response(
        JSON.stringify({
          id: 'm1',
          status: 'running',
          progress: { ...progress, secret: 'private' },
          snapshot: { secret: 'private' },
        }),
      ),
  );
  vi.stubGlobal('fetch', fetcher);
  try {
    const request = new Request('http://localhost' + path);
    const response = await proxyProjects(request, path, 'GET');
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ id: 'm1', status: 'running', progress });
    expect((await proxyProjects(request, path, 'DELETE')).status).toBe(400);
    expect((await proxyProjects(request, path + '?limit=1', 'GET')).status).toBe(400);
    expect(fetcher).toHaveBeenCalledTimes(1);
  } finally {
    vi.unstubAllGlobals();
  }
});

it('projects search engines and validates the provider and depth', () => {
  const raw = {
    id: 'p1',
    name: 'Pizza',
    brand: 'Dodo',
    site_url: 'https://example.ru',
    competitors: [],
    queries: [],
    connections: [],
    search_engines: [],
    revision: 1,
    created_at: 'now',
    updated_at: 'now',
  };
  expect(publicProject(raw).search_engines).toEqual([]);
  const engine = { provider: 'yandex', region: 213 };
  for (const depth of [10, 20, 50, 100]) {
    const search_engines = [{ ...engine, depth }];
    expect(publicProject({ ...raw, search_engines }).search_engines).toEqual(search_engines);
  }
  for (const depth of [0, 11, 101, '20', null]) {
    expect(() => publicProject({ ...raw, search_engines: [{ ...engine, depth }] })).toThrow();
  }
  expect(() =>
    publicProject({ ...raw, search_engines: [{ ...engine, provider: 'unknown', depth: 20 }] }),
  ).toThrow();
});
