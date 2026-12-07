import { afterEach, expect, it, vi } from 'vitest';
import { analyticsExportPath, getAnalyticsExport } from './analytics-export';
import { exportMediaTypes } from './analytics-export-types';
import { overviewFixture } from './analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/tracker' }));
afterEach(() => vi.unstubAllGlobals());

it('pins the effective report dates, series and every applied filter', () => {
  const overview = overviewFixture();
  overview.filters = {
    complete_only: false,
    connection_id: 'connection',
    model_key: 'a'.repeat(64),
    group: 'Продажи & бренд',
    category: 'commercial',
    include_sources: false,
  };
  const url = new URL(analyticsExportPath(overview, 'xlsx'), 'http://local');
  expect(url.pathname).toBe('/api/v1/projects/p1/analytics/export');
  expect(Object.fromEntries(url.searchParams)).toEqual({
    format: 'xlsx',
    start_date: '2026-11-01',
    end_date: '2026-11-30',
    series_key: 'series',
    complete_only: 'false',
    connection_id: 'connection',
    model_key: 'a'.repeat(64),
    group: 'Продажи & бренд',
    category: 'commercial',
  });
});

it('refuses to export an unpinned series or unsafe project ID', () => {
  expect(() => analyticsExportPath({ ...overviewFixture(), series_key: null }, 'csv')).toThrow();
  expect(() =>
    analyticsExportPath({ ...overviewFixture(), project_id: '../other' }, 'csv'),
  ).toThrow();
});

it('downloads a binary response using the application base and AbortSignal', async () => {
  const signal = new AbortController().signal;
  const bytes = new Uint8Array([0x50, 0x4b, 0, 0xff]);
  const fetcher = vi.fn(
    async () => new Response(bytes, { headers: { 'content-type': exportMediaTypes.xlsx } }),
  );
  vi.stubGlobal('fetch', fetcher);
  const result = await getAnalyticsExport(overviewFixture(), 'xlsx', signal);
  expect(new Uint8Array(await result.arrayBuffer())).toEqual(bytes);
  expect(fetcher).toHaveBeenCalledWith(
    '/tracker' + analyticsExportPath(overviewFixture(), 'xlsx'),
    {
      method: 'GET',
      signal,
    },
  );
});

it('shows public API errors instead of saving JSON as a workbook', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ detail: 'Сократите период' }), { status: 400 }),
  );
  await expect(getAnalyticsExport(overviewFixture(), 'xlsx')).rejects.toThrow('Сократите период');
});

it('rejects unexpected media types, empty files and oversized responses', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response('<html>error</html>', { headers: { 'content-type': 'text/html' } }),
  );
  await expect(getAnalyticsExport(overviewFixture(), 'csv')).rejects.toThrow('формат');
  vi.stubGlobal('fetch', async () => new Response('', { headers: { 'content-type': 'text/csv' } }));
  await expect(getAnalyticsExport(overviewFixture(), 'csv')).rejects.toThrow('размер');
  vi.stubGlobal(
    'fetch',
    async () =>
      new Response('a', { headers: { 'content-type': 'text/csv', 'content-length': '99999999' } }),
  );
  await expect(getAnalyticsExport(overviewFixture(), 'csv')).rejects.toThrow('слишком большой');
});


it('serializes each selected model and group separately for export', () => {
  const overview = overviewFixture();
  overview.filters.model_keys = ['a'.repeat(64), 'b'.repeat(64)];
  overview.filters.groups = ['A, B', 'Без группы'];
  const url = new URL(analyticsExportPath(overview, 'csv'), 'http://local');
  expect(url.searchParams.getAll('model_keys')).toEqual(overview.filters.model_keys);
  expect(url.searchParams.getAll('groups')).toEqual(overview.filters.groups);
});
