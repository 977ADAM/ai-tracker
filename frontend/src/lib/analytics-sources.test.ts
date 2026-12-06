import { afterEach, expect, it, vi } from 'vitest';
import {
  filterSources,
  getAnalyticsSearch,
  getAnalyticsSources,
  sortSearchSites,
  sourceFrequency,
  type AnalyticsSearchSite,
} from './analytics-sources';
import { overviewFixture } from './analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
afterEach(() => vi.unstubAllGlobals());

const rows = [
  { domain: 'alpha.ru', answers: 4, citations: 6 },
  { domain: 'beta.ru', answers: 2, citations: 9 },
  { domain: 'gamma.org', answers: 4, citations: 7 },
];
const own: AnalyticsSearchSite = {
  brand: 'A',
  site_url: 'https://a.ru',
  is_project_site: true,
  successful: 10,
  found: 5,
  visibility: 0.5,
  average_position: 3,
};
const rival: AnalyticsSearchSite = {
  ...own,
  brand: 'B',
  site_url: 'https://b.ru',
  is_project_site: false,
  found: 9,
  visibility: 0.9,
  average_position: 7,
};
const missing: AnalyticsSearchSite = {
  ...rival,
  brand: 'C',
  site_url: 'https://c.ru',
  successful: 0,
  found: 0,
  visibility: null,
  average_position: null,
};
function fixture() {
  const overview = overviewFixture();
  overview.metrics.citation = { successes: 2, denominator: 10, share: 0.2 };
  return overview;
}
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });

it('pins source frequency to completed web-search answers, not citation counts', () => {
  expect(sourceFrequency(rows[0], 10)).toBe(0.4);
  expect(sourceFrequency(rows[0], 0)).toBeNull();
  expect(sourceFrequency(rows[0], 3)).toBeNull();
  expect(sourceFrequency({ ...rows[0], answers: 0 }, 10)).toBe(0);
});

it('ranks by answers, breaking ties by citations without mutating input', () => {
  expect(filterSources(rows, '', 'answers', false, 10).map((r) => r.domain)).toEqual([
    'gamma.org',
    'alpha.ru',
    'beta.ru',
  ]);
  expect(rows[0].domain).toBe('alpha.ru');
});

it('supports domain search, frequency and citation sorting', () => {
  expect(filterSources(rows, ' RU ', 'citations', false, 10).map((r) => r.domain)).toEqual([
    'beta.ru',
    'alpha.ru',
  ]);
  expect(filterSources(rows, '', 'frequency', true, 10)[0].domain).toBe('beta.ru');
  expect(filterSources(rows, '', 'domain', true, 10)[0].domain).toBe('alpha.ru');
  expect(filterSources(rows, 'missing', 'answers', false, 10)).toEqual([]);
});

it('sorts Yandex rank ascending and keeps missing positions last in either direction', () => {
  expect(sortSearchSites([rival, missing, own], 'average_position', true)).toEqual([
    own,
    rival,
    missing,
  ]);
  expect(sortSearchSites([rival, missing, own], 'average_position', false)).toEqual([
    rival,
    own,
    missing,
  ]);
  expect(sortSearchSites([own, missing, rival], 'visibility', false)).toEqual([
    rival,
    own,
    missing,
  ]);
});

it('requests both endpoints using actual overview filters and AbortSignal', async () => {
  const overview = fixture();
  overview.filters.group = 'A & B';
  overview.filters.model_key = 'model-key';
  overview.filters.complete_only = false;
  const fetcher = vi.fn(async (url: string) => {
    const source = url.includes('/sources?');
    return json({
      ...overview,
      filters: { ...overview.filters, include_sources: source },
      sources: rows,
      search: [own],
    });
  });
  vi.stubGlobal('fetch', fetcher);
  const { signal } = new AbortController();
  expect((await getAnalyticsSources(overview, signal)).sources).toEqual(rows);
  expect((await getAnalyticsSearch(overview, signal)).search).toEqual([own]);
  for (const endpoint of ['sources', 'search']) {
    expect(fetcher).toHaveBeenCalledWith(
      `/clustering/tracker/api/v1/projects/p1/analytics/${endpoint}?start_date=2026-11-01&end_date=2026-11-30&series_key=series&complete_only=false&model_key=model-key&group=A+%26+B`,
      expect.objectContaining({ method: 'GET', signal }),
    );
  }
});

it('rejects scope changes and unexpected project IDs', async () => {
  const overview = fixture();
  vi.stubGlobal('fetch', async () => json({ ...overview, project_id: 'p2', search: [] }));
  await expect(getAnalyticsSearch(overview)).rejects.toThrow('Выборка изменилась');
  vi.stubGlobal('fetch', async () => json({ ...overview, series_key: 'new', search: [] }));
  await expect(getAnalyticsSearch(overview)).rejects.toThrow('Выборка изменилась');
  vi.stubGlobal('fetch', async () =>
    json({ ...overview, measurements: { ...overview.measurements, included: 1 }, search: [] }),
  );
  await expect(getAnalyticsSearch(overview)).rejects.toThrow('Выборка изменилась');
});

it('rejects inconsistent source counts and incorrect source mode', async () => {
  const overview = fixture();
  vi.stubGlobal('fetch', async () => json({ ...overview, sources: rows }));
  await expect(getAnalyticsSources(overview)).rejects.toThrow('Выборка изменилась');
  vi.stubGlobal('fetch', async () =>
    json({
      ...overview,
      filters: { ...overview.filters, include_sources: true },
      sources: [{ ...rows[0], answers: 11 }],
    }),
  );
  await expect(getAnalyticsSources(overview)).rejects.toThrow('Некорректные данные источников');
});

it('preserves empty search and unknown rank and rejects impossible counts', async () => {
  const overview = fixture();
  vi.stubGlobal('fetch', async () => json({ ...overview, search: [] }));
  expect((await getAnalyticsSearch(overview)).search).toEqual([]);
  vi.stubGlobal('fetch', async () => json({ ...overview, search: [missing] }));
  expect((await getAnalyticsSearch(overview)).search[0].average_position).toBeNull();
  vi.stubGlobal('fetch', async () => json({ ...overview, search: [{ ...own, found: 11 }] }));
  await expect(getAnalyticsSearch(overview)).rejects.toThrow(
    'Некорректные данные поисковой выдачи',
  );
});

it('rejects invalid IDs before fetch and propagates HTTP errors', async () => {
  const fetcher = vi.fn(async () => json({ detail: 'Недоступно' }, 503));
  vi.stubGlobal('fetch', fetcher);
  await expect(getAnalyticsSources({ ...fixture(), project_id: '../p1' })).rejects.toThrow(
    'Некорректный ID',
  );
  expect(fetcher).not.toHaveBeenCalled();
  await expect(getAnalyticsSearch(fixture())).rejects.toMatchObject({
    status: 503,
    message: 'Недоступно',
  });
});
