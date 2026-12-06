// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import PromptMentions from './PromptMentions.svelte';

afterEach(cleanup);

it('shows brand mentions, successful answers and sentiment counts', () => {
  render(PromptMentions, {
    mentions: { mentioned: 12, successful: 19, positive: 7, neutral: 4, negative: 1, unknown: 0 },
    measurementCount: 3,
  });
  expect(screen.getByRole('heading', { name: 'Упоминаний по промптам' })).toBeTruthy();
  expect(screen.getByText('12 из 19')).toBeTruthy();
  expect(screen.getByText('Положительных: 7')).toBeTruthy();
  expect(screen.getByText('Нейтральных: 4')).toBeTruthy();
  expect(screen.getByText('Отрицательных: 1')).toBeTruthy();
});

it('shows an empty state without completed measurements', () => {
  render(PromptMentions, {
    mentions: { mentioned: 0, successful: 0, positive: 0, neutral: 0, negative: 0, unknown: 0 },
    measurementCount: 0,
  });
  expect(screen.getByText('Завершённых замеров пока нет.')).toBeTruthy();
});
