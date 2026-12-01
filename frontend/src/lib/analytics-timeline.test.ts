import { describe, expect, it } from 'vitest';
import { overviewFixture, timelineFixture } from './analytics-test-fixture';
import {
  chartBounds,
  formatTimelineDelta,
  hasTimelineDelta,
  nearestTimelineIndex,
  sameTimelineScope,
  timelineAxisDate,
  timelineDate,
  timelineTickIndices,
  timelineDelta,
  timelineGeometry,
  timelineQuery,
  timelineValue,
  timelineX,
} from './analytics-timeline';

const points = (values: (number | null)[]) =>
  values.map((value, index) => ({
    ...timelineFixture().timeline[0],
    measurement_id: `m${index + 1}`,
    previous_id: index ? `m${index}` : null,
    metrics: { ...overviewFixture().metrics, visibility: value },
  }));

describe('historical chart geometry and values', () => {
  it('distinguishes zero from missing data and breaks the path at nulls', () => {
    const { dots, path } = timelineGeometry(points([0, 0.5, null, 1, 0.25]), 'visibility');
    expect(dots[0].y).toBe(chartBounds.bottom);
    expect(dots[2].y).toBeNull();
    expect(dots[3].y).toBe(chartBounds.top);
    expect(path.match(/M /g)).toHaveLength(2);
    expect(path.match(/L /g)).toHaveLength(2);
  });

  it('handles an empty series, all-null points and a single centered point', () => {
    expect(timelineGeometry([], 'visibility')).toEqual({ dots: [], path: '' });
    expect(timelineGeometry(points([null, null]), 'visibility').path).toBe('');
    expect(timelineGeometry(points([0]), 'visibility').dots[0].x).toBe(
      (chartBounds.left + chartBounds.right) / 2,
    );
  });

  it('does not connect incomplete or non-adjacent measurements', () => {
    const data = points([0.3, 0.5, 0.6, 0.7, 0.8]);
    data[1].complete = false;
    data[4].previous_id = 'other';
    const { path } = timelineGeometry(data, 'visibility');
    expect(path.match(/M /g)).toHaveLength(4);
    expect(path.match(/L /g)).toHaveLength(1);
  });

  it('uses the API position shares and handles invalid fractions defensively', () => {
    const point = points([1.2])[0];
    point.metrics.position.first = { successes: 2, denominator: 8, share: 0.25 };
    expect(timelineValue(point, 'first')).toBe(0.25);
    expect(timelineValue(point, 'visibility')).toBeNull();
    expect(timelineValue(point, 'citation_rate')).toBeNull();
  });

  it('maps pointer coordinates to clamped measurement indices', () => {
    expect(nearestTimelineIndex(-100, 4)).toBe(0);
    expect(nearestTimelineIndex(900, 4)).toBe(3);
    expect(nearestTimelineIndex(timelineX(2, 4), 4)).toBe(2);
    expect(nearestTimelineIndex(400, 1)).toBe(0);
  });

  it('uses backend percentage-point deltas without multiplying by 100', () => {
    const point = points([0.3])[0];
    point.visibility_delta_pp = 12.34;
    expect(formatTimelineDelta(timelineDelta(point, 'visibility'))).toBe('+12,34 п.п.');
    expect(formatTimelineDelta(0)).toBe('0 п.п.');
    expect(formatTimelineDelta(null)).toBe('—');
    expect(formatTimelineDelta(-2.5)).toBe('-2,5 п.п.');
    expect(timelineDelta(point, 'coverage')).toBeNull();
    expect(hasTimelineDelta('coverage')).toBe(false);
  });

  it('limits axis labels and keeps both ends of a long ordinal series', () => {
    expect(timelineTickIndices(0)).toEqual([]);
    expect(timelineTickIndices(1)).toEqual([0]);
    expect(timelineTickIndices(4)).toEqual([0, 1, 2, 3]);
    expect(timelineTickIndices(100)).toEqual([0, 33, 66, 99]);
    expect(timelineAxisDate('2026-11-02T02:03:04+03:00')).toBe('01.11.2026');
    expect(timelineAxisDate('invalid')).toBe('—');
  });

  it('formats timestamps in UTC independently of browser timezone', () => {
    expect(timelineDate('2026-11-02T02:03:04+03:00')).toBe(timelineDate('2026-11-01T23:03:04Z'));
    expect(timelineDate('invalid')).toBe('invalid');
  });
});

describe('timeline scope', () => {
  it('pins the exact overview period, series and all sample filters', () => {
    const report = overviewFixture();
    report.filters = {
      ...report.filters,
      complete_only: false,
      connection_id: 'llm',
      model_key: 'key',
      group: 'A & B',
      category: 'commercial',
    };
    expect(timelineQuery(report)).toEqual({
      start_date: '2026-11-01',
      end_date: '2026-11-30',
      series_key: 'series',
      complete_only: false,
      connection_id: 'llm',
      model_key: 'key',
      group: 'A & B',
      category: 'commercial',
    });
  });

  it('rejects mismatched series, dates, filters, versions and measurement counts', () => {
    const report = overviewFixture();
    const timeline = timelineFixture(report);
    expect(sameTimelineScope(report, timeline)).toBe(true);
    expect(sameTimelineScope(report, { ...timeline, series_key: 'other' })).toBe(false);
    expect(sameTimelineScope(report, { ...timeline, analytics_version: 'other' })).toBe(false);
    expect(
      sameTimelineScope(report, {
        ...timeline,
        period: { ...timeline.period, end_date: '2026-11-29' },
      }),
    ).toBe(false);
    expect(
      sameTimelineScope(report, {
        ...timeline,
        filters: { ...timeline.filters, complete_only: false },
      }),
    ).toBe(false);
    expect(
      sameTimelineScope(report, {
        ...timeline,
        measurements: { ...timeline.measurements, included: 1 },
      }),
    ).toBe(false);
    expect(sameTimelineScope(report, { ...timeline, timeline: [] })).toBe(false);
  });
});
