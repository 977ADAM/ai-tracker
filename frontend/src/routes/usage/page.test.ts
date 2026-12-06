// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import { projectRequest } from '$lib/project-client';
import { currentUtcMonth, type UsageReport, type UsageTotals } from '$lib/usage-types';
import Page from './+page.svelte';

vi.mock('$lib/project-client', () => ({ projectRequest: vi.fn() }));
const request = vi.mocked(projectRequest);
afterEach(() => {
  cleanup();
  request.mockReset();
});

const totals: UsageTotals = {
  attempts: 2,
  priced_attempts: 1,
  unknown_cost_attempts: 1,
  unpriced_attempts: 0,
  started_attempts: 0,
  reported_attempts: 1,
  partial_attempts: 0,
  unknown_usage_attempts: 1,
  cost_usd: '0.00001234',
  input_tokens: null,
  output_tokens: null,
  total_tokens: null,
  cached_tokens: null,
  cache_creation_tokens: null,
  reasoning_tokens: null,
  search_calls: '0',
};
function fixture(): UsageReport {
  const empty = { items: [], total_groups: 0 };
  return {
    query: { ...currentUtcMonth(), scope: 'all', project_id: null, measurement_id: null },
    totals,
    daily: empty,
    monthly: empty,
    projects: empty,
    models: empty,
    operations: empty,
    measurements: empty,
  };
}

it('links to all breakdowns and preserves decimal costs and unknown values', async () => {
  request.mockResolvedValue(fixture());
  render(Page);
  const nav = await screen.findByRole('navigation', { name: 'Разделы расходов' });
  const links = within(nav).getAllByRole('link');
  expect(links).toHaveLength(6);
  for (const link of links) {
    expect(document.getElementById(link.getAttribute('href')!.slice(1))).toBeTruthy();
  }
  const summary = screen.getByRole('region', { name: 'Итоги отчёта' });
  expect(within(summary).getByText('$0.00001234')).toBeTruthy();
  expect(within(summary).getByText('—', { exact: true })).toBeTruthy();
  expect(within(summary).getByText('0', { exact: true })).toBeTruthy();
  expect(request).toHaveBeenCalledWith('/api/v1/usage/report', 'POST', fixture().query);
});

it('shows a request error and allows retrying without dropping the filters', async () => {
  request.mockRejectedValueOnce(new Error('Ошибка загрузки')).mockResolvedValue(fixture());
  render(Page);
  expect((await screen.findByRole('alert')).textContent).toContain('Ошибка загрузки');
  await fireEvent.click(screen.getByRole('button', { name: 'Обновить отчёт' }));
  expect(await screen.findByRole('navigation', { name: 'Разделы расходов' })).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(request).toHaveBeenCalledTimes(2);
  expect(request.mock.calls[0]).toEqual(request.mock.calls[1]);
});
