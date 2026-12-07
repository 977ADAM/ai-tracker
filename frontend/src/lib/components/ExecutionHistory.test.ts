// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import ProjectNavigation from '../layout/ProjectNavigation.svelte';
import ExecutionHistory from './ExecutionHistory.svelte';
vi.mock('$app/paths', () => ({ base: '/tracker' }));
afterEach(cleanup);
it('shows prompt navigation permanently', () => {
  render(ProjectNavigation, { projectId: 'p', current: 'executions' });
  expect(screen.getByRole('link', { name: 'Выполнения' }).getAttribute('href')).toBe(
    '/tracker/projects/p/executions',
  );
  expect(screen.getByRole('link', { name: 'Выполнения' }).getAttribute('aria-current')).toBe(
    'page',
  );
  expect(screen.queryByRole('link', { name: 'Замеры' })).toBeNull();
});
it('has no legacy navigation by default', () => {
  render(ProjectNavigation, { projectId: 'p' });
  expect(screen.queryByRole('link', { name: 'Замеры' })).toBeNull();
  expect(screen.getByRole('link', { name: 'Выполнения' })).toBeTruthy();
});
it('links history to execution detail within the same project and preserves cursor', () => {
  render(ExecutionHistory, {
    root: '/tracker/projects/p/prompts/q',
    projectRoot: '/tracker/projects/p',
    cursor: 'a&b',
    items: [
      {
        id: 'e',
        prompt_id: 'q',
        prompt_revision: 1,
        batch_id: null,
        text: 'Prompt',
        category: null,
        group: null,
        status: 'completed',
        legacy_imported: false,
        created_at: '2026-12-07T12:00:00Z',
        started_at: null,
        finished_at: null,
      },
    ],
  });
  expect(screen.getByRole('link', { name: 'Prompt' }).getAttribute('href')).toBe(
    '/tracker/projects/p/executions/e',
  );
  expect(screen.getByRole('link', { name: /Следующая страница/ }).getAttribute('href')).toBe(
    '/tracker/projects/p/prompts/q?cursor=a%26b',
  );
});
