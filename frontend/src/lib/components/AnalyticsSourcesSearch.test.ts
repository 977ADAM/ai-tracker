// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsSourcesSearch from './AnalyticsSourcesSearch.svelte';
import AnalyticsDashboard from './AnalyticsDashboard.svelte';
import { overviewFixture, timelineFixture } from '$lib/analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const domains = Array.from({ length: 30 }, (_, i) => ({
  domain: `site${i + 1}.ru`,
  answers: 4,
  citations: i + 4,
}));
const search = [
  {
    brand: 'Проект',
    site_url: 'https://own.ru',
    is_project_site: true,
    successful: 10,
    found: 5,
    visibility: 0.5,
    average_position: 2,
  },
  {
    brand: 'Другой',
    site_url: 'https://other.ru',
    is_project_site: false,
    successful: 10,
    found: 0,
    visibility: 0,
    average_position: null,
  },
];
function setup() {
  const overview = overviewFixture();
  overview.metrics.citation = { successes: 3, denominator: 10, share: 0.3 };
  return overview;
}
const sourceReport = (overview = setup(), sources = domains) => ({
  ...overview,
  filters: { ...overview.filters, include_sources: true },
  sources,
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('renders all domains with local pagination, search, frequency and sortable columns', async () => {
  const overview = setup();
  const fetcher = vi.fn(async (url: string) =>
    json(url.includes('/sources?') ? sourceReport(overview) : { ...overview, search }),
  );
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsSourcesSearch, { overview });
  const table = await screen.findByRole('table', { name: 'Рейтинг источников' });
  expect(within(table).getAllByRole('row')).toHaveLength(26);
  expect(within(table).getAllByRole('rowheader')[0].textContent).toBe('site30.ru');
  expect(within(table).getAllByText(/40\s*%/)).toHaveLength(25);
  await fireEvent.click(screen.getByRole('button', { name: 'Далее' }));
  expect(within(table).getAllByRole('row')).toHaveLength(6);
  await fireEvent.input(screen.getByRole('searchbox', { name: 'Поиск домена' }), {
    target: { value: 'SITE1.RU' },
  });
  expect(within(table).getAllByRole('rowheader')).toHaveLength(1);
  expect(within(table).getByRole('rowheader', { name: 'site1.ru' })).toBeTruthy();
  await fireEvent.input(screen.getByRole('searchbox'), { target: { value: '' } });
  await fireEvent.click(within(table).getByRole('button', { name: 'Домен' }));
  expect(within(table).getAllByRole('rowheader')[0].textContent).toBe('site1.ru');
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it('shows actual Yandex visibility, project site, missing rank and model-filter notice', async () => {
  const overview = setup();
  overview.filters.model_key = 'model';
  vi.stubGlobal('fetch', async (url: string) =>
    json(url.includes('/sources?') ? sourceReport(overview, []) : { ...overview, search }),
  );
  render(AnalyticsSourcesSearch, { overview });
  const table = await screen.findByRole('table', { name: 'Видимость сайтов в Яндексе' });
  expect(within(table).getByRole('rowheader', { name: /Проект \(проект\)/ })).toBeTruthy();
  expect(within(table).getByText(/50\s*%/)).toBeTruthy();
  expect(within(table).getByText(/^0\s*%$/)).toBeTruthy();
  expect(within(table).getByText('—')).toBeTruthy();
  expect(screen.getByText(/не фильтрует запросы Яндекса/)).toBeTruthy();
  await fireEvent.click(within(table).getByRole('button', { name: 'Средняя позиция' }));
  expect(within(table).getAllByRole('rowheader')[0].textContent).toContain('Проект');
});

it('keeps Yandex visible when sources fail and retries only the failed endpoint', async () => {
  const overview = setup();
  let calls = 0;
  const fetcher = vi.fn(async (url: string) =>
    url.includes('/sources?')
      ? ++calls === 1
        ? json({ detail: 'Источники недоступны' }, 503)
        : json(sourceReport(overview, []))
      : json({ ...overview, search }),
  );
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsSourcesSearch, { overview });
  expect(await screen.findByRole('table', { name: 'Видимость сайтов в Яндексе' })).toBeTruthy();
  expect((await screen.findByRole('alert')).textContent).toContain('Источники недоступны');
  await fireEvent.click(screen.getByRole('button', { name: 'Повторить загрузку источников' }));
  expect(await screen.findByText('В выбранной выборке нет внешних цитирований.')).toBeTruthy();
  expect(fetcher.mock.calls.filter(([url]) => url.includes('/search?'))).toHaveLength(1);
});

it('distinguishes no web-search answers and no saved Yandex data', async () => {
  const overview = overviewFixture();
  vi.stubGlobal('fetch', async (url: string) =>
    json(url.includes('/sources?') ? sourceReport(overview, []) : { ...overview, search: [] }),
  );
  render(AnalyticsSourcesSearch, { overview });
  expect(await screen.findByText('Нет ответов с завершённым веб-поиском.')).toBeTruthy();
  expect(
    await screen.findByText('Нет сохранённых данных выдачи Яндекса в выбранной выборке.'),
  ).toBeTruthy();
});

it('aborts both pending requests when dashboard filters change, ignoring late responses', async () => {
  const project = { id: 'p1', name: 'Проект', brand: 'Бренд' };
  const onSearch = vi.fn();
  const old: { signal: AbortSignal; finish: (value: Response) => void; endpoint: string }[] = [];
  let overviewCalls = 0;
  const fetcher = vi.fn((url: string, init: RequestInit) => {
    if (url.includes('/analytics/dashboard'))
      return Promise.resolve(json({ detail: 'Not Found' }, 404));
    const overview = setup();
    overview.filters.complete_only = false;
    if (url.includes('/analytics/overview')) overviewCalls += 1;
    const filtered = overviewCalls > 1;
    if (url.includes('/analytics/series'))
      return Promise.resolve(json({ project_id: 'p1', items: [] }));
    if (url.includes('/analytics/models'))
      return Promise.resolve(json({ ...overview, models: [] }));
    if (url.includes('/analytics/prompts'))
      return Promise.resolve(json({ ...overview, prompts: [], groups: [] }));
    if (url.includes('/analytics/timeline'))
      return Promise.resolve(json(timelineFixture(overview)));
    if (url.includes('/analytics/competitors'))
      return Promise.resolve(json({ ...overview, competitors: [] }));
    if (url.includes('/analytics/sources') || url.includes('/analytics/search')) {
      const endpoint = url.includes('/sources?') ? 'sources' : 'search';
      if (!filtered)
        return new Promise<Response>((finish) =>
          old.push({ signal: init.signal!, finish, endpoint }),
        );
      return Promise.resolve(
        json(
          endpoint === 'sources'
            ? sourceReport(overview, [{ domain: 'new.ru', answers: 1, citations: 1 }])
            : { ...overview, search },
        ),
      );
    }
    return Promise.resolve(json(overview));
  });
  vi.stubGlobal('fetch', fetcher);
  const view = render(AnalyticsDashboard, { project, search: '', onSearch });
  await waitFor(() => expect(old).toHaveLength(2));
  await view.rerender({ project, search: '?group=A', onSearch });
  expect(await screen.findByRole('rowheader', { name: 'new.ru' })).toBeTruthy();
  expect(old.every(({ signal }) => signal.aborted)).toBe(true);
  for (const item of old)
    item.finish(json(item.endpoint === 'sources' ? sourceReport() : { ...setup(), search: [] }));
  await Promise.resolve();
  expect(screen.queryByRole('rowheader', { name: 'site30.ru' })).toBeNull();
  expect(await screen.findByRole('table', { name: 'Видимость сайтов в Яндексе' })).toBeTruthy();
  expect(
    fetcher.mock.calls.filter(([url]) => url.includes('/sources?') || url.includes('/search?')),
  ).toHaveLength(4);
});
