import { expect, it } from 'vitest';
import { dashboardFixture } from './analytics-test-fixture';
import { comparablePeriods, previousPeriodQuery, projectKpis, sparkline } from './project-kpis';

function reports() {
  const current = { ...dashboardFixture(), sample_signature: 'same', average_mention_paragraph: 2 };
  const previous = {
    ...current,
    period: { ...current.period, start_date: '2026-10-02', end_date: '2026-10-31' },
    measurements: { ...current.measurements, excluded: 0, excluded_incomplete: 0 },
    metrics: { ...current.metrics, visibility: 0.5 },
    average_mention_paragraph: 3,
  };
  current.measurements = { ...current.measurements, excluded: 0, excluded_incomplete: 0 };
  return { current, previous };
}

it('pins resolved series and preserves multiple filters for the prior inclusive interval', () => {
  const { current } = reports();
  expect(previousPeriodQuery(current, { groups: ['A', 'B'], complete_only: false })).toEqual({
    start_date: '2026-10-02',
    end_date: '2026-10-31',
    series_key: 'series',
    groups: ['A', 'B'],
    complete_only: false,
  });
});

it('compares matching complete samples and treats earlier mention as improvement', () => {
  const { current, previous } = reports();
  expect(comparablePeriods(current, previous)).toBe(true);
  const cards = projectKpis(current, previous);
  expect(cards[0].delta).toBe('+15 п.п.');
  expect(cards[2].value).toBe('—');
  expect(cards[3].direction).toBe('positive');
});

it('suppresses differences for changed or incomplete samples', () => {
  const { current, previous } = reports();
  expect(
    projectKpis(current, { ...previous, sample_signature: 'other' }).every((c) => c.delta === null),
  ).toBe(true);
  expect(
    comparablePeriods(current, {
      ...previous,
      timeline: previous.timeline.map((p) => ({ ...p, complete: false })),
    }),
  ).toBe(false);
});

it('does not connect missing observations or invent a trend for a single point', () => {
  expect(sparkline([null, 1, null, 2])).toEqual([]);
  expect(sparkline([1, 2, null, 4, 5])).toHaveLength(2);
});
