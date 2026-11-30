import type { AnalyticsOverview } from '$lib/analytics-types';
import { usd } from '$lib/usage-types';

const percentFormatter = new Intl.NumberFormat('ru-RU', {
  style: 'percent',
  maximumFractionDigits: 2,
});
const countFormatter = new Intl.NumberFormat('ru-RU');
export const analyticsPercent = (value: number | null) =>
  value === null ? '—' : percentFormatter.format(value);
const count = (value: number) => countFormatter.format(value);

export type AnalyticsKpi = { label: string; value: string; detail: string };

/** Present backend aggregates without recomputing or averaging historical rates. */
export function analyticsKpis(report: AnalyticsOverview): AnalyticsKpi[] {
  const { metrics: m, cost } = report;
  const knownSentiment = m.sentiment.positive + m.sentiment.neutral + m.sentiment.negative;
  const costDetail = !cost
    ? 'Стоимость для выбранной выборки недоступна'
    : cost.status === 'recorded'
      ? `Учтено вызовов: ${count(cost.priced_attempts)} из ${count(cost.attempts)}`
      : cost.status === 'partial'
        ? `Известная часть: ${usd(cost.known_cost_usd)}. Полная стоимость неизвестна.`
        : 'Нет данных о полной стоимости';
  return [
    {
      label: 'Видимость бренда (AI Visibility)',
      value: analyticsPercent(m.visibility),
      detail: `Ответов с брендом: ${count(m.brand_mentions)} из ${count(m.successful_answers)}`,
    },
    {
      label: 'Доля присутствия (Share of Voice)',
      value: analyticsPercent(m.share_of_voice),
      detail: `Упоминания бренда среди отслеживаемых брендов: ${count(m.brand_mentions)} из ${count(m.share_of_voice_denominator)}`,
    },
    {
      label: 'Цитирование сайта',
      value: analyticsPercent(m.citation_rate),
      detail: `Ответов с цитированием: ${count(m.citation.successes)} из ${count(m.citation.denominator)}`,
    },
    {
      label: 'Покрытие (Coverage)',
      value: analyticsPercent(m.coverage),
      detail: `Успешных ответов: ${count(m.successful_answers)} из ${count(m.planned_answers)}`,
    },
    {
      label: 'Положительная тональность',
      value: analyticsPercent(m.positive_sentiment),
      detail: `Положительных: ${count(m.sentiment.positive)} из ${count(knownSentiment)} с известной тональностью`,
    },
    {
      label: 'Ответы с брендом',
      value: count(m.brand_mentions),
      detail: 'Количество успешных ответов с упоминанием бренда',
    },
    {
      label: 'Расходы на замеры',
      value: cost?.status === 'recorded' ? usd(cost.cost_usd) : '—',
      detail: costDetail,
    },
    {
      label: 'Стоимость упоминания',
      value: cost?.status === 'recorded' ? usd(cost.cost_per_mention_usd) : '—',
      detail: 'Учтённые расходы на один ответ с брендом',
    },
  ];
}

const warnings: Record<string, string> = {
  incomplete_measurements: 'В отчёт включены неполные замеры.',
  sample_not_present_in_some_measurements: 'В части замеров выбранная выборка отсутствует.',
  incomplete_measurements_excluded: 'Неполные замеры исключены из расчёта.',
  no_measurements: 'За выбранный период нет подходящих замеров.',
  cost_not_available_for_filtered_sample: 'Расходы для выбранной выборки недоступны.',
  ledger_cost_incomplete: 'Финансовый журнал содержит неполные данные.',
  search_metrics_not_filtered_by_model: 'Поисковые метрики не фильтруются по модели.',
  duplicate_brand_names_in_competitors: 'В списке конкурентов есть повторяющиеся названия брендов.',
  unknown_sentiment: 'У части упоминаний тональность не определена.',
};

export function analyticsWarning(code: string): string {
  return Object.prototype.hasOwnProperty.call(warnings, code)
    ? warnings[code]
    : 'Дополнительное предупреждение аналитики.';
}
