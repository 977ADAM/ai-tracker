// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsDashboard from './AnalyticsDashboard.svelte';
import { overviewFixture } from '$lib/analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
const project = { id: 'p1', name: 'Pizza', brand: 'Pizza' };
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const refresh = () => screen.getByRole('button', { name: 'Обновить отчёт' }) as HTMLButtonElement;
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('renders loading, real metrics, period, and base-aware navigation', async () => {
  let finish!: (response: Response) => void;
  const fetcher = vi.fn(() => new Promise<Response>((resolve) => (finish = resolve)));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  expect(screen.getByRole('status').textContent).toContain('Загрузка аналитики');
  expect(refresh().disabled).toBe(true);
  expect(screen.getByRole('link', { name: 'Замеры' }).getAttribute('href')).toBe('/clustering/tracker/projects/p1');
  expect(screen.getByRole('link', { name: 'Настройки' }).getAttribute('href')).toBe('/clustering/tracker/projects/p1/settings');
  finish(json(overviewFixture()));
  const cards = await screen.findByRole('region', { name: 'Ключевые показатели' });
  expect(within(cards).getAllByRole('article')).toHaveLength(8);
  expect(within(cards).getByText(/65\s*%/)).toBeTruthy();
  expect(screen.getByText('2026-11-01 — 2026-11-30, UTC')).toBeTruthy();
  expect(refresh().disabled).toBe(false);
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('shows an API error and retries successfully', async () => {
  const fetcher = vi.fn()
    .mockResolvedValueOnce(json({ detail: 'Хранилище недоступно' }, 503))
    .mockResolvedValueOnce(json(overviewFixture()));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  expect((await screen.findByRole('alert')).textContent).toContain('Хранилище недоступно');
  expect(screen.queryByRole('region', { name: 'Ключевые показатели' })).toBeNull();
  await fireEvent.click(screen.getByRole('button', { name: 'Повторить запрос' }));
  expect(await screen.findByRole('region', { name: 'Ключевые показатели' })).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it('shows an empty state instead of fabricated metrics', async () => {
  const report = overviewFixture();
  report.measurements = { total: 1, included: 0, excluded: 1, excluded_incomplete: 1, excluded_sample: 0 };
  report.warnings = ['incomplete_measurements_excluded', 'no_measurements'];
  vi.stubGlobal('fetch', async () => json(report));
  render(AnalyticsDashboard, { project });
  expect(await screen.findByRole('heading', { name: 'Нет данных для аналитики' })).toBeTruthy();
  expect(screen.getByText('Неполные замеры исключены из расчёта.')).toBeTruthy();
  expect(screen.queryByRole('region', { name: 'Ключевые показатели' })).toBeNull();
});

it('refreshes without creating a measurement or keeping stale KPIs', async () => {
  let finish!: (response: Response) => void;
  const fetcher = vi.fn()
    .mockResolvedValueOnce(json(overviewFixture()))
    .mockImplementationOnce(() => new Promise<Response>((resolve) => (finish = resolve)));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsDashboard, { project });
  await screen.findByRole('region', { name: 'Ключевые показатели' });
  await fireEvent.click(refresh());
  expect(refresh().disabled).toBe(true);
  expect(screen.queryByRole('region', { name: 'Ключевые показатели' })).toBeNull();
  const updated = overviewFixture();
  updated.metrics.visibility = 0;
  finish(json(updated));
  const heading = await screen.findByRole('heading', { name: 'Видимость бренда (AI Visibility)' });
  expect(within(heading.closest('article')!).getByText(/^0\s*%$/)).toBeTruthy();
  expect(fetcher).toHaveBeenCalledTimes(2);
  for (const [url, options] of fetcher.mock.calls) {
    expect(url).toBe('/clustering/tracker/api/projects/p1/analytics/overview');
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
  vi.stubGlobal('fetch', async () => json(report));
  render(AnalyticsDashboard, { project });
  const cards = await screen.findByRole('region', { name: 'Ключевые показатели' });
  const visibility = within(cards).getByRole('heading', { name: 'Видимость бренда (AI Visibility)' });
  const coverage = within(cards).getByRole('heading', { name: 'Покрытие (Coverage)' });
  expect(within(visibility.closest('article')!).getByText('—')).toBeTruthy();
  expect(within(coverage.closest('article')!).getByText(/^0\s*%$/)).toBeTruthy();
  expect(within(cards).getByText(/Известная часть:/)).toBeTruthy();
  expect(screen.getByText('Финансовый журнал содержит неполные данные.')).toBeTruthy();
});
