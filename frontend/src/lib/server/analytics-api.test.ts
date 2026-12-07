import { afterEach, expect, it, vi } from 'vitest';
import { proxyProjects } from './projects-api';
import { validateAnalyticsPath } from './analytics-api';

const path = '/api/v1/projects/p/analytics';
afterEach(() => vi.unstubAllGlobals());

it('rejects all retired analytics endpoints before upstream', async () => {
  const fetcher = vi.fn(async () => new Response(''));
  vi.stubGlobal('fetch', fetcher);
  for (const route of [
    'series',
    'overview',
    'timeline',
    'models',
    'competitors',
    'prompts',
    'sources',
    'search',
    'dashboard',
    'export?format=csv',
  ]) {
    const url = `${path}/${route}`;
    expect((await proxyProjects(new Request('http://localhost' + url), url, 'GET')).status).toBe(
      400,
    );
  }
  expect(fetcher).not.toHaveBeenCalled();
});

it('accepts only current analytics paths and valid filters', () => {
  for (const route of ['prompt-dashboard', 'prompt-details']) {
    const url = `http://localhost${path}/${route}`;
    expect(() =>
      validateAnalyticsPath(new URL(url + '?groups=A&groups=B&complete_only=true'), 'GET'),
    ).not.toThrow();
    for (const query of ['?series_key=s', '?group=A&group=B', '?complete_only=1', '?unknown=x']) {
      expect(() => validateAnalyticsPath(new URL(url + query), 'GET')).toThrow();
    }
    expect(() => validateAnalyticsPath(new URL(url), 'POST')).toThrow();
  }
});
