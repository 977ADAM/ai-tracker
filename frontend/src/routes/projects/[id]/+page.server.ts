import type { PageServerLoad } from './$types';
import { loadPromptAnalytics, promptModeEnabled } from '$lib/server/prompt-dashboard-load';
import { error } from '@sveltejs/kit';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';
import { publicAnalytics } from '$lib/server/analytics-api';
import { analyticsSearch, parseAnalyticsQuery } from '$lib/analytics-filters';
import { projectVisibilityHistory } from '$lib/project-visibility';
import { previousPeriodQuery, projectKpis } from '$lib/project-kpis';
import type { AnalyticsDashboardReport, AnalyticsQuery } from '$lib/analytics-types';

export const load: PageServerLoad = async ({ params, url }) => {
  const project = await getProjectsResource(projectPath(params.id), publicProject).catch(() => error(404, 'Проект не найден или API недоступен'));
  const prompt = promptModeEnabled() ? await loadPromptAnalytics(params.id, url.search) : null;
  if (prompt) return { project, prompt };
  let filters: AnalyticsQuery = { complete_only: false };
  let filterError = '';
  let report: AnalyticsDashboardReport | null = null;
  try {
    filters = { ...parseAnalyticsQuery(url.search), complete_only: false };
    const path = `/api/v1/projects/${params.id}/analytics/dashboard`;
    report = await getProjectsResource(path + analyticsSearch('', filters), (value) => publicAnalytics(path, value) as AnalyticsDashboardReport);
  } catch (e) {
    filterError = e instanceof Error ? e.message : 'Не удалось загрузить аналитику';
  }
  let previous: AnalyticsDashboardReport | null = null;
  let comparisonError = '';
  if (report) {
    const query = previousPeriodQuery(report, filters);
    if (query) {
      try {
        const path = `/api/v1/projects/${params.id}/analytics/dashboard`;
        previous = await getProjectsResource(path + analyticsSearch('', query), (value) => publicAnalytics(path, value) as AnalyticsDashboardReport);
      } catch {
        comparisonError = 'Не удалось загрузить предыдущий период. Текущие показатели доступны.';
      }
    }
  }
  const metrics = report?.metrics;
  return {
    project, prompt: null, filters, filterError,
    options: { series: report?.series ?? [], models: report?.option_models ?? [], prompts: report?.option_prompts ?? [], error: report?.option_error ?? '' },
    reportLoaded: report !== null,
    kpis: report ? projectKpis(report, previous) : [],
    comparisonError,
    visibilityHistory: report ? projectVisibilityHistory(report) : null,
    mentions: metrics ? { mentioned: metrics.brand_mentions, successful: metrics.successful_answers, ...metrics.sentiment } : null,
    visibility: metrics?.visibility ?? null,
    measurementCount: report?.measurements.included ?? 0,
  };
};
