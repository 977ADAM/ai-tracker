/** Public ANL-004 contract. Fractions are 0..1; USD values are exact decimal strings. */
export type AnalyticsQuery = {
  start_date?: string;
  end_date?: string;
  series_key?: string;
  complete_only?: boolean;
  connection_id?: string;
  model_key?: string;
  group?: string;
  category?: string;
  model_keys?: string[];
  groups?: string[];
};

export type AnalyticsShare = {
  successes: number;
  denominator: number;
  share: number | null;
};

export type AnalyticsMetrics = {
  planned_answers: number;
  successful_answers: number;
  brand_mentions: number;
  visibility: number | null;
  coverage: number | null;
  sentiment: Record<'positive' | 'neutral' | 'negative' | 'unknown', number>;
  positive_sentiment: number | null;
  citation_rate: number | null;
  citation: AnalyticsShare;
  position: Record<'first' | 'early' | 'late' | 'absent' | 'ahead', AnalyticsShare>;
  share_of_voice: number | null;
  share_of_voice_denominator: number;
};

export type AnalyticsCost = {
  status: 'recorded' | 'partial' | 'unavailable';
  known_cost_usd: string | null;
  cost_usd: string | null;
  cost_per_mention_usd: string | null;
  attempts: number;
  priced_attempts: number;
  unknown_attempts: number;
  unpriced_attempts: number;
  started_attempts: number;
  missing_measurements: number;
  missing_success_records: number;
};

export type AnalyticsMetadata = {
  project_id: string;
  metric_version: string;
  analytics_version: string;
  series_key: string | null;
  period: { start_date: string; end_date: string; timezone: 'UTC' };
  filters: {
    complete_only: boolean;
    connection_id: string | null;
    model_key: string | null;
    group: string | null;
    category: string | null;
    include_sources: boolean;
    model_keys?: string[];
    groups?: string[];
  };
  measurements: {
    total: number;
    included: number;
    excluded: number;
    excluded_incomplete: number;
    excluded_sample: number;
  };
  warnings: string[];
};

export type AnalyticsOverview = AnalyticsMetadata & {
  metrics: AnalyticsMetrics;
  cost: AnalyticsCost | null;
};

export type AnalyticsSeriesItem = {
  series_key: string;
  measurement_count: number;
  completed_count: number;
  first_created_at: string;
  last_created_at: string;
  last_completed_at: string | null;
};

export type AnalyticsSeries = { project_id: string; items: AnalyticsSeriesItem[] };

export type AnalyticsModel = Omit<
  AnalyticsMetrics,
  'share_of_voice' | 'share_of_voice_denominator'
> & {
  model_key: string;
  connection_id: string;
  name: string;
  kind: string;
  model: string;
  answer_mode: string;
};

export type AnalyticsCompetitor = {
  brand: string;
  site_url: string;
  successful_answers: number;
  brand_mentions: number;
  visibility: number | null;
  share_of_voice: number | null;
  competitive_gap_pp: number | null;
};

export type AnalyticsPoint = {
  measurement_id: string;
  created_at: string;
  status: 'completed' | 'failed' | 'cancelled' | 'interrupted';
  complete: boolean;
  metrics: AnalyticsMetrics;
  models: AnalyticsModel[];
  competitors: AnalyticsCompetitor[];
  cost: AnalyticsCost | null;
  previous_id: string | null;
  visibility_delta_pp: number | null;
  citation_delta_pp: number | null;
  positive_sentiment_delta_pp: number | null;
  comparison_reason: string | null;
};

export type AnalyticsTimeline = AnalyticsMetadata & { timeline: AnalyticsPoint[] };

export type AnalyticsModels = AnalyticsMetadata & { models: AnalyticsModel[] };

export type AnalyticsVisibilityMetrics = Pick<
  AnalyticsMetrics,
  | 'planned_answers'
  | 'successful_answers'
  | 'brand_mentions'
  | 'visibility'
  | 'coverage'
  | 'sentiment'
  | 'positive_sentiment'
>;

export type AnalyticsPrompt = AnalyticsVisibilityMetrics & {
  text: string;
  category: string | null;
  group: string | null;
};

export type AnalyticsPrompts = AnalyticsMetadata & {
  prompts: AnalyticsPrompt[];
  groups: (AnalyticsVisibilityMetrics & { name: string })[];
};

export type AnalyticsDashboardReport = AnalyticsOverview &
  AnalyticsTimeline &
  AnalyticsModels &
  AnalyticsPrompts &
  import('./analytics-competitors').AnalyticsCompetitors &
  import('./analytics-sources').AnalyticsSources &
  import('./analytics-sources').AnalyticsSearch & {
    series: AnalyticsSeriesItem[];
    option_models: AnalyticsModel[];
    option_prompts: AnalyticsPrompt[];
    option_error: string | null;
    sample_signature?: string | null;
    average_mention_paragraph?: number | null;
    mention_paragraph_count?: number;
    mention_paragraph_timeline?: (number | null)[];
  };
