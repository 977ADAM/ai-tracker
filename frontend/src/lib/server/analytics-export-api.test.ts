import { afterEach, expect, it, vi } from 'vitest';
import { proxyProjects } from './projects-api';
import { exportMaxBytes, exportMediaTypes } from '$lib/analytics-export-types';

const path = '/api/v1/projects/p/analytics/prompt-export';
const request = (suffix: string, method = 'GET') =>
  new Request('http://localhost' + path + suffix, { method });
const proxy = (suffix: string, method = 'GET') =>
  proxyProjects(request(suffix, method), path + suffix, method);
afterEach(() => vi.unstubAllGlobals());

it('proxies binary bytes without JSON parsing or unsafe upstream headers', async () => {
  const bytes = new Uint8Array([0x50, 0x4b, 0, 0xff]);
  const fetcher = vi.fn(
    async () =>
      new Response(bytes, {
        headers: {
          'content-type': exportMediaTypes.xlsx,
          'content-disposition': 'attachment; filename="untrusted.xlsx"',
          'set-cookie': 'private=value',
        },
      }),
  );
  vi.stubGlobal('fetch', fetcher);
  const suffix = '?format=xlsx&group=sales';
  const response = await proxy(suffix);
  expect(response.status).toBe(200);
  expect(new Uint8Array(await response.arrayBuffer())).toEqual(bytes);
  expect(response.headers.get('content-disposition')).toBe(
    'attachment; filename="analytics-p.xlsx"',
  );
  expect(response.headers.get('set-cookie')).toBeNull();
  expect(response.headers.get('cache-control')).toBe('no-store');
  expect(response.headers.get('x-content-type-options')).toBe('nosniff');
  expect(fetcher).toHaveBeenCalledWith(
    expect.stringContaining(path + suffix),
    expect.objectContaining({ method: 'GET', redirect: 'error' }),
  );
});

it('preserves CSV encoding and public API errors', async () => {
  const bytes = new TextEncoder().encode('\ufeff"section","text"\r\n"Prompts","Привет"\r\n');
  vi.stubGlobal(
    'fetch',
    async () => new Response(bytes, { headers: { 'content-type': 'text/csv; charset=utf-8' } }),
  );
  const response = await proxy('?format=csv');
  expect(response.headers.get('content-type')).toBe('text/csv; charset=utf-8');
  expect(new Uint8Array(await response.arrayBuffer())).toEqual(bytes);
  vi.stubGlobal(
    'fetch',
    async () =>
      new Response(JSON.stringify({ detail: 'Сократите период', private: 'secret' }), {
        status: 400,
      }),
  );
  const error = await proxy('?format=csv');
  expect(error.status).toBe(400);
  expect(await error.json()).toEqual({ detail: 'Сократите период' });
});

it('rejects invalid format, repeated filters, non-GET and format on JSON routes before fetching', async () => {
  const fetcher = vi.fn(async () => new Response(''));
  vi.stubGlobal('fetch', fetcher);
  for (const suffix of [
    '',
    '?format=pdf',
    '?format=csv&format=xlsx',
    '?format=csv&group=a&group=b',
    '?format=csv&include_sources=true',
    '?format=csv&series_key=s',
  ]) {
    expect((await proxy(suffix)).status).toBe(400);
  }
  expect((await proxy('?format=csv', 'POST')).status).toBe(400);
  const overview = '/api/v1/projects/p/analytics/prompt-details?format=csv';
  expect(
    (await proxyProjects(new Request('http://localhost' + overview), overview, 'GET')).status,
  ).toBe(400);
  expect(fetcher).not.toHaveBeenCalled();
});

it('rejects unexpected upstream media types and content-length over the limit', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response('<html>error</html>', { headers: { 'content-type': 'text/html' } }),
  );
  expect((await proxy('?format=xlsx')).status).toBe(502);
  vi.stubGlobal(
    'fetch',
    async () =>
      new Response('x', {
        headers: { 'content-type': 'text/csv', 'content-length': String(exportMaxBytes + 1) },
      }),
  );
  expect((await proxy('?format=csv')).status).toBe(502);
});

it('bounds a streamed response even without Content-Length', async () => {
  vi.stubGlobal(
    'fetch',
    async () =>
      new Response(
        new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(new Uint8Array(exportMaxBytes));
            controller.enqueue(new Uint8Array(1));
            controller.close();
          },
        }),
        { headers: { 'content-type': 'text/csv' } },
      ),
  );
  expect((await proxy('?format=csv')).status).toBe(502);
});
