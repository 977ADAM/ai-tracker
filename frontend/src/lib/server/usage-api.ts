import {
  usageCountFields,
  usageDecimalFields,
  usageGroupFields,
  usageBreakdowns,
} from '../usage-types';
import type {
  UsageTotals,
  UsageGroup,
  UsageQuery,
  UsageReport,
  UsageBreakdown,
} from '../usage-types';

function record(value: unknown): Record<string, unknown> {
  if (value === null || typeof value !== 'object' || Array.isArray(value))
    throw new Error('Invalid usage response');
  return value as Record<string, unknown>;
}
function count(value: unknown): number {
  if (typeof value !== 'number' || !Number.isSafeInteger(value) || value < 0)
    throw new Error('Invalid usage count');
  return value;
}
function text(value: unknown): string | null {
  if (value === null || typeof value === 'string') return value;
  throw new Error('Invalid usage text');
}
function decimal(value: unknown, money: boolean): string | null {
  if (value === null) return null;
  if (typeof value !== 'string' || !(money ? /^\d+(?:\.\d{1,12})?$/ : /^\d+$/).test(value))
    throw new Error('Invalid usage decimal');
  return value;
}
function totals(value: unknown): UsageTotals {
  const item = record(value);
  return {
    ...Object.fromEntries(usageCountFields.map((key) => [key, count(item[key])])),
    ...Object.fromEntries(
      usageDecimalFields.map((key) => [key, decimal(item[key], key === 'cost_usd')]),
    ),
  } as UsageTotals;
}
function group(value: unknown): UsageGroup {
  const item = record(value);
  return {
    ...totals(item),
    ...Object.fromEntries(usageGroupFields.map((key) => [key, text(item[key])])),
  } as UsageGroup;
}
function breakdown(value: unknown): UsageBreakdown {
  const item = record(value);
  if (!Array.isArray(item.items) || item.items.length > 366)
    throw new Error('Invalid usage groups');
  const total_groups = count(item.total_groups);
  if (total_groups < item.items.length) throw new Error('Invalid group count');
  return { items: item.items.map(group), total_groups };
}
function query(value: unknown): UsageQuery {
  const item = record(value);
  const { start_date, end_date, scope } = item;
  if (
    typeof start_date !== 'string' ||
    typeof end_date !== 'string' ||
    !/^\d{4}-\d{2}-\d{2}$/.test(start_date) ||
    !/^\d{4}-\d{2}-\d{2}$/.test(end_date) ||
    (scope !== 'all' && scope !== 'project' && scope !== 'unassigned')
  )
    throw new Error('Invalid usage query');
  return {
    start_date,
    end_date,
    scope,
    project_id: text(item.project_id),
    measurement_id: text(item.measurement_id),
  };
}
export function publicUsageReport(value: unknown): UsageReport {
  const item = record(value);
  return {
    query: query(item.query),
    totals: totals(item.totals),
    ...Object.fromEntries(usageBreakdowns.map((key) => [key, breakdown(item[key])])),
  } as UsageReport;
}
