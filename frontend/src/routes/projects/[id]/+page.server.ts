import type { PageServerLoad } from './$types';
import { error } from '@sveltejs/kit';
import { loadProjectData } from '$lib/server/projects-api';
export const load: PageServerLoad = async ({ params, parent }) => {
  try {
    const projectData = await loadProjectData(params.id);
    const { settingsProviders, loadError } = await parent();
    return { ...projectData, providers: settingsProviders, providerLoadError: loadError };
  } catch {
    error(404, 'Проект не найден или API недоступен');
  }
};
