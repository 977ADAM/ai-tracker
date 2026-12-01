export type ThemePreference = 'light' | 'dark' | 'system';
export type ResolvedTheme = 'light' | 'dark';

export const THEME_STORAGE_KEY = 'ai-tracker.theme';

/** Unknown or missing persisted values follow the operating system. */
export function parseThemePreference(value: unknown): ThemePreference {
  return value === 'light' || value === 'dark' ? value : 'system';
}

/** Explicit preferences always take priority over the system preference. */
export function resolveTheme(preference: ThemePreference, prefersDark: boolean): ResolvedTheme {
  if (preference !== 'system') return preference;
  return prefersDark ? 'dark' : 'light';
}
