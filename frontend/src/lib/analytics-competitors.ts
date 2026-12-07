import { projectRequest } from '$lib/project-client';
import { timelineQuery, timelineX, timelineY } from '$lib/analytics-timeline';
import type {
  AnalyticsCompetitor,
  AnalyticsMetadata,
  AnalyticsOverview,
  AnalyticsPoint,
} from '$lib/analytics-types';

export type AnalyticsCompetitors = AnalyticsMetadata & { competitors: AnalyticsCompetitor[] };
export type CompetitorMetric = 'visibility' | 'share_of_voice';
export type CompetitorSort = CompetitorMetric | 'brand_mentions' | 'competitive_gap_pp' | 'brand';
export type CompetitorRow = AnalyticsCompetitor & { key: string; own: boolean };

export async function getAnalyticsCompetitors(
  overview: AnalyticsOverview,
  signal?: AbortSignal,
): Promise<AnalyticsCompetitors> {
  const id = overview.project_id;
  if (!/^[a-zA-Z0-9_-]{1,100}$/.test(id)) throw new Error('Некорректный ID проекта');
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(timelineQuery(overview))) {
    if (Array.isArray(value)) for (const item of value) params.append(key, item);
    else if (value !== undefined) params.set(key, String(value));
  }
  const result = await projectRequest<AnalyticsCompetitors>(
    `/api/v1/projects/${id}/analytics/competitors?${params}`,
    'GET',
    undefined,
    signal,
  );
  if (result?.project_id !== id || !Array.isArray(result.competitors)) {
    throw new Error('Некорректный список конкурентов');
  }
  if (!sameCompetitorScope(overview, result)) {
    throw new Error('Данные конкурентов изменились. Обновите отчёт целиком.');
  }
  return result;
}

export function sameCompetitorScope(a: AnalyticsMetadata, b: AnalyticsMetadata): boolean {
  const aQuery = timelineQuery(a);
  const bQuery = timelineQuery(b);
  return (
    a.project_id === b.project_id &&
    a.metric_version === b.metric_version &&
    a.analytics_version === b.analytics_version &&
    a.series_key === b.series_key &&
    a.period.timezone === b.period.timezone &&
    Object.entries(aQuery).every(([key, value]) =>
      Object.is(value, bQuery[key as keyof typeof bQuery]),
    ) &&
    a.measurements.total === b.measurements.total &&
    a.measurements.included === b.measurements.included &&
    a.measurements.excluded === b.measurements.excluded &&
    a.measurements.excluded_incomplete === b.measurements.excluded_incomplete &&
    a.measurements.excluded_sample === b.measurements.excluded_sample
  );
}

// The API rollup groups competitors by brand, not website. Prefer the actual label;
// a conservative normalized fallback handles ordinary spelling changes in a series.
export function normalizedBrand(brand: string): string {
  return brand.normalize('NFKC').toLowerCase().replace(/ё/g, 'е').replace(/\s/g, '');
}

export function competitorRows(
  overview: AnalyticsOverview,
  report: AnalyticsCompetitors,
): CompetitorRow[] {
  const m = overview.metrics;
  return [
    {
      key: 'project',
      own: true,
      brand: 'Бренд проекта',
      site_url: '',
      successful_answers: m.successful_answers,
      brand_mentions: m.brand_mentions,
      visibility: m.visibility,
      share_of_voice: m.share_of_voice,
      competitive_gap_pp: null,
    },
    ...report.competitors.map((row) => ({
      ...row,
      key: `competitor:${row.brand}`,
      own: false,
    })),
  ];
}

export function sortCompetitors(
  rows: CompetitorRow[],
  metric: CompetitorSort,
  ascending: boolean,
): CompetitorRow[] {
  const direction = ascending ? 1 : -1;
  const collator = new Intl.Collator('ru', { numeric: true });
  return [...rows].sort((a, b) => {
    if (metric === 'brand') return direction * collator.compare(a.brand, b.brand);
    const left = a[metric];
    const right = b[metric];
    if (left === null) return right === null ? collator.compare(a.brand, b.brand) : 1;
    if (right === null) return -1;
    return direction * (left - right) || collator.compare(a.brand, b.brand);
  });
}

export function competitorValue(
  point: AnalyticsPoint,
  row: CompetitorRow,
  metric: CompetitorMetric,
): number | null {
  let value: number | null = null;
  if (row.own) {
    value = point.metrics[metric];
  } else {
    const exact = point.competitors.filter((item) => item.brand === row.brand);
    const candidates = exact.length
      ? exact
      : point.competitors.filter(
          (item) => normalizedBrand(item.brand) === normalizedBrand(row.brand),
        );
    if (candidates.length === 1) value = candidates[0][metric];
  }
  return value !== null && Number.isFinite(value) && value >= 0 && value <= 1 ? value : null;
}

export function competitorGeometry(
  points: AnalyticsPoint[],
  row: CompetitorRow,
  metric: CompetitorMetric,
) {
  const dots = points.map((point, index) => {
    const value = competitorValue(point, row, metric);
    return {
      id: point.measurement_id,
      x: timelineX(index, points.length),
      y: value === null ? null : timelineY(value),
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
