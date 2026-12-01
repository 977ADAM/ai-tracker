import { describe, expect, it } from 'vitest';
import type { MeasurementSummary, ProjectSummary } from './project-types';
import { parseProjectView, selectProjects } from './projects-workspace';

const progress = {
  model_done: 10,
  model_total: 10,
  sentiment_done: 0,
  sentiment_total: 0,
  search_done: 0,
  search_total: 0,
};
function measurement(
  visibility: number | null,
  delta: number | null,
  date: string,
): MeasurementSummary {
  return {
    id: date,
    status: 'completed',
    created_at: date,
    finished_at: date,
    progress,
    aggregates: {
      successful: 10,
      mentioned: Math.round((visibility ?? 0) * 10),
      visibility,
      sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 0 },
      planned: 10,
      model_errors: 0,
      search_errors: 0,
      progress,
      models: [],
      queries: [],
      competitors: [],
      sources: [],
      search: [],
    },
    comparison: {
      visibility_delta: delta,
      mentioned_delta: null,
      sentiment_delta: null,
      reason: null,
    },
  };
}
const projects = [
  { name: 'Ёлки 10', brand: 'Лес', site_url: 'https://forest.ru', latest_measurement: null },
  {
    name: 'Ёлки 2',
    brand: 'Лес',
    site_url: 'https://forest2.ru',
    latest_measurement: measurement(0, -4, '2026-10-10T12:00:00Z'),
  },
  {
    name: 'Клиника',
    brand: 'Медцентр',
    site_url: 'https://clinic.ru',
    latest_measurement: measurement(0.8, 10, '2026-10-11T12:00:00Z'),
  },
  {
    name: 'Магазин',
    brand: 'Техника',
    site_url: 'https://shop.ru',
    latest_measurement: measurement(null, null, '2026-10-09T12:00:00Z'),
  },
] satisfies Pick<ProjectSummary, 'name' | 'brand' | 'site_url' | 'latest_measurement'>[];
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

  it('keeps missing values last in both directions and distinguishes zero', () => {
    expect(names(selectProjects(projects, '', 'visibility-desc'))).toEqual([
      'Клиника',
      'Ёлки 2',
      'Ёлки 10',
      'Магазин',
    ]);
    expect(names(selectProjects(projects, '', 'visibility-asc'))).toEqual([
      'Ёлки 2',
      'Клиника',
      'Ёлки 10',
      'Магазин',
    ]);
    expect(names(selectProjects(projects, '', 'delta-asc'))).toEqual([
      'Ёлки 2',
      'Клиника',
      'Ёлки 10',
      'Магазин',
    ]);
  });

  it('sorts by the last measurement date rather than the project update date', () => {
    expect(names(selectProjects(projects, '', 'latest'))).toEqual([
      'Клиника',
      'Ёлки 2',
      'Магазин',
      'Ёлки 10',
    ]);
  });

  it('accepts only supported stored views', () => {
    expect(parseProjectView('cards')).toBe('cards');
    expect(parseProjectView('table')).toBe('table');
    expect(parseProjectView('invalid')).toBe('table');
    expect(parseProjectView(null)).toBe('table');
  });
});
