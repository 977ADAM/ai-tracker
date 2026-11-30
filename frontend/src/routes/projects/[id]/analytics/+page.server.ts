import type { PageServerLoad } from './$types';
import { error } from '@sveltejs/kit';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';

export const load: PageServerLoad = async ({ params }) => {
  try {
    const { id, name, brand } = await getProjectsResource(projectPath(params.id), publicProject);
    if (id !== params.id) throw new Error('Некорректный проект');
    return { project: { id, name, brand } };
  } catch {
    error(404, 'Не удалось загрузить проект');
  }
};
