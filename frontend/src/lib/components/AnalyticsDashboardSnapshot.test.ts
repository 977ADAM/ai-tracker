// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsDashboard from './AnalyticsDashboard.svelte';
import { dashboardFixture, overviewFixture } from '$lib/analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function snapshot(label: string, completeOnly: boolean) {
  const overview = overviewFixture();
  overview.filters.complete_only = completeOnly;
  overview.metrics.citation = { successes: 2, denominator: 10, share: 0.2 };
  const bundle = dashboardFixture(overview);
  bundle.competitors = [
    {
      brand: `Конкурент ${label}`,
      site_url: '',
      successful_answers: 20,
      brand_mentions: 10,
      visibility: 0.5,
      share_of_voice: 0.25,
      competitive_gap_pp: 15,
    },
  ];
  for (const point of bundle.timeline) point.competitors = bundle.competitors;
  bundle.sources = [{ domain: `${label}.example`, answers: 2, citations: 2 }];
  bundle.prompts = [
    {
      text: `Запрос ${label}`,
      group: null,
      category: null,
      planned_answers: 20,
      successful_answers: 20,
      brand_mentions: 10,
      visibility: 0.5,
      coverage: 1,
      sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 10 },
      positive_sentiment: null,
    },
  ];
  return bundle;
}

const json = (value: unknown) => new Response(JSON.stringify(value));

it('keeps every section on the latest bundled snapshot after a filter change', async () => {
  let finish!: (value: Response) => void;
  let firstSignal: AbortSignal | undefined;
  const fetcher = vi.fn((url: string, init: RequestInit) => {
    expect(url).toContain('/analytics/dashboard');
    if (!url.includes('complete_only=false')) {
      firstSignal = init.signal ?? undefined;
      return new Promise<Response>((resolve) => (finish = resolve));
    }
    return Promise.resolve(json(snapshot('new', false)));
  });
  vi.stubGlobal('fetch', fetcher);
  const project = { id: 'p1', name: 'Проект', brand: 'Бренд' };
  const onSearch = vi.fn();
  const view = render(AnalyticsDashboard, { project, search: '', onSearch });
  await waitFor(() => expect(finish).toBeDefined());
  await view.rerender({ project, search: '?complete_only=false', onSearch });

  const competitors = await screen.findByRole('table', { name: 'Сравнение брендов' });
  const sources = await screen.findByRole('table', { name: 'Рейтинг источников' });
  const prompts = await screen.findByRole('table', { name: 'Эффективность промптов' });
  expect(firstSignal?.aborted).toBe(true);
  expect(within(competitors).getByRole('rowheader', { name: /Конкурент new/ })).toBeTruthy();
  expect(within(sources).getByRole('rowheader', { name: 'new.example' })).toBeTruthy();
  expect(within(prompts).getByRole('rowheader', { name: /Запрос new/ })).toBeTruthy();

  const late = json(snapshot('old', true));
  const readLate = vi.spyOn(late, 'json');
  finish(late);
  await waitFor(() => expect(readLate).toHaveBeenCalledOnce());
  // Allow the response body and the component's asynchronous continuation to settle.
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(screen.queryByRole('rowheader', { name: /Конкурент old/ })).toBeNull();
  expect(screen.queryByRole('rowheader', { name: 'old.example' })).toBeNull();
  expect(screen.queryByRole('rowheader', { name: /Запрос old/ })).toBeNull();
  expect(screen.getByRole('rowheader', { name: /Конкурент new/ })).toBeTruthy();
  expect(screen.getByRole('rowheader', { name: 'new.example' })).toBeTruthy();
  expect(screen.getByRole('rowheader', { name: /Запрос new/ })).toBeTruthy();
  expect(fetcher).toHaveBeenCalledTimes(2);
});
