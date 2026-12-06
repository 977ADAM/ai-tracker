import type { PageServerLoad } from './$types';
import { error } from '@sveltejs/kit';
import {
  getProjectsResource,
  loadAllMeasurements,
  projectPath,
  publicProject,
} from '$lib/server/projects-api';
import { aggregateMentions, mentionFilterOptions } from '$lib/project-prompts';
import { parseAnalyticsQuery } from '$lib/analytics-filters';
import type { AnalyticsQuery } from '$lib/analytics-types';

export const load: PageServerLoad = async ({ params, url }) => {
  let filters: AnalyticsQuery = {};
  let filterError = '';
  try {
    filters = parseAnalyticsQuery(url.search);
  } catch (e) {
    filterError = e instanceof Error ? e.message : 'Некорректные фильтры';
  }
  try {
    const [project, measurements] = await Promise.all([
      getProjectsResource(projectPath(params.id), publicProject),
      loadAllMeasurements(params.id),
    ]);
    const { totals, measurementCount } = aggregateMentions(measurements, filters);
    return {
      project,
      mentions: totals,
      visibility: totals.successful > 0 ? totals.mentioned / totals.successful : null,
      measurementCount,
      filters,
      filterError,
      options: mentionFilterOptions(measurements, filters),
    };
  } catch {
    error(404, 'Проект не найден или API недоступен');
  }
};
