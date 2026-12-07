import { projectRequest, ProjectRequestError } from '$lib/project-client';
import type {
  AnalyticsDashboardReport,
  AnalyticsModels,
  AnalyticsPrompts,
  AnalyticsOverview,
  AnalyticsQuery,
  AnalyticsSeries,
  AnalyticsTimeline,
} from '$lib/analytics-types';

function analyticsPath(
  projectId: string,
  endpoint: 'overview' | 'series' | 'timeline' | 'models' | 'prompts' | 'dashboard',
): string {
  if (!/^[a-zA-Z0-9_-]{1,100}$/.test(projectId)) throw new Error('Некорректный ID проекта');
  return `/api/v1/projects/${projectId}/analytics/${endpoint}`;
}

function queryString(filters: AnalyticsQuery): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (Array.isArray(value)) for (const item of value) params.append(key, item);
    else if (value !== undefined) params.set(key, String(value));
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

/** Only an absent route permits legacy mode, not a malformed or failed report. */
export async function getAnalyticsDashboard(
  projectId: string,
  filters: AnalyticsQuery = {},
  signal?: AbortSignal,
): Promise<AnalyticsDashboardReport | null> {
  let result: AnalyticsDashboardReport;
  try {
    result = await projectRequest<AnalyticsDashboardReport>(
      analyticsPath(projectId, 'dashboard') + queryString(filters),
      'GET',
      undefined,
      signal,
    );
  } catch (error) {
    if (
      !signal?.aborted &&
      error instanceof ProjectRequestError &&
      error.status === 404 &&
      error.message === 'Not Found'
    )
      return null;
    throw error;
  }
  if (
    result?.project_id !== projectId ||
    result.filters?.include_sources !== true ||
    !result.metrics ||
    !result.period ||
    !result.measurements ||
    ![
      result.timeline,
      result.models,
      result.competitors,
      result.prompts,
      result.groups,
      result.sources,
      result.search,
      result.series,
      result.option_models,
      result.option_prompts,
    ].every(Array.isArray) ||
    result.timeline.length !== result.measurements.included ||
    (result.option_error !== null && typeof result.option_error !== 'string')
  )
    throw new Error('Некорректный сводный отчёт аналитики');
  return result;
}
