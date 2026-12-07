import { error } from '@sveltejs/kit';
import { apiOrigin, DEFAULT_TIMEOUT_MS } from '$lib/server/python-api';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = async ({ params, url, getClientAddress }) => {
  const loopback = ['127.0.0.1', '::1', '::ffff:127.0.0.1'];
  if (
    !['localhost', '127.0.0.1', '[::1]'].includes(url.hostname) ||
    !loopback.includes(getClientAddress())
  ) {
    error(403, 'Просмотр базы доступен только на локальном сервере');
  }

  const segments = params.path.split('/');
  const [resource, schema, table, ...extra] = segments;
  const browser = resource === 'browser' && !schema;
  const tables = resource === 'tables' && (!schema || (table && !extra.length));
  if ((!browser && !tables) || segments.some((part) => !part || part === '.' || part === '..'))
    error(404, 'Страница не найдена');

  try {
    const path = segments.map(encodeURIComponent).join('/');
    const upstream = await fetch(
      `${apiOrigin()}/api/v1/database/${path}${browser ? url.search : ''}`,
      {
        redirect: 'error',
        signal: AbortSignal.timeout(DEFAULT_TIMEOUT_MS),
      },
    );
    const headers = new Headers({ 'cache-control': 'no-store' });
    for (const name of ['content-type', 'content-security-policy', 'x-content-type-options']) {
      const value = upstream.headers.get(name);
      if (value) headers.set(name, value);
    }
    return new Response(upstream.body, { status: upstream.status, headers });
  } catch {
    error(502, 'Не удалось получить данные PostgreSQL');
  }
};
