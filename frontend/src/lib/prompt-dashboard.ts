import { analyticsPercent } from './analytics-format';
import { analyticsSearch, parseAnalyticsQuery, presetDates } from './analytics-filters';
import type { AnalyticsQuery } from './analytics-types';
import type { ProjectKpi } from './project-kpis';
import type { VisibilityHistory } from './project-visibility';
import type { PromptDashboardReport, PromptDelta } from './prompt-analytics-types';

export function promptFilters(search: string): AnalyticsQuery {
  const params = new URLSearchParams(search);
  params.delete('series_key');
  return {
    ...presetDates(30),
    ...parseAnalyticsQuery(params.toString()),
    complete_only: params.get('complete_only') === 'true',
  };
}
export function promptSearch(search: string, query: AnalyticsQuery): string {
  return analyticsSearch(search, { ...query, series_key: undefined });
}
const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
const signed = new Intl.NumberFormat('ru-RU', {
  maximumFractionDigits: 2,
  signDisplay: 'exceptZero',
});
export function promptKpis(report: PromptDashboardReport): ProjectKpi[] {
  const m = report.metrics,
    c = report.comparison;
  const card = (
    label: string,
    value: number | null,
    delta: PromptDelta,
    detail: string,
    points: (number | null)[],
    kind: 'share' | 'count' | 'position',
  ): ProjectKpi => {
    const d = delta.reason === null ? delta.value : null;
    const direction = d === null ? 0 : d * (kind === 'position' ? -1 : 1);
    return {
      label,
      value:
        kind === 'share' ? analyticsPercent(value) : value === null ? '—' : number.format(value),
      detail,
      points,
      delta: d === null ? null : signed.format(d) + (kind === 'share' ? ' п.п.' : ''),
      direction: direction > 0 ? 'positive' : direction < 0 ? 'negative' : 'neutral',
    };
  };
  return [
    card(
      'Видимость бренда',
      m.visibility,
      c.visibility_delta_pp,
      'Равный вес промптов и моделей · ' +
        number.format(m.successful_answers) +
        ' успешных ответов',
      report.timeline.map((d) => d.metrics.visibility),
      'share',
    ),
    card(
      'Упоминания бренда',
      m.successful_answers ? m.brand_mentions : null,
      c.mentions_delta,
      'Количество ответов с брендом',
      report.timeline.map((d) => (d.metrics.successful_answers ? d.metrics.brand_mentions : null)),
      'count',
    ),
    card(
      'Цитирование сайта',
      m.citation_rate,
      c.citation_delta_pp,
      'Равный вес промптов и моделей · ответов с данными: ' +
        number.format(m.citation_eligible_answers),
      report.timeline.map((d) => d.metrics.citation_rate),
      'share',
    ),
    card(
      'Средняя позиция упоминания',
      m.average_mention_paragraph,
      c.mention_paragraph_delta,
      'Номер первого абзаца с брендом · ответов: ' + number.format(m.mention_paragraph_count),
      report.timeline.map((d) => d.metrics.average_mention_paragraph),
      'position',
    ),
  ];
}
export function promptVisibilityHistory(report: PromptDashboardReport): VisibilityHistory {
  return {
    measurements: report.timeline.map((d, i) => ({
      id: d.date,
      createdAt: d.date + 'T00:00:00Z',
      complete: true,
      previousId: report.timeline[i - 1]?.date ?? null,
    })),
    series: report.models.map((m) => ({
      key: m.model_key,
      label: `${m.name} · ${m.model} · ${m.model_key.slice(0, 8)}`,
      observations: report.timeline.map((d) => {
        const p = d.models.find((x) => x.model_key === m.model_key);
        return p && p.terminal_results
          ? { value: p.visibility, mentions: p.brand_mentions, successful: p.successful_answers }
          : null;
      }),
    })),
  };
}
