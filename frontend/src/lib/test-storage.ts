import { vi } from 'vitest';

/** Use jsdom storage rather than Node's optional global Web Storage implementation. */
export function installTestStorage() {
  const { jsdom } = globalThis as typeof globalThis & { jsdom: { window: Window } };
  vi.stubGlobal('localStorage', jsdom.window.localStorage);
  localStorage.clear();
}
