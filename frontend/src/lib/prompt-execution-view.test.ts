import { it } from 'vitest';
import assert from 'node:assert/strict';
import { canRetry, costLabel, executionActive, utcTime } from './prompt-execution-view';
import {
  publicExecution,
  publicExecutionPage,
  uuid,
  changeExecution,
  executionHistory,
  startExecution,
  publicBatch,
  publicCost,
  batchHistory,
  startBatch,
  cancelBatch,
} from './server/prompt-executions-api';
const id = '11111111-1111-4111-8111-111111111111';
const prompt = '22222222-2222-4222-8222-222222222222';
const attemptId = '33333333-3333-4333-8333-333333333333';
const date = '2026-12-07T12:00:00+00:00';
const summary = {
  id,
  prompt_id: prompt,
  project_id: 'p',
  prompt_revision: 1,
  batch_id: null,
  text: 'Prompt',
  category: null,
  group_name: 'Group',
  status: 'completed',
  legacy_imported: false,
  created_at: date,
  started_at: date,
  finished_at: date,
};
const model = {
  id: attemptId,
  attempt: 1,
  connection_id: 'c',
  provider: 'openai',
  model: 'm',
  status: 'error',
  legacy_imported: false,
  error: 'timeout',
  sentiment_error: null,
  sentiment_status: 'not_applicable',
  sentiment: null,
  brand_mentioned: null,
  domain_mentioned: null,
  finished_at: date,
  evidence: null,
};
const detail = {
  ...summary,
  model_results: [model],
  search_results: [],
  snapshot: { hidden: 'secret' },
};
it('projects the execution without configuration and preserves unknown answers', () => {
  const parsed = publicExecution(detail, 'p', id);
  assert.equal('snapshot' in parsed, false);
  assert.equal(parsed.model_results[0].answer, null);
  assert.equal(parsed.model_results[0].brand_mentioned, null);
  assert.throws(() => publicExecution(detail, 'other', id));
  assert.throws(() => publicExecution(detail, 'p', prompt));
});
it('supports old history and displays unknown dates without inventing timestamps', () => {
  const parsed = publicExecution(
    {
      ...detail,
      legacy_imported: true,
      started_at: null,
      finished_at: null,
      model_results: [{ ...model, finished_at: null }],
    },
    'p',
    id,
  );
  assert.equal(utcTime(parsed.model_results[0].finished_at), '—');
  assert.equal(parsed.legacy_imported, true);
  assert.match(utcTime(date), /UTC$/);
});
it('returns only public answer and citation fields', () => {
  const result = publicExecution(
    {
      ...detail,
      model_results: [
        {
          ...model,
          status: 'success',
          brand_mentioned: false,
          domain_mentioned: false,
          evidence: {
            text: '<script>bad</script>',
            citations: [{ url: 'https://example.com', title: null, secret: 'hidden' }],
            secret: 'hidden',
          },
        },
      ],
    },
    'p',
    id,
  );
  assert.equal(result.model_results[0].answer, '<script>bad</script>');
  assert.equal(result.model_results[0].brand_mentioned, false);
  assert.deepEqual(result.model_results[0].citations, [
    { url: 'https://example.com', title: null },
  ]);
});
it('rejects invalid UUIDs and history from another scope', () => {
  assert.throws(() => uuid('../other'));
  assert.deepEqual(
    publicExecutionPage({ items: [summary], cursor: 'next' }, 'p', prompt).cursor,
    'next',
  );
  assert.throws(() => publicExecutionPage({ items: [summary], cursor: null }, 'other'));
  assert.throws(() => publicExecutionPage({ items: [summary], cursor: null }, 'p', id));
});
it('retry requires latest failed attempt in a terminal non-legacy execution', () => {
  const a = { id: attemptId, key: 'c', attempt: 1, status: 'error', legacy_imported: false };
  assert.equal(canRetry(summary, a, [a]), true);
  assert.equal(canRetry(summary, a, [a, { ...a, attempt: 2, status: 'success' }]), false);
  assert.equal(canRetry({ ...summary, status: 'running' }, a, [a]), false);
  assert.equal(canRetry({ ...summary, legacy_imported: true }, a, [a]), false);
  assert.equal(canRetry(summary, { ...a, status: 'success' }, [a]), false);
  assert.equal(executionActive('queued'), true);
});
it('validates ownership before paid retry and submits only the explicit confirmation', async () => {
  const saved = globalThis.fetch;
  const calls: { url: string; method: string; body: unknown }[] = [];
  globalThis.fetch = async (input, init) => {
    calls.push({
      url: String(input),
      method: init?.method ?? 'GET',
      body: init?.body ? JSON.parse(String(init.body)) : null,
    });
    return Response.json(init?.method === 'POST' ? { id: attemptId } : detail);
  };
  try {
    await assert.rejects(changeExecution('other', id, 'retry', 'model', attemptId));
    assert.equal(calls.length, 1);
    await assert.rejects(changeExecution('p', id, 'retry', 'model', prompt));
    assert.equal(calls.length, 2);
    await changeExecution('p', id, 'retry', 'model', attemptId);
    assert.equal(calls.length, 4);
    assert.match(calls[3].url, new RegExp(`/executions/${id}/attempts/model/${attemptId}/retry$`));
    assert.deepEqual(calls[3].body, { accept_possible_charge: true });
  } finally {
    globalThis.fetch = saved;
  }
});
it('uses fixed paths and encodes cursor and explicit model selection', async () => {
  const saved = globalThis.fetch;
  const calls: { url: string; body: unknown }[] = [];
  globalThis.fetch = async (input, init) => {
    calls.push({ url: String(input), body: init?.body ? JSON.parse(String(init.body)) : null });
    return Response.json(init?.method === 'POST' ? { id } : { items: [summary], cursor: null });
  };
  try {
    await executionHistory('p', undefined, 'a&b');
    assert.match(calls[0].url, /\/projects\/p\/executions\?cursor=a%26b$/);
    await assert.rejects(startExecution('p', prompt, [], true));
    assert.equal(await startExecution('p', prompt, ['c'], false), id);
    assert.deepEqual(calls[1].body, { connection_ids: ['c'], include_search: false });
  } finally {
    globalThis.fetch = saved;
  }
});

const batch = {
  id,
  project_id: 'p',
  trigger_type: 'manual',
  status: 'running',
  legacy_imported: false,
  created_at: date,
  started_at: date,
  finished_at: null,
  executions: [
    {
      id: attemptId,
      prompt_id: prompt,
      prompt_revision: 1,
      text: 'Prompt',
      status: 'running',
      created_at: date,
      started_at: date,
      finished_at: null,
    },
  ],
  cost: { entries: 2, priced_entries: 1, known_cost_usd: '0.000000000001' },
};
it('keeps exact decimal costs, including zero, and flags unknown operations', () => {
  assert.equal(costLabel(publicCost(batch.cost)), '$0.000000000001 · рассчитано 1 из 2');
  assert.equal(
    costLabel(publicCost({ entries: 1, priced_entries: 0, known_cost_usd: null })),
    'Стоимость неизвестна (1 операций)',
  );
  assert.equal(
    costLabel(publicCost({ entries: 1, priced_entries: 1, known_cost_usd: '0.000000000000' })),
    '$0.000000000000 · рассчитано 1 из 1',
  );
  assert.throws(() => publicCost({ entries: 1, priced_entries: 2, known_cost_usd: '0.01' }));
  assert.throws(() => publicCost({ entries: 1, priced_entries: 0, known_cost_usd: '0' }));
});
it('validates batch scope and child history', () => {
  assert.equal(publicBatch(batch, 'p', id).executions[0].text, 'Prompt');
  assert.throws(() => publicBatch(batch, 'other', id));
  assert.throws(() => publicBatch(batch, 'p', prompt));
});
it('sends explicit selected prompt IDs and verifies scope before cancelling', async () => {
  const saved = globalThis.fetch;
  const calls: { url: string; method: string; body: unknown }[] = [];
  globalThis.fetch = async (input, init) => {
    calls.push({
      url: String(input),
      method: init?.method ?? 'GET',
      body: init?.body ? JSON.parse(String(init.body)) : null,
    });
    if (String(input).includes('/projects/p/batches?'))
      return Response.json({ items: [batch], cursor: null });
    return Response.json(batch);
  };
  try {
    assert.equal((await batchHistory('p', 'a&b')).items[0].id, id);
    assert.match(calls[0].url, /cursor=a%26b$/);
    await assert.rejects(startBatch('p', [], ['c'], false));
    await assert.rejects(startBatch('p', [prompt, prompt], ['c'], false));
    assert.equal(await startBatch('p', [prompt], ['c'], false), id);
    assert.deepEqual(calls[1].body, {
      prompt_ids: [prompt],
      connection_ids: ['c'],
      include_search: false,
    });
    await assert.rejects(cancelBatch('other', id));
    assert.equal(calls.length, 3);
    await cancelBatch('p', id);
    assert.equal(calls.length, 5);
    assert.match(calls[4].url, /\/cancel$/);
  } finally {
    globalThis.fetch = saved;
  }
});
