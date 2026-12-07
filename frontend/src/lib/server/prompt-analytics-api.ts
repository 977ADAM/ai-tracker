import type {
  PromptDashboardReport,
  PromptDetailsReport,
  PromptMetrics,
  PromptReportBase,
  PromptDelta,
} from '../prompt-analytics-types';

const invalid = (): never => {
  throw new Error('Некорректный ответ аналитики промптов');
};
function obj(v: unknown): Record<string, unknown> {
  return v && typeof v === 'object' && !Array.isArray(v)
    ? (v as Record<string, unknown>)
    : invalid();
}
function str(v: unknown): string {
  return typeof v === 'string' ? v : invalid();
}
function num(v: unknown): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : invalid();
}
function count(v: unknown): number {
  const n = num(v);
  return Number.isSafeInteger(n) && n >= 0 ? n : invalid();
}
function bool(v: unknown): boolean {
  return typeof v === 'boolean' ? v : invalid();
}
function nullable<T>(v: unknown, f: (x: unknown) => T): T | null {
  return v === null ? null : f(v);
}
function arr<T>(v: unknown, f: (x: unknown) => T): T[] {
  return Array.isArray(v) ? v.map(f) : invalid();
}
function share(v: unknown): number | null {
  return nullable(v, (x) => {
    const n = num(x);
    return n >= 0 && n <= 1 ? n : invalid();
  });
}
function date(v: unknown): string {
  const s = str(v);
  const n = Date.parse(s + 'T00:00:00Z');
  return /^\d{4}-\d{2}-\d{2}$/.test(s) &&
    Number.isFinite(n) &&
    new Date(n).toISOString().slice(0, 10) === s
    ? s
    : invalid();
}
function period(v: unknown) {
  const r = obj(v);
  if (r.timezone !== 'UTC') invalid();
  const start_date = date(r.start_date),
    end_date = date(r.end_date);
  if (start_date > end_date) invalid();
  return { start_date, end_date, timezone: 'UTC' as const };
}
function metrics(v: unknown): PromptMetrics {
  const r = obj(v);
  return {
    terminal_results: count(r.terminal_results),
    executed_prompts: count(r.executed_prompts),
    executions: count(r.executions),
    successful_answers: count(r.successful_answers),
    brand_mentions: count(r.brand_mentions),
    visibility: share(r.visibility),
    raw_visibility: share(r.raw_visibility),
    citation_rate: share(r.citation_rate),
    citation_eligible_answers: count(r.citation_eligible_answers),
    cited_answers: count(r.cited_answers),
    average_mention_paragraph: nullable(r.average_mention_paragraph, num),
    mention_paragraph_count: count(r.mention_paragraph_count),
    coverage: share(r.coverage),
    legacy_results: count(r.legacy_results),
  };
}
function model(v: unknown) {
  const r = obj(v);
  return {
    model_key: str(r.model_key),
    name: str(r.name),
    model: str(r.model),
    connection_id: str(r.connection_id),
  };
}
function delta(v: unknown): PromptDelta {
  const r = obj(v),
    reason = r.reason;
  if (reason !== null && reason !== 'no_eligible_results' && reason !== 'incompatible_cohort')
    return invalid();
  const value = nullable(r.value, num);
  if ((value === null) !== (reason !== null)) return invalid();
  return { value, reason };
}
function base(r: Record<string, unknown>, id: string): PromptReportBase {
  if (r.project_id !== id || r.analytics_version !== 'prompt-analytics-v1') invalid();
  return {
    project_id: id,
    analytics_version: 'prompt-analytics-v1',
    complete_only: bool(r.complete_only),
    period: period(r.period),
    metrics: metrics(r.metrics),
    warnings: arr(r.warnings, str),
  };
}
export function publicPromptDashboard(value: unknown, id: string): PromptDashboardReport {
  const r = obj(value),
    c = obj(r.comparison),
    o = obj(r.options),
    b = base(r, id);
  const timeline = arr(r.timeline, (v) => {
    const p = obj(v);
    return {
      date: date(p.date),
      metrics: metrics(p.metrics),
      models: arr(p.models, (v) => ({ ...metrics(v), model_key: str(obj(v).model_key) })),
    };
  });
  const start = Date.parse(b.period.start_date),
    end = Date.parse(b.period.end_date);
  if (
    timeline.length !== (end - start) / 86400000 + 1 ||
    timeline.length > 366 ||
    timeline.some((p, i) => Date.parse(p.date) !== start + i * 86400000)
  )
    invalid();
  return {
    ...b,
    previous_period: period(r.previous_period),
    previous_metrics: metrics(r.previous_metrics),
    comparison: {
      visibility_delta_pp: delta(c.visibility_delta_pp),
      citation_delta_pp: delta(c.citation_delta_pp),
      mentions_delta: delta(c.mentions_delta),
      mention_paragraph_delta: delta(c.mention_paragraph_delta),
    },
    models: arr(r.models, (v) => ({ ...model(v), ...metrics(v) })),
    timeline,
    options: {
      models: arr(o.models, model),
      groups: arr(o.groups, str),
      categories: arr(o.categories, str),
    },
  };
}
function sentiment(v: unknown) {
  const r = obj(v);
  return {
    positive: count(r.positive),
    neutral: count(r.neutral),
    negative: count(r.negative),
    unknown: count(r.unknown),
    positive_sentiment: share(r.positive_sentiment),
  };
}
function detail(v: unknown) {
  return { ...metrics(v), sentiment: sentiment(obj(v).sentiment) };
}
function source(v: unknown) {
  const r = obj(v);
  return { answers: count(r.answers), citations: count(r.citations) };
}
export function publicPromptDetails(value: unknown, id: string): PromptDetailsReport {
  const r = obj(value);
  return {
    ...base(r, id),
    sentiment: sentiment(r.sentiment),
    prompts: arr(r.prompts, (v) => {
      const p = obj(v);
      return {
        ...detail(v),
        prompt_id: str(p.prompt_id),
        revision: count(p.revision),
        text: str(p.text),
        group: str(p.group),
        category: nullable(p.category, str),
      };
    }),
    groups: arr(r.groups, (v) => ({ ...detail(v), group: str(obj(v).group) })),
    models: arr(r.models, (v) => ({ ...detail(v), ...model(v) })),
    competitors: arr(r.competitors, (v) => {
      const p = obj(v);
      return {
        brand: str(p.brand),
        site_url: str(p.site_url),
        successful_answers: count(p.successful_answers),
        brand_mentions: count(p.brand_mentions),
        visibility: share(p.visibility),
        raw_visibility: share(p.raw_visibility),
        competitive_gap_pp: nullable(p.competitive_gap_pp, num),
      };
    }),
    sources: arr(r.sources, (v) => ({ ...source(v), domain: str(obj(v).domain) })),
    pages: arr(r.pages, (v) => ({ ...source(v), url: str(obj(v).url) })),
    search: arr(r.search, (v) => {
      const p = obj(v);
      return {
        brand: str(p.brand),
        site_url: str(p.site_url),
        is_project_site: bool(p.is_project_site),
        region: nullable(p.region, count),
        depth: count(p.depth),
        include_subdomains: bool(p.include_subdomains),
        search_key: str(p.search_key),
        terminal_results: count(p.terminal_results),
        successful: count(p.successful),
        found: count(p.found),
        visibility: share(p.visibility),
        average_position: nullable(p.average_position, num),
      };
    }),
  };
}
