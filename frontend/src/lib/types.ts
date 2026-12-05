export type ApiPath =
  | '/api/pricing'
  | '/api/usage/report'
  | '/api/config'
  | '/api/version'
  | '/api/providers'
  | '/api/settings/providers'
  | '/api/settings/search'
  | '/api/settings/search/credentials'
  | '/api/settings/seo'
  | '/api/settings/seo/credentials'
  | '/api/settings/seo/test'
  | `/api/settings/providers/${string}`;

export type ProviderId =
  'openai' | 'google' | 'deepseek' | 'anthropic' | 'xai' | 'perplexity' | 'yandex' | 'mistral';
export type ProviderSearchMode = 'optional' | 'unsupported' | 'always';
export type SettingsModel = {
  id: string;
  name: string;
  search_mode: ProviderSearchMode;
  search_reason: string | null;
};
export type SettingsProvider = {
  id: ProviderId;
  name: string;
  configured: boolean;
  connection_id: string | null;
  model: string | null;
  model_name: string | null;
  folder_id: string | null;
  web_search: boolean;
  search_mode: ProviderSearchMode;
  search_reason: string | null;
  requires_folder_id: boolean;
};

export type YandexSearchSettings = {
  enabled: boolean;
  folder_id: string | null;
  has_api_key: boolean;
  api_key_source: 'ui' | 'env' | 'none';
  folder_id_source: 'ui' | 'env' | 'none';
};

/** Per-field origin of a resolved SEO setting: UI override, environment, or unset. */
export type SeoSource = 'ui' | 'env' | 'none';

/** Public projection of the service-LLM settings; the key is only a boolean here. */
export type SeoSettings = {
  endpoint: string | null;
  model: string | null;
  has_api_key: boolean;
  endpoint_source: SeoSource;
  model_source: SeoSource;
  api_key_source: SeoSource;
};

/** The availability probe: whether one chat completion succeeded. */
export type SeoSettingsTest = {
  ok: boolean;
  model: string | null;
  error: string | null;
};

export type PricingRates = {
  input_per_million: string | null;
  output_per_million: string | null;
  cached_per_million: string | null;
  creation_per_million: string | null;
  search_per_thousand: string | null;
};
export type PricingRecord = PricingRates & {
  id: string;
  provider: string;
  model: string;
  revision: number;
  created_at: string;
};
