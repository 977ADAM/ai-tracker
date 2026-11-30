import { projectRequest } from '$lib/project-client';
import type { AnalyticsOverview, AnalyticsQuery, AnalyticsSeries } from '$lib/analytics-types';

function analyticsPath(projectId: string, endpoint: 'overview' | 'series'): string {
  if (!/^[a-zA-Z0-9_-]{1,100}$/.test(projectId)) throw new Error('Некорректный ID проекта');
  return `/api/projects/${projectId}/analytics/${endpoint}`;
}

export async function getAnalyticsOverview(
  projectId: string,
  filters: AnalyticsQuery = {},
): Promise<AnalyticsOverview> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined) params.set(key, String(value));
  }
  const query = params.toString();
  const result = await projectRequest<AnalyticsOverview>(
    analyticsPath(projectId, 'overview') + (query ? `?${query}` : ''),
  );
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  return result;
}

export async function getAnalyticsSeries(projectId: string): Promise<AnalyticsSeries> {
  const result = await projectRequest<AnalyticsSeries>(analyticsPath(projectId, 'series'));
  if (result?.project_id !== projectId) throw new Error('Некорректный проект аналитики');
  return result;
}
