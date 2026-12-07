import type { ScheduleInput, ScheduleRun } from './project-types';

export const scheduleOutcomes: Record<ScheduleRun['outcome'], string> = {
  enqueued: 'Запуск поставлен в очередь',
  skipped_active: 'Пропущен: уже есть активное выполнение',
  skipped_missed: 'Пропущен: время запуска прошло',
  skipped_budget: 'Пропущен: ограничение бюджета',
  skipped_disabled: 'Пропущен: автоматический запуск отключён',
  failed: 'Ошибка создания запуска',
};

export function localDate(now: Date, timezone: string): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: timezone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(now);
  return ['year', 'month', 'day']
    .map((type) => parts.find((p) => p.type === type)?.value)
    .join('-');
}

export function defaultSchedule(): ScheduleInput {
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  return { enabled: false, frequency: 'weekly', timezone, time: '09:00', weekdays: [1] };
}

/** Never send fields belonging to an inactive frequency or server-generated fields. */
export function schedulePayload(draft: ScheduleInput): ScheduleInput {
  const { enabled, frequency, timezone, time } = draft;
  const result: ScheduleInput = { enabled, frequency, timezone: timezone.trim(), time };
  if (frequency === 'weekly') result.weekdays = [...(draft.weekdays ?? [])].sort((a, b) => a - b);
  if (frequency === 'monthly') result.month_day = draft.month_day ?? null;
  if (frequency === 'interval') {
    result.interval_days = draft.interval_days ?? null;
    result.anchor_date = draft.anchor_date || null;
  }
  return result;
}

export function scheduleDate(value: string, timezone: string): string {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return '—';
  try {
    return new Intl.DateTimeFormat('ru-RU', {
      timeZone: timezone,
      dateStyle: 'medium',
      timeStyle: 'short',
    }).format(date);
  } catch {
    return date.toISOString() + ' (UTC)';
  }
}
