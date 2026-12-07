import { promptFilters, promptSearch } from '../prompt-dashboard';
import type { AnalyticsQuery } from '../analytics-types';
import type { PromptDashboardReport, PromptDetailsReport } from '../prompt-analytics-types';
import { getProjectsResource, projectPath } from './projects-api';
import { publicPromptDashboard, publicPromptDetails } from './prompt-analytics-api';

export const promptModeEnabled = () => ['1', 'true'].includes((process.env.AI_TRACKER_PROMPT_EXECUTION_ENABLED ?? '').trim().toLowerCase());
export async function loadPromptAnalytics(id: string, search: string, detailed = false) {
  let filters: AnalyticsQuery = promptFilters('');
  let dashboard: PromptDashboardReport | null = null;
  let details: PromptDetailsReport | null = null;
  let filterError = '', detailsError = '';
  try {
    filters = promptFilters(search);
    const path = projectPath(id) + '/analytics/';
    const query = promptSearch('', filters);
    dashboard = await getProjectsResource(path+'prompt-dashboard'+query, value => publicPromptDashboard(value,id));
    if (detailed) {
      try { details = await getProjectsResource(path+'prompt-details'+query, value => publicPromptDetails(value,id)); }
      catch { detailsError = 'Не удалось загрузить детализацию. Повторите попытку.'; }
    }
  } catch (e) { filterError = e instanceof Error ? e.message : 'Не удалось загрузить аналитику промптов'; }
  return { filters, dashboard, details, filterError, detailsError, seriesRemoved: new URLSearchParams(search).has('series_key') };
}
