// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import Page from './+page.svelte';
import { projectKpis } from '$lib/project-kpis';
import { dashboardFixture } from '$lib/analytics-test-fixture';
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

it('renders filters, mentions and visibility blocks', async () => {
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
      prompt: null,
      mentions: { mentioned: 0, successful: 0, positive: 0, neutral: 0, negative: 0, unknown: 0 },
      visibility: null,
      reportLoaded: true,
      comparisonError: '',
      visibilityHistory: { measurements: [], series: [] },
      kpis: projectKpis({ ...dashboardFixture(), timeline: [], metrics: { ...dashboardFixture().metrics, visibility: null, successful_answers: 0, brand_mentions: 0 } }, null),
      measurementCount: 0,
      filters: {},
      filterError: '',
      options: { series: [], models: [], prompts: [], error: '' },
    },
  });
  expect(screen.getByRole('heading', { level: 1, name: 'Pizza' })).toBeTruthy();
  const nav = screen.getByRole('navigation', { name: 'Разделы проекта' });
  const tabs = within(nav).getAllByRole('link');
  expect(tabs.map((tab) => tab.getAttribute('href'))).toEqual([
    '/projects/p1/measurements',
    '/projects/p1/analytics',
  ]);
  expect(tabs.some((tab) => tab.getAttribute('aria-current') === 'page')).toBe(false);
  expect(screen.getByRole('form', { name: 'Фильтры главного экрана' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Упоминаний по промптам' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Видимость бренда' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Упоминания бренда' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Цитирование сайта' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Средняя позиция упоминания' })).toBeTruthy();
  expect(screen.getByText('За выбранный период нет подходящих замеров.')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Динамика видимости' })).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', { name: 'Скрыть график' }));
  expect(screen.queryByRole('heading', { name: 'Динамика видимости' })).toBeNull();
  await fireEvent.click(screen.getByRole('button', { name: 'Показать график' }));
  expect(screen.getByRole('heading', { name: 'Динамика видимости' })).toBeTruthy();
});
