import { afterEach, expect, it, vi } from 'vitest';
import { assessPrompt, filterPromptRows, getPromptReport, promptRows } from './analytics-prompts';
import { overviewFixture } from './analytics-test-fixture';
import type { AnalyticsOverview, AnalyticsPrompt, AnalyticsPrompts } from './analytics-types';

vi.mock('$app/paths', () => ({ base: '/clustering/tracker' }));
afterEach(() => vi.unstubAllGlobals());

const weak: AnalyticsPrompt = {
  text: 'Где купить пиццу?',
  group: 'Продажи',
  category: 'commercial',
  planned_answers: 5,
  successful_answers: 4,
  brand_mentions: 1,
  visibility: 0.25,
  coverage: 0.8,
  sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 1 },
  positive_sentiment: null,
};
const good: AnalyticsPrompt = {
  ...weak,
  text: 'Пиццерия рядом',
  group: null,
  brand_mentions: 3,
  visibility: 0.75,
  sentiment: { positive: 2, neutral: 1, negative: 0, unknown: 0 },
  positive_sentiment: 2 / 3,
};
const missing: AnalyticsPrompt = {
  ...weak,
  text: 'Нет ответа',
  successful_answers: 0,
  brand_mentions: 0,
  visibility: null,
  coverage: 0,
  sentiment: { positive: 0, neutral: 0, negative: 0, unknown: 0 },
};
function fixture(overview: AnalyticsOverview = overviewFixture()): AnalyticsPrompts {
  return { ...overview, prompts: [good, weak, missing], groups: [{ ...weak, name: 'Продажи' }] };
}
const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });

it('uses weighted API values directly for prompts and groups', () => {
  const report = fixture();
  expect(promptRows(report, 'groups')[0].visibility).toBe(0.25);
  expect(promptRows(report, 'prompts')[0].positive_sentiment).toBe(2 / 3);
  const duplicate = { ...good, group: 'Другая группа' };
  expect(
    new Set(promptRows({ ...report, prompts: [good, duplicate] }, 'prompts').map((r) => r.key))
      .size,
  ).toBe(2);
});

it('identifies weak prompts only with adequate coverage and enough answers', () => {
  expect(assessPrompt(weak, 0.5)).toBe('weak');
  expect(assessPrompt(weak, 0.25)).toBe('ok');
  expect(assessPrompt(good, 0.5)).toBe('ok');
  expect(assessPrompt(missing, 0.5)).toBe('insufficient');
  expect(assessPrompt({ ...weak, successful_answers: 2 }, 0.5)).toBe('insufficient');
  expect(assessPrompt({ ...weak, coverage: 0.79 }, 0.5)).toBe('insufficient');
  expect(assessPrompt({ ...weak, visibility: 0 }, 0.5)).toBe('weak');
});

it('sorts numerically with unknown values last in both directions, without mutation', () => {
  const rows = promptRows(fixture(), 'prompts');
  expect(filterPromptRows(rows, '', 'visibility', true).map((r) => r.name)).toEqual([
    weak.text,
    good.text,
    missing.text,
  ]);
  expect(filterPromptRows(rows, '', 'visibility', false).map((r) => r.name)).toEqual([
    good.text,
    weak.text,
    missing.text,
  ]);
  expect(filterPromptRows(rows, '', 'positive_sentiment', false)[0].name).toBe(good.text);
  expect(rows[0].name).toBe(good.text);
});

it('searches prompt text, group and category and combines weak-only filtering', () => {
  const rows = promptRows(fixture(), 'prompts');
  expect(filterPromptRows(rows, ' КУПИТЬ ', 'name', true)[0].name).toBe(weak.text);
  expect(filterPromptRows(rows, 'Без группы', 'name', true)[0].name).toBe(good.text);
  expect(filterPromptRows(rows, 'коммерческий', 'visibility', true).length).toBe(3);
  expect(filterPromptRows(rows, 'commercial', 'visibility', true, true).map((r) => r.name)).toEqual(
    [weak.text],
  );
  expect(filterPromptRows(rows, '', 'visibility', true, true, 0.25)).toEqual([]);
  expect(
    filterPromptRows(
      promptRows(fixture(), 'groups'),
      'Без группы',
      'name',
      true,
      false,
      0.5,
      'groups',
    ),
  ).toEqual([]);
});

it('requests exact report scope including model, group, category and signal', async () => {
  const overview = overviewFixture();
  overview.filters.model_key = 'model-key';
  overview.filters.group = 'A & B';
  overview.filters.category = 'commercial';
  overview.filters.complete_only = false;
  const fetcher = vi.fn(async () => json(fixture(overview)));
  vi.stubGlobal('fetch', fetcher);
  const { signal } = new AbortController();
  expect((await getPromptReport(overview, signal)).prompts).toEqual(fixture(overview).prompts);
  expect(fetcher).toHaveBeenCalledWith(
    '/clustering/tracker/api/v1/projects/p1/analytics/prompts?start_date=2026-11-01&end_date=2026-11-30&series_key=series&complete_only=false&model_key=model-key&group=A+%26+B&category=commercial',
    expect.objectContaining({ method: 'GET', signal }),
  );
});

it('rejects different series, filter or measurement count', async () => {
  const overview = overviewFixture();
  for (const response of [
    { ...fixture(), series_key: 'other' },
    { ...fixture(), filters: { ...overview.filters, group: 'other' } },
    { ...fixture(), measurements: { ...overview.measurements, included: 1 } },
  ]) {
    vi.stubGlobal('fetch', async () => json(response));
    await expect(getPromptReport(overview)).rejects.toThrow('Выборка промптов изменилась');
  }
});

it('rejects invalid counts or rates, preserves zero and unknown', async () => {
  const overview = overviewFixture();
  vi.stubGlobal('fetch', async () => json(fixture()));
  const report = await getPromptReport(overview);
  expect(report.prompts[2].coverage).toBe(0);
  expect(report.prompts[2].visibility).toBeNull();
  for (const invalid of [
    { ...weak, brand_mentions: 9 },
    { ...weak, visibility: 1.5 },
  ]) {
    vi.stubGlobal('fetch', async () => json({ ...fixture(), prompts: [invalid] }));
    await expect(getPromptReport(overview)).rejects.toThrow(
      'Некорректные данные аналитики промптов',
    );
  }
});

it('accepts empty lists and propagates API errors', async () => {
  vi.stubGlobal('fetch', async () => json({ ...fixture(), prompts: [], groups: [] }));
  expect((await getPromptReport(overviewFixture())).prompts).toEqual([]);
  vi.stubGlobal('fetch', async () => json({ detail: 'Недоступно' }, 503));
  await expect(getPromptReport(overviewFixture())).rejects.toMatchObject({
    status: 503,
    message: 'Недоступно',
  });
});

it('rejects duplicate identities before rendering keyed rows', async () => {
  vi.stubGlobal('fetch', async () => json({ ...fixture(), prompts: [weak, weak] }));
  await expect(getPromptReport(overviewFixture())).rejects.toThrow(
    'Некорректные данные аналитики промптов',
  );
});
