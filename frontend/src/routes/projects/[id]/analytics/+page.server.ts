import type { PageServerLoad } from './$types';
import { loadPromptAnalytics, promptModeEnabled } from '$lib/server/prompt-dashboard-load';
import { error } from '@sveltejs/kit';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';

export const load: PageServerLoad = async ({ params, url }) => {
  try {
    const { id, name, brand } = await getProjectsResource(projectPath(params.id), publicProject);
    if (id !== params.id) throw new Error('Некорректный проект');
    return { project: { id, name, brand }, prompt: promptModeEnabled() ? await loadPromptAnalytics(id,url.search,true) : null };
  } catch {
    error(404, 'Не удалось загрузить проект');
  }
};
