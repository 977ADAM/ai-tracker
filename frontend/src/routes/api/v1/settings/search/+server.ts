import type { RequestHandler } from './$types';
import { proxyJson } from '$lib/server/python-api';

export const GET: RequestHandler = ({ request }) =>
  proxyJson(request, '/api/v1/settings/search', 'GET');
export const PUT: RequestHandler = ({ request }) =>
  proxyJson(request, '/api/v1/settings/search', 'PUT');
