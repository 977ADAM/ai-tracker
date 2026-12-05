import type { SettingsProvider } from './types';

export const PROJECT_PROVIDER_LIMIT = 5;

export function configuredConnectionIds(providers: SettingsProvider[]): string[] {
  return providers.flatMap(({ configured, connection_id }) =>
    configured && connection_id ? [connection_id] : [],
  );
}

export function unavailableConnectionIds(ids: string[], providers: SettingsProvider[]): string[] {
  const available = new Set(configuredConnectionIds(providers));
  return ids.filter((id) => !available.has(id));
}
