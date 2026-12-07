import { publicPromptDashboard, publicPromptDetails } from './prompt-analytics-api';
// Public analytics projection. Never forward arbitrary upstream objects.
function obj(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error('Некорректный ответ аналитики');
  return value as Record<string, unknown>;
}
function str(value: unknown): string {
  if (typeof value !== 'string') throw new Error('Некорректный ответ аналитики');
  return value;
}
function num(value: unknown): number {
  if (typeof value !== 'number' || !Number.isFinite(value))
    throw new Error('Некорректный ответ аналитики');
  return value;
}
function bool(value: unknown): boolean {
  if (typeof value !== 'boolean') throw new Error('Некорректный ответ аналитики');
  return value;
}
function nullable<T>(value: unknown, parse: (v: unknown) => T): T | null {
  return value === null ? null : parse(value);
}
function arr<T>(value: unknown, parse: (v: unknown) => T): T[] {
  if (!Array.isArray(value)) throw new Error('Некорректный ответ аналитики');
  return value.map(parse);
}
function choice<T extends string>(value: unknown, allowed: readonly T[]): T {
  const text = str(value);
  if (!(allowed as readonly string[]).includes(text))
    throw new Error('Некорректный ответ аналитики');
  return text as T;
}
function money(value: unknown): string {
  const text = str(value);
  if (!/^\d+(?:\.\d+)?$/.test(text)) throw new Error('Некорректная сумма');
  return text;
}
function share(value: unknown) {
  const r = obj(value);
  return {
    successes: num(r.successes),
    denominator: num(r.denominator),
    share: nullable(r.share, num),
  };
}
function visibility(value: unknown) {
  const r = obj(value),
    s = obj(r.sentiment);
  return {
    planned_answers: num(r.planned_answers),
    successful_answers: num(r.successful_answers),
    brand_mentions: num(r.brand_mentions),
    visibility: nullable(r.visibility, num),
    coverage: nullable(r.coverage, num),
    sentiment: {
      positive: num(s.positive),
      neutral: num(s.neutral),
      negative: num(s.negative),
      unknown: num(s.unknown),
    },
    positive_sentiment: nullable(r.positive_sentiment, num),
  };
}
function detailed(value: unknown) {
  const r = obj(value),
    p = obj(r.position);
  return {
    ...visibility(r),
    citation_rate: nullable(r.citation_rate, num),
    citation: share(r.citation),
    position: {
      first: share(p.first),
      early: share(p.early),
      late: share(p.late),
      absent: share(p.absent),
      ahead: share(p.ahead),
    },
  };
}
function metrics(value: unknown) {
  const r = obj(value);
  return {
    ...detailed(r),
    share_of_voice: nullable(r.share_of_voice, num),
    share_of_voice_denominator: num(r.share_of_voice_denominator),
  };
}
function cost(value: unknown) {
  const r = obj(value);
  return {
    status: choice(r.status, ['recorded', 'partial', 'unavailable']),
    known_cost_usd: nullable(r.known_cost_usd, money),
    cost_usd: nullable(r.cost_usd, money),
    cost_per_mention_usd: nullable(r.cost_per_mention_usd, money),
    attempts: num(r.attempts),
    priced_attempts: num(r.priced_attempts),
    unknown_attempts: num(r.unknown_attempts),
    unpriced_attempts: num(r.unpriced_attempts),
    started_attempts: num(r.started_attempts),
    missing_measurements: num(r.missing_measurements),
    missing_success_records: num(r.missing_success_records),
  };
}
function model(value: unknown) {
  const r = obj(value);
  return {
    ...detailed(r),
    model_key: str(r.model_key),
    connection_id: str(r.connection_id),
    name: str(r.name),
    kind: str(r.kind),
    model: str(r.model),
    answer_mode: str(r.answer_mode),
  };
}
function competitor(value: unknown) {
  const r = obj(value);
  return {
    brand: str(r.brand),
    site_url: str(r.site_url),
    successful_answers: num(r.successful_answers),
    brand_mentions: num(r.brand_mentions),
    visibility: nullable(r.visibility, num),
    share_of_voice: nullable(r.share_of_voice, num),
    competitive_gap_pp: nullable(r.competitive_gap_pp, num),
  };
}
function point(value: unknown) {
  const r = obj(value);
  return {
    measurement_id: str(r.measurement_id),
    created_at: str(r.created_at),
    status: choice(r.status, ['completed', 'failed', 'cancelled', 'interrupted']),
    complete: bool(r.complete),
    metrics: metrics(r.metrics),
    models: arr(r.models, model),
    competitors: arr(r.competitors, competitor),
    cost: nullable(r.cost, cost),
    previous_id: nullable(r.previous_id, str),
    visibility_delta_pp: nullable(r.visibility_delta_pp, num),
    citation_delta_pp: nullable(r.citation_delta_pp, num),
    positive_sentiment_delta_pp: nullable(r.positive_sentiment_delta_pp, num),
    comparison_reason: nullable(r.comparison_reason, str),
  };
}
function seriesItem(value: unknown) {
  const r = obj(value);
  return {
    series_key: str(r.series_key),
    measurement_count: num(r.measurement_count),
    completed_count: num(r.completed_count),
    first_created_at: str(r.first_created_at),
    last_created_at: str(r.last_created_at),
    last_completed_at: nullable(r.last_completed_at, str),
  };
}
function prompt(value: unknown) {
  const r = obj(value);
  return {
    ...visibility(r),
    text: str(r.text),
    category: nullable(r.category, str),
    group: nullable(r.group, str),
  };
}
function group(value: unknown) {
  const r = obj(value);
  return { ...visibility(r), name: str(r.name) };
}
function source(value: unknown) {
  const r = obj(value);
  return { domain: str(r.domain), answers: num(r.answers), citations: num(r.citations) };
}
function search(value: unknown) {
  const r = obj(value);
  return {
    brand: str(r.brand),
    site_url: str(r.site_url),
    is_project_site: bool(r.is_project_site),
    successful: num(r.successful),
    found: num(r.found),
    visibility: nullable(r.visibility, num),
    average_position: nullable(r.average_position, num),
  };
}
function metadata(r: Record<string, unknown>) {
  const p = obj(r.period),
    f = obj(r.filters),
    m = obj(r.measurements);
  return {
    project_id: str(r.project_id),
    metric_version: str(r.metric_version),
    analytics_version: str(r.analytics_version),
    series_key: nullable(r.series_key, str),
    period: {
      start_date: str(p.start_date),
      end_date: str(p.end_date),
      timezone: choice(p.timezone, ['UTC']),
    },
    filters: {
      complete_only: bool(f.complete_only),
      connection_id: nullable(f.connection_id, str),
      model_key: nullable(f.model_key, str),
      group: nullable(f.group, str),
      category: nullable(f.category, str),
      include_sources: bool(f.include_sources),
      ...(f.model_keys === undefined ? {} : { model_keys: arr(f.model_keys, str) }),
      ...(f.groups === undefined ? {} : { groups: arr(f.groups, str) }),
    },
    measurements: {
      total: num(m.total),
      included: num(m.included),
      excluded: num(m.excluded),
      excluded_incomplete: num(m.excluded_incomplete),
      excluded_sample: num(m.excluded_sample),
    },
    warnings: arr(r.warnings, str),
  };
}

export const analyticsPath =
  /^\/api\/v1\/projects\/([a-zA-Z0-9_-]{1,100})\/analytics\/(prompt-dashboard|prompt-details)$/;
const filterKeys = [
  'start_date',
  'end_date',
  'series_key',
  'complete_only',
  'connection_id',
  'model_key',
  'group',
  'category',
  'model_keys',
  'groups',
];

export function validateAnalyticsPath(url: URL, method: string) {
  const match = analyticsPath.exec(url.pathname);
  if (!match || method !== 'GET' || url.hash) throw new Error('Некорректный запрос');
  const keys = [...url.searchParams.keys()];
  if (
    keys.some(
      (k) =>
        match[2] === 'series' ||
        (match[2].startsWith('prompt-') && k === 'series_key') ||
        !filterKeys.includes(k) ||
        (!['model_keys', 'groups'].includes(k) && url.searchParams.getAll(k).length !== 1),
    )
  )
    throw new Error('Некорректный фильтр аналитики');
  for (const [key, single] of [
    ['model_keys', 'model_key'],
    ['groups', 'group'],
  ]) {
    const values = url.searchParams.getAll(key);
    if (
      values.length > 50 ||
      new Set(values).size !== values.length ||
      (values.length && url.searchParams.has(single))
    )
      throw new Error('Некорректный фильтр аналитики');
  }
  for (const [key, value] of url.searchParams) {
    if (
      !value.trim() ||
      value.length > 512 ||
      (key === 'model_keys' && !/^[0-9a-f]{64}$/.test(value)) ||
      (key === 'complete_only' && !['true', 'false'].includes(value))
    )
      throw new Error('Некорректный фильтр аналитики');
  }
}

export function publicAnalytics(pathname: string, value: unknown) {
  const match = analyticsPath.exec(pathname),
    r = obj(value);
  if (!match || str(r.project_id) !== match[1]) throw new Error('Некорректный проект аналитики');
  if (match[2] === 'prompt-dashboard') return publicPromptDashboard(value, match[1]);
  if (match[2] === 'prompt-details') return publicPromptDetails(value, match[1]);
  if (match[2] === 'series')
    return { project_id: str(r.project_id), items: arr(r.items, seriesItem) };
  const base = metadata(r);
  switch (match[2]) {
    case 'dashboard':
      return {
        ...base,
        metrics: metrics(r.metrics),
        cost: nullable(r.cost, cost),
        timeline: arr(r.timeline, point),
        models: arr(r.models, model),
        competitors: arr(r.competitors, competitor),
        prompts: arr(r.prompts, prompt),
        groups: arr(r.groups, group),
        sources: arr(r.sources, source),
        search: arr(r.search, search),
        series: arr(r.series, seriesItem),
        option_models: arr(r.option_models, model),
        option_prompts: arr(r.option_prompts, prompt),
        option_error: nullable(r.option_error, str),
        sample_signature:
          r.sample_signature === undefined ? null : nullable(r.sample_signature, str),
        average_mention_paragraph:
          r.average_mention_paragraph === undefined
            ? null
            : nullable(r.average_mention_paragraph, num),
        mention_paragraph_count:
          r.mention_paragraph_count === undefined ? 0 : num(r.mention_paragraph_count),
        mention_paragraph_timeline:
          r.mention_paragraph_timeline === undefined
            ? []
            : arr(r.mention_paragraph_timeline, (v) => nullable(v, num)),
      };
    case 'overview':
      return { ...base, metrics: metrics(r.metrics), cost: nullable(r.cost, cost) };
    case 'timeline':
      return { ...base, timeline: arr(r.timeline, point) };
    case 'models':
      return { ...base, models: arr(r.models, model) };
    case 'competitors':
      return { ...base, competitors: arr(r.competitors, competitor) };
    case 'prompts':
      return { ...base, prompts: arr(r.prompts, prompt), groups: arr(r.groups, group) };
    case 'sources':
      return { ...base, sources: arr(r.sources, source) };
    case 'search':
      return { ...base, search: arr(r.search, search) };
    default:
      throw new Error('Некорректный запрос');
  }
}
