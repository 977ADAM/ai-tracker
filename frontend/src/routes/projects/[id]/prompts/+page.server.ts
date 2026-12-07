import { error, fail, redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { Actions, PageServerLoad } from './$types';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';
import { promptModeEnabled } from '$lib/server/prompt-dashboard-load';
import { startBatch, uuid } from '$lib/server/prompt-executions-api';
export const load: PageServerLoad = async ({ params }) => {
  if (!promptModeEnabled()) error(404, 'Режим выполнений выключен');
  return { project: await getProjectsResource(projectPath(params.id), publicProject) };
};
export const actions: Actions = {
  start: async ({ params, request }) => {
    if (!promptModeEnabled()) return fail(409, { message: 'Режим выполнений выключен' });
    let id: string;
    try {
      const form = await request.formData();
      if (form.get('confirm') !== 'yes') return fail(400, { message: 'Подтвердите возможные расходы API' });
      const project = await getProjectsResource(projectPath(params.id), publicProject);
      const prompts = form.getAll('prompt').map(uuid);
      const connections = form.getAll('connection');
      if (!prompts.every(id => project.queries.some(p => p.id === id))) return fail(400, { message: 'Некорректный выбор промптов' });
      if (!connections.every((c): c is string => typeof c === 'string' && project.connections.some(p => p.connection_id === c))) return fail(400, { message: 'Некорректный выбор моделей' });
      id = await startBatch(params.id, prompts, connections, form.get('search') === 'yes' && project.search_engines.length > 0);
    } catch (e) { return fail(400, { message: e instanceof Error ? e.message : 'Не удалось создать запуск' }); }
    redirect(303, `${base}/projects/${encodeURIComponent(params.id)}/batches/${id}`);
  },
};
