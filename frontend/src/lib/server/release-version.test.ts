import { afterEach, expect, it, vi } from 'vitest';
import manifest from '../../../package.json';
import { proxyJson } from './python-api';

afterEach(() => vi.unstubAllGlobals());

it.each([manifest.version, '0.2.0-alpha.3'])(
  'forwards backend version %s without replacing it with the build version',
  async (version) => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ version, extra: 'ignored' }), {
          headers: { 'content-type': 'application/json' },
        }),
      ),
    );
    const response = await proxyJson(
      new Request('http://127.0.0.1:5173/clustering/tracker/api/v1/version'),
      '/api/v1/version',
      'GET',
    );
    expect(response.status).toBe(200);
    expect(await response.json()).toEqual({ version });
  },
);
