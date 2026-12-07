// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { goto } from '$app/navigation';
import ProjectWizard from './ProjectWizard.svelte';

import type { SettingsProvider } from '$lib/types';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
const connected: SettingsProvider = {
  id: 'openai',
  name: 'OpenAI / ChatGPT',
  configured: true,
  connection_id: 'm1',
  model: 'm',
  model_name: 'Model M',
  folder_id: null,
  web_search: true,
  search_mode: 'optional',
  search_reason: null,
  requires_folder_id: false,
};

const project = {
  id: 'p1',
  name: 'Додо',
  brand: 'Додопицца',
  site_url: 'https://example.ru',
  include_subdomains: false,
  brand_description: 'Сеть пиццерий',
  brand_aliases: [],
  queries: [],
  competitors: [],
  connections: [],
  search_engines: [],
  revision: 1,
  created_at: 'now',
  updated_at: 'now',
};
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute('open', '');
  };
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});
it('generates on opening an unfinished step and displays the search sources', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(new Response(JSON.stringify(project)))
    .mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          kind: 'queries',
          sources: [{ url: 'https://example.ru/about', title: 'О компании' }],
          proposal: { queries: [{ text: 'Где заказать пиццу?', category: null }] },
        }),
      ),
    );
  vi.stubGlobal('fetch', fetch);
  render(ProjectWizard, { initial: project, providers: [connected] });
  await waitFor(() =>
    expect(screen.getByRole('link', { name: 'О компании' }).getAttribute('href')).toBe(
      'https://example.ru/about',
    ),
  );
  expect(fetch.mock.calls[0][0]).toBe('/api/v1/projects/p1');
  expect(JSON.parse(fetch.mock.calls[0][1].body).expected_revision).toBe(1);
  expect(fetch.mock.calls[1][0]).toBe('/api/v1/projects/p1/generate');
});
it('uses save labels when configuring an existing project', () => {
  render(ProjectWizard, {
    initial: {
      ...project,
      queries: [{ text: 'Пицца?', category: null }],
      connections: [{ connection_id: 'm1', name: 'Model' }],
    },
    providers: [connected],
  });
  expect(screen.getByRole('button', { name: 'Сохранить проект ›' })).toBeTruthy();
  expect(screen.getByRole('button', { name: '↻ Сохранить и выбрать промпты' })).toBeTruthy();
});

it('prevents manual competitor edits while generation can replace the list', async () => {
  let completeSearch!: (value: Response) => void;
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (!path.endsWith('/generate'))
      return Response.json({ ...project, ...JSON.parse(String(init.body)), revision: 2 });
    const { kind } = JSON.parse(String(init.body));
    if (kind === 'queries')
      return new Response(
        JSON.stringify({
          kind,
          proposal: { queries: [{ text: 'Pizza?', category: null }] },
          sources: [],
        }),
      );
    return new Promise<Response>((resolve) => {
      completeSearch = resolve;
    });
  });
  const { fireEvent } = await import('@testing-library/svelte');
  render(ProjectWizard, { initial: project, providers: [connected] });
  await waitFor(() =>
    expect(screen.getByLabelText('Промпт 1').getAttribute('aria-label')).toBe('Промпт 1'),
  );
  await waitFor(() =>
    expect((screen.getByRole('button', { name: '✓ Далее' }) as HTMLButtonElement).disabled).toBe(
      false,
    ),
  );
  await fireEvent.click(screen.getByRole('button', { name: '✓ Далее' }));
  await waitFor(() => expect(completeSearch).toBeTypeOf('function'));
  const input = screen.getByLabelText('Бренд или сайт конкурента') as HTMLInputElement;
  try {
    expect(input.disabled).toBe(true);
  } finally {
    completeSearch(
      new Response(
        JSON.stringify({ kind: 'competitors', proposal: { competitors: [] }, sources: [] }),
      ),
    );
  }
  await waitFor(() => expect(input.disabled).toBe(false));
});

it('prevents deleting competitors while regeneration can restore them', async () => {
  let completeSearch!: (value: Response) => void;
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    if (!path.endsWith('/generate'))
      return Response.json({ ...project, ...JSON.parse(String(init.body)), revision: 2 });
    return new Promise<Response>((resolve) => {
      completeSearch = resolve;
    });
  });
  const { fireEvent } = await import('@testing-library/svelte');
  render(ProjectWizard, {
    initial: {
      ...project,
      queries: [{ text: 'Pizza?', category: null }],
      connections: [{ connection_id: 'm1', name: 'Model' }],
      competitors: [{ brand: 'Pizza Hut', site_url: '' }],
    },
    providers: [connected],
  });
  await fireEvent.click(screen.getByRole('button', { name: /Конкуренты/ }));
  await fireEvent.click(screen.getByRole('button', { name: '✧ Сгенерировать' }));
  await waitFor(() => expect(completeSearch).toBeTypeOf('function'));
  try {
    expect(
      (screen.getByRole('button', { name: 'Удалить конкурента 1' }) as HTMLButtonElement).disabled,
    ).toBe(true);
  } finally {
    completeSearch(
      new Response(
        JSON.stringify({ kind: 'competitors', proposal: { competitors: [] }, sources: [] }),
      ),
    );
  }
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'Удалить конкурента 1' })).toBeNull(),
  );
});

it('uses the last saved revision and stays in the wizard on conflict', async () => {
  const current = {
    ...project,
    queries: [{ text: 'Pizza?', category: null }],
    connections: [{ connection_id: 'm1', name: 'Model' }],
  };
  const fetcher = vi
    .fn()
    .mockResolvedValueOnce(
      Response.json({
        ...current,
        queries: [{ ...current.queries[0], id: 'prompt-id', revision: 1 }],
        revision: 2,
      }),
    )
    .mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: 'Проект уже изменён' }), { status: 409 }),
    );
  vi.stubGlobal('fetch', fetcher);
  render(ProjectWizard, { initial: current, providers: [connected] });
  await fireEvent.click(screen.getByRole('button', { name: /Бренд и сайт/ }));
  await fireEvent.click(screen.getByRole('button', { name: '✓ Далее' }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  await waitFor(() =>
    expect((screen.getByRole('button', { name: /Запуск/ }) as HTMLButtonElement).disabled).toBe(
      false,
    ),
  );
  await fireEvent.click(screen.getByRole('button', { name: /Запуск/ }));
  await fireEvent.click(screen.getByRole('button', { name: '↻ Сохранить и выбрать промпты' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Проект уже изменён');
  expect(fetcher).toHaveBeenCalledTimes(2);
  expect(JSON.parse(fetcher.mock.calls[0][1].body).expected_revision).toBe(1);
  expect(JSON.parse(fetcher.mock.calls[1][1].body).expected_revision).toBe(2);
  expect(JSON.parse(fetcher.mock.calls[1][1].body).queries[0].id).toBe('prompt-id');
  expect(goto).not.toHaveBeenCalled();
});

it('identifies the current step and prevents jumping ahead in a new project', () => {
  render(ProjectWizard, { providers: [connected] });
  expect(screen.getByText('Шаг 1 из 7')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Бренд и сайт' }).getAttribute('aria-current')).toBe(
    'step',
  );
  expect((screen.getByRole('button', { name: 'Запуск' }) as HTMLButtonElement).disabled).toBe(true);
});

it('shows the request estimate and opens prompt selection after saving the project', async () => {
  const current = {
    ...project,
    queries: [
      { text: 'Pizza?', category: null },
      { text: 'Delivery?', category: null },
    ],
    connections: [{ connection_id: 'm1', name: 'Model' }],
  };
  const fetcher = vi.fn().mockResolvedValueOnce(Response.json({ ...current, revision: 2 }));
  vi.stubGlobal('fetch', fetcher);
  render(ProjectWizard, { initial: current, providers: [connected] });
  expect(screen.getByText('Шаг 7 из 7')).toBeTruthy();
  expect(screen.getByText('Запросы к моделям за групповой запуск')).toBeTruthy();
  expect(screen.getByText('2 × 1')).toBeTruthy();
  expect(fetcher).not.toHaveBeenCalled();

  await fireEvent.click(screen.getByRole('button', { name: '↻ Сохранить и выбрать промпты' }));

  await waitFor(() => expect(goto).toHaveBeenCalledWith('/projects/p1/prompts'));
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(fetcher).toHaveBeenCalledWith(
    '/api/v1/projects/p1',
    expect.objectContaining({ method: 'PUT' }),
  );
});

it('offers a separate optional search step and disables unconfigured systems', async () => {
  const { fireEvent } = await import('@testing-library/svelte');
  render(ProjectWizard, {
    initial: {
      ...project,
      queries: [{ text: 'Pizza?', category: null }],
      connections: [{ connection_id: 'm1', name: 'Model' }],
    },
    providers: [connected],
  });
  await fireEvent.click(screen.getByRole('button', { name: 'Поисковые системы' }));
  expect(screen.getByText('Шаг 6 из 7')).toBeTruthy();
  for (const name of ['Яндекс', 'Google', 'Bing']) {
    expect((screen.getByRole('checkbox', { name }) as HTMLInputElement).disabled).toBe(true);
  }
  expect(screen.getByRole('button', { name: 'Пропустить' })).toBeTruthy();
});

it('persists the selected Yandex depth and can skip the search step', async () => {
  const { fireEvent } = await import('@testing-library/svelte');
  const current = {
    ...project,
    queries: [{ text: 'Pizza?', category: null }],
    connections: [{ connection_id: 'm1', name: 'Model' }],
  };
  const fetcher = vi.fn(async (_path: string, init: RequestInit) => {
    const body = JSON.parse(String(init.body));
    return new Response(JSON.stringify({ ...current, ...body, revision: 2 }));
  });
  vi.stubGlobal('fetch', fetcher);
  render(ProjectWizard, {
    initial: current,
    providers: [connected],
    searchSettings: {
      enabled: true,
      has_api_key: true,
      folder_id: 'folder',
      api_key_source: 'ui',
      folder_id_source: 'ui',
    },
  });
  await fireEvent.click(screen.getByRole('button', { name: 'Поисковые системы' }));
  await fireEvent.click(screen.getByRole('checkbox', { name: 'Яндекс' }));
  await fireEvent.change(screen.getByLabelText('Глубина выдачи'), { target: { value: '100' } });
  await fireEvent.click(screen.getByRole('button', { name: '✓ Далее' }));
  await waitFor(() => expect(screen.getByText('Шаг 7 из 7')).toBeTruthy());
  expect(JSON.parse(String(fetcher.mock.calls[0][1].body))).toMatchObject({
    search_engines: [{ provider: 'yandex', region: 213, depth: 100 }],
  });
  await fireEvent.click(screen.getByRole('button', { name: 'Поисковые системы' }));
  await fireEvent.click(screen.getByRole('button', { name: 'Пропустить' }));
  await waitFor(() => expect(screen.getByText('Шаг 7 из 7')).toBeTruthy());
  expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toMatchObject({
    search_engines: [],
  });
});

it('shows the catalog and leaves an old connection selected until removed explicitly', async () => {
  const { fireEvent } = await import('@testing-library/svelte');
  const current = {
    ...project,
    queries: [{ text: 'Pizza?', category: null }],
    connections: [{ connection_id: 'old-id', name: 'Старая модель' }],
  };
  const fetcher = vi.fn(async (_path: string, init: RequestInit) =>
    Response.json({ ...current, ...JSON.parse(String(init.body)), revision: 2 }),
  );
  vi.stubGlobal('fetch', fetcher);
  render(ProjectWizard, {
    initial: current,
    providers: [
      {
        id: 'openai',
        name: 'OpenAI / ChatGPT',
        configured: true,
        connection_id: 'catalog:openai',
        model: 'm',
        model_name: 'Model M',
        folder_id: null,
        web_search: true,
        search_mode: 'optional',
        search_reason: null,
        requires_folder_id: false,
      },
      {
        id: 'google',
        name: 'Google Gemini',
        configured: false,
        connection_id: null,
        model: null,
        model_name: null,
        folder_id: null,
        web_search: false,
        search_mode: 'unsupported',
        search_reason: null,
        requires_folder_id: false,
      },
    ],
  });
  expect(screen.getByText('Шаг 5 из 7')).toBeTruthy();
  expect(
    (screen.getByRole('checkbox', { name: 'Google Gemini' }) as HTMLInputElement).disabled,
  ).toBe(true);
  expect(screen.getByText('Model M')).toBeTruthy();
  expect(screen.getByText('Интернет-поиск включён')).toBeTruthy();
  await fireEvent.click(screen.getByRole('checkbox', { name: 'OpenAI / ChatGPT' }));
  await fireEvent.click(screen.getByRole('button', { name: '✓ Далее' }));
  expect(fetcher).not.toHaveBeenCalled();
  await fireEvent.click(screen.getByRole('checkbox', { name: /Недоступное подключение/ }));
  await fireEvent.click(screen.getByRole('button', { name: '✓ Далее' }));
  await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(1));
  expect(JSON.parse(String(fetcher.mock.calls[0][1].body)).connections).toEqual([
    { connection_id: 'catalog:openai' },
  ]);
});
