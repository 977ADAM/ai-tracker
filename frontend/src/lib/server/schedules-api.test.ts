import { afterEach, describe, expect, it, vi } from 'vitest';
import { proxyProjects, publicSchedule } from './projects-api';

const path = '/api/v1/projects/p1/schedule';
const schedule = {
  enabled: true,
  frequency: 'weekly',
  timezone: 'UTC',
  time: '09:00',
  weekdays: [1, 3],
  month_day: null,
  interval_days: null,
  anchor_date: null,
  next_run_at: '2026-12-02T09:00:00Z',
};
const saved = { revision: 1, scheduler_enabled: false, schedule };
const request = (suffix = '', method = 'GET', body?: unknown, origin?: string) =>
  new Request('http://localhost' + path + suffix, {
    method,
    headers: {
      ...(body === undefined ? {} : { 'content-type': 'application/json' }),
      ...(origin ? { origin } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

function upstream(value: unknown, status = 200) {
  const fetcher = vi.fn(async () => new Response(JSON.stringify(value), { status }));
  vi.stubGlobal('fetch', fetcher);
  return fetcher;
}
afterEach(() => vi.unstubAllGlobals());

describe('schedule BFF', () => {
  it('projects only public fields and supports an absent schedule', () => {
    expect(
      publicSchedule({ ...saved, secret: 'private', schedule: { ...schedule, secret: 'private' } }),
    ).toEqual(saved);
    expect(publicSchedule({ revision: 0, scheduler_enabled: false, schedule: null })).toEqual({
      revision: 0,
      scheduler_enabled: false,
      schedule: null,
    });
    expect(() =>
      publicSchedule({ ...saved, schedule: { ...schedule, frequency: 'bad' } }),
    ).toThrow();
  });

  it('forwards a GET and a versioned PUT', async () => {
    const fetcher = upstream(saved);
    const get = await proxyProjects(request(), path, 'GET');
    expect(await get.json()).toEqual(saved);
    const payload = {
      expected_revision: 0,
      schedule: { enabled: false, frequency: 'daily', timezone: 'UTC', time: '09:00' },
    };
    const put = await proxyProjects(request('', 'PUT', payload), path, 'PUT');
    expect(put.status).toBe(200);
    expect(fetcher).toHaveBeenLastCalledWith(
      expect.stringContaining(path),
      expect.objectContaining({ method: 'PUT', body: JSON.stringify(payload) }),
    );
  });

  it('preserves revision conflicts', async () => {
    upstream({ detail: 'Расписание уже изменено', private: 'secret' }, 409);
    const result = await proxyProjects(request('', 'PUT', {}), path, 'PUT');
    expect(result.status).toBe(409);
    expect(await result.json()).toEqual({ detail: 'Расписание уже изменено' });
  });

  it('projects preview dates only', async () => {
    const occurrences = ['2026-12-02T09:00:00Z'];
    upstream({ occurrences, secret: 'private' });
    const result = await proxyProjects(request('/preview', 'POST', {}), path + '/preview', 'POST');
    expect(await result.json()).toEqual({ occurrences });
  });

  it('projects paginated run history only', async () => {
    const run = {
      scheduled_for: '2026-12-02T09:00:00Z',
      decided_at: '2026-12-02T09:00:02Z',
      schedule_revision: 1,
      outcome: 'skipped_missed',
      measurement_id: null,
      batch_id: null,
    };
    upstream({ items: [{ ...run, secret: 'private' }], cursor: 'next', secret: 'private' });
    const suffix = '/runs?limit=1&cursor=abc';
    const result = await proxyProjects(request(suffix), path + suffix, 'GET');
    expect(await result.json()).toEqual({ items: [run], cursor: 'next' });
  });

  it('rejects unsupported routes, methods, query keys, and cross-origin writes', async () => {
    const fetcher = upstream(saved);
    for (const [suffix, method] of [
      ['', 'DELETE'],
      ['/preview', 'GET'],
      ['/runs', 'POST'],
      ['?limit=1', 'GET'],
      ['/runs?kind=model', 'GET'],
      ['/runs?limit=101', 'GET'],
      ['/runs?cursor=a&cursor=b', 'GET'],
      ['/private', 'GET'],
    ]) {
      expect((await proxyProjects(request(suffix, method), path + suffix, method)).status).toBe(
        400,
      );
    }
    expect(
      (await proxyProjects(request('', 'PUT', {}, 'http://other.example'), path, 'PUT')).status,
    ).toBe(403);
    expect(fetcher).not.toHaveBeenCalled();
  });
});
