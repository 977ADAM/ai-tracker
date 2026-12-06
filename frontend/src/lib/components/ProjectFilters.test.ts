// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import ProjectFilters from './ProjectFilters.svelte';

afterEach(cleanup);

const options = {
  series: [{ value: 's1', label: '2026-12-05 · 2/2 завершено · s1' }],
  connections: [{ value: 'c1', label: 'OpenAI · gpt · text' }],
  groups: ['Пицца'],
  categories: ['commercial'],
};

it('applies the selected period', async () => {
  const onApply = vi.fn();
  render(ProjectFilters, { applied: {}, options, onApply });
  await fireEvent.click(screen.getByRole('button', { name: '7 дней' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  const [query] = onApply.mock.calls[0];
  expect(query.start_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  expect(query.end_date).toMatch(/^\d{4}-\d{2}-\d{2}$/);
});

it('passes the selected model', async () => {
  const onApply = vi.fn();
  render(ProjectFilters, { applied: {}, options, onApply });
  await fireEvent.change(screen.getByLabelText('Модель'), { target: { value: 'c1' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  expect(onApply.mock.calls[0][0].connection_id).toBe('c1');
});

it('resets prompt filters when a model is selected', async () => {
  const onApply = vi.fn();
  render(ProjectFilters, { applied: { group: 'Пицца' }, options, onApply });
  await fireEvent.change(screen.getByLabelText('Модель'), { target: { value: 'c1' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Применить фильтры' }));
  const [query] = onApply.mock.calls[0];
  expect(query.connection_id).toBe('c1');
  expect(query.group).toBeUndefined();
});
