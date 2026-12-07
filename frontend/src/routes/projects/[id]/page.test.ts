// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import Page from './+page.svelte';
import type { PromptDashboardReport, PromptMetrics } from '$lib/prompt-analytics-types';
import type { Project } from '$lib/project-types';

afterEach(cleanup);

const project: Project = {
  id: 'p1',
  name: 'Pizza',
  brand: 'Pizza',
  site_url: 'https://pizza.example',
  competitors: [],
  queries: [],
  connections: [],
  search_engines: [],
  revision: 1,
  created_at: '',
  updated_at: '',
};

const metrics: PromptMetrics = {
  terminal_results: 0,
  executed_prompts: 0,
  executions: 0,
  successful_answers: 0,
  brand_mentions: 0,
  visibility: null,
  raw_visibility: null,
  citation_rate: null,
  citation_eligible_answers: 0,
  cited_answers: 0,
  average_mention_paragraph: null,
  mention_paragraph_count: 0,
  coverage: null,
  legacy_results: 0,
};
const absent = { value: null, reason: 'no_eligible_results' as const };
const dashboard: PromptDashboardReport = {
  project_id: 'p1',
  analytics_version: 'prompt-analytics-v1',
  complete_only: false,
  period: { start_date: '2026-12-01', end_date: '2026-12-01', timezone: 'UTC' },
  previous_period: { start_date: '2026-11-30', end_date: '2026-11-30', timezone: 'UTC' },
  metrics,
  previous_metrics: metrics,
  comparison: {
    visibility_delta_pp: absent,
    citation_delta_pp: absent,
    mentions_delta: absent,
    mention_paragraph_delta: absent,
  },
  models: [],
  timeline: [{ date: '2026-12-01', metrics, models: [] }],
  options: { models: [], groups: [], categories: [] },
  warnings: ['no_terminal_results'],
};
it('renders the prompt dashboard and keeps the graph toggle', async () => {
  render(Page, {
    data: {
      version: '0.2.0-alpha.5',
      settingsProviders: [],
      searchSettings: null,
      searchSettingsError: '',
      seoSettings: null,
      seoSettingsError: '',
      loadError: '',
      project,
      prompt: {
        filters: { complete_only: false },
        dashboard,
        details: null,
        filterError: '',
        detailsError: '',
        seriesRemoved: false,
      },
    },
  });
  expect(screen.getByRole('heading', { level: 1, name: 'Pizza' })).toBeTruthy();
  const nav = screen.getByRole('navigation', { name: 'Разделы проекта' });
  expect(
    within(nav)
      .getAllByRole('link')
      .map((tab) => tab.getAttribute('href')),
  ).toEqual([
    '/projects/p1/prompts',
    '/projects/p1/executions',
    '/projects/p1/batches',
    '/projects/p1/analytics?complete_only=false',
  ]);
  expect(screen.getByRole('form', { name: 'Фильтры главного экрана' })).toBeTruthy();
  expect(screen.getByText('Нет завершённых результатов за выбранный период.')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Динамика видимости' })).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', { name: 'Скрыть график' }));
  expect(screen.queryByRole('heading', { name: 'Динамика видимости' })).toBeNull();
  await fireEvent.click(screen.getByRole('button', { name: 'Показать график' }));
  expect(screen.getByRole('heading', { name: 'Динамика видимости' })).toBeTruthy();
});
