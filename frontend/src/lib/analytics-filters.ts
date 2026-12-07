import type { AnalyticsModel, AnalyticsPrompt, AnalyticsQuery } from './analytics-types';

export const periodPresets = [7, 30, 90, 365] as const;
export type PeriodPreset = (typeof periodPresets)[number];
const textKeys = ['series_key', 'connection_id', 'model_key', 'group', 'category'] as const;
const dateKeys = ['start_date', 'end_date'] as const;
const listKeys = ['model_keys', 'groups'] as const;
const knownKeys = [...dateKeys, 'complete_only', ...textKeys, ...listKeys] as const;
export const sameSelection = (a?: string[], b?: string[]) =>
  JSON.stringify([...(a ?? [])].sort()) === JSON.stringify([...(b ?? [])].sort());
const dayMs = 86_400_000;

function dateMillis(value: string): number {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value.startsWith('0000-')) return NaN;
  const time = Date.parse(`${value}T00:00:00Z`);
  return Number.isFinite(time) && new Date(time).toISOString().slice(0, 10) === value ? time : NaN;
}

/** Compare filter values, not object key insertion order or undefined properties. */
export function hasAnalyticsDraftChanges(applied: AnalyticsQuery, draft: AnalyticsQuery): boolean {
  return knownKeys.some((key) =>
    key === 'complete_only'
      ? (applied.complete_only ?? true) !== (draft.complete_only ?? true)
      : key === 'model_keys' || key === 'groups'
        ? !sameSelection(applied[key], draft[key])
        : applied[key] !== draft[key],
  );
}

/** Match ANL-004: inclusive UTC dates, both or neither, maximum 366 days. */
export function validateAnalyticsQuery(query: AnalyticsQuery): void {
  const { start_date: start, end_date: end } = query;
  if (start !== undefined || end !== undefined) {
    if (!start || !end) throw new Error('Укажите обе даты периода.');
    const days = (dateMillis(end) - dateMillis(start)) / dayMs;
    if (!Number.isFinite(days) || days < 0 || days >= 366 || end === '9999-12-31')
      throw new Error('Укажите корректный период: не более 366 дней включительно.');
  }
  for (const key of textKeys) {
    const value = query[key];
    if (value !== undefined && (!value.trim() || Array.from(value).length > 512))
      throw new Error(`Некорректный фильтр: ${key}.`);
  }
  if (query.model_key !== undefined && !/^[0-9a-f]{64}$/.test(query.model_key))
    throw new Error('Некорректный идентификатор модели.');
  for (const [key, single] of [
    ['model_keys', 'model_key'],
    ['groups', 'group'],
  ] as const) {
    const values = query[key];
    if (values === undefined) continue;
    if (
      query[single] !== undefined ||
      !Array.isArray(values) ||
      !values.length ||
      values.length > 50 ||
      new Set(values).size !== values.length ||
      values.some(
        (value) =>
          !value.trim() ||
          Array.from(value).length > 512 ||
          (key === 'model_keys' && !/^[0-9a-f]{64}$/.test(value)),
      )
    )
      throw new Error(`Некорректный фильтр: ${key}.`);
  }
  if (query.complete_only !== undefined && typeof query.complete_only !== 'boolean')
    throw new Error('Некорректный фильтр полноты замеров.');
}

export function parseAnalyticsQuery(search: string): AnalyticsQuery {
  const params = new URLSearchParams(search);
  const query: AnalyticsQuery = {};
  for (const key of knownKeys) {
    const values = params.getAll(key);
    if (key === 'model_keys' || key === 'groups') {
      if (values.length) query[key] = values;
      continue;
    }
    if (values.length > 1) throw new Error(`Повторяющийся фильтр: ${key}.`);
    if (!values.length) continue;
    const value = values[0];
    if (key === 'complete_only') {
      if (value !== 'true' && value !== 'false')
        throw new Error('Некорректный фильтр полноты замеров.');
      query[key] = value === 'true';
    } else query[key] = value;
  }
  validateAnalyticsQuery(query);
  return query;
}

/** Keep unrelated URL parameters; never send them to Analytics API. */
export function analyticsSearch(search: string, query: AnalyticsQuery): string {
  validateAnalyticsQuery(query);
  const params = new URLSearchParams(search);
  for (const key of knownKeys) {
    params.delete(key);
    const value = query[key];
    if (Array.isArray(value)) for (const item of value) params.append(key, item);
    else if (value !== undefined) params.set(key, String(value));
  }
  const result = params.toString();
  return result ? `?${result}` : '';
}

export function presetDates(
  days: PeriodPreset,
  now = new Date(),
): Pick<AnalyticsQuery, 'start_date' | 'end_date'> {
  const end = now.toISOString().slice(0, 10);
  return {
    start_date: new Date(dateMillis(end) - (days - 1) * dayMs).toISOString().slice(0, 10),
    end_date: end,
  };
}

export function periodPreset(query: AnalyticsQuery, now = new Date()): PeriodPreset | null {
  if (!query.start_date && !query.end_date) return 30;
  return (
    periodPresets.find((days) => {
      const dates = presetDates(days, now);
      return dates.start_date === query.start_date && dates.end_date === query.end_date;
    }) ?? null
  );
}

/** Options must not be restricted by the active sample itself. */
export function optionsScope(query: AnalyticsQuery): AnalyticsQuery {
  const { start_date, end_date, series_key, complete_only } = query;
  return { start_date, end_date, series_key, complete_only };
}

export type FilterOption = { value: string; label: string };
export function includeSelected(
  options: FilterOption[],
  selected: string,
  label: string,
): FilterOption[] {
  return selected && !options.some((option) => option.value === selected)
    ? [...options, { value: selected, label }]
    : options;
}

export function modelOptions(models: AnalyticsModel[]): FilterOption[] {
  return Array.from(
    new Map(
      models.map((model) => [
        model.model_key,
        {
          value: model.model_key,
          label: `${model.name} · ${model.model} · ${model.answer_mode} · ${model.model_key.slice(0, 8)}`,
        },
      ]),
    ).values(),
  );
}

export function promptOptions(
  prompts: AnalyticsPrompt[],
  field: 'group' | 'category',
  other?: string | string[],
): FilterOption[] {
  const otherField = field === 'group' ? 'category' : 'group';
  const valueFor = (prompt: AnalyticsPrompt, key: 'group' | 'category') =>
    key === 'group' ? prompt.group || 'Без группы' : prompt.category;
  const values = prompts
    .filter(
      (prompt) =>
        !other ||
        (Array.isArray(other)
          ? other.includes(valueFor(prompt, otherField) ?? '')
          : valueFor(prompt, otherField) === other),
    )
    .map((prompt) => valueFor(prompt, field));
  return [...new Set(values.filter((value): value is string => value !== null && !!value.trim()))]
    .sort((a, b) => a.localeCompare(b, 'ru'))
    .map((value) => ({ value, label: value }));
}
