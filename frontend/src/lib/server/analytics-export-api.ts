import { apiOrigin } from './python-api';
import { validateAnalyticsPath } from './analytics-api';
import { exportFormat, exportMaxBytes, exportMediaTypes } from '$lib/analytics-export-types';

export const analyticsExportRoute =
  /^\/api\/v1\/projects\/([a-zA-Z0-9_-]{1,100})\/analytics\/(export|prompt-export)$/;

/** Export accepts the same filters as overview, plus one explicit format. */
export function validateAnalyticsExportPath(path: string, method: string) {
  const match = analyticsExportRoute.exec(path.split('?')[0]);
  const url = new URL(path, 'http://local');
  const format = url.searchParams.get('format');
  if (!match || url.hash || !exportFormat(format) || url.searchParams.getAll('format').length !== 1)
    throw new Error('Некорректный формат отчёта');
  url.pathname = `/api/v1/projects/${match[1]}/analytics/${match[2] === 'prompt-export' ? 'prompt-details' : 'overview'}`;
  url.searchParams.delete('format');
  validateAnalyticsPath(url, method);
  return { id: match[1], format };
}

const jsonError = (detail: string, status: number) =>
  new Response(JSON.stringify({ detail }), {
    status,
    headers: { 'content-type': 'application/json', 'cache-control': 'no-store' },
  });

/** Read at most the permitted number of bytes, including when Content-Length is absent. */
export async function boundedBody(
  response: Response,
  maxBytes: number,
): Promise<Uint8Array<ArrayBuffer>> {
  if (!response.body) throw new Error('Пустой ответ');
  if (Number(response.headers.get('content-length')) > maxBytes) {
    await response.body.cancel();
    throw new Error('Ответ слишком большой');
  }
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) {
        await reader.cancel();
        throw new Error('Ответ слишком большой');
      }
      chunks.push(value);
    }
  } finally {
    reader.releaseLock();
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return bytes;
}

/** The binary endpoint is separate from the JSON projection. Never forward upstream headers. */
export async function proxyAnalyticsExport(request: Request, path: string): Promise<Response> {
  let selection: ReturnType<typeof validateAnalyticsExportPath>;
  try {
    selection = validateAnalyticsExportPath(path, request.method);
  } catch {
    return jsonError('Некорректный запрос', 400);
  }
  const { id, format } = selection;
  try {
    const response = await fetch(apiOrigin() + path, {
      method: 'GET',
      redirect: 'error',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(60000)]),
    });
    if (!response.ok) {
      const bytes = await boundedBody(response, 64 * 1024);
      const error = JSON.parse(new TextDecoder().decode(bytes));
      return jsonError(
        typeof error?.detail === 'string' ? error.detail : 'Не удалось экспортировать отчёт',
        response.status,
      );
    }
    if (
      response.status !== 200 ||
      response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !==
        exportMediaTypes[format]
    ) {
      await response.body?.cancel();
      throw new Error('Некорректный тип отчёта');
    }
    const bytes = await boundedBody(response, exportMaxBytes);
    if (!bytes.length) throw new Error('Пустой отчёт');
    return new Response(bytes, {
      headers: {
        'content-type': exportMediaTypes[format] + (format === 'csv' ? '; charset=utf-8' : ''),
        'content-disposition': `attachment; filename="analytics-${id}.${format}"`,
        'cache-control': 'no-store',
        'x-content-type-options': 'nosniff',
      },
    });
  } catch {
    return jsonError('Не удалось получить файл аналитики', 502);
  }
}
