import { it } from 'vitest';
import assert from 'node:assert/strict';
import {
  promptFilters,
  promptSearch,
  promptKpis,
  promptVisibilityHistory,
} from './prompt-dashboard';
import { visibilityGeometry } from './project-visibility';
import { publicPromptDashboard, publicPromptDetails } from './server/prompt-analytics-api';
import { validateAnalyticsPath, publicAnalytics } from './server/analytics-api';
import { validateAnalyticsExportPath } from './server/analytics-export-api';
import type { PromptDashboardReport, PromptMetrics } from './prompt-analytics-types';
const key = 'a'.repeat(64);
const m: PromptMetrics = {
  terminal_results: 1,
  executed_prompts: 1,
  executions: 1,
  successful_answers: 1,
  brand_mentions: 0,
  visibility: 0,
  raw_visibility: 0,
  citation_rate: null,
  citation_eligible_answers: 0,
  cited_answers: 0,
  average_mention_paragraph: null,
  mention_paragraph_count: 0,
  coverage: 1,
  legacy_results: 0,
};
const empty: PromptMetrics = {
  ...m,
  terminal_results: 0,
  executed_prompts: 0,
  executions: 0,
  successful_answers: 0,
  visibility: null,
  raw_visibility: null,
  coverage: null,
};
const model = { model_key: key, name: 'Source', model: 'test', connection_id: 'a' };
const absent = { value: null, reason: 'incompatible_cohort' as const };
function fixture(): PromptDashboardReport {
  return {
    project_id: 'p1',
    analytics_version: 'prompt-analytics-v1',
    complete_only: false,
    period: { start_date: '2026-12-01', end_date: '2026-12-03', timezone: 'UTC' },
    previous_period: { start_date: '2026-11-28', end_date: '2026-11-30', timezone: 'UTC' },
    metrics: m,
    previous_metrics: m,
    comparison: {
      visibility_delta_pp: { value: -12.5, reason: null },
      citation_delta_pp: absent,
      mentions_delta: absent,
      mention_paragraph_delta: absent,
    },
    models: [{ ...model, ...m }],
    timeline: [
      { date: '2026-12-01', metrics: m, models: [{ ...m, model_key: key }] },
      { date: '2026-12-02', metrics: empty, models: [{ ...empty, model_key: key }] },
      { date: '2026-12-03', metrics: m, models: [{ ...m, model_key: key }] },
    ],
    options: { models: [model], groups: ['g'], categories: ['c'] },
    warnings: [],
  };
}
it('keeps new multi-select and completeness while discarding series', () => {
  const q = promptFilters(
    `?series_key=old&model_keys=${key}&groups=A&groups=B&complete_only=true&start_date=2026-12-01&end_date=2026-12-03`,
  );
  assert.equal(q.series_key, undefined);
  assert.deepEqual(q.groups, ['A', 'B']);
  assert.equal(q.complete_only, true);
  const search = promptSearch('?series_key=old&tab=1', q);
  assert.equal(new URLSearchParams(search).has('series_key'), false);
  assert.equal(new URLSearchParams(search).get('tab'), '1');
  assert.throws(() => promptFilters('?complete_only=wrong'));
  assert.throws(() => promptFilters('?start_date=2026-12-01'));
});
it('uses server percentage-point delta without multiplying again; preserves zero and unknown', () => {
  const cards = promptKpis(fixture());
  assert.match(cards[0].value, /^0/);
  assert.equal(cards[0].delta, '-12,5 п.п.');
  assert.equal(cards[0].direction, 'negative');
  assert.equal(cards[2].value, '—');
  assert.equal(cards[2].delta, null);
});
it('calendar chart does not bridge an empty day', () => {
  const h = promptVisibilityHistory(fixture());
  assert.equal(h.measurements.length, 3);
  assert.equal(h.series[0].observations[1], null);
  assert.equal(h.series[0].observations[0]?.value, 0);
  assert.equal(visibilityGeometry(h)[0].path.includes('L'), false);
});
it('dashboard projection rejects project mismatch, malformed timeline and invalid fraction', () => {
  const f = fixture();
  const parsed = publicPromptDashboard({ ...f, secret: 'never forward' }, 'p1');
  assert.equal('secret' in parsed, false);
  assert.throws(() => publicPromptDashboard(f, 'other'));
  assert.throws(() => publicPromptDashboard({ ...f, timeline: f.timeline.slice(1) }, 'p1'));
  assert.throws(() => publicPromptDashboard({ ...f, metrics: { ...m, visibility: 2 } }, 'p1'));
});
it('detail projection keeps explicit fields, not unknown upstream data', () => {
  const d = {
    project_id: 'p1',
    analytics_version: 'prompt-analytics-v1',
    complete_only: false,
    period: fixture().period,
    metrics: m,
    warnings: [],
    sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 0, positive_sentiment: null },
    prompts: [],
    groups: [],
    models: [],
    competitors: [],
    sources: [{ domain: 'a.test', answers: 1, citations: 2, secret: 'hidden' }],
    pages: [],
    search: [],
  };
  const result = publicPromptDetails(d, 'p1');
  assert.deepEqual(result.sources, [{ domain: 'a.test', answers: 1, citations: 2 }]);
  assert.throws(() => publicPromptDetails({ ...d, search: null }, 'p1'));
});
it('allowlist recognizes prompt API and export and rejects measurement series', () => {
  const root = 'http://local/api/v1/projects/p1/analytics/';
  validateAnalyticsPath(new URL(root + 'prompt-dashboard?groups=A&groups=B'), 'GET');
  assert.throws(() => validateAnalyticsPath(new URL(root + 'prompt-details?series_key=x'), 'GET'));
  assert.throws(() => validateAnalyticsPath(new URL(root + 'prompt-dashboard'), 'POST'));
  assert.equal(
    validateAnalyticsExportPath(
      '/api/v1/projects/p1/analytics/prompt-export?format=xlsx&groups=A',
      'GET',
    ).format,
    'xlsx',
  );
  assert.throws(() =>
    validateAnalyticsExportPath(
      '/api/v1/projects/p1/analytics/prompt-export?format=csv&series_key=x',
      'GET',
    ),
  );
  assert.equal(
    publicAnalytics('/api/v1/projects/p1/analytics/prompt-dashboard', fixture()).project_id,
    'p1',
  );
});
