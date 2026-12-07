// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import ProjectVisibilityTimeline from './ProjectVisibilityTimeline.svelte';
import type { VisibilityHistory } from '$lib/project-visibility';

afterEach(cleanup);
const history: VisibilityHistory = {
  measurements: [
    { id: 'm1', createdAt: '2026-11-01T10:00:00Z', complete: true, previousId: null },
    { id: 'm2', createdAt: '2026-11-05T10:00:00Z', complete: false, previousId: 'm1' },
  ],
  series: [
    {
      key: 'a',
      label: 'OpenAI',
      observations: [
        { value: 0, mentions: 0, successful: 10 },
        { value: 0.5, mentions: 5, successful: 10 },
      ],
    },
    { key: 'b', label: 'Gemini', observations: [{ value: 1, mentions: 10, successful: 10 }, null] },
  ],
};

it('shows per-source values, a missing source and keyboard-accessible measurement selection', async () => {
  render(ProjectVisibilityTimeline, { history });
  expect(screen.getByRole('img', { name: /График динамики видимости/ })).toBeTruthy();
  const detail = within(
    screen.getByRole('group', { name: 'Значения видимости выбранного замера' }),
  );
  expect(detail.getByText('Неполный замер')).toBeTruthy();
  expect(detail.getByText(/^50\s*%$/)).toBeTruthy();
  expect(detail.getByText('Источник отсутствует в замере')).toBeTruthy();
  await fireEvent.input(screen.getByRole('slider'), { target: { value: '0' } });
  expect(detail.getByText(/^0\s*%$/)).toBeTruthy();
  expect(detail.getByText(/^100\s*%$/)).toBeTruthy();
});

it('does not render a fake chart when there are no measurements', () => {
  render(ProjectVisibilityTimeline, { history: { measurements: [], series: [] } });
  expect(screen.getByText('Нет замеров для построения графика.')).toBeTruthy();
  expect(screen.queryByRole('img')).toBeNull();
});

it('does not render a fake zero when no successful answers exist', () => {
  render(ProjectVisibilityTimeline, {
    history: {
      ...history,
      series: [
        {
          key: 'a',
          label: 'OpenAI',
          observations: [null, { value: null, mentions: 0, successful: 0 }],
        },
      ],
    },
  });
  expect(screen.getByText('Нет успешных ответов для построения графика.')).toBeTruthy();
  expect(screen.queryByRole('img')).toBeNull();
});
