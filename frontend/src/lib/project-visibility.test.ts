import { describe, expect, it } from 'vitest';
import { dashboardFixture } from './analytics-test-fixture';
import type { AnalyticsModel } from './analytics-types';
import { chartBounds, projectVisibilityHistory, visibilityGeometry } from './project-visibility';

function model(key: string, value: number | null, successful = 10): AnalyticsModel {
  const {
    planned_answers,
    coverage,
    sentiment,
    positive_sentiment,
    citation_rate,
    citation,
    position,
  } = dashboardFixture().metrics;
  return {
    planned_answers,
    coverage,
    sentiment,
    positive_sentiment,
    citation_rate,
    citation,
    position,
    model_key: key,
    connection_id: key,
    name: 'Same provider',
    kind: 'openai',
    model: 'gpt',
    answer_mode: 'plain',
    visibility: value,
    successful_answers: successful,
    brand_mentions: Math.round((value ?? 0) * successful),
  };
}

describe('project visibility timeline', () => {
  it('uses the filtered per-model rows, not unfiltered option models, and preserves zero and missing values', () => {
    const report = dashboardFixture();
    report.option_models = [model('excluded', 1)];
    report.timeline[0].models = [model('a', 0), model('b', 0.5)];
    report.timeline[1].models = [model('a', 1, 0)];
    const history = projectVisibilityHistory(report);
    expect(history.series.map((s) => s.key)).toEqual(['a', 'b']);
    expect(history.series[0].observations.map((o) => o?.value)).toEqual([0, null]);
    expect(history.series[1].observations[1]).toBeNull();
    expect(history.series[0].label).not.toBe(history.series[1].label);
    const [a, b] = visibilityGeometry(history);
    expect(a.dots[0].y).toBe(chartBounds.bottom);
    expect(a.dots[1].y).toBeNull();
    expect(b.dots[1].y).toBeNull();
  });

  it('connects adjacent complete observations only and never bridges missing points', () => {
    const report = dashboardFixture();
    const first = report.timeline[0];
    report.timeline = [0, 0.5, null, 0.7, 0.8, 1, 0.4].map((value, i) => ({
      ...first,
      measurement_id: `m${i}`,
      previous_id: i === 6 ? 'other' : i ? `m${i - 1}` : null,
      complete: i !== 4,
      models: [model('a', value)],
    }));
    const [line] = visibilityGeometry(projectVisibilityHistory(report));
    expect(line.path.match(/L /g)).toHaveLength(1);
    expect(line.path.match(/M /g)).toHaveLength(5);
    expect(line.dots[4].complete).toBe(false);
    expect(line.dots[5].y).toBe(chartBounds.top);
  });

  it('handles an empty history and a single observation', () => {
    const report = dashboardFixture();
    report.timeline = [];
    expect(projectVisibilityHistory(report)).toEqual({ measurements: [], series: [] });
    const single = dashboardFixture();
    single.timeline = [{ ...single.timeline[0], models: [model('a', 0.4)] }];
    const [line] = visibilityGeometry(projectVisibilityHistory(single));
    expect(line.dots[0].x).toBe((chartBounds.left + chartBounds.right) / 2);
    expect(line.path).not.toContain('L ');
  });
});
