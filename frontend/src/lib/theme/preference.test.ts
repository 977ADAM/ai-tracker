import { expect, it } from 'vitest';
import { parseThemePreference, resolveTheme } from './preference';

it('accepts supported preferences and falls back to system for invalid values', () => {
  expect(parseThemePreference('light')).toBe('light');
  expect(parseThemePreference('dark')).toBe('dark');
  expect(parseThemePreference('system')).toBe('system');
  expect(parseThemePreference(null)).toBe('system');
  expect(parseThemePreference('invalid')).toBe('system');
});

it('uses explicit preferences regardless of the operating system', () => {
  expect(resolveTheme('light', true)).toBe('light');
  expect(resolveTheme('dark', false)).toBe('dark');
});

it('resolves system preference in both directions', () => {
  expect(resolveTheme('system', true)).toBe('dark');
  expect(resolveTheme('system', false)).toBe('light');
});
