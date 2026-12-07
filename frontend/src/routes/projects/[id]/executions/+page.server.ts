import type { PageServerLoad } from './$types';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';
import { executionHistory } from '$lib/server/prompt-executions-api';
export const load: PageServerLoad = async ({ params, url }) => {
  const [project, history] = await Promise.all([
    getProjectsResource(projectPath(params.id), publicProject),
    executionHistory(params.id, undefined, url.searchParams.get('cursor')),
  ]);
  return { project, history };
};
