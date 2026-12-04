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
  | `/api/settings/providers/${string}`
  | `/api/providers/${string}`;

export type SettingsModel = { id: string; model: string; name: string };
export type SettingsProvider = {
  id: string;
  name: string;
  kind: string;
  endpoint: string;
  configured: boolean;
  models: SettingsModel[];
  answer_mode?: string;
};

export type PublicProvider = {
  answer_mode?: string;
  id: string;
  name: string;
  kind: string;
  endpoint: string | null;
  model: string;
  configured: boolean;
  editable_fields: string[];
  can_reset: boolean;
  can_delete: boolean;
  status_label: string;
  delete_label: string;
  delete_prompt: string;
  delete_success: string;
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
