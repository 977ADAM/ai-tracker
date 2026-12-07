// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsDashboard from './AnalyticsDashboard.svelte';
import { dashboardFixture, overviewFixture, timelineFixture } from '$lib/analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
const project = { id: 'p1', name: 'Pizza', brand: 'Pizza' };
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const isTimeline = (url: string) => url.includes('/analytics/timeline');
const optionsResponse = (url: string) => {
  if (url.includes('/analytics/dashboard')) return json({ detail: 'Not Found' }, 404);
  if (url.includes('/analytics/series'))
    return json({
      project_id: 'p1',
      items: [
        {
          series_key: 'series',
          measurement_count: 3,
          completed_count: 2,
          first_created_at: '2026-11-01',
          last_created_at: '2026-11-30',
          last_completed_at: '2026-11-30',
        },
      ],
    });
  if (url.includes('/analytics/models')) return json({ ...overviewFixture(), models: [] });
  if (url.includes('/analytics/prompts'))
    return json({ ...overviewFixture(), prompts: [], groups: [] });
  if (url.includes('/analytics/competitors')) {
    const overview = overviewFixture();
    overview.filters.complete_only = !url.includes('complete_only=false');
    return json({ ...overview, competitors: [] });
  }
  if (url.includes('/analytics/sources') || url.includes('/analytics/search')) {
    const overview = overviewFixture();
    overview.filters.complete_only = !url.includes('complete_only=false');
    overview.filters.include_sources = url.includes('/analytics/sources');
    return json({ ...overview, sources: [], search: [] });
  }
  return null;
};
const isReport = (url: string) => url.includes('/analytics/overview') || isTimeline(url);
const refresh = () => screen.getByRole('button', { name: 'Обновить отчёт' }) as HTMLButtonElement;
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('renders loading, real metrics, period, and base-aware navigation', async () => {
  let finish!: (response: Response) => void;
  const fetcher = vi.fn((url: string) =>
    optionsResponse(url)
      ? Promise.resolve(optionsResponse(url)!)
      : isTimeline(url)
        ? Promise.resolve(json(timelineFixture()))
        : new Promise<Response>((resolve) => (finish = resolve)),
  );
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  expect(screen.getByRole('status').textContent).toContain('Загрузка аналитики');
  expect(refresh().disabled).toBe(true);
  expect(screen.getByRole('link', { name: 'Замеры' }).getAttribute('href')).toBe(
    '/clustering/tracker/projects/p1/measurements',
  );
  await waitFor(() => expect(finish).toBeDefined());
  finish(json(overviewFixture()));
  const cards = await screen.findByRole('region', { name: 'Ключевые показатели' });
  expect(within(cards).getAllByRole('article')).toHaveLength(8);
  const sections = within(screen.getByRole('navigation', { name: 'Разделы отчёта' }));
  for (const link of sections.getAllByRole('link')) {
    const id = link.getAttribute('href')?.slice(1) ?? '';
    expect(document.getElementById(id)).toBeTruthy();
  }

  expect(within(cards).getByText(/65\s*%/)).toBeTruthy();
  expect(screen.getByText('2026-11-01 — 2026-11-30, UTC')).toBeTruthy();
  expect(refresh().disabled).toBe(false);
  await screen.findByRole('img', { name: /График:/ });
  expect(fetcher.mock.calls.filter(([url]) => isReport(url))).toHaveLength(2);
});

it('shows an API error and retries successfully', async () => {
  let calls = 0;
  const fetcher = vi.fn((url: string) =>
    Promise.resolve(
      optionsResponse(url) ??
        (isTimeline(url)
          ? json(timelineFixture())
          : ++calls === 1
            ? json({ detail: 'Хранилище недоступно' }, 503)
            : json(overviewFixture())),
    ),
  );
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  expect((await screen.findByRole('alert')).textContent).toContain('Хранилище недоступно');
  expect(screen.queryByRole('region', { name: 'Ключевые показатели' })).toBeNull();
  await fireEvent.click(screen.getByRole('button', { name: 'Повторить запрос' }));
  expect(await screen.findByRole('region', { name: 'Ключевые показатели' })).toBeTruthy();
  await screen.findByRole('img', { name: /График:/ });
  expect(screen.queryByRole('alert')).toBeNull();
  expect(fetcher.mock.calls.filter(([url]) => isReport(url))).toHaveLength(3);
});

it('shows an empty state instead of fabricated metrics', async () => {
  const report = overviewFixture();
  report.measurements = {
    total: 1,
    included: 0,
    excluded: 1,
    excluded_incomplete: 1,
    excluded_sample: 0,
  };
  report.warnings = ['incomplete_measurements_excluded', 'no_measurements'];
  vi.stubGlobal('fetch', async (url: string) => optionsResponse(url) ?? json(report));
  render(AnalyticsDashboard, { project });
  expect(await screen.findByRole('heading', { name: 'Нет данных для аналитики' })).toBeTruthy();
  expect(screen.getByText('Неполные замеры исключены из расчёта.')).toBeTruthy();
  expect(screen.queryByRole('region', { name: 'Ключевые показатели' })).toBeNull();
});

it('refreshes without creating a measurement or keeping stale KPIs', async () => {
  let finish!: (response: Response) => void;
  let current = overviewFixture();
  let overviewCalls = 0;
  const fetcher = vi.fn((url: string, options: RequestInit) => {
    expect(options.method).toBe('GET');
    const optionsResult = optionsResponse(url);
    if (optionsResult) return Promise.resolve(optionsResult);
    if (isTimeline(url)) return Promise.resolve(json(timelineFixture(current)));
    if (++overviewCalls === 1) return Promise.resolve(json(current));
    return new Promise<Response>((resolve) => (finish = resolve));
  });
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  await screen.findByRole('img', { name: /График:/ });
  await fireEvent.click(refresh());
  expect(refresh().disabled).toBe(true);
  expect(screen.queryByRole('region', { name: 'Ключевые показатели' })).toBeNull();
  const updated = overviewFixture();
  updated.metrics.visibility = 0;
  current = updated;
  await waitFor(() => expect(finish).toBeDefined());
  finish(json(updated));
  const heading = await screen.findByRole('heading', { name: 'Видимость бренда (AI Visibility)' });
  expect(within(heading.closest('article')!).getByText(/^0\s*%$/)).toBeTruthy();
  await screen.findByRole('img', { name: /График:/ });
  expect(fetcher.mock.calls.filter(([url]) => isReport(url))).toHaveLength(4);
  expect(fetcher.mock.calls.filter(([url]) => isTimeline(url))).toHaveLength(2);
  for (const [url, options] of fetcher.mock.calls.filter(([url]) => isReport(url))) {
    expect(url).toMatch(
      /^\/clustering\/tracker\/api\/v1\/projects\/p1\/analytics\/(overview|timeline\?)/,
    );
    expect(options.method).toBe('GET');
  }
});

it('displays zero coverage separately from unavailable visibility and partial expenses', async () => {
  const report = overviewFixture();
  report.metrics.successful_answers = 0;
  report.metrics.brand_mentions = 0;
  report.metrics.visibility = null;
  report.metrics.coverage = 0;
  report.cost = { ...report.cost!, status: 'partial', cost_usd: null, cost_per_mention_usd: null };
  report.warnings = ['ledger_cost_incomplete'];
  vi.stubGlobal(
    'fetch',
    async (url: string) =>
      optionsResponse(url) ?? json(isTimeline(url) ? timelineFixture(report) : report),
  );
  render(AnalyticsDashboard, { project });
  const cards = await screen.findByRole('region', { name: 'Ключевые показатели' });
  const visibility = within(cards).getByRole('heading', {
    name: 'Видимость бренда (AI Visibility)',
  });
  const coverage = within(cards).getByRole('heading', { name: 'Покрытие (Coverage)' });
  expect(within(visibility.closest('article')!).getByText('—')).toBeTruthy();
  expect(within(coverage.closest('article')!).getByText(/^0\s*%$/)).toBeTruthy();
  expect(within(cards).getByText(/Известная часть:/)).toBeTruthy();
  expect(screen.getByText('Финансовый журнал содержит неполные данные.')).toBeTruthy();
});

it('keeps overview KPIs visible if timeline loading fails', async () => {
  vi.stubGlobal(
    'fetch',
    async (url: string) =>
      optionsResponse(url) ??
      (isTimeline(url) ? json({ detail: 'Динамика недоступна' }, 503) : json(overviewFixture())),
  );
  render(AnalyticsDashboard, { project });
  expect((await screen.findByRole('alert')).textContent).toContain('Динамика недоступна');
  expect(screen.getByRole('region', { name: 'Ключевые показатели' })).toBeTruthy();
});

it('applies URL filters and ignores a late response from an aborted request', async () => {
  let finish!: (response: Response) => void;
  let firstSignal: AbortSignal | undefined;
  let overviewCalls = 0;
  const fetcher = vi.fn((url: string, init: RequestInit) => {
    const options = optionsResponse(url);
    if (options) return Promise.resolve(options);
    if (isTimeline(url)) return Promise.resolve(json(timelineFixture()));
    if (++overviewCalls === 1) {
      firstSignal = init.signal ?? undefined;
      return new Promise<Response>((resolve) => (finish = resolve));
    }
    const current = overviewFixture();
    current.metrics.visibility = 0;
    current.filters.complete_only = false;
    return Promise.resolve(json(current));
  });
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  await waitFor(() => expect(finish).toBeDefined());
  await fireEvent.click(screen.getByRole('button', { name: 'Выбрать период' }));
  await fireEvent.click(screen.getByRole('button', { name: '7 дней' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  const cards = await screen.findByRole('region', { name: 'Ключевые показатели' });
  expect(firstSignal?.aborted).toBe(true);
  finish(json(overviewFixture()));
  await Promise.resolve();
  expect(within(cards).getByText(/^0\s*%$/)).toBeTruthy();
  expect(within(cards).queryByText(/65\s*%/)).toBeNull();
  expect(
    fetcher.mock.calls.some(([url]) => isTimeline(url) && url.includes('complete_only=false')),
  ).toBe(true);
});

it('restores a shared URL and handles navigation back to unfiltered analytics', async () => {
  const fetcher = vi.fn(
    async (url: string) =>
      optionsResponse(url) ?? json(isTimeline(url) ? timelineFixture() : overviewFixture()),
  );
  vi.stubGlobal('fetch', fetcher);
  const onSearch = vi.fn();
  const result = render(AnalyticsDashboard, { project, search: '?group=A+%26+B', onSearch });
  await screen.findByRole('region', { name: 'Ключевые показатели' });
  expect(fetcher.mock.calls.some(([url]) => url.includes('/overview?group=A+%26+B'))).toBe(true);
  await fireEvent.click(screen.getByRole('button', { name: 'Дополнительные фильтры' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Сбросить фильтры' }));
  expect(onSearch).toHaveBeenCalledWith('');
  await result.rerender({ project, search: '', onSearch });
  await waitFor(() =>
    expect(fetcher.mock.calls.some(([url]) => url.includes('/overview'))).toBe(true),
  );
});

it('does not request a report for an invalid URL, but allows reset', async () => {
  const fetcher = vi.fn(async (url: string) => optionsResponse(url) ?? json(overviewFixture()));
  vi.stubGlobal('fetch', fetcher);
  const onSearch = vi.fn();
  render(AnalyticsDashboard, { project, search: '?start_date=2026-11-01', onSearch });
  expect((await screen.findByRole('alert')).textContent).toContain('Укажите обе даты');
  expect(fetcher.mock.calls.some(([url]) => isReport(url))).toBe(false);
  await fireEvent.click(screen.getByRole('button', { name: 'Дополнительные фильтры' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Сбросить фильтры' }));
  expect(onSearch).toHaveBeenCalledWith('');
});

it('loads every dashboard section with one GET and refreshes the entire snapshot', async () => {
  let current = dashboardFixture();
  const fetcher = vi.fn(async (url: string, init: RequestInit) => {
    expect(url).toContain('/analytics/dashboard');
    expect(init.method).toBe('GET');
    return json(current);
  });
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  await screen.findByRole('img', { name: /График:/ });
  await screen.findByRole('region', { name: 'Источники цитирования' });
  await screen.findByRole('region', { name: 'Аналитика промптов' });
  expect(fetcher.mock.calls).toHaveLength(1);
  expect(fetcher.mock.calls[0][0]).toContain('/analytics/dashboard');
  expect(fetcher.mock.calls[0][1].method).toBe('GET');
  const changed = overviewFixture();
  changed.metrics.visibility = 0;
  current = dashboardFixture(changed);
  await fireEvent.click(refresh());
  const cards = await screen.findByRole('region', { name: 'Ключевые показатели' });
  expect(within(cards).getByText(/^0\s*%$/)).toBeTruthy();
  await screen.findByRole('img', { name: /График:/ });
  expect(fetcher.mock.calls).toHaveLength(2);
});

it('cancels the previous bundled request and never renders its late response', async () => {
  let finish!: (response: Response) => void;
  let firstSignal: AbortSignal | undefined;
  let calls = 0;
  const fetcher = vi.fn((url: string, init: RequestInit) => {
    if (++calls === 1) {
      firstSignal = init.signal ?? undefined;
      return new Promise<Response>((resolve) => (finish = resolve));
    }
    const current = overviewFixture();
    current.metrics.visibility = 0;
    current.filters.complete_only = false;
    return Promise.resolve(json(dashboardFixture(current)));
  });
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  await waitFor(() => expect(finish).toBeDefined());
  await fireEvent.click(screen.getByRole('button', { name: 'Выбрать период' }));
  await fireEvent.click(screen.getByRole('button', { name: '7 дней' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  const cards = await screen.findByRole('region', { name: 'Ключевые показатели' });
  expect(firstSignal?.aborted).toBe(true);
  finish(json(dashboardFixture()));
  await screen.findByRole('img', { name: /График:/ });
  expect(within(cards).getByText(/^0\s*%$/)).toBeTruthy();
  expect(fetcher.mock.calls).toHaveLength(2);
});

it('toggles historical chart without removing competitors or refetching', async () => {
  const fetcher = vi.fn(async () => json(dashboardFixture()));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  await screen.findByRole('region', { name: 'Историческая динамика' });
  const calls = fetcher.mock.calls.length;
  await fireEvent.click(screen.getByRole('button', { name: 'Скрыть график' }));
  expect(screen.queryByRole('region', { name: 'Историческая динамика' })).toBeNull();
  expect(screen.getByRole('link', { name: 'Конкуренты' })).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', { name: 'Показать график' }));
  expect(screen.getByRole('region', { name: 'Историческая динамика' })).toBeTruthy();
  expect(fetcher.mock.calls.length).toBe(calls);
});
