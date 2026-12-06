// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsCompetitors from './AnalyticsCompetitors.svelte';
import AnalyticsDashboard from './AnalyticsDashboard.svelte';
import { overviewFixture, timelineFixture } from '$lib/analytics-test-fixture';
import type { AnalyticsCompetitor } from '$lib/analytics-types';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const rival: AnalyticsCompetitor = {
  brand: 'Конкурент А',
  site_url: 'https://example.test',
  successful_answers: 20,
  brand_mentions: 14,
  visibility: 0.7,
  share_of_voice: 0.35,
  competitive_gap_pp: -5,
};

function setup() {
  const overview = overviewFixture();
  const timeline = timelineFixture(overview);
  const competitors = [
    rival,
    { ...rival, brand: 'Конкурент Б', visibility: 0, share_of_voice: 0, competitive_gap_pp: 65 },
  ];
  timeline.timeline[0].competitors = competitors;
  timeline.timeline[1].competitors = [rival];
  return { overview, timeline, timelineLoading: false, report: { ...overview, competitors } };
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('renders actual weighted values and sorts without requesting data again', async () => {
  const { report, ...props } = setup();
  const fetcher = vi.fn(async () => json(report));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsCompetitors, props);
  const table = await screen.findByRole('table', { name: 'Сравнение брендов' });
  const rows = () => within(table).getAllByRole('row').slice(1);
  expect(rows()[0].textContent).toContain('Конкурент А');
  expect(rows()[0].textContent).toContain('-5 п.п.');
  await fireEvent.click(within(table).getByRole('button', { name: /Видимость/ }));
  expect(rows()[0].textContent).toContain('Конкурент Б');
  expect(within(rows()[0]).getAllByText(/^0\s*%$/)).toHaveLength(2);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('switches selected brands and chart metrics using the existing timeline', async () => {
  const { report, ...props } = setup();
  const fetcher = vi.fn(async () => json(report));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsCompetitors, props);
  await screen.findByRole('img', { name: 'График динамики конкурентов' });
  const row = screen.getByRole('rowheader', { name: /Конкурент А/ });
  expect(row.querySelector('svg line')?.getAttribute('stroke-dasharray')).toBeTruthy();

  await fireEvent.change(screen.getByLabelText('Метрика конкурентов'), {
    target: { value: 'share_of_voice' },
  });
  await fireEvent.input(screen.getByRole('slider'), { target: { value: '0' } });
  expect(screen.getAllByText(/^35\s*%$/).length).toBeGreaterThan(1);
  await fireEvent.click(screen.getByRole('checkbox', { name: 'Показать на графике: Конкурент А' }));
  expect(screen.getAllByText(/^35\s*%$/)).toHaveLength(1);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('has an independent error, retry and empty state', async () => {
  const { report, ...props } = setup();
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(json({ detail: 'Недоступно' }, 503))
    .mockResolvedValueOnce(json({ ...report, competitors: [] }));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsCompetitors, props);
  expect((await screen.findByRole('alert')).textContent).toContain('Недоступно');
  await fireEvent.click(screen.getByRole('button', { name: 'Повторить загрузку конкурентов' }));
  expect(
    await screen.findByText('В выбранной выборке нет отслеживаемых конкурентов.'),
  ).toBeTruthy();
  expect(screen.queryByRole('table')).toBeNull();
});

it('keeps the table when history is unavailable', async () => {
  const { report, ...props } = setup();
  vi.stubGlobal('fetch', async () => json(report));
  render(AnalyticsCompetitors, { ...props, timeline: null });
  expect(await screen.findByRole('table')).toBeTruthy();
  expect(
    screen.getByText('История недоступна. Проверьте раздел исторической динамики.'),
  ).toBeTruthy();
  expect(screen.queryByRole('img')).toBeNull();
});

it('aborts the request on unmount', async () => {
  const { report, ...props } = setup();
  let finish!: (value: Response) => void;
  let signal: AbortSignal | undefined;
  vi.stubGlobal('fetch', (_url: string, init: RequestInit) => {
    signal = init.signal ?? undefined;
    return new Promise<Response>((resolve) => (finish = resolve));
  });
  const view = render(AnalyticsCompetitors, props);
  await waitFor(() => expect(signal).toBeDefined());
  view.unmount();
  expect(signal?.aborted).toBe(true);
  finish(json(report));
  await Promise.resolve();
  expect(screen.queryByRole('table')).toBeNull();
});

it('pins competitors to the applied Dashboard filters and discards a late previous response', async () => {
  const { report } = setup();
  let finish!: (value: Response) => void;
  let oldSignal: AbortSignal | undefined;
  let overviewCalls = 0;
  const fetcher = vi.fn((url: string, init: RequestInit) => {
    if (url.includes('/analytics/dashboard'))
      return Promise.resolve(json({ detail: 'Not Found' }, 404));
    const overview = overviewFixture();
    overview.filters.complete_only = false;
    if (url.includes('/analytics/overview')) overviewCalls += 1;
    const filtered = overviewCalls > 1;
    if (url.includes('/analytics/series')) {
      return Promise.resolve(json({ project_id: 'p1', items: [] }));
    }
    if (url.includes('/analytics/models'))
      return Promise.resolve(json({ ...overview, models: [] }));
    if (url.includes('/analytics/prompts')) {
      return Promise.resolve(json({ ...overview, prompts: [], groups: [] }));
    }
    if (url.includes('/analytics/sources') || url.includes('/analytics/search')) {
      overview.filters.include_sources = url.includes('/analytics/sources');
      return Promise.resolve(json({ ...overview, sources: [], search: [] }));
    }
    if (url.includes('/analytics/timeline')) {
      const timeline = timelineFixture(overview);
      for (const point of timeline.timeline) point.competitors = [rival];
      return Promise.resolve(json(timeline));
    }
    if (url.includes('/analytics/competitors')) {
      if (!filtered) {
        oldSignal = init.signal ?? undefined;
        return new Promise<Response>((resolve) => (finish = resolve));
      }
      return Promise.resolve(json({ ...overview, competitors: [rival] }));
    }
    return Promise.resolve(json(overview));
  });
  vi.stubGlobal('fetch', fetcher);
  const project = { id: 'p1', name: 'Проект', brand: 'Наш бренд' };
  const onSearch = vi.fn();
  const view = render(AnalyticsDashboard, { project, search: '', onSearch });
  await waitFor(() => expect(finish).toBeDefined());
  await view.rerender({ project, search: '?group=A', onSearch });
  const table = await screen.findByRole('table', { name: 'Сравнение брендов' });
  expect(oldSignal?.aborted).toBe(true);
  finish(json(report));
  await Promise.resolve();
  expect(within(table).getByRole('rowheader', { name: /Конкурент А/ })).toBeTruthy();
  expect(within(table).queryByRole('rowheader', { name: /Конкурент Б/ })).toBeNull();
  expect(fetcher.mock.calls.filter(([url]) => url.includes('/analytics/timeline'))).toHaveLength(2);
  expect(fetcher.mock.calls.filter(([url]) => url.includes('/analytics/competitors'))).toHaveLength(
    2,
  );
  expect(
    fetcher.mock.calls.some(
      ([url]) =>
        url.includes('/analytics/competitors?') &&
        url.includes('complete_only=false') &&
        url.includes('series_key=series'),
    ),
  ).toBe(true);
});
