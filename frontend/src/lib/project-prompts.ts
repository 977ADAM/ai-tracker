import { presetDates } from '$lib/analytics-filters';
import type { Measurement } from '$lib/project-types';

export type MentionTotals = {
  mentioned: number;
  successful: number;
  positive: number;
  neutral: number;
  negative: number;
  unknown: number;
};

export type MentionFilters = {
  start_date?: string;
  end_date?: string;
  series_key?: string;
  connection_id?: string;
  group?: string;
  category?: string;
  complete_only?: boolean;
};

export type FilterOption = { value: string; label: string; kind?: string };
export type MentionFilterOptions = {
  series: FilterOption[];
  connections: FilterOption[];
  groups: string[];
  categories: string[];
};

type Sentiment = { positive: number; neutral: number; negative: number; unknown: number };

const emptyTotals = (): MentionTotals => ({
  mentioned: 0,
  successful: 0,
  positive: 0,
  neutral: 0,
  negative: 0,
  unknown: 0,
});

function dateRange(filters: MentionFilters, now: Date): { start: string; end: string } {
  if (filters.start_date && filters.end_date) {
    return { start: filters.start_date, end: filters.end_date };
  }
  const dates = presetDates(30, now);
  return { start: dates.start_date ?? '', end: dates.end_date ?? '' };
}

function scopedMeasurements(
  measurements: Measurement[],
  filters: MentionFilters,
  now: Date,
): Measurement[] {
  const { start, end } = dateRange(filters, now);
  const completeOnly = filters.complete_only ?? false;
  return measurements.filter(
    (measurement) =>
      measurement.status === 'completed' &&
      measurement.created_at.slice(0, 10) >= start &&
      measurement.created_at.slice(0, 10) <= end &&
      (!completeOnly || !measurement.incomplete) &&
      (!filters.series_key || measurement.series_key === filters.series_key),
  );
}

function measurementPart(
  measurement: Measurement,
  filters: MentionFilters,
): { mentioned: number; successful: number; sentiment: Sentiment } | null {
  const aggregates = measurement.aggregates;
  if (filters.connection_id) {
    const model = aggregates.models.find((item) => item.connection_id === filters.connection_id);
    return model
      ? { mentioned: model.mentioned, successful: model.successful, sentiment: model.sentiment }
      : null;
  }
  if (filters.group || filters.category) {
    let mentioned = 0;
    let successful = 0;
    const sentiment = { positive: 0, neutral: 0, negative: 0, unknown: 0 };
    let matched = false;
    for (const query of aggregates.queries) {
      if (filters.group && (query.group ?? '') !== filters.group) continue;
      if (filters.category && (query.category ?? '') !== filters.category) continue;
      matched = true;
      mentioned += query.mentioned;
      successful += query.successful;
      sentiment.positive += query.sentiment.positive;
      sentiment.neutral += query.sentiment.neutral;
      sentiment.negative += query.sentiment.negative;
      sentiment.unknown += query.sentiment.unknown;
    }
    return matched ? { mentioned, successful, sentiment } : null;
  }
  return {
    mentioned: aggregates.mentioned,
    successful: aggregates.successful,
    sentiment: aggregates.sentiment,
  };
}

/** Sums mentions over the period and the selected series only. */
export function aggregateMentions(
  measurements: Measurement[],
  filters: MentionFilters = {},
  now = new Date(),
): { totals: MentionTotals; measurementCount: number } {
  const totals = emptyTotals();
  let measurementCount = 0;
  for (const measurement of scopedMeasurements(measurements, filters, now)) {
    const part = measurementPart(measurement, filters);
    if (!part) continue;
    totals.mentioned += part.mentioned;
    totals.successful += part.successful;
    totals.positive += part.sentiment.positive;
    totals.neutral += part.sentiment.neutral;
    totals.negative += part.sentiment.negative;
    totals.unknown += part.sentiment.unknown;
    measurementCount += 1;
  }
  return { totals, measurementCount };
}

/** Dropdown values are built from the period/series scope, not the detail filters. */
export function mentionFilterOptions(
  measurements: Measurement[],
  filters: MentionFilters = {},
  now = new Date(),
): MentionFilterOptions {
  const series = new Map<string, { completed: number; total: number; last: string }>();
  for (const measurement of measurements) {
    const entry = series.get(measurement.series_key) ?? { completed: 0, total: 0, last: '' };
    entry.total += 1;
    if (measurement.status === 'completed') entry.completed += 1;
    if (measurement.created_at > entry.last) entry.last = measurement.created_at;
    series.set(measurement.series_key, entry);
  }
  const scope = scopedMeasurements(
    measurements,
    { ...filters, connection_id: undefined, group: undefined, category: undefined },
    now,
  );
  const connections = new Map<string, { label: string; kind?: string }>();
  const groups = new Set<string>();
  const categories = new Set<string>();
  for (const measurement of scope) {
    for (const connection of measurement.snapshot.connections) {
      if (!connections.has(connection.connection_id)) {
        connections.set(connection.connection_id, {
          label: `${connection.name} · ${connection.model} · ${connection.answer_mode}`,
          ...(connection.provider_id || connection.kind
            ? { kind: connection.provider_id || connection.kind }
            : {}),
        });
      }
    }
    for (const group of measurement.aggregates.groups ?? []) groups.add(group.name);
    for (const query of measurement.aggregates.queries) {
      if (query.category) categories.add(query.category);
    }
  }
  return {
    series: [...series.entries()]
      .sort((a, b) => b[1].last.localeCompare(a[1].last))
      .map(([key, value]) => ({
        value: key,
        label: `${value.last.slice(0, 10)} · ${value.completed}/${value.total} завершено · ${key.slice(0, 8)}`,
      })),
    connections: [...connections.entries()]
      .sort((a, b) => a[1].label.localeCompare(b[1].label, 'ru'))
      .map(([value, item]) => ({ value, ...item })),
    groups: [...groups].sort((a, b) => a.localeCompare(b, 'ru')),
    categories: [...categories].sort((a, b) => a.localeCompare(b, 'ru')),
  };
}
