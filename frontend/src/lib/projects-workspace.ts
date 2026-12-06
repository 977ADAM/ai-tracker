import type { ProjectSummary } from './project-types';

export const projectSortOptions = [
  { value: 'server', label: 'Порядок загрузки' },
  { value: 'name', label: 'Название: А–Я' },
] as const;
export type ProjectSort = (typeof projectSortOptions)[number]['value'];
export type ProjectView = 'table' | 'cards';
export const projectViewKey = 'ai-tracker.projects-view';
export const parseProjectView = (value: string | null): ProjectView =>
  value === 'cards' ? 'cards' : 'table';

const collator = new Intl.Collator('ru', { sensitivity: 'base', numeric: true });
const normalize = (value: string) => value.normalize('NFKC').toLowerCase().replace(/ё/g, 'е');

type WorkspaceProject = Pick<ProjectSummary, 'name' | 'brand' | 'site_url'>;

/** Filter only the loaded cursor pages; preserve server order unless explicitly sorted. */
export function selectProjects<T extends WorkspaceProject>(
  projects: readonly T[],
  term: string,
  sort: ProjectSort,
): T[] {
  const words = normalize(term).trim().split(/\s+/).filter(Boolean);
  const result = projects.filter((project) => {
    const haystack = normalize(`${project.name} ${project.brand} ${project.site_url}`);
    return words.every((word) => haystack.includes(word));
  });
  return sort === 'name' ? result.sort((a, b) => collator.compare(a.name, b.name)) : result;
}
