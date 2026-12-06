import { afterEach, describe, expect, it, vi } from 'vitest';
import { proxyProjects, publicBudget } from './projects-api';

const path = '/api/v1/projects/p1/budget';
const saved = {
  revision: 1,
  monthly_limit_usd: '10.000000',
  measurement_reserve_usd: '1.000000',
  spent_usd: '0.000000000001',
  remaining_usd: '9.999999999999',
  last_measurement_cost_usd: null,
  unknown_calls: 0,
  period_start: '2026-11-01T00:00:00Z',
  period_end: '2026-12-01T00:00:00Z',
  status: 'available',
};
const request = (method = 'GET', origin?: string) =>
  new Request('http://localhost' + path, {
    method,
    headers: { 'content-type': 'application/json', ...(origin ? { origin } : {}) },
    body: method === 'PUT' ? '{}' : undefined,
  });
function upstream(value: unknown, status = 200) {
  const fetcher = vi.fn(async () => new Response(JSON.stringify(value), { status }));
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}
afterEach(() => vi.unstubAllGlobals());

describe('budget BFF', () => {
  it('projects only public fields and preserves exact monetary strings', () => {
    expect(publicBudget({ ...saved, secret: 'private' })).toEqual(saved);
    expect(() => publicBudget({ ...saved, spent_usd: 0 })).toThrow();
  });
  it('forwards GET and PUT', async () => {
    const fetcher = upstream(saved);
    expect(await (await proxyProjects(request(), path, 'GET')).json()).toEqual(saved);
    expect((await proxyProjects(request('PUT'), path, 'PUT')).status).toBe(200);
    expect(fetcher).toHaveBeenLastCalledWith(
      expect.stringContaining(path),
      expect.objectContaining({ method: 'PUT', body: '{}' }),
    );
  });
  it('preserves conflicts and strips private fields', async () => {
    upstream({ detail: 'Бюджет изменён', secret: 'private' }, 409);
    const response = await proxyProjects(request('PUT'), path, 'PUT');
    expect(response.status).toBe(409);
    expect(await response.json()).toEqual({ detail: 'Бюджет изменён' });
  });
  it('rejects invalid methods, query parameters and cross-origin updates', async () => {
    const fetcher = upstream(saved);
    expect((await proxyProjects(request('DELETE'), path, 'DELETE')).status).toBe(400);
    expect((await proxyProjects(request(), path + '?limit=1', 'GET')).status).toBe(400);
    expect((await proxyProjects(request('PUT', 'https://other.example'), path, 'PUT')).status).toBe(
      403,
    );
    expect(fetcher).not.toHaveBeenCalled();
  });
});
