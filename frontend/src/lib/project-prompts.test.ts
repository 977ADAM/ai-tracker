import { expect, it } from 'vitest';
import { aggregateMentions, mentionFilterOptions } from './project-prompts';
import type { Measurement } from '$lib/project-types';

const now = new Date('2026-12-06T12:00:00.000Z');

function sentiment(positive = 0, neutral = 0, negative = 0, unknown = 0) {
  return { positive, neutral, negative, unknown };
}

function measurement(overrides: Record<string, unknown> = {}): Measurement {
  const extra = (overrides.aggregates ?? {}) as Record<string, unknown>;
  const rest = Object.fromEntries(
    Object.entries(overrides).filter(([key]) => key !== 'aggregates'),
  );
  return {
    id: 'm',
    project_id: 'p',
    series_key: 'series-a',
    status: 'completed',
    incomplete: false,
    created_at: '2026-12-05T10:00:00.000Z',
    aggregates: {
      mentioned: 0,
      successful: 0,
      sentiment: sentiment(),
      models: [],
      groups: [],
      queries: [],
      ...extra,
    },
    ...rest,
  } as unknown as Measurement;
}

function model(connection_id: string, mentioned: number, successful: number) {
  return {
    connection_id,
    name: 'Модель',
    model: 'model',
    answer_mode: 'text',
    planned: successful,
    position: {},
    citation: { successes: 0, denominator: successful, share: null, average_position: null },
    mentioned,
    successful,
    visibility: successful > 0 ? mentioned / successful : null,
    sentiment: sentiment(mentioned, 0, 0, 0),
  };
}

function query(
  text: string,
  group: string | null,
  category: string | null,
  successful: number,
  mentioned: number,
) {
  return {
    text,
    group,
    category,
    successful,
    mentioned,
    visibility: successful > 0 ? mentioned / successful : null,
    sentiment: sentiment(mentioned, 0, 0, successful - mentioned),
  };
}

it('sums only the default 30-day window', () => {
  const { totals, measurementCount } = aggregateMentions(
    [
      measurement({
        created_at: '2026-12-05T10:00:00.000Z',
        aggregates: { mentioned: 3, successful: 5, sentiment: sentiment(2, 1, 0, 2) },
      }),
      measurement({
        created_at: '2026-12-04T10:00:00.000Z',
        aggregates: { mentioned: 2, successful: 4, sentiment: sentiment(1, 0, 1, 2) },
      }),
      measurement({
        created_at: '2026-09-01T10:00:00.000Z',
        aggregates: { mentioned: 9, successful: 9 },
      }),
    ],
    {},
    now,
  );
  expect(totals).toEqual({
    mentioned: 5,
    successful: 9,
    positive: 3,
    neutral: 1,
    negative: 1,
    unknown: 4,
  });
  expect(measurementCount).toBe(2);
});

it('filters by series and includes incomplete measurements by default', () => {
  const measurements = [
    measurement({ series_key: 'a', aggregates: { mentioned: 2, successful: 5 } }),
    measurement({ series_key: 'b', aggregates: { mentioned: 9, successful: 9 } }),
    measurement({ series_key: 'a', incomplete: true, aggregates: { mentioned: 7, successful: 7 } }),
  ];
  expect(aggregateMentions(measurements, { series_key: 'a' }, now).totals).toEqual({
    mentioned: 9,
    successful: 12,
    positive: 0,
    neutral: 0,
    negative: 0,
    unknown: 0,
  });
  expect(
    aggregateMentions(measurements, { series_key: 'a', complete_only: true }, now).totals,
  ).toEqual({
    mentioned: 2,
    successful: 5,
    positive: 0,
    neutral: 0,
    negative: 0,
    unknown: 0,
  });
});

it('filters by a connection and by prompt group or category', () => {
  const measurements = [
    measurement({
      aggregates: {
        models: [model('c1', 1, 3), model('c2', 4, 2)],
        queries: [
          query('q1', 'Пицца', 'commercial', 3, 2),
          query('q2', 'Пицца', 'informational', 2, 0),
          query('q3', 'Доставка', 'commercial', 4, 3),
        ],
      },
    }),
  ];
  expect(aggregateMentions(measurements, { connection_id: 'c1' }, now).totals).toEqual({
    mentioned: 1,
    successful: 3,
    positive: 1,
    neutral: 0,
    negative: 0,
    unknown: 0,
  });
  expect(aggregateMentions(measurements, { group: 'Пицца' }, now).totals).toEqual({
    mentioned: 2,
    successful: 5,
    positive: 2,
    neutral: 0,
    negative: 0,
    unknown: 3,
  });
  expect(aggregateMentions(measurements, { category: 'commercial' }, now).totals).toEqual({
    mentioned: 5,
    successful: 7,
    positive: 5,
    neutral: 0,
    negative: 0,
    unknown: 2,
  });
  expect(
    aggregateMentions(measurements, { group: 'Пицца', category: 'commercial' }, now).totals,
  ).toEqual({
    mentioned: 2,
    successful: 3,
    positive: 2,
    neutral: 0,
    negative: 0,
    unknown: 1,
  });
});

it('builds filter options from the scope', () => {
  const options = mentionFilterOptions(
    [
      measurement({
        series_key: 'series-a',
        snapshot: {
          connections: [
            {
              connection_id: 'c1',
              name: 'OpenAI',
              kind: 'openai',
              model: 'gpt',
              answer_mode: 'text',
            },
          ],
        },
        aggregates: {
          groups: [
            { name: 'Пицца', successful: 1, mentioned: 1, visibility: 1, sentiment: sentiment() },
          ],
          queries: [
            query('q1', 'Пицца', 'commercial', 1, 1),
            query('q2', 'Пицца', 'informational', 1, 0),
          ],
        },
      }),
    ],
    {},
    now,
  );
  expect(options.series.map((item) => item.value)).toEqual(['series-a']);
  expect(options.connections).toEqual([
    { value: 'c1', label: 'OpenAI · gpt · text', kind: 'openai' },
  ]);
  expect(options.groups).toEqual(['Пицца']);
  expect(options.categories).toEqual(['commercial', 'informational']);
});
