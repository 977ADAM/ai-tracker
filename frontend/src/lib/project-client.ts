import type { Progress } from '$lib/project-types';
export class ProjectRequestError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message);
    this.name = 'ProjectRequestError';
  }
}

export async function projectRequest<T>(
  path: string,
  method = 'GET',
  payload?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    method,
    ...(signal ? { signal } : {}),
    headers: payload === undefined ? undefined : { 'content-type': 'application/json' },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  if (response.status === 204) return undefined as T;
  const value = await response.json();
  if (!response.ok)
    throw new ProjectRequestError(
      typeof value?.detail === 'string' ? value.detail : 'Не удалось выполнить запрос',
      response.status,
    );
  return value as T;
}
export const percent = (value: number | null) =>
  value == null ? '—' : Math.round(value * 100) + '%';
export const sentimentLabels: Record<string, string> = {
  positive: 'Положительная',
  neutral: 'Нейтральная',
  negative: 'Отрицательная',
  unknown: 'Не определена',
};
export const measurementLabels: Record<string, string> = {
  queued: 'В очереди',
  running: 'Выполняется',
  completed: 'Завершён',
  failed: 'Ошибка',
  cancelled: 'Отменён',
  interrupted: 'Прерван',
};
import { base } from '$app/paths';

/** All counters matter: sentiment or search can finish without a new model answer. */
export function sameProgress(a: Progress, b: Progress): boolean {
  return (
    a.model_done === b.model_done &&
    a.model_total === b.model_total &&
    a.sentiment_done === b.sentiment_done &&
    a.sentiment_total === b.sentiment_total &&
    a.search_done === b.search_done &&
    a.search_total === b.search_total
  );
}

export const isActiveMeasurement = (status: string) => status === 'queued' || status === 'running';
