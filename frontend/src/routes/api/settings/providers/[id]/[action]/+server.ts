import { json } from '@sveltejs/kit';
import type { RequestHandler } from './$types';
import { proxyJson, settingsProviderPath } from '$lib/server/python-api';

export const POST: RequestHandler = ({ request, params: { id, action } }) => {
  if (action !== 'models' && action !== 'test')
    return json({ detail: 'Неизвестная операция' }, { status: 404 });
  try {
    return proxyJson(request, settingsProviderPath(id, action), 'POST');
  } catch {
    return json({ detail: 'Неизвестный провайдер' }, { status: 400 });
  }
};
