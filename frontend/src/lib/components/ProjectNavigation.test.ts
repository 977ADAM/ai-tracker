// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import Page from '../../routes/+page.svelte';
import ProjectHeader from './ProjectHeader.svelte';
import ProjectCard from './ProjectCard.svelte';
import type { Project, ProjectSummary } from '$lib/project-types';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
afterEach(cleanup);
const project: ProjectSummary = {
  id: 'p1',
  name: 'Pizza',
  brand: 'Pizza',
  site_url: 'https://example.com',
  connections: [],
  active_measurement: null,
};
it.each([false, true])(
  'keeps project creation beneath the base path (populated: %s)',
  (populated) => {
    render(Page, {
      data: { projects: { items: populated ? [project] : [], cursor: null }, projectsError: '' },
    });
    expect(screen.getByRole('link', { name: /Создать проект/ }).getAttribute('href')).toBe(
      '/clustering/tracker/projects/new',
    );
  },
);
it('keeps project card navigation beneath the base path', () => {
  render(ProjectCard, { project });
  expect(screen.getByRole('link', { name: 'Pizza' }).getAttribute('href')).toBe(
    '/clustering/tracker/projects/p1',
  );
});
it('keeps breadcrumbs, project setup and analytics beneath the base path', () => {
  const detail: Project = {
    ...project,
    queries: [],
    competitors: [],
    search_engines: [],
    revision: 1,
    created_at: '',
    updated_at: '',
  };
  render(ProjectHeader, { project: detail, onStart: () => {}, onRename: async () => {} });
  expect(screen.getByRole('link', { name: 'Главная' }).getAttribute('href')).toBe(
    '/clustering/tracker/',
  );
  expect(screen.getByRole('link', { name: 'Проекты' }).getAttribute('href')).toBe(
    '/clustering/tracker/',
  );
  expect(screen.getByRole('link', { name: 'Мастер настройки' }).getAttribute('href')).toBe(
    '/clustering/tracker/projects/p1/setup',
  );
  expect(screen.getByRole('link', { name: 'Аналитика' }).getAttribute('href')).toBe(
    '/clustering/tracker/projects/p1/analytics',
  );
});
