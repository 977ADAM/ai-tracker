export type ProjectQuery = { text: string; category: string | null; group?: string | null };
export type Competitor = { brand: string; site_url: string };
export type ProjectInput = {
  name: string;
  brand: string;
  site_url: string;
  include_subdomains?: boolean;
  brand_description?: string;
  brand_aliases?: string[];
  competitors: Competitor[];
  queries: ProjectQuery[];
  connection_ids: string[];
  yandex_enabled: boolean;
  yandex_region: number;
  yandex_depth?: number; // Legacy projects and snapshots default to 10.
};
export type Project = ProjectInput & {
  id: string;
  revision: number;
  created_at: string;
  updated_at: string;
};
export type SentimentCounts = {
  positive: number;
  neutral: number;
  negative: number;
  unknown: number;
};
export type Metric = {
  denominator: number;
  successes: number;
  share: number | null;
  average_position: number | null;
};
export type Visibility = {
  successful: number;
  mentioned: number;
  visibility: number | null;
  sentiment: SentimentCounts;
};
export type Progress = {
  model_done: number;
  model_total: number;
  sentiment_done: number;
  sentiment_total: number;
  search_done: number;
  search_total: number;
};
export type MeasurementProgress = { id: string; status: string; progress: Progress };
export type Aggregates = Visibility & {
  planned: number;
  model_errors: number;
  search_errors: number;
  progress: Progress;
  models: (Visibility & {
    connection_id: string;
    name: string;
    planned: number;
    position: Record<string, Metric>;
    citation: Metric;
  })[];
  queries: (ProjectQuery & Visibility)[];
  groups?: (Visibility & { name: string })[];
  competitors: (Competitor & Omit<Visibility, 'sentiment'>)[];
  sources: { domain: string; answers: number; citations: number }[];
  search: (Competitor & {
    successful: number;
    found: number;
    visibility: number | null;
    average_position: number | null;
  })[];
};
export type Comparison = {
  visibility_delta: number | null;
  mentioned_delta: number | null;
  sentiment_delta: Omit<SentimentCounts, 'unknown'> | null;
  reason: string | null;
  previous_id?: string;
};
export type ConnectionSnapshot = {
  connection_id: string;
  name: string;
  kind: string;
  endpoint: string;
  model: string;
  answer_mode: string;
  thinking_disabled: boolean;
  provider_id?: string;
  folder_id?: string | null;
};
export type Measurement = {
  id: string;
  project_id: string;
  series_key: string;
  status: string;
  incomplete: boolean;
  created_at: string;
  finished_at: string | null;
  estimate: { model_calls: number; sentiment_calls: number; search_calls: number };
  snapshot: {
    project: ProjectInput;
    connections: ConnectionSnapshot[];
    classifier: { endpoint: string; model: string; prompt_version: string };
    yandex: { region: number; mode: string; depth?: number } | null;
    metric_version: string;
  };
  progress: Progress;
  aggregates: Aggregates;
  comparison: Comparison;
};
export type MeasurementSummary = Pick<
  Measurement,
  'id' | 'status' | 'created_at' | 'finished_at' | 'aggregates' | 'comparison' | 'progress'
>;
export type ProjectSummary = Project & {
  connections: { connection_id: string; name: string }[];
  latest_measurement: MeasurementSummary | null;
  active_measurement: MeasurementSummary | null;
};
export type Page<T> = { items: T[]; cursor: string | null };
export type Citation = {
  url: string;
  title: string | null;
  cited_text: string | null;
  block_index: number;
  order: number;
};
export type ModelRow = {
  query_index: number;
  connection_id: string;
  query: string;
  category: string | null;
  group?: string | null;
  provider_name: string;
  status: string;
  answer: string | null;
  brand_mentioned: boolean;
  domain_mentioned: boolean;
  sentiment_status: string;
  sentiment: { label: string; evidence: string } | null;
  error: string | null;
  sentiment_error: string | null;
  answer_mode: string;
  citations: Citation[];
  search_status?: string | null;
  search_calls?: number | null;
  search_queries?: string[];
  search_results?: { url: string; title: string | null }[];
};
export type SearchRow = {
  query_index: number;
  query: string;
  status: string;
  documents: { url: string; title: string }[];
  error: string | null;
};
export type RowsPage = Page<ModelRow | SearchRow> & { kind: string };

export type ScheduleFrequency = 'daily' | 'weekly' | 'monthly' | 'interval';
export interface ScheduleInput {
  enabled: boolean;
  frequency: ScheduleFrequency;
  timezone: string;
  time: string;
  weekdays?: number[] | null;
  month_day?: number | null;
  interval_days?: number | null;
  anchor_date?: string | null;
}
export interface ScheduleResponse {
  revision: number;
  scheduler_enabled: boolean;
  schedule: (ScheduleInput & { next_run_at: string | null }) | null;
}
export interface ScheduleUpdate {
  expected_revision: number;
  schedule: ScheduleInput;
}
export interface SchedulePreviewResponse {
  occurrences: string[];
}
export interface ScheduleRun {
  scheduled_for: string;
  schedule_revision: number;
  decided_at: string;
  outcome:
    | 'enqueued'
    | 'skipped_active'
    | 'skipped_missed'
    | 'skipped_budget'
    | 'skipped_disabled'
    | 'failed';
  measurement_id: string | null;
}

export type BudgetResponse = {
  revision: number;
  monthly_limit_usd: string | null;
  measurement_reserve_usd: string | null;
  spent_usd: string;
  remaining_usd: string | null;
  last_measurement_cost_usd: string | null;
  unknown_calls: number;
  period_start: string;
  period_end: string;
  status: 'disabled' | 'unknown' | 'blocked' | 'warning' | 'available';
};
