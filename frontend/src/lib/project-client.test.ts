import { afterEach, expect, it, vi } from 'vitest';
import { projectRequest, sameProgress } from './project-client';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
afterEach(() => vi.unstubAllGlobals());

it('requests the project API beneath the deployed base path', async () => {
  vi.stubGlobal('fetch', async (path: string) => {
    return path === '/clustering/tracker/api/v1/projects/p1?cursor=next'
      ? new Response(JSON.stringify({ id: 'p1' }))
      : new Response(JSON.stringify({ detail: 'Route not found' }), { status: 404 });
  });
  expect(await projectRequest('/api/v1/projects/p1?cursor=next')).toEqual({ id: 'p1' });
});

it('detects changes to every progress counter', () => {
  const progress = {
    model_done: 1,
    model_total: 3,
    sentiment_done: 0,
    sentiment_total: 1,
    search_done: 0,
    search_total: 3,
  };
  expect(sameProgress(progress, { ...progress })).toBe(true);
  for (const key of Object.keys(progress) as (keyof typeof progress)[]) {
    expect(sameProgress(progress, { ...progress, [key]: progress[key] + 1 })).toBe(false);
  }
});

it('exposes HTTP status for schedule conflicts while preserving the error message', async () => {
  vi.stubGlobal(
    'fetch',
    async () => new Response(JSON.stringify({ detail: 'Расписание изменено' }), { status: 409 }),
  );
  await expect(projectRequest('/api/v1/projects/p1/schedule', 'PUT', {})).rejects.toMatchObject({
    name: 'ProjectRequestError',
    status: 409,
    message: 'Расписание изменено',
  });
});
