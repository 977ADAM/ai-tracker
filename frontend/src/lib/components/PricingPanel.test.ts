// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import PricingPanel from './PricingPanel.svelte';
import type { PricingRecord } from '$lib/types';

vi.mock('$app/paths', () => ({ base: '/tracker' }));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const tariff: PricingRecord = {
  id: 'one',
  provider: 'api.example.com',
  model: 'm',
  revision: 1,
  created_at: '2026-11-30T00:00:00Z',
  input_per_million: '1.00000000',
  output_per_million: '2.00000000',
  cached_per_million: null,
  creation_per_million: null,
  search_per_thousand: '0.00000000',
};
function respond(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), { status });
}

it('edits an existing tariff using its revision and decimal strings', async () => {
  const fetcher = vi.fn(async (_url: string, init?: RequestInit) =>
    init?.method === 'PUT'
      ? respond({ ...tariff, revision: 2, input_per_million: '1.25000000' })
      : respond({ items: [tariff] }),
  );
  vi.stubGlobal('fetch', fetcher);
  render(PricingPanel);
  await fireEvent.click(await screen.findByRole('button', { name: /api.example.com.*v1/ }));
  await fireEvent.input(screen.getByLabelText(/Входные токены/), { target: { value: '1.25' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Сохранить тариф' }));
  await screen.findByText(/Историческая стоимость не изменена/);
  const request = fetcher.mock.calls.find(([, init]) => init?.method === 'PUT');
  expect(request?.[0]).toBe('/tracker/api/v1/pricing');
  expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({
    expected_revision: 1,
    input_per_million: '1.25',
    search_per_thousand: '0.00000000',
    cached_per_million: null,
  });
});

it('preserves the entered rate after a concurrent edit', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === 'PUT' ? respond({ detail: 'conflict' }, 409) : respond({ items: [tariff] }),
    ),
  );
  render(PricingPanel);
  await fireEvent.click(await screen.findByRole('button', { name: /api.example.com.*v1/ }));
  const field = screen.getByLabelText(/Входные токены/) as HTMLInputElement;
  await fireEvent.input(field, { target: { value: '3.50' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Сохранить тариф' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Черновик сохранён');
  expect(field.value).toBe('3.50');
});
