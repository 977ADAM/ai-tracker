// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import ProjectFilters from './ProjectFilters.svelte';
import { overviewFixture } from '$lib/analytics-test-fixture';
import type { AnalyticsModel, AnalyticsPrompt } from '$lib/analytics-types';

const metrics = overviewFixture().metrics;
const keys = ['a', 'b', 'c'].map((letter) => letter.repeat(64));
const models: AnalyticsModel[] = keys.map((model_key, i) => ({...metrics, model_key, connection_id: `c${i}`, name: `Model ${i}`, kind: 'openai', model: 'gpt', answer_mode: 'plain'}));
const prompts: AnalyticsPrompt[] = ['A','B','C'].map((group) => ({...metrics, text: group, group, category: 'sales'}));
const props = {applied: {}, series: [], models, prompts, optionsLoading: false, optionsError: '', onRetry: vi.fn()};
afterEach(cleanup);

it('uses the same multiple selection on the project home', async () => {
  const onApply = vi.fn();
  render(ProjectFilters, {...props, onApply});
  expect(screen.getByRole('form', {name:'Фильтры главного экрана'})).toBeTruthy();
  expect(screen.getByText('3 источника')).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', {name:'Модель'}));
  await fireEvent.click(screen.getByRole('checkbox', {name:/Model 2/}));
  await fireEvent.click(screen.getByRole('button', {name:'Группа промптов'}));
  await fireEvent.click(screen.getByRole('checkbox', {name:'C'}));
  expect(onApply).not.toHaveBeenCalled();
  await fireEvent.click(screen.getByRole('button', {name:'Применить фильтры'}));
  expect(onApply).toHaveBeenCalledWith(expect.objectContaining({model_keys:keys.slice(0,2),groups:['A','B']}));
});

it('restores selected values from the URL', async () => {
  render(ProjectFilters, {...props, applied:{model_keys:keys.slice(0,2), groups:['B']}, onApply:vi.fn()});
  expect(screen.getByText('2 источника')).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', {name:'Модель'}));
  expect((screen.getByRole('checkbox', {name:/Model 2/}) as HTMLInputElement).checked).toBe(false);
});
