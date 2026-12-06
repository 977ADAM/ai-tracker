import { describe, expect, it } from 'vitest';
import type { ProjectSummary } from './project-types';
import { parseProjectView, selectProjects } from './projects-workspace';

const projects = [
  { name: 'Ёлки 10', brand: 'Лес', site_url: 'https://forest.ru' },
  {
    name: 'Ёлки 2',
    brand: 'Лес',
    site_url: 'https://forest2.ru',
  },
  {
    name: 'Клиника',
    brand: 'Медцентр',
    site_url: 'https://clinic.ru',
  },
  {
    name: 'Магазин',
    brand: 'Техника',
    site_url: 'https://shop.ru',
  },
] satisfies Pick<ProjectSummary, 'name' | 'brand' | 'site_url'>[];
const names = (rows: typeof projects) => rows.map((row) => row.name);

describe('projects workspace', () => {
  it('searches loaded names, brands and sites without case or ё differences', () => {
    expect(names(selectProjects(projects, '  ЕЛКИ лес ', 'server'))).toEqual(['Ёлки 10', 'Ёлки 2']);
    expect(names(selectProjects(projects, 'CLINIC.RU медцентр', 'server'))).toEqual(['Клиника']);
    expect(selectProjects(projects, 'missing', 'server')).toEqual([]);
  });

  it('preserves the input order and sorts names naturally', () => {
    expect(names(selectProjects(projects, '', 'server'))).toEqual(names(projects));
    expect(names(selectProjects(projects, '', 'name'))).toEqual([
      'Ёлки 2',
      'Ёлки 10',
      'Клиника',
      'Магазин',
    ]);
    expect(projects[0].name).toBe('Ёлки 10');
  });

  it('accepts only supported stored views', () => {
    expect(parseProjectView('cards')).toBe('cards');
    expect(parseProjectView('table')).toBe('table');
    expect(parseProjectView('invalid')).toBe('table');
    expect(parseProjectView(null)).toBe('table');
  });
});
