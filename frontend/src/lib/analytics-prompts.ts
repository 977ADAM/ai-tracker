import { getAnalyticsPrompts } from '$lib/analytics-client';
import { sameCompetitorScope } from '$lib/analytics-competitors';
import { timelineQuery } from '$lib/analytics-timeline';
import type {
  AnalyticsOverview,
  AnalyticsPrompts,
  AnalyticsVisibilityMetrics,
} from '$lib/analytics-types';

export type PromptRow = AnalyticsVisibilityMetrics & {
  key: string;
  name: string;
  group: string | null;
  category: string | null;
};
export type PromptSort =
  | 'name'
  | 'visibility'
  | 'coverage'
  | 'positive_sentiment'
  | 'brand_mentions'
  | 'successful_answers';
export type PromptAssessment = 'weak' | 'insufficient' | 'ok';
export const minimumPromptAnswers = 3;
export const minimumPromptCoverage = 0.8;
export const defaultWeakThreshold = 0.5;

const isCount = (value: number) => Number.isSafeInteger(value) && value >= 0;
const isShare = (value: number | null) =>
  value === null || (Number.isFinite(value) && value >= 0 && value <= 1);

function validMetrics(row: AnalyticsVisibilityMetrics): boolean {
  return (
    !!row &&
    isCount(row.planned_answers) &&
    isCount(row.successful_answers) &&
    isCount(row.brand_mentions) &&
    row.brand_mentions <= row.successful_answers &&
    row.successful_answers <= row.planned_answers &&
    !!row.sentiment &&
    (['positive', 'neutral', 'negative', 'unknown'] as const).every((key) =>
      isCount(row.sentiment[key]),
    ) &&
    isShare(row.visibility) &&
    isShare(row.coverage) &&
    isShare(row.positive_sentiment) &&
    (row.successful_answers === 0) === (row.visibility === null) &&
    (row.planned_answers === 0) === (row.coverage === null) &&
    (row.sentiment.positive + row.sentiment.neutral + row.sentiment.negative === 0) ===
      (row.positive_sentiment === null)
  );
}

/** Filter options use an unfiltered sample; the analytical table must use the exact KPI scope. */
export async function getPromptReport(
  overview: AnalyticsOverview,
  signal?: AbortSignal,
): Promise<AnalyticsPrompts> {
  return validatePromptReport(
    overview,
    await getAnalyticsPrompts(overview.project_id, timelineQuery(overview), signal),
  );
}

export function validatePromptReport(
  overview: AnalyticsOverview,
  report: AnalyticsPrompts,
): AnalyticsPrompts {
  if (
    !report.period ||
    !report.filters ||
    !report.measurements ||
    report.filters.include_sources !== overview.filters.include_sources ||
    !sameCompetitorScope(overview, report)
  ) {
    throw new Error('Выборка промптов изменилась. Обновите отчёт целиком.');
  }
  if (
    report.prompts.some(
      (row) =>
        !validMetrics(row) ||
        typeof row.text !== 'string' ||
        (row.group !== null && typeof row.group !== 'string') ||
        (row.category !== null && typeof row.category !== 'string'),
    ) ||
    report.groups.some((row) => !validMetrics(row) || typeof row.name !== 'string') ||
    new Set(report.prompts.map((row) => JSON.stringify([row.text, row.group, row.category])))
      .size !== report.prompts.length ||
    new Set(report.groups.map((row) => row.name)).size !== report.groups.length
  ) {
    throw new Error('Некорректные данные аналитики промптов');
  }
  return report;
}

export function promptRows(report: AnalyticsPrompts, kind: 'prompts' | 'groups'): PromptRow[] {
  return kind === 'prompts'
    ? report.prompts.map((row) => ({
        ...row,
        key: JSON.stringify([row.text, row.group, row.category]),
        name: row.text,
      }))
    : report.groups.map((row) => ({ ...row, key: row.name, group: null, category: null }));
}

/** A heuristic for triage, not a significance test or an estimate of market share. */
export function assessPrompt(row: AnalyticsVisibilityMetrics, threshold: number): PromptAssessment {
  if (
    row.visibility === null ||
    row.coverage === null ||
    row.coverage < minimumPromptCoverage ||
    row.successful_answers < minimumPromptAnswers
  ) {
    return 'insufficient';
  }
  return row.visibility < threshold ? 'weak' : 'ok';
}

export function promptCategoryLabel(category: string | null): string {
  switch (category) {
    case 'commercial':
      return 'Коммерческий';
    case 'informational':
      return 'Информационный';
    case 'comparative':
      return 'Сравнительный';
    case 'recommendation':
      return 'Рекомендовательный';
    default:
      return category || 'Без категории';
  }
}

const collator = new Intl.Collator('ru', { numeric: true });

export function filterPromptRows(
  rows: PromptRow[],
  query: string,
  sort: PromptSort,
  ascending: boolean,
  weakOnly = false,
  threshold = defaultWeakThreshold,
  kind: 'prompts' | 'groups' = 'prompts',
): PromptRow[] {
  const term = query.trim().toLocaleLowerCase('ru');
  return rows
    .filter((row) => {
      const fields =
        kind === 'groups'
          ? [row.name]
          : [
              row.name,
              row.group || 'Без группы',
              row.category ?? '',
              promptCategoryLabel(row.category),
            ];
      return (
        fields.some((value) => value.toLocaleLowerCase('ru').includes(term)) &&
        (!weakOnly || assessPrompt(row, threshold) === 'weak')
      );
    })
    .sort((a, b) => {
      const direction = ascending ? 1 : -1;
      if (sort === 'name') {
        return direction * collator.compare(a.name, b.name) || collator.compare(a.key, b.key);
      }
      const left = a[sort];
      const right = b[sort];
      // Missing values always follow known values, even when sorting ascending.
      if (left === null && right !== null) return 1;
      if (right === null && left !== null) return -1;
      return (
        (left === null || right === null ? 0 : direction * (left - right)) ||
        collator.compare(a.name, b.name) ||
        collator.compare(a.key, b.key)
      );
    });
}
