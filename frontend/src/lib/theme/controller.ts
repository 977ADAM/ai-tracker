import { parseThemePreference, resolveTheme, THEME_STORAGE_KEY } from './preference';
import type { ThemePreference } from './preference';

/** Browser-only controller. Mount once and dispose when the root layout is removed. */
export function mountTheme(browser: Window, onPreference: (value: ThemePreference) => void) {
  const media = browser.matchMedia?.('(prefers-color-scheme: dark)');
  let preference: ThemePreference = 'system';

  try {
    preference = parseThemePreference(browser.localStorage.getItem(THEME_STORAGE_KEY));
  } catch {
    // Storage can be disabled. The theme remains usable for this session.
  }

  function apply() {
    browser.document.documentElement.dataset.theme = resolveTheme(
      preference,
      media?.matches ?? false,
    );
    onPreference(preference);
  }

  function onStorage(event: StorageEvent) {
    if (event.key !== THEME_STORAGE_KEY && event.key !== null) return;
    preference = parseThemePreference(event.newValue);
    apply();
  }

  apply();
  media?.addEventListener('change', apply);
  browser.addEventListener('storage', onStorage);

  return {
    setPreference(value: ThemePreference) {
      preference = value;
      try {
        browser.localStorage.setItem(THEME_STORAGE_KEY, value);
      } catch {
        // Changing the active theme must work even without persistence.
      }
      apply();
    },
    destroy() {
      media?.removeEventListener('change', apply);
      browser.removeEventListener('storage', onStorage);
    },
  };
}
