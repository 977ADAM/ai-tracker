import type { ProjectSummary } from './project-types';

export const projectSortOptions = [
  { value: 'server', label: 'Порядок загрузки' },
  { value: 'name', label: 'Название: А–Я' },
  { value: 'visibility-desc', label: 'Видимость: по убыванию' },
  { value: 'visibility-asc', label: 'Видимость: по возрастанию' },
  { value: 'delta-asc', label: 'Динамика: сначала снижение' },
  { value: 'latest', label: 'Последний замер: сначала новые' },
] as const;
export type ProjectSort = (typeof projectSortOptions)[number]['value'];
export type ProjectView = 'table' | 'cards';
export const projectViewKey = 'ai-tracker.projects-view';
export const parseProjectView = (value: string | null): ProjectView =>
  value === 'cards' ? 'cards' : 'table';

const collator = new Intl.Collator('ru', { sensitivity: 'base', numeric: true });
const normalize = (value: string) => value.normalize('NFKC').toLowerCase().replace(/ё/g, 'е');

type WorkspaceProject = Pick<ProjectSummary, 'name' | 'brand' | 'site_url' | 'latest_measurement'>;

function compareNumbers(a: number | null, b: number | null, direction: 1 | -1) {
  if (a == null) return b == null ? 0 : 1;
  if (b == null) return -1;
  return direction * (a - b);
}

function latestTime(project: WorkspaceProject): number | null {
  const latest = project.latest_measurement;
  if (!latest) return null;
  const time = Date.parse(latest.finished_at ?? latest.created_at);
  return Number.isFinite(time) ? time : null;
}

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
  if (sort === 'server') return result;
  return result.sort((a, b) => {
    if (sort === 'name') return collator.compare(a.name, b.name);
    if (sort === 'latest') return compareNumbers(latestTime(a), latestTime(b), -1);
    if (sort === 'delta-asc')
      return compareNumbers(
        a.latest_measurement?.comparison.visibility_delta ?? null,
        b.latest_measurement?.comparison.visibility_delta ?? null,
        1,
      );
    return compareNumbers(
      a.latest_measurement?.aggregates.visibility ?? null,
      b.latest_measurement?.aggregates.visibility ?? null,
      sort === 'visibility-asc' ? 1 : -1,
    );
  });
}
