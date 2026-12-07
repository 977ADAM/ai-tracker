export const executionActive = (status: string) => status === 'queued' || status === 'running';
const labels: Record<string, string> = {
  queued: 'В очереди',
  running: 'Выполняется',
  completed: 'Завершено',
  failed: 'Ошибка',
  interrupted: 'Прервано',
  cancelled: 'Отменено',
  pending: 'Ожидает',
  sent: 'Отправлено',
  waiting: 'Ожидание результата',
  success: 'Успешно',
  error: 'Ошибка',
};
export const executionLabel = (status: string) => labels[status] ?? status;
export type AttemptState = {
  id: string;
  key: string;
  attempt: number;
  status: string;
  legacy_imported: boolean;
};
export function canRetry(
  parent: { status: string; legacy_imported: boolean },
  row: AttemptState,
  rows: AttemptState[],
) {
  return (
    !parent.legacy_imported &&
    !row.legacy_imported &&
    ['completed', 'failed', 'interrupted'].includes(parent.status) &&
    ['error', 'interrupted'].includes(row.status) &&
    !rows.some((other) => other.key === row.key && other.attempt > row.attempt)
  );
}
export function utcTime(value: string | null) {
  return value === null
    ? '—'
    : new Intl.DateTimeFormat('ru-RU', {
        dateStyle: 'short',
        timeStyle: 'short',
        timeZone: 'UTC',
      }).format(new Date(value)) + ' UTC';
}

export function costLabel(
  cost: { entries: number; priced_entries: number; known_cost_usd: string | null } | null,
) {
  if (!cost || cost.entries === 0) return 'Нет связанных расходов';
  if (cost.known_cost_usd === null) return `Стоимость неизвестна (${cost.entries} операций)`;
  return `$${cost.known_cost_usd} · рассчитано ${cost.priced_entries} из ${cost.entries}`;
}
