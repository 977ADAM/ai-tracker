// @vitest-environment jsdom
import { fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import SettingsPanel from './SettingsPanel.svelte';
import type { SettingsProvider } from '$lib/types';

vi.mock('$app/navigation', () => ({ invalidateAll: vi.fn().mockResolvedValue(undefined) }));
vi.mock('$app/paths', () => ({ base: '' }));

const provider: SettingsProvider = {
  id: 'openai',
  name: 'OpenAI / ChatGPT',
  configured: false,
  connection_id: null,
  model: null,
  model_name: null,
  folder_id: null,
  web_search: false,
  search_mode: 'unsupported',
  search_reason: null,
  requires_folder_id: false,
};
const models = [
  { id: 'm1', name: 'First model', search_mode: 'optional', search_reason: null },
  { id: 'm2', name: 'Second model', search_mode: 'unsupported', search_reason: 'Поиск недоступен' },
];

async function open(overrides: Partial<SettingsProvider> = {}) {
  render(SettingsPanel, {
    data: { settingsProviders: [{ ...provider, ...overrides }], loadError: '' },
  });
  await fireEvent.click(screen.getByText('OpenAI / ChatGPT'));
}

afterEach(() => vi.unstubAllGlobals());

it('discovers with the draft key and uses the selected model and search mode in test and save', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(Response.json(models))
    .mockResolvedValueOnce(Response.json({ ok: true }))
    .mockResolvedValueOnce(
      Response.json({
        ...provider,
        ...{
          configured: true,
          model: 'm1',
          model_name: 'First model',
          connection_id: 'new-id',
          search_mode: 'optional',
          web_search: true,
        },
      }),
    );
  vi.stubGlobal('fetch', fetch);
  await open();
  expect(fetch).not.toHaveBeenCalled();
  await fireEvent.input(screen.getByLabelText('API-ключ'), { target: { value: 'draft-key' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Показать модели' }));
  await fireEvent.input(await screen.findByLabelText('Поиск модели'), {
    target: { value: 'first' },
  });
  expect(screen.queryByRole('radio', { name: /Second model/ })).toBeNull();
  await fireEvent.click(screen.getByRole('radio', { name: /First model/ }));
  await fireEvent.change(screen.getByLabelText('Интернет-поиск'), { target: { value: 'on' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Проверить подключение' }));
  await screen.findByText('Проверка подключения прошла успешно');
  await fireEvent.click(screen.getByRole('button', { name: 'Сохранить настройки' }));
  await screen.findByText('Настройки сохранены');
  expect(fetch.mock.calls.map(([url, init]) => [url, init.method, JSON.parse(init.body)])).toEqual([
    ['/api/v1/settings/providers/openai/models', 'POST', { api_key: 'draft-key' }],
    [
      '/api/v1/settings/providers/openai/test',
      'POST',
      { model: 'm1', web_search: true, api_key: 'draft-key' },
    ],
    [
      '/api/v1/settings/providers/openai',
      'PUT',
      { model: 'm1', web_search: true, api_key: 'draft-key' },
    ],
  ]);
});

it('discovers with a saved key and ignores a discovery result after editing the key', async () => {
  let complete!: (result: Response) => void;
  const fetch = vi
    .fn()
    .mockImplementationOnce(
      () =>
        new Promise<Response>((resolve) => {
          complete = resolve;
        }),
    )
    .mockResolvedValueOnce(Response.json([models[1]]));
  vi.stubGlobal('fetch', fetch);
  await open({
    configured: true,
    connection_id: 'active',
    model: 'm1',
    model_name: 'First model',
    search_mode: 'optional',
  });
  await fireEvent.click(screen.getByRole('button', { name: 'Показать модели' }));
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({});
  await fireEvent.input(screen.getByLabelText('API-ключ'), { target: { value: 'new-key' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Показать модели' }));
  await fireEvent.click(await screen.findByRole('radio', { name: /Second model/ }));
  expect((screen.getByLabelText('Интернет-поиск') as HTMLSelectElement).disabled).toBe(true);
  expect(screen.getByText('Поиск недоступен')).toBeTruthy();
  complete(Response.json([models[0]]));
  await waitFor(() => expect(screen.queryByRole('radio', { name: /First model/ })).toBeNull());
});

it('shows when search is always required and cannot be switched off', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json([
        { ...models[0], search_mode: 'always', search_reason: 'Поиск всегда включён' },
      ]),
    )
    .mockResolvedValueOnce(
      Response.json({
        ...provider,
        configured: true,
        connection_id: 'catalog:openai',
        model: 'm1',
        model_name: 'First model',
        web_search: true,
        search_mode: 'always',
        search_reason: 'Поиск всегда включён',
      }),
    );
  vi.stubGlobal('fetch', fetch);
  await open();
  await fireEvent.input(screen.getByLabelText('API-ключ'), { target: { value: 'draft-key' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Показать модели' }));
  await fireEvent.click(await screen.findByRole('radio', { name: /First model/ }));
  expect(screen.queryByLabelText('Интернет-поиск')).toBeNull();
  expect(screen.getByText('Поиск всегда включён')).toBeTruthy();
  await fireEvent.click(screen.getByRole('button', { name: 'Сохранить настройки' }));
  await screen.findByText('Настройки сохранены');
  expect(JSON.parse(fetch.mock.calls[1][1].body).web_search).toBe(true);
});

it('does not present a previous connection test as valid after changing search', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ok: true })));
  await open({
    configured: true,
    connection_id: 'catalog:openai',
    model: 'm1',
    model_name: 'First model',
    search_mode: 'optional',
  });
  await fireEvent.click(screen.getByRole('button', { name: 'Проверить подключение' }));
  await screen.findByText('Проверка подключения прошла успешно');
  await fireEvent.change(screen.getByLabelText('Интернет-поиск'), { target: { value: 'on' } });
  expect(screen.queryByText('Проверка подключения прошла успешно')).toBeNull();
  expect(screen.getByText('Несохранённые изменения')).toBeTruthy();
});

it('defaults to search off when switching from an always-search model', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(Response.json([models[0], { ...models[1], search_mode: 'always' }])),
  );
  await open();
  await fireEvent.input(screen.getByLabelText('API-ключ'), { target: { value: 'draft-key' } });
  await fireEvent.click(screen.getByRole('button', { name: 'Показать модели' }));
  await fireEvent.click(await screen.findByRole('radio', { name: /Second model/ }));
  await fireEvent.click(screen.getByRole('radio', { name: /First model/ }));
  expect((screen.getByLabelText('Интернет-поиск') as HTMLSelectElement).value).toBe('off');
});
