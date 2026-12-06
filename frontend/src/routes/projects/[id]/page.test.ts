// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/svelte';
import { afterEach, expect, it } from 'vitest';
import Page from './+page.svelte';
import type { Project } from '$lib/project-types';

afterEach(cleanup);

const project: Project = {
  id: 'p1',
  name: 'Pizza',
  brand: 'Pizza',
  site_url: 'https://pizza.example',
  competitors: [],
  queries: [],
  connection_ids: [],
  yandex_enabled: false,
  yandex_region: 213,
  revision: 1,
  created_at: '',
  updated_at: '',
};

it('renders filters, mentions and visibility blocks', () => {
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
      mentions: { mentioned: 0, successful: 0, positive: 0, neutral: 0, negative: 0, unknown: 0 },
      visibility: null,
      measurementCount: 0,
      filters: {},
      filterError: '',
      options: { series: [], connections: [], groups: [], categories: [] },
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
  expect(screen.getAllByText('Завершённых замеров пока нет.')).toHaveLength(2);
});
