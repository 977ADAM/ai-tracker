// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import BrandVisibility from './BrandVisibility.svelte';

afterEach(cleanup);

it('shows brand visibility as a percentage', () => {
  render(BrandVisibility, { visibility: 0.63, measurementCount: 3 });
  expect(screen.getByRole('heading', { name: 'Видимость бренда' })).toBeTruthy();
  expect(screen.getByText('63%')).toBeTruthy();
});

it('shows a dash when there are no successful answers', () => {
  render(BrandVisibility, { visibility: null, measurementCount: 2 });
  expect(screen.getByText('—')).toBeTruthy();
});

it('shows an empty state without completed measurements', () => {
  render(BrandVisibility, { visibility: null, measurementCount: 0 });
  expect(screen.getByText('Завершённых замеров пока нет.')).toBeTruthy();
});
