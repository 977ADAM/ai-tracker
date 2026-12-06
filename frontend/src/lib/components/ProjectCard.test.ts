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

it('offers one launch action when no measurement is active', async () => {
  const onStart = vi.fn();
  render(ProjectCard, { project: emptyProject, onStart });
  expect(screen.queryByText('Всего упоминаний')).toBeNull();
  expect(screen.getAllByRole('button', { name: 'Запустить замер' })).toHaveLength(1);
  await fireEvent.click(screen.getByRole('button', { name: 'Запустить замер' }));
  expect(onStart).toHaveBeenCalledTimes(1);
});

it('prevents another launch while the request is pending', () => {
  render(ProjectCard, { project: emptyProject, busy: true });
  expect((screen.getByRole('button', { name: 'Запускаем…' }) as HTMLButtonElement).disabled).toBe(
    true,
  );
});

it.each(['running', 'queued'])(
  'shows active measurement progress without offering a duplicate launch (%s)',
  (status) => {
    render(ProjectCard, {
      project: {
        ...emptyProject,
        active_measurement: {
          id: 'running',
          status,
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
    expect(screen.getByRole('status').textContent).toContain(
      status === 'queued' ? 'Замер в очереди' : 'Замер выполняется',
    );
    expect(screen.getByRole('status').textContent).toContain('Получено 2 из 10 ответов');
    expect(screen.queryByRole('button', { name: 'Запустить замер' })).toBeNull();
  },
);

it('loads a local provider logo and retains the full connection name', () => {
  const { container } = render(ProjectCard, {
    project: { ...emptyProject, connections: [{ connection_id: 'd1', name: 'DeepSeek · Flash' }] },
  });
  expect(screen.getByLabelText('DeepSeek · Flash')).toBeTruthy();
  expect(container.querySelector('img')?.getAttribute('src')).toContain(
    '/providers/deepseek-color.svg',
  );
});
