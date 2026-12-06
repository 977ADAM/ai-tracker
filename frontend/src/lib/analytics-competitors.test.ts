import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  competitorGeometry,
  competitorRows,
  competitorValue,
  getAnalyticsCompetitors,
  sameCompetitorScope,
  sortCompetitors,
  type AnalyticsCompetitors,
} from './analytics-competitors';
import { overviewFixture, timelineFixture } from './analytics-test-fixture';
import { chartBounds } from './analytics-timeline';
import type { AnalyticsCompetitor } from './analytics-types';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
afterEach(() => vi.unstubAllGlobals());

const rival: AnalyticsCompetitor = {
  brand: 'Ёлка',
  site_url: 'https://example.test',
  successful_answers: 20,
  brand_mentions: 10,
  visibility: 0.5,
  share_of_voice: 0.25,
  competitive_gap_pp: 15,
};

const fixture = (): AnalyticsCompetitors => ({
  ...overviewFixture(),
  competitors: [rival, { ...rival, brand: 'Пусто', visibility: null, competitive_gap_pp: null }],
});

describe('competitor analytics', () => {
  it('uses the overview and API rollups, including signed percentage-point gaps', () => {
    const rows = competitorRows(overviewFixture(), fixture());
    expect(rows[0]).toMatchObject({ own: true, visibility: 0.65, share_of_voice: 0.325 });
    expect(rows[1]).toMatchObject({ own: false, visibility: 0.5, competitive_gap_pp: 15 });
    expect(rows[0].competitive_gap_pp).toBeNull();
  });

  it('sorts numerically in both directions, keeps nulls last and does not mutate rows', () => {
    const rows = competitorRows(overviewFixture(), fixture());
    expect(sortCompetitors(rows, 'visibility', false).map((r) => r.brand)).toEqual([
      'Бренд проекта',
      'Ёлка',
      'Пусто',
    ]);
    expect(sortCompetitors(rows, 'visibility', true).map((r) => r.brand)).toEqual([
      'Ёлка',
      'Бренд проекта',
      'Пусто',
    ]);
    expect(rows[0].own).toBe(true);
    expect(sortCompetitors(rows, 'competitive_gap_pp', false)[0].brand).toBe('Ёлка');
  });

  it('uses the original SoV denominator regardless of the visible brands', () => {
    const rows = competitorRows(overviewFixture(), fixture());
    const point = timelineFixture().timeline[0];
    point.competitors = [rival];
    expect(competitorValue(point, rows[1], 'share_of_voice')).toBe(0.25);
    expect(competitorValue(point, rows[0], 'share_of_voice')).toBe(0.325);
  });

  it('matches labels across case, whitespace and ё changes, but never invents missing values', () => {
    const row = competitorRows(overviewFixture(), fixture())[1];
    const point = timelineFixture().timeline[0];
    expect(competitorValue(point, row, 'visibility')).toBeNull();
    point.competitors = [{ ...rival, brand: ' ЕЛ КА ', visibility: 0 }];
    expect(competitorValue(point, row, 'visibility')).toBe(0);
    point.competitors.push({ ...rival, brand: 'елка' });
    expect(competitorValue(point, row, 'visibility')).toBeNull();
  });

  it('breaks lines at missing and incomplete points and keeps zero on the baseline', () => {
    const row = competitorRows(overviewFixture(), fixture())[1];
    const points = [0, 0.2, null, 0.4, 0.5, 0.6, 0.7].map((visibility, i) => ({
      ...timelineFixture().timeline[0],
      measurement_id: `m${i}`,
      previous_id: i ? `m${i - 1}` : null,
      complete: i !== 4,
      competitors: visibility === null ? [] : [{ ...rival, visibility }],
    }));
    const geometry = competitorGeometry(points, row, 'visibility');
    expect(geometry.dots[0].y).toBe(chartBounds.bottom);
    expect(geometry.dots[2].y).toBeNull();
    expect(geometry.path.match(/M /g)).toHaveLength(4);
    expect(geometry.path.match(/L /g)).toHaveLength(2);
  });

  it('rejects mismatched series, filters, versions and measurement counts', () => {
    const overview = overviewFixture();
    const report = fixture();
    expect(sameCompetitorScope(overview, report)).toBe(true);
    expect(sameCompetitorScope(overview, { ...report, series_key: 'other' })).toBe(false);
    expect(sameCompetitorScope(overview, { ...report, analytics_version: 'other' })).toBe(false);
    expect(
      sameCompetitorScope(overview, {
        ...report,
        filters: { ...report.filters, group: 'other' },
      }),
    ).toBe(false);
    expect(
      sameCompetitorScope(overview, {
        ...report,
        measurements: { ...report.measurements, included: 1 },
      }),
    ).toBe(false);
  });
});

describe('competitors API', () => {
  it('pins the exact scope, encodes filters and forwards the abort signal', async () => {
    const overview = overviewFixture();
    overview.filters = {
      ...overview.filters,
      complete_only: false,
      group: 'A & B',
      model_key: 'key',
    };
    const report = { ...overview, competitors: [rival] };
    const fetcher = vi.fn(async () => new Response(JSON.stringify(report)));
    vi.stubGlobal('fetch', fetcher);
    const controller = new AbortController();
    expect(await getAnalyticsCompetitors(overview, controller.signal)).toEqual(report);
    expect(fetcher).toHaveBeenCalledWith(
      '/clustering/tracker/api/v1/projects/p1/analytics/competitors?start_date=2026-11-01&end_date=2026-11-30&series_key=series&complete_only=false&model_key=key&group=A+%26+B',
      expect.objectContaining({ method: 'GET', signal: controller.signal }),
    );
  });

  it('rejects an invalid project, a malformed response and an outdated scope', async () => {
    const fetcher = vi.fn(async () => new Response(JSON.stringify(fixture())));
    vi.stubGlobal('fetch', fetcher);
    await expect(
      getAnalyticsCompetitors({ ...overviewFixture(), project_id: '../p1' }),
    ).rejects.toThrow('Некорректный ID');
    expect(fetcher).not.toHaveBeenCalled();
    fetcher.mockResolvedValueOnce(new Response(JSON.stringify({ ...fixture(), project_id: 'p2' })));
    await expect(getAnalyticsCompetitors(overviewFixture())).rejects.toThrow('Некорректный список');
    fetcher.mockResolvedValueOnce(
      new Response(JSON.stringify({ ...fixture(), competitors: null })),
    );
    await expect(getAnalyticsCompetitors(overviewFixture())).rejects.toThrow('Некорректный список');
    fetcher.mockResolvedValueOnce(
      new Response(JSON.stringify({ ...fixture(), series_key: 'other' })),
    );
    await expect(getAnalyticsCompetitors(overviewFixture())).rejects.toThrow(
      'Обновите отчёт целиком',
    );
  });

  it('preserves public API errors', async () => {
    vi.stubGlobal(
      'fetch',
      async () => new Response(JSON.stringify({ detail: 'Недоступно' }), { status: 503 }),
    );
    await expect(getAnalyticsCompetitors(overviewFixture())).rejects.toMatchObject({
      status: 503,
      message: 'Недоступно',
    });
  });
});
