import { publicUsageReport } from './usage-api';
import type {
  ApiPath,
  PricingRecord,
  SettingsProvider,
  SettingsModel,
  ProviderId,
  YandexSearchSettings,
  SeoSettings,
  SeoSettingsTest,
  SeoSource,
} from '$lib/types';

const DEFAULT_API_ORIGIN = 'http://127.0.0.1:8000';
const MAX_BODY_BYTES = 64 * 1024;
/** The shared request budget; a real LLM call does not fit into it. */
export const DEFAULT_TIMEOUT_MS = 10_000;
/** `POST /api/v1/settings/seo/test` waits for one real chat completion. */
export const SEO_SETTINGS_TEST_TIMEOUT_MS = 120_000;
const PROVIDER_CATALOG_TIMEOUT_MS = 40_000;
const PROVIDER_TEST_TIMEOUT_MS = 170_000;

function json(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8', 'cache-control': 'no-store' },
  });
}

function record(value: unknown): Record<string, unknown> {
  if (value === null || typeof value !== 'object' || Array.isArray(value))
    throw new Error('Invalid API response');
  return value as Record<string, unknown>;
}

function requiredString(value: unknown): string {
  if (typeof value !== 'string' || !value) throw new Error('Invalid API response');
  return value;
}

function optionalString(value: unknown): string | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== 'string') throw new Error('Invalid API response');
  return value;
}

function nullableString(value: unknown): string | null {
  return value === null ? null : requiredString(value);
}

function oneOf<T extends string>(value: unknown, allowed: readonly T[]): T {
  if (typeof value !== 'string' || !allowed.includes(value as T))
    throw new Error('Invalid API response');
  return value as T;
}

function requiredBoolean(value: unknown): boolean {
  if (typeof value !== 'boolean') throw new Error('Invalid API response');
  return value;
}

/** Hosts the BFF may call without being told: the API of a local run. */
const DEFAULT_API_HOSTS = ['127.0.0.1', 'localhost'];

/**
 * The hosts the BFF is allowed to reach: loopback plus the names the deployment
 * lists in `AI_TRACKER_API_HOSTS`. A container reaches the API by its compose
 * service name instead of a loopback address, and an explicit list keeps the
 * rule "never call an arbitrary host from the server" intact.
 */
function apiHosts(): string[] {
  const configured = (process.env.AI_TRACKER_API_HOSTS || '')
    .split(',')
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
  return [...DEFAULT_API_HOSTS, ...configured];
}

export function apiOrigin(): string {
  const url = new URL(process.env.AI_TRACKER_API_URL || DEFAULT_API_ORIGIN);
  if (
    url.protocol !== 'http:' ||
    !apiHosts().includes(url.hostname) ||
    url.username ||
    url.password ||
    url.pathname !== '/' ||
    url.search ||
    url.hash
  ) {
    throw new Error('Invalid Python API origin');
  }
  return url.origin;
}

/**
 * Whether a state-changing request comes from the interface itself.
 *
 * The browser sends `Origin` and `Host` together, and they name the same address
 * exactly when the request is same-origin — whatever spelling the user opened.
 * `localhost:3000` and `127.0.0.1:3000` are different origins to the browser but
 * the same server, and `ORIGIN` can only ever be one of them, so the comparison
 * is on the address the browser really called. A request without an `Origin`
 * header (a plain client, a healthcheck) is not a cross-site request.
 */
export function sameOriginRequest(request: Request): boolean {
  const origin = request.headers.get('origin');
  if (!origin) return true;
  let host: string;
  try {
    host = new URL(origin).host;
  } catch {
    return false;
  }
  return host === (request.headers.get('host') || new URL(request.url).host);
}

// These IDs form the public route contract. Provider names and capabilities come from FastAPI.
const PROVIDER_IDS: readonly ProviderId[] = [
  'openai',
  'google',
  'google-ai-overviews',
  'deepseek',
  'anthropic',
  'xai',
  'perplexity',
  'yandex',
  'yandex-gensearch',
  'mistral',
];
const SETTINGS_PROVIDERS = '/api/v1/settings/providers';
const SEARCH_MODES = ['optional', 'unsupported', 'always'] as const;
type ProviderAction = 'models' | 'test';

export function settingsProviderPath(id: string, action?: ProviderAction): ApiPath {
  const providerId = oneOf(id, PROVIDER_IDS);
  return `${SETTINGS_PROVIDERS}/${providerId}${action ? `/${action}` : ''}`;
}

function providerSettingsRoute(path: ApiPath) {
  const [, id, action, trailing] = path.slice(SETTINGS_PROVIDERS.length).split('/');
  if (!id || trailing !== undefined || !PROVIDER_IDS.includes(id as ProviderId)) return null;
  if (action !== undefined && action !== 'models' && action !== 'test') return null;
  return { id, action };
}

function validPath(path: ApiPath): boolean {
  // The service-LLM settings of the measurements and project generation.
  if (
    path === '/api/v1/settings/seo' ||
    path === '/api/v1/settings/seo/credentials' ||
    path === '/api/v1/settings/seo/test'
  )
    return true;
  if (
    path === '/api/v1/config' ||
    path === '/api/v1/version' ||
    path === '/api/v1/pricing' ||
    path === '/api/v1/usage/report'
  )
    return true;
  if (path === '/api/v1/providers' || path === '/api/v1/settings/providers') return true;
  if (path === '/api/v1/settings/search' || path === '/api/v1/settings/search/credentials')
    return true;
  return path.startsWith(SETTINGS_PROVIDERS + '/') && providerSettingsRoute(path) !== null;
}

/**
 * The configuration document: the directory it comes from, whether anything is
 * stored there, and the JSON text with the providers, the search settings, and
 * the SEO settings. A key is never part of it — the keyring holds those.
 */
export function publicConfig(value: unknown): {
  directory: string;
  exists: boolean;
  content: string | null;
} {
  const item = record(value);
  const exists = item.exists;
  if (typeof exists !== 'boolean') throw new Error('Invalid configuration');
  const content = item.content;
  if (exists) {
    if (typeof content !== 'string' || content.length === 0)
      throw new Error('Invalid configuration');
    return { directory: requiredString(item.directory), exists, content };
  }
  if (content !== null) throw new Error('Invalid configuration');
  return { directory: requiredString(item.directory), exists, content: null };
}

export function publicSettingsProvider(value: unknown): SettingsProvider {
  const item = record(value);
  const provider = {
    id: oneOf(item.id, PROVIDER_IDS),
    name: requiredString(item.name),
    configured: requiredBoolean(item.configured),
    connection_id: nullableString(item.connection_id),
    model: nullableString(item.model),
    model_name: nullableString(item.model_name),
    folder_id: nullableString(item.folder_id),
    web_search: requiredBoolean(item.web_search),
    search_mode: oneOf(item.search_mode, SEARCH_MODES),
    search_reason: nullableString(item.search_reason),
    requires_folder_id: requiredBoolean(item.requires_folder_id),
  };
  if (
    (provider.configured && (!provider.connection_id || !provider.model || !provider.model_name)) ||
    (provider.web_search && provider.search_mode === 'unsupported') ||
    (provider.configured && !provider.web_search && provider.search_mode === 'always')
  )
    throw new Error('Invalid settings provider');
  return provider;
}

function publicSettingsCatalog(value: unknown): SettingsProvider[] {
  if (!Array.isArray(value) || value.length !== PROVIDER_IDS.length)
    throw new Error('Invalid provider catalog');
  const providers = value.map(publicSettingsProvider);
  if (new Set(providers.map(({ id }) => id)).size !== PROVIDER_IDS.length)
    throw new Error('Duplicate provider');
  const connected = providers.flatMap(({ connection_id }) =>
    connection_id ? [connection_id] : [],
  );
  if (new Set(connected).size !== connected.length) throw new Error('Duplicate connection');
  return providers;
}

function publicSettingsModels(value: unknown): SettingsModel[] {
  if (!Array.isArray(value)) throw new Error('Invalid model list');
  const models = value.map((raw) => {
    const item = record(raw);
    return {
      id: requiredString(item.id),
      name: requiredString(item.name),
      search_mode: oneOf(item.search_mode, SEARCH_MODES),
      search_reason: nullableString(item.search_reason),
    };
  });
  if (new Set(models.map(({ id }) => id)).size !== models.length)
    throw new Error('Duplicate model');
  return models;
}

function validProviderSettingsWrite(value: unknown, id: string, discovery: boolean) {
  const item = record(value);
  const keys = [
    'api_key',
    ...(id === 'yandex' || id === 'yandex-gensearch' ? ['folder_id'] : []),
    ...(discovery ? [] : ['model', 'web_search']),
  ];
  if (Object.keys(item).some((key) => !keys.includes(key))) return false;
  const validText = (key: string, maxLength: number) => {
    const text = item[key];
    return typeof text === 'string' && text.trim().length > 0 && text.length <= maxLength;
  };
  return (
    (!('api_key' in item) || validText('api_key', 10_000)) &&
    (!('folder_id' in item) || validText('folder_id', 50)) &&
    (discovery || (validText('model', 512) && typeof item.web_search === 'boolean'))
  );
}

function providerError(status: number): string {
  switch (status) {
    case 400:
    case 422:
      return 'Проверьте API-ключ, модель и параметры подключения.';
    case 401:
      return 'Неверный API-ключ.';
    case 403:
      return 'Недостаточно прав для доступа к API или модели.';
    case 404:
      return 'Модель недоступна с указанными настройками.';
    case 409:
      return 'Настройки подключения изменились. Обновите страницу и повторите операцию.';
    case 429:
      return 'Провайдер ограничил частоту запросов. Повторите позже.';
    case 504:
      return 'Провайдер не ответил вовремя. Повторите запрос.';
    default:
      return 'API провайдера недоступен. Повторите запрос позже.';
  }
}

export function publicProvider(value: unknown): Record<string, unknown> {
  const item = record(value);
  const allowed = [
    'id',
    'name',
    'kind',
    'endpoint',
    'model',
    'configured',
    'answer_mode',
    'editable_fields',
    'can_reset',
    'can_delete',
    'status_label',
    'delete_label',
    'delete_prompt',
    'delete_success',
  ] as const;
  return Object.fromEntries(allowed.filter((key) => key in item).map((key) => [key, item[key]]));
}

export function publicSearchSettings(value: unknown): { yandex: YandexSearchSettings } {
  const item = record(record(value).yandex);
  if (
    typeof item.enabled !== 'boolean' ||
    typeof item.has_api_key !== 'boolean' ||
    (item.folder_id !== null && typeof item.folder_id !== 'string')
  )
    throw new Error('Invalid search settings');
  return {
    yandex: {
      enabled: item.enabled,
      folder_id: item.folder_id,
      has_api_key: item.has_api_key,
      api_key_source: oneOf(item.api_key_source, ['ui', 'env', 'none'] as const),
      folder_id_source: oneOf(item.folder_id_source, ['ui', 'env', 'none'] as const),
    },
  };
}

const SEO_SOURCES: readonly SeoSource[] = ['ui', 'env', 'none'];

/**
 * Project the public service-LLM settings.
 *
 * Only the six public fields are copied: a returned `api_key`, an upstream
 * echo, or any future backend field is dropped instead of being forwarded.
 */
export function publicSeoSettings(value: unknown): SeoSettings {
  const item = record(value);
  return {
    endpoint: optionalString(item.endpoint),
    model: optionalString(item.model),
    has_api_key: requiredBoolean(item.has_api_key),
    endpoint_source: oneOf(item.endpoint_source, SEO_SOURCES),
    model_source: oneOf(item.model_source, SEO_SOURCES),
    api_key_source: oneOf(item.api_key_source, SEO_SOURCES),
  };
}

/** The availability probe answers with a safe result and never with a key. */
export function publicSeoSettingsTest(value: unknown): SeoSettingsTest {
  const item = record(value);
  return {
    ok: requiredBoolean(item.ok),
    model: optionalString(item.model),
    error: optionalString(item.error),
  };
}

/**
 * The request budget for one upstream path.
 *
 * Catalog model discovery is bounded at 30 seconds. A connection test performs
 * discovery and can then spend up to 120 seconds on the model call.
 */
export function apiTimeoutMs(path: ApiPath): number | undefined {
  if (path === '/api/v1/settings/seo/test') return SEO_SETTINGS_TEST_TIMEOUT_MS;
  if (path.startsWith(SETTINGS_PROVIDERS + '/'))
    return path.endsWith('/test') ? PROVIDER_TEST_TIMEOUT_MS : PROVIDER_CATALOG_TIMEOUT_MS;
  return DEFAULT_TIMEOUT_MS;
}

export async function pythonApi(path: ApiPath, init: RequestInit = {}): Promise<Response> {
  if (!validPath(path)) throw new Error('Invalid Python API path');
  const timeout = apiTimeoutMs(path);
  const signal = init.signal ?? (timeout === undefined ? undefined : AbortSignal.timeout(timeout));
  return fetch(`${apiOrigin()}${path}`, { ...init, signal, redirect: 'manual' });
}

async function loadApplicationVersion(): Promise<string> {
  try {
    const response = await pythonApi('/api/v1/version');
    if (
      !response.ok ||
      !/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type') || '')
    )
      throw new Error('Invalid API response');
    return requiredString(record(await response.json()).version);
  } catch {
    return '';
  }
}

export async function loadPageData(): Promise<{
  settingsProviders: SettingsProvider[];
  searchSettings: YandexSearchSettings | null;
  searchSettingsError: string;
  seoSettings: SeoSettings | null;
  seoSettingsError: string;
  loadError: string;
  version: string;
}> {
  // Keep the catalog, search settings, service LLM and version independent.
  const [
    { providers: settingsProviders, error: loadError },
    { settings: searchSettings, error: searchSettingsError },
    { settings: seoSettings, error: seoSettingsError },
    version,
  ] = await Promise.all([
    loadSettingsCatalog(),
    loadSearchSettings(),
    loadSeoSettings(),
    loadApplicationVersion(),
  ]);
  return {
    settingsProviders,
    searchSettings,
    searchSettingsError,
    seoSettings,
    seoSettingsError,
    loadError,
    version,
  };
}

async function loadSettingsCatalog(): Promise<{ providers: SettingsProvider[]; error: string }> {
  try {
    const response = await pythonApi(SETTINGS_PROVIDERS);
    if (
      !response.ok ||
      !/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type') || '')
    )
      throw new Error('Invalid provider catalog');
    return { providers: publicSettingsCatalog(await response.json()), error: '' };
  } catch {
    return { providers: [], error: 'Не удалось загрузить каталог нейросетей. Обновите страницу.' };
  }
}

async function loadSeoSettings(): Promise<{ settings: SeoSettings | null; error: string }> {
  try {
    const response = await pythonApi('/api/v1/settings/seo');
    if (
      !response.ok ||
      !/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type') || '')
    )
      throw new Error('Invalid SEO settings');
    return { settings: publicSeoSettings(await response.json()), error: '' };
  } catch {
    return { settings: null, error: 'Настройки служебной LLM недоступны' };
  }
}

async function loadSearchSettings(): Promise<{
  settings: YandexSearchSettings | null;
  error: string;
}> {
  try {
    const response = await pythonApi('/api/v1/settings/search');
    if (
      !response.ok ||
      !/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type') || '')
    )
      throw new Error('Invalid search settings');
    return { settings: publicSearchSettings(await response.json()).yandex, error: '' };
  } catch {
    return { settings: null, error: 'Настройки поисковых систем недоступны' };
  }
}

function publicPricing(value: unknown): PricingRecord {
  const item = record(value);
  function rate(raw: unknown): string | null {
    if (raw === null) return null;
    if (typeof raw !== 'string' || !/^[0-9]{1,7}(?:\.[0-9]{1,8})?$/.test(raw))
      throw new Error('Invalid tariff');
    return raw;
  }
  if (
    typeof item.revision !== 'number' ||
    !Number.isSafeInteger(item.revision) ||
    item.revision < 1
  )
    throw new Error('Invalid tariff revision');
  if (typeof item.model !== 'string') throw new Error('Invalid tariff model');
  return {
    id: requiredString(item.id),
    provider: requiredString(item.provider),
    model: item.model,
    revision: item.revision,
    created_at: requiredString(item.created_at),
    input_per_million: rate(item.input_per_million),
    output_per_million: rate(item.output_per_million),
    cached_per_million: rate(item.cached_per_million),
    creation_per_million: rate(item.creation_per_million),
    search_per_thousand: rate(item.search_per_thousand),
  };
}

export async function proxyJson(
  request: Request,
  path: ApiPath,
  method: string,
): Promise<Response> {
  if (!validPath(path)) return json({ detail: 'Некорректное подключение' }, 400);
  if (!['GET', 'POST', 'PUT', 'DELETE'].includes(method))
    return json({ detail: 'Недопустимый метод' }, 405);
  const searchSettingsPath =
    path === '/api/v1/settings/search' || path === '/api/v1/settings/search/credentials';
  if (
    searchSettingsPath &&
    !(path === '/api/v1/settings/search' ? ['GET', 'PUT'].includes(method) : method === 'DELETE')
  )
    return json({ detail: 'Недопустимый метод' }, 405);
  if (path === '/api/v1/usage/report' && method !== 'POST')
    return json({ detail: 'Недопустимый метод' }, 405);
  if (path === '/api/v1/pricing' && !['GET', 'PUT'].includes(method))
    return json({ detail: 'Недопустимый метод' }, 405);
  if (path === '/api/v1/version' && method !== 'GET')
    return json({ detail: 'Недопустимый метод' }, 405);
  const seoSettingsPath =
    path === '/api/v1/settings/seo' ||
    path === '/api/v1/settings/seo/credentials' ||
    path === '/api/v1/settings/seo/test';
  if (seoSettingsPath) {
    const allowed =
      path === '/api/v1/settings/seo'
        ? ['GET', 'PUT']
        : path === '/api/v1/settings/seo/credentials'
          ? ['DELETE']
          : ['POST'];
    if (!allowed.includes(method)) return json({ detail: 'Недопустимый метод' }, 405);
  }
  const providerRoute = path.startsWith(SETTINGS_PROVIDERS + '/')
    ? providerSettingsRoute(path)
    : null;
  if ((path === '/api/v1/providers' || path === SETTINGS_PROVIDERS) && method !== 'GET')
    return json({ detail: 'Недопустимый метод' }, 405);
  if (
    providerRoute &&
    !(providerRoute.action ? method === 'POST' : ['PUT', 'DELETE'].includes(method))
  )
    return json({ detail: 'Недопустимый метод' }, 405);
  // The connection probe is a bodyless POST: it carries no payload and triggers
  // one upstream chat call.
  const bodylessPost = path === '/api/v1/settings/seo/test';
  let body: string | undefined;
  let draftKey: unknown;
  if (method !== 'GET') {
    if (!sameOriginRequest(request)) return json({ detail: 'Недопустимый источник запроса' }, 403);
    const declared = request.headers.get('content-length');
    if (declared && Number(declared) > MAX_BODY_BYTES)
      return json({ detail: 'Запрос слишком большой' }, 413);
    if (method === 'DELETE') {
      if (await request.text()) return json({ detail: 'Удаление не принимает тело запроса' }, 400);
    } else if (!bodylessPost) {
      if (!/^application\/json(?:\s*;|$)/i.test(request.headers.get('content-type') || ''))
        return json({ detail: 'Ожидается JSON' }, 415);
      body = await request.text();
      if (new TextEncoder().encode(body).byteLength > MAX_BODY_BYTES)
        return json({ detail: 'Запрос слишком большой' }, 413);
      try {
        const input: unknown = JSON.parse(body);
        if (providerRoute) {
          if (
            !validProviderSettingsWrite(input, providerRoute.id, providerRoute.action === 'models')
          )
            return json({ detail: 'Некорректные поля настроек провайдера' }, 400);
          draftKey = record(input).api_key;
        }
      } catch {
        return json({ detail: 'Некорректный JSON' }, 400);
      }
    }
  }
  let upstream: Response;
  try {
    upstream = await pythonApi(path, {
      method,
      headers: body === undefined ? undefined : { 'content-type': 'application/json' },
      body,
    });
  } catch (error) {
    if (providerRoute && error instanceof Error && error.name === 'TimeoutError')
      return json({ detail: providerError(504) }, 504);
    return json({ detail: 'Python API недоступен' }, 502);
  }
  if (
    method === 'DELETE' &&
    upstream.status === 204 &&
    !searchSettingsPath &&
    !seoSettingsPath &&
    !providerRoute
  )
    return new Response(null, { status: 204, headers: { 'cache-control': 'no-store' } });
  if (
    providerRoute &&
    !upstream.ok &&
    !/^application\/json(?:\s*;|$)/i.test(upstream.headers.get('content-type') || '')
  )
    return json({ detail: providerError(upstream.status) }, upstream.status);
  if (!/^application\/json(?:\s*;|$)/i.test(upstream.headers.get('content-type') || ''))
    return json({ detail: 'Некорректный ответ Python API' }, 502);
  try {
    const value: unknown = await upstream.json();
    if (!upstream.ok) {
      if (searchSettingsPath)
        return json({ detail: 'Ошибка настроек поисковой системы' }, upstream.status);
      if (seoSettingsPath)
        return json({ detail: 'Ошибка настроек служебной LLM' }, upstream.status);
      if (providerRoute) {
        // FastAPI maps external errors to safe user-facing messages.
        const detail = record(value).detail;
        const key = typeof draftKey === 'string' ? draftKey.trim() : '';
        return json(
          {
            detail:
              typeof detail === 'string' &&
              detail.trim() &&
              detail.length <= 512 &&
              !(key && detail.includes(key))
                ? detail
                : providerError(upstream.status),
          },
          upstream.status,
        );
      }
      const detail = record(value).detail;
      return json(
        { detail: typeof detail === 'string' ? detail : 'Ошибка Python API' },
        upstream.status,
      );
    }
    if (path === '/api/v1/usage/report') return json(publicUsageReport(value), upstream.status);
    if (path === '/api/v1/pricing') {
      if (method === 'PUT') return json(publicPricing(value), upstream.status);
      const items = record(value).items;
      if (!Array.isArray(items)) throw new Error('Invalid tariffs');
      return json({ items: items.map(publicPricing) }, upstream.status);
    }
    if (path === '/api/v1/settings/seo' || path === '/api/v1/settings/seo/credentials')
      return json(publicSeoSettings(value), upstream.status);
    if (path === '/api/v1/settings/seo/test')
      return json(publicSeoSettingsTest(value), upstream.status);
    if (searchSettingsPath) return json(publicSearchSettings(value), upstream.status);
    if (path === '/api/v1/providers' && method === 'GET') {
      if (!Array.isArray(value)) throw new Error('Invalid providers');
      return json(value.map(publicProvider), upstream.status);
    }
    if (path === SETTINGS_PROVIDERS) return json(publicSettingsCatalog(value), upstream.status);
    if (path === '/api/v1/config' && method === 'GET')
      return json(publicConfig(value), upstream.status);
    if (path === '/api/v1/version' && method === 'GET')
      return json({ version: requiredString(record(value).version) }, upstream.status);
    if (providerRoute) {
      if (providerRoute.action === 'models')
        return json(publicSettingsModels(value), upstream.status);
      if (providerRoute.action === 'test' && record(value).ok === true)
        return json({ ok: true }, upstream.status);
      if (method === 'DELETE' && record(value).deleted === true)
        return json({ deleted: true }, upstream.status);
      if (method === 'PUT') {
        const saved = publicSettingsProvider(value);
        if (saved.id === providerRoute.id && saved.configured) return json(saved, upstream.status);
      }
    }
    throw new Error('Unknown response');
  } catch {
    return json({ detail: 'Некорректный ответ Python API' }, 502);
  }
}
