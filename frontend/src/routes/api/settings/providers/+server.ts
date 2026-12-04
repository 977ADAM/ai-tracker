import type { RequestHandler } from './$types';
import { proxyJson } from '$lib/server/python-api';

export const GET: RequestHandler = ({ request }) =>
  proxyJson(request, '/api/settings/providers', 'GET');
export const POST: RequestHandler = ({ request }) =>
  proxyJson(request, '/api/settings/providers', 'POST');
