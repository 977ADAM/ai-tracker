import type { AnalyticsDashboardReport, AnalyticsQuery } from './analytics-types';
import { analyticsPercent } from './analytics-format';

const day = 86_400_000;
const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const signed = new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: 2,
  signDisplay: 'exceptZero',
});
export type ProjectKpi = {
  label: string;
  value: string;
  detail: string;
  delta: string | null;
  direction: 'positive' | 'negative' | 'neutral';
  points: (number | null)[];
};

/** Previous equal-length, inclusive UTC interval; pin the server-resolved series. */
export function previousPeriodQuery(
  report: AnalyticsDashboardReport,
  filters: AnalyticsQuery,
): AnalyticsQuery | null {
  if (!report.series_key || !report.measurements.included) return null;
  const start = Date.parse(`${report.period.start_date}T00:00:00Z`);
  const end = Date.parse(`${report.period.end_date}T00:00:00Z`);
  const length = end - start + day;
  if (!Number.isFinite(length) || length < day || length > 366 * day) return null;
  const previousStart = new Date(start - length).toISOString().slice(0, 10);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(previousStart) || previousStart.startsWith('0000-')) return null;
  return {
    ...filters,
    series_key: report.series_key,
    start_date: previousStart,
    end_date: new Date(start - day).toISOString().slice(0, 10),
  };
}

/** Conservative: no comparison across different samples or incomplete runs. */
export function comparablePeriods(
  current: AnalyticsDashboardReport,
  previous: AnalyticsDashboardReport | null,
): boolean {
  const complete = (r: AnalyticsDashboardReport) =>
    r.measurements.included > 0 &&
    r.measurements.excluded_sample === 0 &&
    r.measurements.excluded_incomplete === 0 &&
    r.timeline.length === r.measurements.included &&
    r.timeline.every((p) => p.complete) &&
    r.metrics.planned_answers > 0 &&
    r.metrics.successful_answers === r.metrics.planned_answers;
  const expected = previousPeriodQuery(current, {});
  return (
    !!previous &&
    !!expected &&
    !!current.sample_signature &&
    current.sample_signature === previous.sample_signature &&
    current.project_id === previous.project_id &&
    current.series_key === previous.series_key &&
    current.metric_version === previous.metric_version &&
    current.analytics_version === previous.analytics_version &&
    previous.period.start_date === expected.start_date &&
    previous.period.end_date === expected.end_date &&
    complete(current) &&
    complete(previous)
  );
}

export function projectKpis(
  current: AnalyticsDashboardReport,
  previous: AnalyticsDashboardReport | null,
): ProjectKpi[] {
  const m = current.metrics;
  const p = comparablePeriods(current, previous) ? previous : null;
  const card = (
    label: string,
    value: number | null,
    old: number | null,
    detail: string,
    points: (number | null)[],
    kind: 'share' | 'count' | 'position',
  ): ProjectKpi => {
    const delta =
      value === null || old === null ? null : (value - old) * (kind === 'share' ? 100 : 1);
    const rounded = delta === null ? null : Math.round(delta * 100) / 100;
    const improved = rounded === null ? 0 : rounded * (kind === 'position' ? -1 : 1);
    return {
      label,
      detail,
      points,
      value:
        kind === 'share' ? analyticsPercent(value) : value === null ? '—' : number.format(value),
      delta:
        rounded === null ? null : `${signed.format(rounded)}${kind === 'share' ? ' п.п.' : ''}`,
      direction: improved > 0 ? 'positive' : improved < 0 ? 'negative' : 'neutral',
    };
  };
  const count = (r: AnalyticsDashboardReport) =>
    r.metrics.successful_answers ? r.metrics.brand_mentions : null;
  const citationComparable =
    p &&
    m.citation.denominator * p.metrics.planned_answers ===
      p.metrics.citation.denominator * m.planned_answers;
  return [
    card(
      'Видимость бренда',
      m.visibility,
      p?.metrics.visibility ?? null,
      `${number.format(m.brand_mentions)} из ${number.format(m.successful_answers)} успешных ответов`,
      current.timeline.map((v) => v.metrics.visibility),
      'share',
    ),
    card(
      'Упоминания бренда',
      count(current),
      p ? count(p) : null,
      'Количество ответов с брендом за период',
      current.timeline.map((v) => (v.metrics.successful_answers ? v.metrics.brand_mentions : null)),
      'count',
    ),
    card(
      'Цитирование сайта',
      m.citation_rate,
      citationComparable ? (p?.metrics.citation_rate ?? null) : null,
      `${number.format(m.citation.successes)} из ${number.format(m.citation.denominator)} ответов с доступными данными поиска`,
      current.timeline.map((v) => v.metrics.citation_rate),
      'share',
    ),
    card(
      'Средняя позиция упоминания',
      current.average_mention_paragraph ?? null,
      p?.average_mention_paragraph ?? null,
      `Номер первого абзаца с брендом · ответов: ${number.format(current.mention_paragraph_count ?? 0)}`,
      current.mention_paragraph_timeline ?? [],
      'position',
    ),
  ];
}

/** Gaps are preserved; never join across missing observations. */
export function sparkline(points: (number | null)[]): string[] {
  const values = points.filter((p): p is number => p !== null && Number.isFinite(p));
  if (values.length < 2) return [];
  const min = Math.min(...values),
    max = Math.max(...values);
  const segments: string[][] = [];
  let segment: string[] = [];
  points.forEach((value, i) => {
    if (value === null || !Number.isFinite(value)) {
      if (segment.length >= 2) segments.push(segment);
      segment = [];
      return;
    }
    const x = 2 + (i * 136) / (points.length - 1);
    const y = max === min ? 22 : 40 - ((value - min) * 36) / (max - min);
    segment.push(`${x.toFixed(2)},${y.toFixed(2)}`);
  });
  if (segment.length >= 2) segments.push(segment);
  return segments.map((part) => part.join(' '));
}
