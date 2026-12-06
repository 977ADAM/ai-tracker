// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsTimeline from './AnalyticsTimeline.svelte';
import { overviewFixture, timelineFixture } from '$lib/analytics-test-fixture';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
const tooltip = () => within(screen.getByRole('group', { name: 'Подсказка графика' }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('loads the pinned timeline and switches metrics and selected measurements without new requests', async () => {
  const overview = overviewFixture();
  const timeline = timelineFixture(overview);
  timeline.timeline[0].metrics.visibility = 0;
  timeline.timeline[1].metrics.visibility = 0.65;
  timeline.timeline[1].visibility_delta_pp = 65;
  const fetcher = vi.fn(async () => json(timeline));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsTimeline, { overview });
  expect(screen.getByRole('status').textContent).toContain('Загрузка динамики');
  const chart = await screen.findByRole('img', { name: /График: Видимость бренда/ });
  expect(tooltip().getByText('+65 п.п.')).toBeTruthy();
  expect(tooltip().getByText(/65\s*%/)).toBeTruthy();
  vi.spyOn(chart, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 0, 800, 240));
  await fireEvent.pointerMove(chart, { clientX: 52, pointerType: 'mouse' });
  expect(tooltip().getByText(/^0\s*%$/)).toBeTruthy();
  await fireEvent.input(screen.getByRole('slider'), { target: { value: '1' } });
  expect(tooltip().getByText(/65\s*%/)).toBeTruthy();
  await fireEvent.input(screen.getByRole('slider'), { target: { value: '0' } });
  expect(tooltip().getByText(/^0\s*%$/)).toBeTruthy();
  expect(tooltip().getByText('Первый замер в периоде.')).toBeTruthy();
  await fireEvent.change(screen.getByLabelText('Метрика графика'), {
    target: { value: 'citation_rate' },
  });
  expect(screen.getByText('Нет значений для выбранной метрики.')).toBeTruthy();
  expect(screen.queryByRole('img')).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(fetcher).toHaveBeenCalledWith(
    '/clustering/tracker/api/v1/projects/p1/analytics/timeline?start_date=2026-11-01&end_date=2026-11-30&series_key=series&complete_only=true',
    expect.objectContaining({ method: 'GET' }),
  );
});

it('handles the API error and retries independently', async () => {
  const overview = overviewFixture();
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(json({ detail: 'Хранилище недоступно' }, 503))
    .mockResolvedValueOnce(json(timelineFixture(overview)));
  vi.stubGlobal('fetch', fetcher);
  render(AnalyticsTimeline, { overview });
  expect((await screen.findByRole('alert')).textContent).toContain('Хранилище недоступно');
  await fireEvent.click(screen.getByRole('button', { name: 'Повторить загрузку динамики' }));
  expect(await screen.findByRole('img')).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(fetcher).toHaveBeenCalledTimes(2);
});

it('rejects a timeline from a different scope rather than mixing it with the KPI', async () => {
  const overview = overviewFixture();
  vi.stubGlobal('fetch', async () => json({ ...timelineFixture(overview), series_key: 'other' }));
  render(AnalyticsTimeline, { overview });
  expect((await screen.findByRole('alert')).textContent).toContain('Обновите отчёт целиком');
  expect(screen.queryByRole('img')).toBeNull();
});

it('shows a single incomplete measurement without a fabricated delta', async () => {
  const overview = overviewFixture();
  overview.filters.complete_only = false;
  overview.measurements = {
    total: 1,
    included: 1,
    excluded: 0,
    excluded_incomplete: 0,
    excluded_sample: 0,
  };
  const timeline = timelineFixture(overview);
  timeline.timeline[0].complete = false;
  timeline.timeline[0].status = 'interrupted';
  vi.stubGlobal('fetch', async () => json(timeline));
  render(AnalyticsTimeline, { overview });
  await screen.findByRole('img');
  expect(screen.queryByRole('slider')).toBeNull();
  expect(tooltip().getByText('Прерван · Неполный замер')).toBeTruthy();
  expect(tooltip().getByText('—')).toBeTruthy();
});

it('renders an empty timeline without a fake chart', async () => {
  const overview = overviewFixture();
  overview.measurements = {
    total: 0,
    included: 0,
    excluded: 0,
    excluded_incomplete: 0,
    excluded_sample: 0,
  };
  vi.stubGlobal('fetch', async () => json(timelineFixture(overview)));
  render(AnalyticsTimeline, { overview });
  expect(await screen.findByText('Нет замеров для построения графика.')).toBeTruthy();
  expect(screen.queryByRole('img')).toBeNull();
});
