import type { AnalyticsMetadata } from './analytics-types';

export type PromptMetrics = {
  terminal_results: number;
  executed_prompts: number;
  executions: number;
  successful_answers: number;
  brand_mentions: number;
  visibility: number | null;
  raw_visibility: number | null;
  citation_rate: number | null;
  citation_eligible_answers: number;
  cited_answers: number;
  average_mention_paragraph: number | null;
  mention_paragraph_count: number;
  coverage: number | null;
  legacy_results: number;
};
export type PromptModelOption = {
  model_key: string;
  name: string;
  model: string;
  connection_id: string;
};
export type PromptOptions = { models: PromptModelOption[]; groups: string[]; categories: string[] };
export type PromptDelta = {
  value: number | null;
  reason: 'no_eligible_results' | 'incompatible_cohort' | null;
};
export type PromptReportBase = {
  project_id: string;
  analytics_version: 'prompt-analytics-v1';
  complete_only: boolean;
  period: AnalyticsMetadata['period'];
  metrics: PromptMetrics;
  warnings: string[];
};
export type PromptDashboardReport = PromptReportBase & {
  previous_period: AnalyticsMetadata['period'];
  previous_metrics: PromptMetrics;
  comparison: Record<
    'visibility_delta_pp' | 'citation_delta_pp' | 'mentions_delta' | 'mention_paragraph_delta',
    PromptDelta
  >;
  models: (PromptModelOption & PromptMetrics)[];
  timeline: {
    date: string;
    metrics: PromptMetrics;
    models: (PromptMetrics & { model_key: string })[];
  }[];
  options: PromptOptions;
};
export type PromptSentiment = {
  positive: number;
  neutral: number;
  negative: number;
  unknown: number;
  positive_sentiment: number | null;
};
export type PromptDetailedMetrics = PromptMetrics & { sentiment: PromptSentiment };
export type PromptDetailsReport = PromptReportBase & {
  sentiment: PromptSentiment;
  prompts: (PromptDetailedMetrics & {
    prompt_id: string;
    revision: number;
    text: string;
    group: string;
    category: string | null;
  })[];
  groups: (PromptDetailedMetrics & { group: string })[];
  models: (PromptDetailedMetrics & PromptModelOption)[];
  competitors: {
    brand: string;
    site_url: string;
    successful_answers: number;
    brand_mentions: number;
    visibility: number | null;
    raw_visibility: number | null;
    competitive_gap_pp: number | null;
  }[];
  sources: { domain: string; answers: number; citations: number }[];
  pages: { url: string; answers: number; citations: number }[];
  search: {
    brand: string;
    site_url: string;
    is_project_site: boolean;
    region: number | null;
    depth: number;
    include_subdomains: boolean;
    search_key: string;
    terminal_results: number;
    successful: number;
    found: number;
    visibility: number | null;
    average_position: number | null;
  }[];
};
