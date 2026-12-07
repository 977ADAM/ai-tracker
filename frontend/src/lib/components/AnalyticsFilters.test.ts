// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsFilters from './AnalyticsFilters.svelte';
import { overviewFixture } from '$lib/analytics-test-fixture';
import { presetDates } from '$lib/analytics-filters';
import type { AnalyticsModel, AnalyticsPrompt, AnalyticsQuery } from '$lib/analytics-types';

const modelKey = 'a'.repeat(64);
const metrics = overviewFixture().metrics;
const models: AnalyticsModel[] = [
  {
    ...metrics,
    model_key: modelKey,
    connection_id: 'c1',
    name: 'DeepSeek',
    kind: 'deepseek',
    model: 'deepseek-chat',
    answer_mode: 'plain',
  },
];
models.push(
  { ...models[0], model_key: 'b'.repeat(64), connection_id: 'c2', name: 'OpenAI', kind: 'openai' },
  { ...models[0], model_key: 'c'.repeat(64), connection_id: 'c3', name: 'Gemini', kind: 'google' },
);
const prompts: AnalyticsPrompt[] = [
  { ...metrics, text: 'a', group: 'A', category: 'sales' },
  { ...metrics, text: 'b', group: 'B', category: 'info' },
];
function mount(applied: AnalyticsQuery = {}) {
  const onApply = vi.fn();
  render(AnalyticsFilters, {
    applied,
    series: [
      {
        series_key: 's1',
        measurement_count: 2,
        completed_count: 2,
        first_created_at: '2026-11-01',
        last_created_at: '2026-11-30',
        last_completed_at: '2026-11-30',
      },
    ],
    models,
    prompts,
    optionsLoading: false,
    optionsError: '',
    onApply,
    onRetry: vi.fn(),
  });
  return onApply;
}
afterEach(cleanup);

it('applies the selected preset with concrete UTC dates', async () => {
  const onApply = mount();
  await fireEvent.click(screen.getByRole('button', { name: 'Выбрать период' }));
  await fireEvent.click(screen.getByRole('button', { name: '90 дней' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  expect(onApply).toHaveBeenCalledWith(expect.objectContaining(presetDates(90)));
});

it('combines stable model keys and valid prompt groups and categories', async () => {
  const onApply = mount();
  await fireEvent.click(screen.getByRole('button', { name: 'Модель' }));
  await fireEvent.click(screen.getByRole('checkbox', { name: /Gemini/ }));
  await fireEvent.click(screen.getByRole('button', { name: 'Группа промптов' }));
  await fireEvent.click(screen.getByRole('checkbox', { name: 'B' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Дополнительные фильтры' }));
  const category = screen.getByLabelText('Категория промптов');
  expect(within(category).queryByRole('option', { name: 'info' })).toBeNull();
  await fireEvent.change(category, { target: { value: 'sales' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  expect(onApply).toHaveBeenCalledWith(
    expect.objectContaining({
      model_keys: [modelKey, 'b'.repeat(64)],
      groups: ['A'],
      category: 'sales',
    }),
  );
});

it('clears incompatible sample selection when changing series', async () => {
  const onApply = mount({ model_key: modelKey, group: 'A', category: 'sales' });
  await fireEvent.click(screen.getByRole('button', { name: 'Дополнительные фильтры' }));
  await fireEvent.change(screen.getByLabelText('Серия замеров'), { target: { value: 's1' } });
  expect((screen.getByRole('button', { name: 'Модель' }) as HTMLButtonElement).disabled).toBe(true);
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  expect(onApply).toHaveBeenCalledWith(
    expect.objectContaining({
      series_key: 's1',
      model_key: undefined,
      group: undefined,
      category: undefined,
    }),
  );
});

it('validates a reversed custom period and allows reset', async () => {
  const onApply = mount({ start_date: '2026-11-01', end_date: '2026-11-30' });
  await fireEvent.click(screen.getByRole('button', { name: 'Выбрать период' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Свой период' }));
  await fireEvent.change(screen.getByLabelText('Начало периода'), {
    target: { value: '2026-12-01' },
  });
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  expect(screen.getByRole('alert').textContent).toContain('корректный период');
  expect(onApply).not.toHaveBeenCalled();
  await fireEvent.click(screen.getByRole('button', { name: 'Дополнительные фильтры' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Сбросить фильтры' }));
  expect(onApply).toHaveBeenCalledWith({});
});

it('indicates an unapplied draft without applying it automatically', async () => {
  const onApply = mount();
  expect(screen.queryByText('Есть неприменённые изменения')).toBeNull();
  await fireEvent.click(screen.getByRole('button', { name: 'Модель' }));
  await fireEvent.click(screen.getByRole('checkbox', { name: /Gemini/ }));
  expect(screen.getByText('Есть неприменённые изменения')).toBeTruthy();
  expect(onApply).not.toHaveBeenCalled();
  await fireEvent.click(screen.getByRole('button', { name: 'Выбрать все' }));
  expect(screen.queryByText('Есть неприменённые изменения')).toBeNull();
});
