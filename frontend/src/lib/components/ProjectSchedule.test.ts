// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import ProjectSchedule from './ProjectSchedule.svelte';
import type { ScheduleResponse } from '$lib/project-types';

vi.mock('$app/paths', () => ({ base: '/tracker' }));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const endpoint = '/tracker/api/v1/projects/p1/schedule';
const saved: ScheduleResponse = {
  revision: 1,
  scheduler_enabled: false,
  schedule: {
    enabled: false,
    frequency: 'weekly',
    timezone: 'UTC',
    time: '09:00',
    weekdays: [1],
    next_run_at: null,
  },
};
function respond(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), { status });
}
async function open() {
  render(ProjectSchedule, { projectId: 'p1' });
  await screen.findByText(/Только ручные запуски/);
  await fireEvent.click(screen.getByRole('button', { name: 'Настроить расписание' }));
}

it('loads a saved rule, previews only the active frequency, and saves the pinned revision', async () => {
  const requests: { method: string; path: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    const method = init.method ?? 'GET';
    const body = init.body ? JSON.parse(String(init.body)) : null;
    requests.push({ path, method, body });
    if (path.includes('/runs?')) return respond({ items: [], cursor: null });
    if (path.endsWith('/preview')) return respond({ occurrences: ['2026-12-01T09:00:00Z'] });
    if (method === 'PUT')
      return respond({
        ...saved,
        revision: 2,
        schedule: { ...body.schedule, next_run_at: '2026-12-01T09:00:00Z' },
      });
    return respond(saved);
  });
  await open();
  expect(screen.getByText(/Общий планировщик отключён/)).toBeTruthy();
  await fireEvent.click(screen.getByLabelText('Автоматические запуски'));
  await fireEvent.change(screen.getByLabelText('Периодичность'), { target: { value: 'daily' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Предпросмотр 5 запусков' }));
  await screen.findByText('Ближайшие запланированные даты');
  const schedule = { enabled: true, frequency: 'daily', timezone: 'UTC', time: '09:00' };
  expect(requests.find((r) => r.path.endsWith('/preview'))?.body).toEqual({ schedule, count: 5 });
  await fireEvent.click(screen.getByRole('button', { name: 'Сохранить расписание' }));
  await screen.findByText(/Автоматические запуски включены/);
  expect(requests.find((r) => r.method === 'PUT')).toEqual({
    path: endpoint,
    method: 'PUT',
    body: { expected_revision: 1, schedule },
  });
  expect(screen.queryByText('Ближайшие запланированные даты')).toBeNull();
});

it('preserves the draft on 409 and requires an explicit reload before a new save', async () => {
  let revision = 1;
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (path.includes('/runs?')) return respond({ items: [], cursor: null });
    if (init.method === 'PUT') {
      revision = 2;
      return respond({ detail: 'conflict' }, 409);
    }
    return respond({ ...saved, revision });
  });
  await open();
  await fireEvent.input(screen.getByLabelText('Время запуска'), { target: { value: '14:30' } });
  const save = screen.getByRole('button', { name: 'Сохранить расписание' }) as HTMLButtonElement;
  await fireEvent.click(save);
  expect((await screen.findByRole('alert')).textContent).toContain('Ваши правки сохранены');
  expect((screen.getByLabelText('Время запуска') as HTMLInputElement).value).toBe('14:30');
  expect(save.disabled).toBe(true);
  await fireEvent.click(screen.getByRole('button', { name: /Загрузить актуальные настройки/ }));
  await waitFor(() =>
    expect((screen.getByLabelText('Время запуска') as HTMLInputElement).value).toBe('09:00'),
  );
  expect(screen.queryByRole('alert')).toBeNull();
});

it('paginates automatic run history and labels skipped events', async () => {
  const run = {
    scheduled_for: '2026-12-01T09:00:00Z',
    decided_at: '2026-12-01T09:00:01Z',
    schedule_revision: 1,
    outcome: 'skipped_missed',
    measurement_id: null,
    batch_id: null,
  };
  const fetcher = vi.fn(async (path: string) => {
    if (path.includes('cursor='))
      return respond({
        items: [{ ...run, scheduled_for: '2026-11-30T09:00:00Z', outcome: 'skipped_active' }],
        cursor: null,
      });
    if (path.includes('/runs?')) return respond({ items: [run], cursor: 'next+page' });
    return respond(saved);
  });
  vi.stubGlobal('fetch', fetcher);
  await open();
  await screen.findByText('Пропущен: время запуска прошло');
  await fireEvent.click(screen.getByRole('button', { name: 'Показать ещё запуски' }));
  await screen.findByText('Пропущен: уже есть активное выполнение');
  expect(fetcher.mock.calls.some(([path]) => path.includes('cursor=next%2Bpage'))).toBe(true);
  expect(screen.queryByRole('button', { name: 'Показать ещё запуски' })).toBeNull();
});

it('creates the first rule with revision zero and keeps automatic runs off initially', async () => {
  const fetcher = vi.fn(async (path: string, init: RequestInit) => {
    if (path.includes('/runs?')) return respond({ items: [], cursor: null });
    if (init.method === 'PUT') return respond(saved);
    return respond({ revision: 0, scheduler_enabled: false, schedule: null });
  });
  vi.stubGlobal('fetch', fetcher);
  await open();
  expect((screen.getByLabelText('Автоматические запуски') as HTMLInputElement).checked).toBe(false);
  await fireEvent.click(screen.getByRole('button', { name: 'Сохранить расписание' }));
  await waitFor(() =>
    expect(fetcher.mock.calls.some(([, init]) => init.method === 'PUT')).toBe(true),
  );
  const put = fetcher.mock.calls.find(([, init]) => init.method === 'PUT');
  expect(JSON.parse(String(put?.[1].body))).toMatchObject({
    expected_revision: 0,
    schedule: { enabled: false },
  });
});
