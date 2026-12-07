import { error, fail, redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { Actions, PageServerLoad } from './$types';
import { getProjectsResource, projectPath, publicProject } from '$lib/server/projects-api';
import { promptModeEnabled } from '$lib/server/prompt-dashboard-load';
import { executionHistory, startExecution, uuid } from '$lib/server/prompt-executions-api';
export const load: PageServerLoad = async ({ params, url }) => {
  if (!promptModeEnabled()) error(404, 'Режим выполнений выключен');
  const [project, history] = await Promise.all([
    getProjectsResource(projectPath(params.id), publicProject),
    executionHistory(params.id, params.promptId, url.searchParams.get('cursor')),
  ]);
  return { project, history, promptId: uuid(params.promptId), prompt: project.queries.find(p => p.id === params.promptId) ?? null };
};
export const actions: Actions = {
  start: async ({ params, request }) => {
    if (!promptModeEnabled()) return fail(409, { message: 'Режим выполнений выключен' });
    let id: string;
    try {
      const form = await request.formData();
      if (form.get('confirm') !== 'yes') return fail(400, { message: 'Подтвердите возможные расходы API' });
      const project = await getProjectsResource(projectPath(params.id), publicProject);
      const connections = form.getAll('connection');
      if (!connections.every((c): c is string => typeof c === 'string' && project.connections.some(p => p.connection_id === c))) return fail(400, { message: 'Некорректный выбор моделей' });
      id = await startExecution(params.id, params.promptId, connections, form.get('search') === 'yes');
    } catch (e) { return fail(400, { message: e instanceof Error ? e.message : 'Не удалось запустить промпт' }); }
    redirect(303, `${base}/projects/${encodeURIComponent(params.id)}/executions/${id}`);
  },
};
