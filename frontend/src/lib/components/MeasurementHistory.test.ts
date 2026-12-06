// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import type { Measurement } from '$lib/project-types';
import MeasurementHistory from './MeasurementHistory.svelte';

afterEach(cleanup);

const progress = {
  model_done: 0,
  model_total: 1,
  sentiment_done: 0,
  sentiment_total: 0,
  search_done: 0,
  search_total: 0,
};
function measurement(id: string, status: string, visibility: number | null): Measurement {
  return {
    id,
    project_id: 'p1',
    series_key: 's1',
    status,
    incomplete: status !== 'completed',
    created_at: '2026-10-10T12:00:00Z',
    finished_at: null,
    estimate: { model_calls: 1, sentiment_calls: 0, search_calls: 0 },
    snapshot: {
      project: {
        name: 'Project',
        brand: 'Brand',
        site_url: 'https://example.com',
        competitors: [],
        queries: [],
        connection_ids: [],
        yandex_enabled: false,
        yandex_region: 213,
      },
      connections: [],
      classifier: { endpoint: '', model: '', prompt_version: '' },
      yandex: null,
      metric_version: '1',
    },
    progress,
    aggregates: {
      successful: visibility === null ? 0 : 1,
      mentioned: 0,
      visibility,
      sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 0 },
      planned: 1,
      model_errors: 0,
      search_errors: 0,
      progress,
      models: [],
      queries: [],
      competitors: [],
      sources: [],
      search: [],
    },
    comparison: {
      visibility_delta: null,
      mentioned_delta: null,
      sentiment_delta: null,
      reason: null,
    },
  };
}

it('distinguishes zero from missing visibility and keeps deletion separate from selection', async () => {
  const completed = measurement('m1', 'completed', 0);
  const running = measurement('m2', 'running', null);
  const onChoose = vi.fn();
  const onDelete = vi.fn();
  const onMore = vi.fn();
  render(MeasurementHistory, {
    history: [running, completed],
    selectedId: running.id,
    hasMore: true,
    onChoose,
    onDelete,
    onMore,
  });
  const rows = screen.getAllByRole('listitem');
  expect(within(rows[0]).getByText('—')).toBeTruthy();
  expect(within(rows[1]).getByText('0%')).toBeTruthy();
  expect(within(rows[0]).getByRole('button', { pressed: true })).toBeTruthy();
  expect(within(rows[0]).queryByRole('button', { name: 'Удалить замер' })).toBeNull();
  await fireEvent.click(within(rows[1]).getByRole('button', { pressed: false }));
  expect(onChoose).toHaveBeenCalledWith(completed);
  await fireEvent.click(screen.getByRole('button', { name: 'Удалить замер' }));
  expect(onDelete).toHaveBeenCalledWith(completed.id);
  expect(onChoose).toHaveBeenCalledTimes(1);
  await fireEvent.click(screen.getByRole('button', { name: 'Показать ещё' }));
  expect(onMore).toHaveBeenCalledTimes(1);
});

it('shows an empty state and disables pagination while loading', () => {
  render(MeasurementHistory, {
    history: [],
    selectedId: null,
    hasMore: true,
    loading: true,
    onChoose: vi.fn(),
    onDelete: vi.fn(),
    onMore: vi.fn(),
  });
  expect(screen.getByText('Замеров пока нет.')).toBeTruthy();
  expect((screen.getByRole('button', { name: 'Показать ещё' }) as HTMLButtonElement).disabled).toBe(
    true,
  );
});
