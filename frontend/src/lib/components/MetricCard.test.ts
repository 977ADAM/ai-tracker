// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import MetricCard from './MetricCard.svelte';

afterEach(cleanup);
it('shows missing data without fabricating a trend or comparison', () => {
  const { container } = render(MetricCard, {
    metric: {
      label: 'Видимость бренда',
      value: '—',
      detail: 'Нет ответов',
      delta: null,
      direction: 'neutral',
      points: [null],
    },
  });
  expect(screen.getByRole('heading', { name: 'Видимость бренда' })).toBeTruthy();
  expect(screen.getByText('Нет сопоставимых данных')).toBeTruthy();
  expect(container.querySelector('svg')).toBeNull();
});
