// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import AnalyticsExport from './AnalyticsExport.svelte';
import { overviewFixture } from '$lib/analytics-test-fixture';
import { getAnalyticsExport, saveAnalyticsExport } from '$lib/analytics-export';

vi.mock('$lib/analytics-export', () => ({
  getAnalyticsExport: vi.fn(),
  saveAnalyticsExport: vi.fn(),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it('downloads the chosen format and prevents parallel downloads', async () => {
  let finish!: (blob: Blob) => void;
  vi.mocked(getAnalyticsExport).mockImplementation(
    () => new Promise<Blob>((resolve) => (finish = resolve)),
  );
  const overview = overviewFixture();
  render(AnalyticsExport, { overview });
  const csv = screen.getByRole('button', { name: 'Скачать CSV' }) as HTMLButtonElement;
  const xlsx = screen.getByRole('button', { name: 'Скачать XLSX' }) as HTMLButtonElement;
  await fireEvent.click(xlsx);
  expect(csv.disabled).toBe(true);
  expect(xlsx.disabled).toBe(true);
  const blob = new Blob(['workbook']);
  finish(blob);
  await waitFor(() => expect(saveAnalyticsExport).toHaveBeenCalledWith(blob, overview, 'xlsx'));
  expect(getAnalyticsExport).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(csv.disabled).toBe(false));
});

it('shows an error and allows retry', async () => {
  vi.mocked(getAnalyticsExport)
    .mockRejectedValueOnce(new Error('Отчёт слишком большой'))
    .mockResolvedValueOnce(new Blob(['csv']));
  render(AnalyticsExport, { overview: overviewFixture() });
  const csv = screen.getByRole('button', { name: 'Скачать CSV' });
  await fireEvent.click(csv);
  expect((await screen.findByRole('alert')).textContent).toContain('Отчёт слишком большой');
  await fireEvent.click(csv);
  await waitFor(() => expect(saveAnalyticsExport).toHaveBeenCalledTimes(1));
});

it('cancels the old export when the filtered report is replaced', async () => {
  let finish!: (blob: Blob) => void;
  let signal: AbortSignal | undefined;
  vi.mocked(getAnalyticsExport).mockImplementation((_overview, _format, value) => {
    signal = value;
    return new Promise<Blob>((resolve) => (finish = resolve));
  });
  const view = render(AnalyticsExport, { overview: overviewFixture() });
  await fireEvent.click(screen.getByRole('button', { name: 'Скачать CSV' }));
  await view.unmount();
  expect(signal?.aborted).toBe(true);
  finish(new Blob(['old']));
  await Promise.resolve();
  expect(saveAnalyticsExport).not.toHaveBeenCalled();
});
