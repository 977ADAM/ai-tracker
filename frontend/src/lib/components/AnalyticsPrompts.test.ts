// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsPrompts from './AnalyticsPrompts.svelte';
import AnalyticsDashboard from './AnalyticsDashboard.svelte';
import { overviewFixture, timelineFixture } from '$lib/analytics-test-fixture';
import type { AnalyticsOverview, AnalyticsPrompt } from '$lib/analytics-types';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const weak: AnalyticsPrompt = {
  text: 'Где купить пиццу?',
  group: 'Продажи',
  category: 'commercial',
  planned_answers: 5,
  successful_answers: 4,
  brand_mentions: 1,
  visibility: 0.25,
  coverage: 0.8,
  sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 1 },
  positive_sentiment: null,
};
const good: AnalyticsPrompt = {
  ...weak,
  text: 'Пиццерия рядом',
  brand_mentions: 3,
  visibility: 0.75,
  sentiment: { positive: 2, neutral: 1, negative: 0, unknown: 0 },
  positive_sentiment: 2 / 3,
};
const missing: AnalyticsPrompt = {
  ...weak,
  text: 'Нет ответа',
  successful_answers: 0,
  brand_mentions: 0,
  visibility: null,
  coverage: 0,
  sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 0 },
};
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const report = (overview = overviewFixture(), prompts = [good, weak, missing]) => ({
  ...overview,
  prompts,
  groups: [{ ...weak, name: 'Продажи' }],
});

it('shows actual prompt and group values, with unknown distinct from zero', async () => {
  vi.stubGlobal('fetch', async () => json(report()));
  render(AnalyticsPrompts, { overview: overviewFixture() });
  const groups = await screen.findByRole('table', { name: 'Эффективность групп' });
  expect(within(groups).getByRole('rowheader', { name: 'Продажи' })).toBeTruthy();
  const prompts = screen.getByRole('table', { name: 'Эффективность промптов' });
  expect(within(prompts).getByText('Слабый запрос')).toBeTruthy();
  const missingRow = within(prompts)
    .getByRole('rowheader', { name: /Нет ответа/ })
    .closest('tr')!;
  expect(within(missingRow).getByText(/^0\s*%$/)).toBeTruthy();
  expect(within(missingRow).getAllByText('—')).toHaveLength(2);
  expect(within(missingRow).getByText('Недостаточно данных')).toBeTruthy();
});

it('sorts, searches and changes the weak threshold without another request', async () => {
  const fetcher = vi.fn(async () => json(report()));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsPrompts, { overview: overviewFixture() });
  const table = await screen.findByRole('table', { name: 'Эффективность промптов' });
  await fireEvent.click(within(table).getByRole('button', { name: /Видимость/ }));
  expect(within(table).getAllByRole('rowheader')[0].textContent).toContain(good.text);
  await fireEvent.input(screen.getByRole('searchbox', { name: 'Поиск промптов' }), {
    target: { value: 'КУПИТЬ' },
  });
  expect(within(table).getAllByRole('rowheader')).toHaveLength(1);
  await fireEvent.input(screen.getByRole('searchbox', { name: 'Поиск промптов' }), {
    target: { value: '' },
  });
  await fireEvent.click(screen.getByRole('checkbox', { name: 'Только слабые запросы' }));
  expect(within(table).getAllByRole('rowheader')).toHaveLength(1);
  // Select by index because Svelte binds numeric option values.
  const select = screen.getByLabelText('Порог видимости') as HTMLSelectElement;
  select.selectedIndex = 0;
  await fireEvent.change(select);
  expect(screen.getByText('Нет результатов по выбранным условиям.')).toBeTruthy();
  expect(fetcher).toHaveBeenCalledTimes(1);
});

it('paginates prompts and resets pagination when searching', async () => {
  vi.stubGlobal('fetch', async () =>
    json(
      report(
        overviewFixture(),
        Array.from({ length: 30 }, (_, i) => ({ ...weak, text: `Запрос ${i + 1}` })),
      ),
    ),
  );
  render(AnalyticsPrompts, { overview: overviewFixture() });
  const table = await screen.findByRole('table', { name: 'Эффективность промптов' });
  expect(within(table).getAllByRole('rowheader')).toHaveLength(25);
  await fireEvent.click(screen.getByRole('button', { name: 'Далее' }));
  expect(within(table).getAllByRole('rowheader')).toHaveLength(5);
  await fireEvent.input(screen.getByRole('searchbox', { name: 'Поиск промптов' }), {
    target: { value: 'Запрос 1' },
  });
  expect(within(table).getAllByRole('rowheader')).toHaveLength(11);
});

it('shows an independent error, retries, and renders empty lists', async () => {
  let calls = 0;
  vi.stubGlobal('fetch', async () =>
    ++calls === 1
      ? json({ detail: 'Промпты недоступны' }, 503)
      : json({ ...report(), prompts: [], groups: [] }),
  );
  render(AnalyticsPrompts, { overview: overviewFixture() });
  expect((await screen.findByRole('alert')).textContent).toContain('Промпты недоступны');
  await fireEvent.click(screen.getByRole('button', { name: 'Повторить загрузку промптов' }));
  expect(await screen.findByText('Нет данных по промптам в выбранной выборке.')).toBeTruthy();
  expect(screen.getByText('Нет данных по группам в выбранной выборке.')).toBeTruthy();
});

it('aborts stale analytical prompt requests when dashboard filters change', async () => {
  const project = { id: 'p1', name: 'Проект', brand: 'Бренд' };
  const onSearch = vi.fn();
  const pending: { signal: AbortSignal; finish: (value: Response) => void }[] = [];
  let overviewCalls = 0;
  const fetcher = vi.fn((url: string, init: RequestInit) => {
    if (url.includes('/analytics/dashboard'))
      return Promise.resolve(json({ detail: 'Not Found' }, 404));
    const overview: AnalyticsOverview = overviewFixture();
    overview.filters.complete_only = false;
    if (url.includes('/analytics/overview')) overviewCalls += 1;
    const filtered = overviewCalls > 1;
    if (url.includes('/analytics/series'))
      return Promise.resolve(json({ project_id: 'p1', items: [] }));
    if (url.includes('/analytics/models'))
      return Promise.resolve(json({ ...overview, models: [] }));
    if (url.includes('/analytics/prompts')) {
      if (!filtered)
        return new Promise<Response>((finish) => pending.push({ signal: init.signal!, finish }));
      return Promise.resolve(json(report(overview, [{ ...weak, text: 'Новый запрос' }])));
    }
    if (url.includes('/analytics/timeline'))
      return Promise.resolve(json(timelineFixture(overview)));
    if (url.includes('/analytics/competitors'))
      return Promise.resolve(json({ ...overview, competitors: [] }));
    if (url.includes('/analytics/sources') || url.includes('/analytics/search')) {
      overview.filters.include_sources = url.includes('/analytics/sources');
      return Promise.resolve(json({ ...overview, sources: [], search: [] }));
    }
    return Promise.resolve(json(overview));
  });
  vi.stubGlobal('fetch', fetcher);
  const view = render(AnalyticsDashboard, { project, search: '', onSearch });
  await waitFor(() => expect(pending).toHaveLength(2));
  await view.rerender({ project, search: '?group=A', onSearch });
  expect(await screen.findByRole('rowheader', { name: /Новый запрос/ })).toBeTruthy();
  expect(pending.every(({ signal }) => signal.aborted)).toBe(true);
  for (const item of pending) item.finish(json(report()));
  await waitFor(() => expect(screen.queryByRole('rowheader', { name: /Где купить/ })).toBeNull());
  expect(screen.getByRole('region', { name: 'Ключевые показатели' })).toBeTruthy();
});
