import { afterEach, expect, it, vi } from 'vitest';
import {
  getAnalyticsDashboard,
  getAnalyticsOverview,
  getAnalyticsSeries,
  getAnalyticsTimeline,
} from './analytics-client';
import { dashboardFixture, overviewFixture, timelineFixture } from './analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
afterEach(() => vi.unstubAllGlobals());

const prefix = '/clustering/tracker/api/v1/projects/p1/analytics';

it('loads real overview data through the base-aware GET client', async () => {
  const report = overviewFixture();
  const fetcher = vi.fn(async () => new Response(JSON.stringify(report)));
  vi.stubGlobal('fetch', fetcher);
  expect(await getAnalyticsOverview('p1')).toEqual(report);
  expect(fetcher).toHaveBeenCalledWith(
    `${prefix}/overview`,
    expect.objectContaining({ method: 'GET' }),
  );
});

it('encodes combined filters and preserves false', async () => {
  const fetcher = vi.fn(async () => new Response(JSON.stringify(overviewFixture())));
  vi.stubGlobal('fetch', fetcher);
  await getAnalyticsOverview('p1', {
    start_date: '2026-11-01',
    end_date: '2026-11-30',
    complete_only: false,
    group: 'A & B',
    category: undefined,
  });
  expect(fetcher).toHaveBeenCalledWith(
    `${prefix}/overview?start_date=2026-11-01&end_date=2026-11-30&complete_only=false&group=A+%26+B`,
    expect.objectContaining({ method: 'GET' }),
  );
});

it('loads the unfiltered series endpoint', async () => {
  const value = { project_id: 'p1', items: [] };
  const fetcher = vi.fn(async () => new Response(JSON.stringify(value)));
  vi.stubGlobal('fetch', fetcher);
  expect(await getAnalyticsSeries('p1')).toEqual(value);
  expect(fetcher).toHaveBeenCalledWith(
    `${prefix}/series`,
    expect.objectContaining({ method: 'GET' }),
  );
});

it('preserves public API errors', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ detail: 'Хранилище недоступно' }), { status: 503 }),
  );
  await expect(getAnalyticsOverview('p1')).rejects.toMatchObject({
    status: 503,
    message: 'Хранилище недоступно',
  });
});

it('rejects invalid project IDs without fetching', async () => {
  const fetcher = vi.fn();
  vi.stubGlobal('fetch', fetcher);
  await expect(getAnalyticsOverview('../p1')).rejects.toThrow('Некорректный ID проекта');
  expect(fetcher).not.toHaveBeenCalled();
});

it('rejects an unexpected project in the response', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ ...overviewFixture(), project_id: 'other' })),
  );
  await expect(getAnalyticsOverview('p1')).rejects.toThrow('Некорректный проект аналитики');
});

it('loads timeline with encoded filters through the base-aware GET client', async () => {
  const value = timelineFixture();
  const fetcher = vi.fn(async () => new Response(JSON.stringify(value)));
  vi.stubGlobal('fetch', fetcher);
  expect(await getAnalyticsTimeline('p1', { series_key: 's&1', complete_only: false })).toEqual(
    value,
  );
  expect(fetcher).toHaveBeenCalledWith(
    `${prefix}/timeline?series_key=s%261&complete_only=false`,
    expect.objectContaining({ method: 'GET' }),
  );
});

it('rejects a timeline from another project or without an array', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ ...timelineFixture(), project_id: 'p2' })),
  );
  await expect(getAnalyticsTimeline('p1')).rejects.toThrow('Некорректный проект аналитики');
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ project_id: 'p1', timeline: null })),
  );
  await expect(getAnalyticsTimeline('p1')).rejects.toThrow('Некорректный ответ динамики');
});

it('preserves timeline errors and rejects invalid IDs', async () => {
  const fetcher = vi.fn(
    async () => new Response(JSON.stringify({ detail: 'Хранилище недоступно' }), { status: 503 }),
  );
  vi.stubGlobal('fetch', fetcher);
  await expect(getAnalyticsTimeline('../p1')).rejects.toThrow('Некорректный ID проекта');
  expect(fetcher).not.toHaveBeenCalled();
  await expect(getAnalyticsTimeline('p1')).rejects.toMatchObject({ status: 503 });
});

it('forwards AbortSignal for a filtered report', async () => {
  const controller = new AbortController();
  const fetcher = vi.fn(async () => new Response(JSON.stringify(overviewFixture())));
  vi.stubGlobal('fetch', fetcher);
  await getAnalyticsOverview('p1', { complete_only: false }, controller.signal);
  expect(fetcher).toHaveBeenCalledWith(
    `${prefix}/overview?complete_only=false`,
    expect.objectContaining({ signal: controller.signal }),
  );
});

it('loads historical model and prompt options without changing the existing GET contract', async () => {
  const { getAnalyticsModels, getAnalyticsPrompts } = await import('./analytics-client');
  const models = { ...overviewFixture(), models: [] };
  const prompts = { ...overviewFixture(), prompts: [], groups: [] };
  const fetcher = vi.fn(
    async (url: string) => new Response(JSON.stringify(url.includes('/models') ? models : prompts)),
  );
  vi.stubGlobal('fetch', fetcher);
  expect(await getAnalyticsModels('p1', { series_key: 's&1' })).toEqual(models);
  expect(await getAnalyticsPrompts('p1', { complete_only: false })).toEqual(prompts);
  expect(fetcher.mock.calls.map(([url]) => url)).toEqual([
    `${prefix}/models?series_key=s%261`,
    `${prefix}/prompts?complete_only=false`,
  ]);
});

it('loads all sections through one base-aware dashboard request', async () => {
  const value = dashboardFixture();
  const fetcher = vi.fn(async () => new Response(JSON.stringify(value)));
  vi.stubGlobal('fetch', fetcher);
  const signal = new AbortController().signal;
  expect(
    await getAnalyticsDashboard('p1', { group: 'A & B', complete_only: false }, signal),
  ).toEqual(value);
  expect(fetcher).toHaveBeenCalledWith(
    `${prefix}/dashboard?group=A+%26+B&complete_only=false`,
    expect.objectContaining({ method: 'GET', signal }),
  );
});

it('uses legacy mode only for 404, and rejects malformed data', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ detail: 'Not Found' }), { status: 404 }),
  );
  expect(await getAnalyticsDashboard('p1')).toBeNull();
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ detail: 'Проект не найден' }), { status: 404 }),
  );
  await expect(getAnalyticsDashboard('p1')).rejects.toThrow('Проект не найден');
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ detail: 'Storage error' }), { status: 503 }),
  );
  await expect(getAnalyticsDashboard('p1')).rejects.toThrow('Storage error');
  vi.stubGlobal('fetch', async () => new Response(JSON.stringify(overviewFixture())));
  await expect(getAnalyticsDashboard('p1')).rejects.toThrow('Некорректный сводный отчёт аналитики');
});
