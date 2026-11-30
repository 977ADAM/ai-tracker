// @vitest-environment jsdom
import { render, screen, fireEvent } from '@testing-library/svelte';
import { expect, it, vi } from 'vitest';
import ProjectHeader from './ProjectHeader.svelte';
it('renders breadcrumbs and switches the report view', async () => {
  render(ProjectHeader, {
    project: { id: 'p1', name: 'Додопицца — проект', brand: 'Додопицца', revision: 1 },
    ready: true,
    onStart: () => {},
    onRename: async () => {},
  });
  expect(screen.getByRole('navigation', { name: 'Хлебные крошки' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Все упоминания' }).getAttribute('aria-pressed')).toBe(
    'true',
  );
  await fireEvent.click(screen.getByRole('button', { name: 'Источники упоминаний' }));
  expect(
    screen.getByRole('button', { name: 'Источники упоминаний' }).getAttribute('aria-pressed'),
  ).toBe('true');
  expect(screen.getByRole('button', { name: 'Запустить замер' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Удалить проект' })).toBeNull();
});

it('pins the revision at the start of editing and preserves the draft on conflict', async () => {
  const project = { id: 'p1', name: 'Pizza', brand: 'Pizza', revision: 1 };
  const rename = vi.fn(async () => {
    throw new Error('Проект уже изменён');
  });
  const { rerender } = render(ProjectHeader, { project, onStart: () => {}, onRename: rename });
  await fireEvent.click(screen.getByRole('button', { name: 'Изменить название проекта' }));
  await fireEvent.input(screen.getByLabelText('Название проекта'), { target: { value: 'Draft' } });
  await rerender({
    project: { ...project, revision: 2, name: 'Other' },
    onStart: () => {},
    onRename: rename,
  });
  await fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }));
  expect(rename).toHaveBeenCalledWith('Draft', 1, 'p1');
  expect((await screen.findByRole('alert')).textContent).toContain('Проект уже изменён');
  expect((screen.getByLabelText('Название проекта') as HTMLInputElement).value).toBe('Draft');
});
