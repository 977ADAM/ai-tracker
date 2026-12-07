import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';
import { promptModeEnabled } from '$lib/server/prompt-dashboard-load';
import { batchHistory } from '$lib/server/prompt-executions-api';
export const load: PageServerLoad = async ({ params, url }) => {
  if (!promptModeEnabled()) error(404, 'Режим выполнений выключен');
  const [project, history] = await Promise.all([getProjectsResource(projectPath(params.id), publicProject), batchHistory(params.id,url.searchParams.get('cursor'))]);
  return { project, history };
};
