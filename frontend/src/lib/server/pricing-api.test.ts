import { afterEach, expect, it, vi } from 'vitest';
import { proxyJson } from './python-api';

const path = '/api/v1/pricing';
const item = {
  id: 'one',
  provider: 'api.example.com',
  model: '',
  revision: 1,
  created_at: '2026-11-30T00:00:00Z',
  input_per_million: null,
  output_per_million: null,
  cached_per_million: null,
  creation_per_million: null,
  search_per_thousand: '0.00000000',
};
const headers = { 'content-type': 'application/json' };
const request = (method: string, origin = 'http://localhost:3000') =>
  new Request('http://localhost:3000' + path, {
    method,
    headers: { ...headers, origin },
    body: method === 'PUT' ? '{}' : undefined,
  });
afterEach(() => vi.unstubAllGlobals());

it('filters unknown fields while keeping decimal strings and empty model keys', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(
      async () =>
        new Response(JSON.stringify({ items: [{ ...item, secret: 'private' }] }), { headers }),
    ),
  );
  const response = await proxyJson(request('GET'), path, 'GET');
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual({ items: [item] });
});

it('preserves revision conflicts and rejects cross-origin writes and unsupported methods', async () => {
  const fetcher = vi.fn(
    async () => new Response(JSON.stringify({ detail: 'conflict' }), { headers, status: 409 }),
  );
  vi.stubGlobal('fetch', fetcher);
  expect((await proxyJson(request('PUT'), path, 'PUT')).status).toBe(409);
  expect((await proxyJson(request('PUT', 'https://other.example'), path, 'PUT')).status).toBe(403);
  expect((await proxyJson(request('DELETE'), path, 'DELETE')).status).toBe(405);
  expect(fetcher).toHaveBeenCalledTimes(1);
});
