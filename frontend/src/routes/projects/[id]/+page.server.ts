import type { PageServerLoad } from './$types';
import { loadPromptAnalytics } from '$lib/server/prompt-dashboard-load';
import { error } from '@sveltejs/kit';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';

export const load: PageServerLoad = async ({ params, url }) => {
  const project = await getProjectsResource(projectPath(params.id), publicProject).catch(() =>
    error(404, 'Проект не найден или API недоступен'),
  );
  return { project, prompt: await loadPromptAnalytics(params.id, url.search) };
};
