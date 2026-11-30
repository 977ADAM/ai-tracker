import { projectRequest } from '$lib/project-client';
import type {
  AnalyticsOverview,
  AnalyticsQuery,
  AnalyticsSeries,
  AnalyticsTimeline,
} from '$lib/analytics-types';

function analyticsPath(projectId: string, endpoint: 'overview' | 'series' | 'timeline'): string {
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
): Promise<AnalyticsOverview> {
  const result = await projectRequest<AnalyticsOverview>(
    analyticsPath(projectId, 'overview') + queryString(filters),
  );
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  return result;
}

export async function getAnalyticsSeries(projectId: string): Promise<AnalyticsSeries> {
  const result = await projectRequest<AnalyticsSeries>(analyticsPath(projectId, 'series'));
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  return result;
}

export async function getAnalyticsTimeline(
  projectId: string,
  filters: AnalyticsQuery = {},
): Promise<AnalyticsTimeline> {
  const result = await projectRequest<AnalyticsTimeline>(
    analyticsPath(projectId, 'timeline') + queryString(filters),
  );
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  if (!Array.isArray(result.timeline)) throw new Error('Некорректный ответ динамики');
  return result;
}
