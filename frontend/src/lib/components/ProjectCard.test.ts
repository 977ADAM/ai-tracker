// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import ProjectCard from './ProjectCard.svelte';
import type { ProjectSummary } from '$lib/project-types';

afterEach(cleanup);

const emptyProject: ProjectSummary = {
  id: 'empty',
  name: 'Авито',
  brand: 'Авито',
  site_url: 'https://avito.ru',
  connections: [],
  active_measurement: null,
};

it('offers selection of prompts rather than a legacy launch', async () => {
  const onStart = vi.fn();
  render(ProjectCard, { project: emptyProject, onStart });
  expect(screen.queryByText('Всего упоминаний')).toBeNull();
  expect(screen.getAllByRole('button', { name: 'Выбрать промпты' })).toHaveLength(1);
  await fireEvent.click(screen.getByRole('button', { name: 'Выбрать промпты' }));
  expect(onStart).toHaveBeenCalledTimes(1);
});

it('prevents another launch while the request is pending', () => {
  render(ProjectCard, { project: emptyProject, busy: true });
  expect(
    (screen.getByRole('button', { name: 'Выбрать промпты' }) as HTMLButtonElement).disabled,
  ).toBe(true);
});

it('does not present legacy measurement progress as the status of prompt executions', () => {
  render(ProjectCard, {
    project: {
      ...emptyProject,
      active_measurement: {
        id: 'legacy',
        status: 'running',
        progress: {
          model_done: 2,
          model_total: 10,
          sentiment_done: 0,
          sentiment_total: 0,
          search_done: 0,
          search_total: 0,
        },
      },
    },
  });
  expect(screen.queryByRole('status')).toBeNull();
  expect(screen.getByRole('button', { name: 'Выбрать промпты' })).toBeTruthy();
});

it('loads a local provider logo and retains the full connection name', () => {
  const { container } = render(ProjectCard, {
    project: { ...emptyProject, connections: [{ connection_id: 'd1', name: 'DeepSeek · Flash' }] },
  });
  expect(screen.getByLabelText('DeepSeek · Flash')).toBeTruthy();
  expect(container.querySelector('img')?.getAttribute('src')).toContain(
    '/providers/deepseek-color.svg',
  );
});
