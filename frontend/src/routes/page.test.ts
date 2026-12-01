// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Page from './+page.svelte';
import type { ProjectSummary } from '$lib/project-types';
import { projectViewKey } from '$lib/projects-workspace';
import { installTestStorage } from '$lib/test-storage';

beforeEach(installTestStorage);
afterEach(() => {
  cleanup();
  localStorage.removeItem(projectViewKey);
  vi.unstubAllGlobals();
});
it('offers project creation without a chat', () => {
  render(Page, { data: { projects: { items: [], cursor: null }, projectsError: '' } });
  expect(screen.getByRole('heading', { name: 'Проекты' })).toBeTruthy();
  expect(screen.getAllByRole('link', { name: /Создать проект/ }).length).toBe(1);
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(screen.getByRole('heading', { name: 'Подготовьте запросы' })).toBeTruthy();
});

const project: ProjectSummary = {
  id: 'p1',
  name: 'Клиника',
  brand: 'Медцентр',
  site_url: 'https://clinic.ru',
  competitors: [],
  queries: [],
  connection_ids: [],
  connections: [],
  yandex_enabled: false,
  yandex_region: 213,
  revision: 1,
  created_at: '',
  updated_at: '',
  latest_measurement: null,
  active_measurement: null,
};
const items = [
  project,
  { ...project, id: 'p2', name: 'Авто', brand: 'Авто', site_url: 'https://auto.ru' },
];

it('filters and sorts loaded projects without removing the pagination action', async () => {
  const { container } = render(Page, {
    data: { projects: { items, cursor: 'next' }, projectsError: '' },
  });
  expect(container.querySelectorAll('[data-project-row]')).toHaveLength(2);
  await fireEvent.change(screen.getByLabelText('Сортировка'), { target: { value: 'name' } });
  expect(container.querySelector('[data-project-row]')?.textContent).toContain('Авто');
  await fireEvent.input(screen.getByRole('searchbox', { name: 'Поиск проектов' }), {
    target: { value: 'clinic.ru' },
  });
  expect(container.querySelectorAll('[data-project-row]')).toHaveLength(1);
  expect(screen.getByRole('link', { name: 'Клиника' })).toBeTruthy();
  await fireEvent.input(screen.getByRole('searchbox', { name: 'Поиск проектов' }), {
    target: { value: 'missing' },
  });
  expect(screen.getByRole('heading', { name: 'Проекты не найдены' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Показать ещё' })).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', { name: 'Сбросить' }));
  expect(container.querySelectorAll('[data-project-row]')).toHaveLength(2);
});

it('switches views and restores the selected view on remount', async () => {
  const data = { projects: { items, cursor: null }, projectsError: '' };
  const first = render(Page, { data });
  await fireEvent.click(screen.getByRole('button', { name: 'Карточки' }));
  expect(first.container.querySelectorAll('[data-project-card]')).toHaveLength(2);
  expect(localStorage.getItem(projectViewKey)).toBe('cards');
  first.unmount();
  const second = render(Page, { data });
  expect(second.container.querySelectorAll('[data-project-card]')).toHaveLength(2);
  await fireEvent.click(screen.getByRole('button', { name: 'Таблица' }));
  expect(second.container.querySelectorAll('[data-project-row]')).toHaveLength(2);
});
