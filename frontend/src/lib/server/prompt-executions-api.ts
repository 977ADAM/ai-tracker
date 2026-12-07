import { apiOrigin } from './python-api';
import { boundedBody } from './analytics-export-api';
import { projectPath } from './projects-api';
import type { AttemptState } from '../prompt-execution-view';

const invalid = (): never => {
  throw new Error('Некорректный ответ API выполнений');
};
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === 'object' && !Array.isArray(v) ? (v as Record<string, unknown>) : invalid();
const str = (v: unknown): string => (typeof v === 'string' ? v : invalid());
const bool = (v: unknown): boolean => (typeof v === 'boolean' ? v : invalid());
const num = (v: unknown): number =>
  typeof v === 'number' && Number.isSafeInteger(v) && v > 0 ? v : invalid();
const arr = <T>(v: unknown, f: (x: unknown) => T): T[] => (Array.isArray(v) ? v.map(f) : invalid());
const nullable = <T>(v: unknown, f: (x: unknown) => T): T | null => (v === null ? null : f(v));
export function uuid(v: unknown): string {
  const s = str(v);
  return /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(s) ? s.toLowerCase() : invalid();
}
function time(v: unknown) {
  const s = str(v);
  return Number.isFinite(Date.parse(s)) ? s : invalid();
}
function summary(v: unknown, project: string) {
  const r = obj(v);
  if (r.project_id !== project) invalid();
  return {
    id: uuid(r.id),
    prompt_id: uuid(r.prompt_id),
    prompt_revision: num(r.prompt_revision),
    batch_id: nullable(r.batch_id, uuid),
    text: str(r.text),
    category: nullable(r.category, str),
    group: nullable(r.group_name, str),
    status: str(r.status),
    legacy_imported: bool(r.legacy_imported),
    created_at: time(r.created_at),
    started_at: nullable(r.started_at, time),
    finished_at: nullable(r.finished_at, time),
  };
}
export function publicCost(v: unknown) {
  if (v === null || v === undefined) return null;
  const r = obj(v);
  const entries = r.entries,
    priced = r.priced_entries;
  if (
    typeof entries !== 'number' ||
    typeof priced !== 'number' ||
    !Number.isSafeInteger(entries) ||
    !Number.isSafeInteger(priced) ||
    priced < 0 ||
    entries < priced
  )
    return invalid();
  const cost = nullable(r.known_cost_usd, str);
  if ((priced === 0) !== (cost === null) || (cost !== null && !/^\d+(?:\.\d+)?$/.test(cost)))
    invalid();
  return { entries, priced_entries: priced, known_cost_usd: cost };
}
function attempt(r: Record<string, unknown>, key: string): AttemptState {
  return {
    id: uuid(r.id),
    key,
    attempt: num(r.attempt),
    status: str(r.status),
    legacy_imported: bool(r.legacy_imported),
  };
}
function source(v: unknown) {
  const r = obj(v);
  return { title: nullable(r.title, str), url: str(r.url) };
}
export function publicExecution(v: unknown, project: string, id: string) {
  const r = obj(v),
    head = summary(v, project);
  if (head.id !== uuid(id)) invalid();
  return {
    ...head,
    cost: publicCost(r.cost),
    model_results: arr(r.model_results, (v) => {
      const m = obj(v),
        e = m.evidence === null ? null : obj(m.evidence);
      return {
        ...attempt(m, str(m.connection_id)),
        cost: publicCost(m.cost),
        provider: str(m.provider),
        model: str(m.model),
        error: nullable(m.error, str),
        sentiment_error: nullable(m.sentiment_error, str),
        sentiment_status: str(m.sentiment_status),
        sentiment: m.sentiment === null ? null : str(obj(m.sentiment).label),
        brand_mentioned: nullable(m.brand_mentioned, bool),
        domain_mentioned: nullable(m.domain_mentioned, bool),
        finished_at: nullable(m.finished_at, time),
        answer: e === null ? null : str(e.text),
        citations: e === null ? [] : arr(e.citations, source),
      };
    }),
    search_results: arr(r.search_results, (v) => {
      const m = obj(v);
      return {
        ...attempt(m, str(m.search_key)),
        cost: publicCost(m.cost),
        provider: str(m.provider),
        error: nullable(m.error, str),
        finished_at: nullable(m.finished_at, time),
        documents: m.documents === null ? [] : arr(m.documents, source),
      };
    }),
  };
}
export function publicExecutionPage(v: unknown, project: string, prompt?: string) {
  const r = obj(v),
    items = arr(r.items, (v) => summary(v, project));
  if (prompt && items.some((item) => item.prompt_id !== uuid(prompt))) invalid();
  return { items, cursor: nullable(r.cursor, str) };
}
export type ExecutionSummary = ReturnType<typeof summary>;

// Only fixed, locally constructed paths reach the configured upstream. Never proxy arbitrary URLs.
async function request(
  path: string,
  method: 'GET' | 'POST' = 'GET',
  body?: object,
): Promise<unknown> {
  const response = await fetch(apiOrigin() + path, {
    method,
    redirect: 'error',
    signal: AbortSignal.timeout(15000),
    ...(body === undefined
      ? {}
      : { body: JSON.stringify(body), headers: { 'content-type': 'application/json' } }),
  });
  const bytes = await boundedBody(response, response.ok ? 16 * 1024 * 1024 : 64 * 1024);
  const value: unknown = JSON.parse(new TextDecoder().decode(bytes));
  if (!response.ok) {
    const detail = obj(value).detail;
    throw new Error(typeof detail === 'string' ? detail : 'Не удалось выполнить запрос');
  }
  return value;
}
export async function executionHistory(
  project: string,
  prompt: string | undefined,
  cursor: string | null,
) {
  if (cursor && cursor.length > 2048) throw new Error('Некорректная страница');
  const path = projectPath(project) + (prompt ? `/prompts/${uuid(prompt)}` : '') + '/executions';
  return publicExecutionPage(
    await request(path + (cursor ? '?cursor=' + encodeURIComponent(cursor) : '')),
    project,
    prompt,
  );
}
const executionPath = (id: string) => `/api/v1/executions/${uuid(id)}`;
export async function executionDetail(project: string, id: string) {
  return publicExecution(await request(executionPath(id)), project, id);
}
export async function startExecution(
  project: string,
  prompt: string,
  connections: string[],
  includeSearch: boolean,
) {
  if (
    !connections.length ||
    connections.length > 50 ||
    new Set(connections).size !== connections.length
  )
    throw new Error('Выберите подключения моделей');
  return uuid(
    obj(
      await request(projectPath(project) + `/prompts/${uuid(prompt)}/executions`, 'POST', {
        connection_ids: connections,
        include_search: includeSearch,
      }),
    ).id,
  );
}
export async function changeExecution(
  project: string,
  id: string,
  action: 'cancel' | 'rerun' | 'retry',
  kind?: 'model' | 'search',
  attemptId?: string,
) {
  // Prevent a URL scoped to one project from mutating another project's execution.
  const detail = await executionDetail(project, id);
  const path = executionPath(id);
  if (action === 'retry') {
    if (!kind || !attemptId) throw new Error('Не выбрана попытка');
    const rows = kind === 'model' ? detail.model_results : detail.search_results;
    if (!rows.some((row) => row.id === uuid(attemptId))) throw new Error('Попытка не найдена');
    await request(`${path}/attempts/${kind}/${uuid(attemptId)}/retry`, 'POST', {
      accept_possible_charge: true,
    });
    return detail.id;
  }
  const result = await request(`${path}/${action}`, 'POST');
  return action === 'rerun' ? uuid(obj(result).id) : publicExecution(result, project, id).id;
}

function batchSummary(v: unknown, project: string) {
  const r = obj(v);
  if (r.project_id !== project) invalid();
  return {
    id: uuid(r.id),
    trigger_type: str(r.trigger_type),
    status: str(r.status),
    legacy_imported: bool(r.legacy_imported),
    created_at: time(r.created_at),
    started_at: nullable(r.started_at, time),
    finished_at: nullable(r.finished_at, time),
  };
}
export function publicBatch(v: unknown, project: string, id: string) {
  const r = obj(v),
    head = batchSummary(v, project);
  if (head.id !== uuid(id)) invalid();
  return {
    ...head,
    cost: publicCost(r.cost),
    executions: arr(r.executions, (v) => {
      const e = obj(v);
      return {
        id: uuid(e.id),
        prompt_id: uuid(e.prompt_id),
        prompt_revision: num(e.prompt_revision),
        text: str(e.text),
        status: str(e.status),
        created_at: time(e.created_at),
        started_at: nullable(e.started_at, time),
        finished_at: nullable(e.finished_at, time),
      };
    }),
  };
}
export async function batchHistory(project: string, cursor: string | null) {
  if (cursor && cursor.length > 2048) throw new Error('Некорректная страница');
  const r = obj(
    await request(
      projectPath(project) + '/batches' + (cursor ? '?cursor=' + encodeURIComponent(cursor) : ''),
    ),
  );
  return { items: arr(r.items, (v) => batchSummary(v, project)), cursor: nullable(r.cursor, str) };
}
const batchPath = (id: string) => `/api/v1/batches/${uuid(id)}`;
export async function batchDetail(project: string, id: string) {
  return publicBatch(await request(batchPath(id)), project, id);
}
export async function startBatch(
  project: string,
  prompts: string[],
  connections: string[],
  includeSearch: boolean,
) {
  const ids = prompts.map(uuid);
  if (!ids.length || ids.length > 500 || new Set(ids).size !== ids.length)
    throw new Error('Выберите промпты (до 500)');
  if (
    !connections.length ||
    connections.length > 50 ||
    new Set(connections).size !== connections.length
  )
    throw new Error('Выберите подключения моделей');
  return uuid(
    obj(
      await request(projectPath(project) + '/batches', 'POST', {
        prompt_ids: ids,
        connection_ids: connections,
        include_search: includeSearch,
      }),
    ).id,
  );
}
export async function cancelBatch(project: string, id: string) {
  await batchDetail(project, id);
  return publicBatch(await request(batchPath(id) + '/cancel', 'POST'), project, id);
}
