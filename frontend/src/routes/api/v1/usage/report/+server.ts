import type { RequestHandler } from './$types';
import { proxyJson } from '$lib/server/python-api';

export const POST: RequestHandler = ({ request }) =>
  proxyJson(request, '/api/v1/usage/report', 'POST');
