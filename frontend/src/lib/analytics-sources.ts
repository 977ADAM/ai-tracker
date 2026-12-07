import { projectRequest } from '$lib/project-client';
import { sameCompetitorScope } from '$lib/analytics-competitors';
import { timelineQuery } from '$lib/analytics-timeline';
import type { AnalyticsMetadata, AnalyticsOverview } from '$lib/analytics-types';

export type AnalyticsSource = { domain: string; answers: number; citations: number };
export type AnalyticsSources = AnalyticsMetadata & { sources: AnalyticsSource[] };
export type AnalyticsSearchSite = {
  brand: string;
  site_url: string;
  is_project_site: boolean;
  successful: number;
  found: number;
  visibility: number | null;
  average_position: number | null;
};
export type AnalyticsSearch = AnalyticsMetadata & { search: AnalyticsSearchSite[] };
export type SourceSort = 'domain' | 'answers' | 'citations' | 'frequency';
export type SearchSort = 'brand' | 'visibility' | 'found' | 'average_position';

async function getReport<T extends AnalyticsMetadata>(
  overview: AnalyticsOverview,
  endpoint: 'sources' | 'search',
  signal?: AbortSignal,
): Promise<T> {
  const id = overview.project_id;
  if (!/^[a-zA-Z0-9_-]{1,100}$/.test(id)) throw new Error('Некорректный ID проекта');
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(timelineQuery(overview))) {
    if (Array.isArray(value)) for (const item of value) params.append(key, item);
    else if (value !== undefined) params.set(key, String(value));
  }
  const result = await projectRequest<T>(
    `/api/v1/projects/${id}/analytics/${endpoint}?${params}`,
    'GET',
    undefined,
    signal,
  );
  if (
    result?.project_id !== id ||
    !result.period ||
    !result.filters ||
    !result.measurements ||
    !sameCompetitorScope(overview, result) ||
    result.filters.include_sources !== (endpoint === 'sources')
  ) {
    throw new Error('Выборка изменилась. Обновите отчёт целиком.');
  }
  return result;
}

const isCount = (value: number) => Number.isSafeInteger(value) && value >= 0;

export async function getAnalyticsSources(
  overview: AnalyticsOverview,
  signal?: AbortSignal,
): Promise<AnalyticsSources> {
  return validateSources(overview, await getReport<AnalyticsSources>(overview, 'sources', signal));
}

export function validateSources(
  overview: AnalyticsOverview,
  result: AnalyticsSources,
): AnalyticsSources {
  const denominator = overview.metrics.citation.denominator;
  if (
    !Array.isArray(result.sources) ||
    !isCount(denominator) ||
    result.sources.some(
      (row) =>
        !row ||
        typeof row.domain !== 'string' ||
        !row.domain.trim() ||
        !isCount(row.answers) ||
        !isCount(row.citations) ||
        row.answers > denominator ||
        row.citations < row.answers,
    ) ||
    new Set(result.sources.map((row) => row.domain)).size !== result.sources.length
  ) {
    throw new Error('Некорректные данные источников. Обновите отчёт целиком.');
  }
  return result;
}

export async function getAnalyticsSearch(
  overview: AnalyticsOverview,
  signal?: AbortSignal,
): Promise<AnalyticsSearch> {
  return validateSearch(await getReport<AnalyticsSearch>(overview, 'search', signal));
}

export function validateSearch(result: AnalyticsSearch): AnalyticsSearch {
  if (
    !Array.isArray(result.search) ||
    result.search.some(
      (row) =>
        !row ||
        typeof row.brand !== 'string' ||
        typeof row.site_url !== 'string' ||
        typeof row.is_project_site !== 'boolean' ||
        !isCount(row.successful) ||
        !isCount(row.found) ||
        row.found > row.successful ||
        (row.successful === 0
          ? row.visibility !== null
          : row.visibility === null ||
            !Number.isFinite(row.visibility) ||
            row.visibility < 0 ||
            row.visibility > 1) ||
        (row.found === 0
          ? row.average_position !== null
          : row.average_position === null ||
            !Number.isFinite(row.average_position) ||
            row.average_position < 1 ||
            row.average_position > 10),
    )
  ) {
    throw new Error('Некорректные данные поисковой выдачи');
  }
  return result;
}

/** A domain is counted once per answer, but may have several citations in that answer. */
export function sourceFrequency(source: AnalyticsSource, denominator: number): number | null {
  return isCount(denominator) &&
    denominator > 0 &&
    isCount(source.answers) &&
    source.answers <= denominator
    ? source.answers / denominator
    : null;
}

const collator = new Intl.Collator('ru', { numeric: true });

function compareNullable(a: number | null, b: number | null, ascending: boolean): number {
  if (a === null) return b === null ? 0 : 1;
  if (b === null) return -1;
  return (ascending ? 1 : -1) * (a - b);
}

export function filterSources(
  sources: AnalyticsSource[],
  query: string,
  sort: SourceSort,
  ascending: boolean,
  denominator: number,
): AnalyticsSource[] {
  const term = query.trim().toLowerCase();
  return sources
    .filter((source) => source.domain.toLowerCase().includes(term))
    .sort((a, b) => {
      if (sort === 'domain') return (ascending ? 1 : -1) * collator.compare(a.domain, b.domain);
      const left = sort === 'frequency' ? sourceFrequency(a, denominator) : a[sort];
      const right = sort === 'frequency' ? sourceFrequency(b, denominator) : b[sort];
      return (
        compareNullable(left, right, ascending) ||
        b.citations - a.citations ||
        collator.compare(a.domain, b.domain)
      );
    });
}

export function sortSearchSites(
  sites: AnalyticsSearchSite[],
  sort: SearchSort,
  ascending: boolean,
): AnalyticsSearchSite[] {
  return [...sites].sort((a, b) => {
    const result =
      sort === 'brand'
        ? (ascending ? 1 : -1) * collator.compare(a.brand, b.brand)
        : compareNullable(a[sort], b[sort], ascending);
    return result || collator.compare(a.brand, b.brand) || collator.compare(a.site_url, b.site_url);
  });
}
