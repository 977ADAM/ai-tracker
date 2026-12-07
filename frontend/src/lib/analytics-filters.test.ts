import { describe, expect, it } from 'vitest';
import {
  analyticsSearch,
  includeSelected,
  hasAnalyticsDraftChanges,
  modelOptions,
  optionsScope,
  parseAnalyticsQuery,
  periodPreset,
  presetDates,
  promptOptions,
  validateAnalyticsQuery,
} from './analytics-filters';
import type { AnalyticsModel, AnalyticsPrompt } from './analytics-types';

const now = new Date('2026-03-01T00:05:00Z');
const key = 'a'.repeat(64);

describe('analytics URL filters', () => {
  it('round-trips encoded sample filters, false, and unrelated parameters', () => {
    const query = {
      ...presetDates(7, now),
      series_key: 's&1',
      model_key: key,
      group: 'A & Б',
      category: 'sales',
      complete_only: false,
    };
    const search = analyticsSearch('?tab=other&group=old', query);
    expect(parseAnalyticsQuery(search)).toEqual(query);
    expect(new URLSearchParams(search).get('tab')).toBe('other');
    expect(analyticsSearch(search, {})).toBe('?tab=other');
  });
  it('defaults to rolling 30 days when dates are absent', () => {
    expect(parseAnalyticsQuery('')).toEqual({});
    expect(periodPreset({}, now)).toBe(30);
  });
  it.each([7, 30, 90, 365] as const)('uses inclusive UTC dates for %i days', (days) => {
    const query = presetDates(days, now);
    expect(query.end_date).toBe('2026-03-01');
    expect((Date.parse(query.end_date!) - Date.parse(query.start_date!)) / 86400000 + 1).toBe(days);
    expect(periodPreset(query, now)).toBe(days);
  });
  it('allows leap day and the maximum inclusive span', () => {
    expect(() =>
      validateAnalyticsQuery({ start_date: '2024-01-01', end_date: '2024-12-31' }),
    ).not.toThrow();
    expect(periodPreset({ start_date: '2024-02-29', end_date: '2024-03-01' }, now)).toBeNull();
  });
  it.each([
    '?start_date=2026-11-01',
    '?start_date=2026-02-30&end_date=2026-03-01',
    '?start_date=2026-03-02&end_date=2026-03-01',
    '?start_date=2024-01-01&end_date=2025-01-01',
    '?start_date=0000-01-01&end_date=0000-01-02',
    '?start_date=9999-12-31&end_date=9999-12-31',
    '?complete_only=0',
    '?complete_only=true&complete_only=false',
    '?group=',
    '?model_key=bad',
  ])('rejects invalid URL %s', (search) => expect(() => parseAnalyticsQuery(search)).toThrow());
  it('removes all sample filters from option requests', () => {
    expect(
      optionsScope({
        series_key: 's',
        complete_only: false,
        group: 'a',
        category: 'b',
        connection_id: 'c',
        model_key: key,
      }),
    ).toEqual({
      start_date: undefined,
      end_date: undefined,
      series_key: 's',
      complete_only: false,
    });
  });
});

it('round-trips multiple filters without losing escaped group names', () => {
  const query = { model_keys: [key, 'b'.repeat(64)], groups: ['A, B', 'Без группы', 'C & D'] };
  const search = analyticsSearch('?tab=x', query);
  expect(parseAnalyticsQuery(search)).toEqual(query);
  expect(new URLSearchParams(search).getAll('groups')).toEqual(query.groups);
  expect(hasAnalyticsDraftChanges(query, { ...query, groups: [...query.groups].reverse() })).toBe(
    false,
  );
  expect(optionsScope(query)).not.toHaveProperty('groups');
  expect(() => parseAnalyticsQuery('?groups=A&groups=A')).toThrow();
  expect(() => parseAnalyticsQuery('?group=A&groups=B')).toThrow();
  expect(() => parseAnalyticsQuery('?model_keys=bad')).toThrow();
});

describe('historical filter choices', () => {
  it('uses stable model keys even when display names coincide', () => {
    const model = {
      name: 'Same',
      model: 'm',
      answer_mode: 'plain',
      model_key: key,
    } as AnalyticsModel;
    const options = modelOptions([model, { ...model, model_key: 'b'.repeat(64) }, model]);
    expect(options.map((option) => option.value)).toEqual([key, 'b'.repeat(64)]);
    expect(options[0].label).not.toBe(options[1].label);
  });
  it("only offers actual group/category combinations and matches the backend's ungrouped label", () => {
    const prompts = [
      { group: 'A', category: 'sales' },
      { group: 'B', category: 'info' },
      { group: 'A', category: 'sales' },
      { group: null, category: null },
    ] as AnalyticsPrompt[];
    expect(promptOptions(prompts, 'category', 'A')).toEqual([{ value: 'sales', label: 'sales' }]);
    expect(promptOptions(prompts, 'group', 'info')).toEqual([{ value: 'B', label: 'B' }]);
    expect(promptOptions(prompts, 'group')).toHaveLength(3);
    expect(promptOptions(prompts, 'category', 'Без группы')).toEqual([]);
  });
  it('preserves selected values from shared links even if missing from options', () => {
    expect(includeSelected([], 'old', 'Из ссылки')).toEqual([{ value: 'old', label: 'Из ссылки' }]);
    expect(includeSelected([{ value: 'old', label: 'Name' }], 'old', 'Из ссылки')).toHaveLength(1);
  });
});
