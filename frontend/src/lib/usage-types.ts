export type UsageQuery = {
  start_date: string;
  end_date: string;
  scope: 'all' | 'project' | 'unassigned';
  project_id: string | null;
  measurement_id: string | null;
};

export const usageCountFields = [
  'attempts',
  'priced_attempts',
  'unknown_cost_attempts',
  'unpriced_attempts',
  'started_attempts',
  'reported_attempts',
  'partial_attempts',
  'unknown_usage_attempts',
] as const;
export const usageDecimalFields = [
  'cost_usd',
  'input_tokens',
  'output_tokens',
  'total_tokens',
  'cached_tokens',
  'cache_creation_tokens',
  'reasoning_tokens',
  'search_calls',
] as const;
export const usageGroupFields = [
  'period',
  'project_id',
  'project_name',
  'provider',
  'model',
  'operation',
  'measurement_id',
] as const;
export const usageBreakdowns = [
  'daily',
  'monthly',
  'projects',
  'models',
  'operations',
  'measurements',
] as const;
export type UsageTotals = Record<(typeof usageCountFields)[number], number> &
  Record<(typeof usageDecimalFields)[number], string | null>;
export type UsageGroup = UsageTotals & Record<(typeof usageGroupFields)[number], string | null>;
export type UsageBreakdown = { items: UsageGroup[]; total_groups: number };
export type UsageReport = { query: UsageQuery; totals: UsageTotals } & Record<
  (typeof usageBreakdowns)[number],
  UsageBreakdown
>;

export function usd(value: string | null): string {
  if (value === null) return '—';
  const [whole, fraction = ''] = value.split('.');
  const decimals = fraction.replace(/0+$/, '').padEnd(2, '0');
  return '$' + whole + '.' + decimals;
}

export function currentUtcMonth(now = new Date()): Pick<UsageQuery, 'start_date' | 'end_date'> {
  const today = now.toISOString().slice(0, 10);
  return { start_date: today.slice(0, 7) + '-01', end_date: today };
}
