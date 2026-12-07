import { fail, redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
import type { Actions, PageServerLoad } from './$types';
import { batchDetail, cancelBatch } from '$lib/server/prompt-executions-api';
export const load: PageServerLoad = async ({ params }) => {
  return { projectId: params.id, batch: await batchDetail(params.id, params.batchId) };
};
export const actions: Actions = {
  cancel: async ({ params, request }) => {
    try {
      const form = await request.formData();
      if (form.get('confirm') !== 'yes') return fail(400, { message: 'Подтвердите отмену' });
      await cancelBatch(params.id, params.batchId);
    } catch (e) {
      return fail(400, { message: e instanceof Error ? e.message : 'Не удалось отменить запуск' });
    }
    redirect(
      303,
      `${base}/projects/${encodeURIComponent(params.id)}/batches/${encodeURIComponent(params.batchId)}`,
    );
  },
};
