import { projectRequest } from '$lib/project-client';
import type {
  AnalyticsModels,
  AnalyticsPrompts,
  AnalyticsOverview,
  AnalyticsQuery,
  AnalyticsSeries,
  AnalyticsTimeline,
} from '$lib/analytics-types';

function analyticsPath(
  projectId: string,
  endpoint: 'overview' | 'series' | 'timeline' | 'models' | 'prompts',
): string {
  if (!/^[a-zA-Z0-9_-]{1,100}$/.test(projectId)) throw new Error('Некорректный ID проекта');
  return `/api/projects/${projectId}/analytics/${endpoint}`;
}

function queryString(filters: AnalyticsQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined) params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `?${query}` : '';
}

export async function getAnalyticsOverview(
  projectId: string,
  filters: AnalyticsQuery = {},
  signal?: AbortSignal,
): Promise<AnalyticsOverview> {
  const result = await projectRequest<AnalyticsOverview>(
    analyticsPath(projectId, 'overview') + queryString(filters),
    'GET',
    undefined,
    signal,
  );
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  return result;
}

export async function getAnalyticsSeries(
  projectId: string,
  signal?: AbortSignal,
): Promise<AnalyticsSeries> {
  const result = await projectRequest<AnalyticsSeries>(
    analyticsPath(projectId, 'series'),
    'GET',
    undefined,
    signal,
  );
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  if (!Array.isArray(result.items)) throw new Error('Некорректный список серий');
  return result;
}

export async function getAnalyticsTimeline(
  projectId: string,
  filters: AnalyticsQuery = {},
  signal?: AbortSignal,
): Promise<AnalyticsTimeline> {
  const result = await projectRequest<AnalyticsTimeline>(
    analyticsPath(projectId, 'timeline') + queryString(filters),
    'GET',
    undefined,
    signal,
  );
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  if (!Array.isArray(result.timeline)) throw new Error('Некорректный ответ динамики');
  return result;
}

export async function getAnalyticsModels(
  projectId: string,
  filters: AnalyticsQuery = {},
  signal?: AbortSignal,
): Promise<AnalyticsModels> {
  const result = await projectRequest<AnalyticsModels>(
    analyticsPath(projectId, 'models') + queryString(filters),
    'GET',
    undefined,
    signal,
  );
  if (result?.project_id !== projectId || !Array.isArray(result.models))
    throw new Error('Некорректный список моделей');
  return result;
}

export async function getAnalyticsPrompts(
  projectId: string,
  filters: AnalyticsQuery = {},
  signal?: AbortSignal,
): Promise<AnalyticsPrompts> {
  const result = await projectRequest<AnalyticsPrompts>(
    analyticsPath(projectId, 'prompts') + queryString(filters),
    'GET',
    undefined,
    signal,
  );
  if (
    result?.project_id !== projectId ||
    !Array.isArray(result.prompts) ||
    !Array.isArray(result.groups)
  )
    throw new Error('Некорректный список промптов');
  return result;
}
