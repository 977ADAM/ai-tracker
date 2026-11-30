import type { AnalyticsOverview } from './analytics-types';

export function overviewFixture(): AnalyticsOverview {
  const share = { successes: 0, denominator: 0, share: null };
  return {
    project_id: 'p1',
    metric_version: 'project-metrics-v2',
    analytics_version: 'analytics-v1',
    series_key: 'series',
    period: { start_date: '2026-11-01', end_date: '2026-11-30', timezone: 'UTC' },
    filters: {
      complete_only: true,
      connection_id: null,
      model_key: null,
      group: null,
      category: null,
      include_sources: false,
    },
    measurements: { total: 3, included: 2, excluded: 1, excluded_incomplete: 1, excluded_sample: 0 },
    warnings: [],
    metrics: {
      planned_answers: 20,
      successful_answers: 20,
      brand_mentions: 13,
      visibility: 0.65,
      coverage: 1,
      sentiment: { positive: 8, neutral: 3, negative: 1, unknown: 1 },
      positive_sentiment: 8 / 12,
      citation_rate: null,
      citation: share,
      position: { first: share, early: share, late: share, absent: share, ahead: share },
      share_of_voice: 0.325,
      share_of_voice_denominator: 40,
    },
    cost: {
      status: 'recorded',
      known_cost_usd: '0.000000000000000000012345678901',
      cost_usd: '0.000000000000000000012345678901',
      cost_per_mention_usd: '0.000000000000000000000949667607769230769',
      attempts: 20,
      priced_attempts: 20,
      unknown_attempts: 0,
      unpriced_attempts: 0,
      started_attempts: 0,
      missing_measurements: 0,
      missing_success_records: 0,
    },
  };
}
