// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { mountTheme } from './controller';
import { THEME_STORAGE_KEY } from './preference';
import { installTestStorage } from '../test-storage';

let dispose: (() => void) | undefined;

beforeEach(installTestStorage);

afterEach(() => {
  dispose?.();
  dispose = undefined;
  window.localStorage.clear();
  delete document.documentElement.dataset.theme;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function setup(prefersDark: boolean) {
  const media = Object.assign(new EventTarget(), { matches: prefersDark });
  vi.stubGlobal('matchMedia', () => media);
  const onPreference = vi.fn();
  const controller = mountTheme(window, onPreference);
  dispose = controller.destroy;
  return { media, controller, onPreference };
}

it('restores a saved theme and persists a new preference', () => {
  localStorage.setItem(THEME_STORAGE_KEY, 'light');
  const { controller, onPreference } = setup(true);
  expect(document.documentElement.dataset.theme).toBe('light');
  expect(onPreference).toHaveBeenLastCalledWith('light');
  controller.setPreference('dark');
  expect(document.documentElement.dataset.theme).toBe('dark');
  expect(localStorage.getItem(THEME_STORAGE_KEY)).toBe('dark');
});

it('follows changes to the system preference only in system mode', () => {
  const { media, controller } = setup(false);
  expect(document.documentElement.dataset.theme).toBe('light');
  media.matches = true;
  media.dispatchEvent(new Event('change'));
  expect(document.documentElement.dataset.theme).toBe('dark');
  controller.setPreference('light');
  media.dispatchEvent(new Event('change'));
  expect(document.documentElement.dataset.theme).toBe('light');
  controller.setPreference('system');
  expect(document.documentElement.dataset.theme).toBe('dark');
});

it('syncs changes from other tabs and cleans up listeners on destroy', () => {
  const { controller, onPreference } = setup(false);
  window.dispatchEvent(new StorageEvent('storage', { key: THEME_STORAGE_KEY, newValue: 'dark' }));
  expect(document.documentElement.dataset.theme).toBe('dark');
  expect(onPreference).toHaveBeenLastCalledWith('dark');
  controller.destroy();
  window.dispatchEvent(new StorageEvent('storage', { key: THEME_STORAGE_KEY, newValue: 'light' }));
  expect(document.documentElement.dataset.theme).toBe('dark');
});

it('allows changing themes even when storage is unavailable', () => {
  vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
    throw new Error('Storage disabled');
  });
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new Error('Storage disabled');
  });
  const { controller } = setup(true);
  expect(document.documentElement.dataset.theme).toBe('dark');
  controller.setPreference('light');
  expect(document.documentElement.dataset.theme).toBe('light');
});
