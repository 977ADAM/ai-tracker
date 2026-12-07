// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Sidebar from './Sidebar.svelte';
import ProjectNavigation from './ProjectNavigation.svelte';
import { installTestStorage } from '../test-storage';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
const storageKey = 'ai-tracker.sidebar-collapsed';

beforeEach(installTestStorage);

afterEach(() => {
  cleanup();
  localStorage.removeItem(storageKey);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('keeps global navigation base-aware and updates the active section', async () => {
  const { rerender } = render(Sidebar, { routeId: '/projects/[id]/analytics' });
  const projects = screen.getByRole('link', { name: 'Все проекты' });
  const usage = screen.getByRole('link', { name: 'Расходы' });
  const database = screen.getByRole('link', { name: 'База данных' });
  expect(projects.getAttribute('href')).toBe('/clustering/tracker/');
  expect(projects.getAttribute('aria-current')).toBe('location');
  expect(usage.getAttribute('href')).toBe('/clustering/tracker/usage');
  expect(database.getAttribute('href')).toBe('/clustering/tracker/database');
  const nav = screen.getByRole('navigation', { name: 'Основная навигация' });
  expect(within(nav).getAllByRole('link')).toEqual([projects, usage, database]);
  await rerender({ routeId: '/usage' });
  expect(usage.getAttribute('aria-current')).toBe('page');
  expect(projects.hasAttribute('aria-current')).toBe(false);
  await rerender({ routeId: '/database' });
  expect(database.getAttribute('aria-current')).toBe('page');
  expect(usage.hasAttribute('aria-current')).toBe(false);
  await rerender({ routeId: '/' });
  expect(projects.getAttribute('aria-current')).toBe('page');
});

it('restores and persists the collapsed sidebar preference', async () => {
  localStorage.setItem(storageKey, 'true');
  const { container } = render(Sidebar, { routeId: '/' });
  // The toggle is desktop-only; jsdom does not implement responsive layout.
  const toggle = container.querySelector<HTMLButtonElement>('button[aria-controls]')!;
  expect(toggle.getAttribute('aria-expanded')).toBe('false');
  expect(toggle.getAttribute('aria-label')).toBe('Развернуть меню');
  await fireEvent.click(toggle);
  expect(toggle.getAttribute('aria-expanded')).toBe('true');
  expect(localStorage.getItem(storageKey)).toBe('false');
  expect(screen.getByRole('link', { name: 'Все проекты' })).toBeTruthy();
});

it('allows collapsing the sidebar without browser storage', async () => {
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
    throw new Error('Storage disabled');
  });
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new Error('Storage disabled');
  });
  const { container } = render(Sidebar, { routeId: '/' });
  const toggle = container.querySelector<HTMLButtonElement>('button[aria-controls]')!;
  await fireEvent.click(toggle);
  expect(toggle.getAttribute('aria-expanded')).toBe('false');
});

it.each(['prompts', 'executions', 'batches', 'analytics'] as const)(
  'shows the same project destinations and exactly one current tab: %s',
  (current) => {
    render(ProjectNavigation, { projectId: 'p1', current, filterSearch: '?group=pizza' });
    const nav = screen.getByRole('navigation', { name: 'Разделы проекта' });
    const tabs = within(nav).getAllByRole('link');
    expect(tabs.map((tab) => tab.getAttribute('href'))).toEqual([
      '/clustering/tracker/projects/p1/prompts',
      '/clustering/tracker/projects/p1/executions',
      '/clustering/tracker/projects/p1/batches',
      '/clustering/tracker/projects/p1/analytics?group=pizza',
    ]);
    expect(tabs.filter((tab) => tab.getAttribute('aria-current') === 'page')).toEqual([
      tabs[['prompts', 'executions', 'batches', 'analytics'].indexOf(current)],
    ]);
  },
);
