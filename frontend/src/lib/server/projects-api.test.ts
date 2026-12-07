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

it('rejects retired measurement routes without calling upstream', async () => {
  const { proxyProjects } = await import('./projects-api');
  const { vi } = await import('vitest');
  const fetcher = vi.fn(async () => new Response(''));
  vi.stubGlobal('fetch', fetcher);
  try {
    for (const [path, method] of [
      ['/api/v1/projects/p1/measurements', 'GET'],
      ['/api/v1/projects/p1/measurements', 'POST'],
      ['/api/v1/measurements/m1/rows?kind=model', 'GET'],
      ['/api/v1/measurements/m1/progress', 'GET'],
      ['/api/v1/measurements/m1', 'DELETE'],
      ['/api/v1/measurements/m1/cancel', 'POST'],
    ]) {
      const request = new Request('http://localhost' + path, { method });
      expect((await proxyProjects(request, path, method)).status).toBe(400);
    }
    expect(fetcher).not.toHaveBeenCalled();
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
