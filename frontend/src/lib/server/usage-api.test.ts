import { afterEach, expect, it, vi } from 'vitest';
import { proxyJson } from './python-api';
import { publicUsageReport } from './usage-api';
import {
  currentUtcMonth,
  usd,
  usageBreakdowns,
  usageCountFields,
  usageDecimalFields,
  usageGroupFields,
} from '../usage-types';

const path = '/api/v1/usage/report';
const query = {
  start_date: '2026-11-01',
  end_date: '2026-11-30',
  scope: 'all',
  project_id: null,
  measurement_id: null,
};
const totals = {
  ...Object.fromEntries(usageCountFields.map((k) => [k, 0])),
  ...Object.fromEntries(usageDecimalFields.map((k) => [k, null])),
  cost_usd: '0.000000000001',
  input_tokens: '9007199254740993',
};
const group = { ...totals, ...Object.fromEntries(usageGroupFields.map((k) => [k, null])) };
const response = {
  query,
  totals,
  ...Object.fromEntries(usageBreakdowns.map((k) => [k, { items: [group], total_groups: 1 }])),
};
const headers = { 'content-type': 'application/json' };
const request = (origin = 'http://localhost:3000') =>
  new Request('http://localhost:3000' + path, {
    method: 'POST',
    headers: { ...headers, origin },
    body: JSON.stringify(query),
  });
afterEach(() => vi.unstubAllGlobals());

it('filters unknown fields and preserves exact decimal strings', () => {
  const value = publicUsageReport({
    ...response,
    secret: 'private',
    totals: { ...totals, private: 'key' },
    daily: { items: [{ ...group, raw: 'answer' }], total_groups: 1 },
  });
  expect(value).toEqual(response);
  expect(value.totals.input_tokens).toBe('9007199254740993');
});
it('rejects numeric costs, unsafe counts and inconsistent pagination', () => {
  expect(() => publicUsageReport({ ...response, totals: { ...totals, cost_usd: 0.1 } })).toThrow();
  expect(() =>
    publicUsageReport({
      ...response,
      totals: { ...totals, attempts: Number.MAX_SAFE_INTEGER + 1 },
    }),
  ).toThrow();
  expect(() =>
    publicUsageReport({ ...response, models: { items: [group], total_groups: 0 } }),
  ).toThrow();
});
it('uses a read-only POST with same-origin and no-store response', async () => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify(response), { headers }));
  vi.stubGlobal('fetch', fetcher);
  const result = await proxyJson(request(), path, 'POST');
  expect(result.status).toBe(200);
  expect(result.headers.get('cache-control')).toBe('no-store');
  expect(await result.json()).toEqual(response);
  expect((await proxyJson(request('https://other.example'), path, 'POST')).status).toBe(403);
  expect((await proxyJson(request(), path, 'GET')).status).toBe(405);
  expect(fetcher).toHaveBeenCalledTimes(1);
});
it('formats exact tiny amounts without rounding and distinguishes missing from free', () => {
  expect(usd('0.000000000001')).toBe('$0.000000000001');
  expect(usd('0.000000000000')).toBe('$0.00');
  expect(usd(null)).toBe('—');
  expect(usd('123.450000000000')).toBe('$123.45');
  expect(currentUtcMonth(new Date('2026-12-01T00:01:00+02:00'))).toEqual({
    start_date: '2026-11-01',
    end_date: '2026-11-30',
  });
});
