import type { RequestHandler } from './$types';
import { proxyJson } from '$lib/server/python-api';

export const DELETE: RequestHandler = ({ request }) =>
  proxyJson(request, '/api/v1/settings/search/credentials', 'DELETE');
