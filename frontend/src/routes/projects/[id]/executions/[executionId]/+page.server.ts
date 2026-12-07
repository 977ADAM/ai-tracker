import { error, fail, redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { PageServerLoad, Actions } from './$types';
import { promptModeEnabled } from '$lib/server/prompt-dashboard-load';
import { executionDetail, changeExecution } from '$lib/server/prompt-executions-api';
export const load: PageServerLoad = async ({ params }) => {
  if (!promptModeEnabled()) error(404, 'Режим выполнений выключен');
  return { projectId: params.id, execution: await executionDetail(params.id, params.executionId) };
};
export const actions: Actions = {
  change: async ({ params, request }) => {
    if (!promptModeEnabled()) return fail(409, { message: 'Режим выполнений выключен' });
    let id: string;
    try {
      const form = await request.formData();
      const action = form.get('operation');
      if (action !== 'cancel' && action !== 'rerun' && action !== 'retry') return fail(400, { message: 'Неизвестное действие' });
      if (form.get('confirm') !== 'yes') return fail(400, { message: 'Подтвердите действие' });
      const kind = form.get('kind'), attempt = form.get('attempt');
      if (action === 'retry' && ((kind !== 'model' && kind !== 'search') || typeof attempt !== 'string')) return fail(400, { message: 'Некорректная попытка' });
      id = await changeExecution(params.id, params.executionId, action, kind === 'model' || kind === 'search' ? kind : undefined, typeof attempt === 'string' ? attempt : undefined);
    } catch (e) { return fail(400, { message: e instanceof Error ? e.message : 'Не удалось выполнить действие' }); }
    redirect(303, `${base}/projects/${encodeURIComponent(params.id)}/executions/${id}`);
  },
};
