import type {
  AnalyticsMetadata,
  AnalyticsPoint,
  AnalyticsQuery,
  AnalyticsTimeline,
} from '$lib/analytics-types';

import { sameSelection } from '$lib/analytics-filters';

export const timelineMetrics = [
  { key: 'visibility', label: 'Видимость бренда' },
  { key: 'share_of_voice', label: 'Доля присутствия (Share of Voice)' },
  { key: 'citation_rate', label: 'Цитирование сайта' },
  { key: 'positive_sentiment', label: 'Положительная тональность' },
  { key: 'coverage', label: 'Покрытие' },
  { key: 'first', label: 'Упоминание в первом абзаце' },
  { key: 'early', label: 'Упоминание во втором или третьем абзаце' },
  { key: 'late', label: 'Позднее упоминание' },
  { key: 'ahead', label: 'Упоминание раньше конкурентов' },
] as const;

export type TimelineMetric = (typeof timelineMetrics)[number]['key'];

export function timelineValue(point: AnalyticsPoint, metric: TimelineMetric): number | null {
  const value =
    metric === 'first' || metric === 'early' || metric === 'late' || metric === 'ahead'
      ? point.metrics.position[metric].share
      : point.metrics[metric];
  return value !== null && Number.isFinite(value) && value >= 0 && value <= 1 ? value : null;
}

/** Deltas already use percentage points. Never infer deltas suppressed by the backend. */
export function timelineDelta(point: AnalyticsPoint, metric: TimelineMetric): number | null {
  switch (metric) {
    case 'visibility':
      return point.visibility_delta_pp;
    case 'citation_rate':
      return point.citation_delta_pp;
    case 'positive_sentiment':
      return point.positive_sentiment_delta_pp;
    default:
      return null;
  }
}

export function hasTimelineDelta(metric: TimelineMetric): boolean {
  return metric === 'visibility' || metric === 'citation_rate' || metric === 'positive_sentiment';
}

const deltaFormatter = new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: 2,
  signDisplay: 'exceptZero',
});
export function formatTimelineDelta(value: number | null): string {
  return value === null || !Number.isFinite(value) ? '—' : `${deltaFormatter.format(value)} п.п.`;
}

const dateFormatter = new Intl.DateTimeFormat('ru-RU', {
  dateStyle: 'medium',
  timeStyle: 'medium',
  timeZone: 'UTC',
});
export function timelineDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : `${dateFormatter.format(date)} UTC`;
}

/** Pin the actual scope selected by overview, not another auto-selected series/date. */
export function timelineQuery(overview: AnalyticsMetadata): AnalyticsQuery {
  return {
    start_date: overview.period.start_date,
    end_date: overview.period.end_date,
    series_key: overview.series_key ?? undefined,
    complete_only: overview.filters.complete_only,
    connection_id: overview.filters.connection_id ?? undefined,
    model_key: overview.filters.model_key ?? undefined,
    group: overview.filters.group ?? undefined,
    category: overview.filters.category ?? undefined,
    ...(overview.filters.model_keys?.length ? { model_keys: overview.filters.model_keys } : {}),
    ...(overview.filters.groups?.length ? { groups: overview.filters.groups } : {}),
  };
}

/** Separate API calls are not atomic; detect obvious scope/count changes. */
export function sameTimelineScope(overview: AnalyticsMetadata, report: AnalyticsTimeline): boolean {
  return (
    overview.project_id === report.project_id &&
    overview.metric_version === report.metric_version &&
    overview.analytics_version === report.analytics_version &&
    overview.series_key === report.series_key &&
    overview.period.timezone === report.period.timezone &&
    overview.period.start_date === report.period.start_date &&
    overview.period.end_date === report.period.end_date &&
    overview.filters.complete_only === report.filters.complete_only &&
    overview.filters.connection_id === report.filters.connection_id &&
    overview.filters.model_key === report.filters.model_key &&
    overview.filters.group === report.filters.group &&
    overview.filters.category === report.filters.category &&
    sameSelection(overview.filters.model_keys, report.filters.model_keys) &&
    sameSelection(overview.filters.groups, report.filters.groups) &&
    overview.measurements.total === report.measurements.total &&
    overview.measurements.included === report.measurements.included &&
    overview.measurements.excluded === report.measurements.excluded &&
    overview.measurements.excluded_incomplete === report.measurements.excluded_incomplete &&
    overview.measurements.excluded_sample === report.measurements.excluded_sample &&
    report.timeline.length === report.measurements.included
  );
}

export const chartBounds = { width: 800, height: 240, left: 52, right: 778, top: 16, bottom: 212 };

/** Equally spaced measurements, not a calendar-time scale. A singleton is centered. */
export function timelineX(index: number, count: number): number {
  const { left, right } = chartBounds;
  return count <= 1 ? (left + right) / 2 : left + (index / (count - 1)) * (right - left);
}

/** A bounded number of labels for an ordinal (not calendar-time) axis. */
export function timelineTickIndices(count: number): number[] {
  if (count <= 0) return [];
  if (count <= 4) return Array.from({ length: count }, (_, i) => i);
  return Array.from({ length: 4 }, (_, i) => Math.round((i * (count - 1)) / 3));
}

const shortDateFormatter = new Intl.DateTimeFormat('ru-RU', {
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  timeZone: 'UTC',
});
export function timelineAxisDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '—' : shortDateFormatter.format(date);
}

export function timelineY(value: number): number {
  const { top, bottom } = chartBounds;
  return bottom - value * (bottom - top);
}

export function nearestTimelineIndex(x: number, count: number): number {
  const { left, right } = chartBounds;
  if (count <= 1 || !Number.isFinite(x)) return 0;
  return Math.max(0, Math.min(count - 1, Math.round(((x - left) / (right - left)) * (count - 1))));
}

export function timelineGeometry(points: AnalyticsPoint[], metric: TimelineMetric) {
  const dots = points.map((point, index) => {
    const value = timelineValue(point, metric);
    return {
      x: timelineX(index, points.length),
      y: value === null ? null : timelineY(value),
      id: point.measurement_id,
      complete: point.complete,
    };
  });
  const path = dots
    .map((dot, index) => {
      if (dot.y === null) return '';
      const previous = dots[index - 1];
      const connect =
        previous &&
        previous.y !== null &&
        previous.complete &&
        dot.complete &&
        points[index].previous_id === previous.id;
      return `${connect ? 'L' : 'M'} ${dot.x} ${dot.y}`;
    })
    .filter(Boolean)
    .join(' ');
  return { dots, path };
}
