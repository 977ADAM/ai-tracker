<script lang="ts">
  import { base } from '$app/paths';
  import { invalidateAll } from '$app/navigation';
  import { onDestroy } from 'svelte';
  import Badge from '$lib/ui/Badge.svelte';
  import Button from '$lib/ui/Button.svelte';
  import type { SettingsModel, SettingsProvider } from '$lib/types';
  import ProviderLogo from './ProviderLogo.svelte';

  let { provider }: { provider: SettingsProvider } = $props();
  let confirmed = $state<SettingsProvider | null>(null);
  const saved = $derived(confirmed ?? provider);
  const url = $derived(`${base}/api/v1/settings/providers/${provider.id}`);
  const field =
    'w-full rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent disabled:opacity-60';
  let open = $state(false);
  let key = $state('');
  let folder = $state('');
  let filter = $state('');
  let models = $state<SettingsModel[] | null>(null);
  let model = $state<SettingsModel | null>(null);
  let search = $state(false);
  let operation = $state<'models' | 'test' | 'save' | 'disconnect' | null>(null);
  let feedback = $state<{ error: boolean; message: string } | null>(null);
  let discovery: AbortController | null = null;
  let alive = true;
  onDestroy(() => {
    alive = false;
    discovery?.abort();
  });

  const folderChanged = $derived(folder.trim() !== (saved.folder_id ?? ''));
  const ready = $derived(
    (!!key.trim() || saved.configured) && (!saved.requires_folder_id || !!folder.trim()),
  );
  const visibleModels = $derived(
    (models ?? []).filter(({ id, name }) => {
      const term = filter.trim().toLocaleLowerCase();
      return id.toLocaleLowerCase().includes(term) || name.toLocaleLowerCase().includes(term);
    }),
  );
  const dirty = $derived(
    open &&
      (!!key.trim() ||
        folderChanged ||
        (model?.id ?? null) !== saved.model ||
        search !== saved.web_search),
  );

  function credentials() {
    return {
      ...(key.trim() ? { api_key: key.trim() } : {}),
      ...(saved.requires_folder_id && folder.trim() ? { folder_id: folder.trim() } : {}),
    };
  }

  function reset() {
    if (operation === 'models') abortDiscovery();
    key = '';
    folder = saved.folder_id ?? '';
    filter = '';
    model = saved.model
      ? {
          id: saved.model,
          name: saved.model_name ?? saved.model,
          search_mode: saved.search_mode,
          search_reason: saved.search_reason,
        }
      : null;
    models = null;
    search = saved.web_search;
    feedback = null;
  }

  function abortDiscovery() {
    discovery?.abort();
    discovery = null;
    if (operation === 'models') operation = null;
  }

  function changeCredentials() {
    abortDiscovery();
    models = null;
    model = null;
    filter = '';
    search = false;
    feedback = null;
  }

  async function request<T>(
    method: 'POST' | 'PUT' | 'DELETE',
    action = '',
    body?: object,
    signal?: AbortSignal,
  ): Promise<T> {
    let response: Response;
    try {
      response = await fetch(url + action, {
        method,
        signal,
        ...(body
          ? { headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }
          : {}),
      });
    } catch {
      throw new Error('Ошибка сети. Проверьте соединение и повторите запрос.');
    }
    const result = await response.json();
    if (!response.ok)
      throw new Error(
        typeof result.detail === 'string' ? result.detail : 'Не удалось выполнить запрос',
      );
    return result;
  }

  async function discover() {
    if (!ready || operation) return;
    const controller = new AbortController();
    discovery = controller;
    operation = 'models';
    feedback = null;
    try {
      const result = await request<SettingsModel[]>(
        'POST',
        '/models',
        credentials(),
        controller.signal,
      );
      if (discovery !== controller || !alive) return;
      const selection = result.find((item) => item.id === model?.id) ?? null;
      models = result;
      filter = '';
      select(selection);
    } catch (error) {
      if (alive && discovery === controller) showError(error);
    } finally {
      if (discovery === controller) abortDiscovery();
    }
  }

  function select(selection: SettingsModel | null) {
    const retainedSearch = selection?.id === model?.id && search;
    model = selection;
    search =
      selection?.search_mode === 'always' ||
      (selection?.search_mode === 'optional' && retainedSearch);
    feedback = null;
  }

  function showError(error: unknown) {
    feedback = {
      error: true,
      message: error instanceof Error ? error.message : 'Не удалось выполнить запрос',
    };
  }

  async function submit(action: 'test' | 'save') {
    if (!ready || !model || operation) return;
    const form = { ...credentials(), model: model.id, web_search: search };
    operation = action;
    feedback = null;
    try {
      if (action === 'test') {
        await request<{ ok: true }>('POST', '/test', form);
        feedback = { error: false, message: 'Проверка подключения прошла успешно' };
      } else {
        const updated = await request<SettingsProvider>('PUT', '', form);
        if (!alive) return;
        confirmed = updated;
        reset();
        feedback = { error: false, message: 'Настройки сохранены' };
        await refresh();
      }
    } catch (error) {
      if (alive) showError(error);
    } finally {
      operation = null;
    }
  }

  async function disconnect() {
    if (operation || !saved.configured || !confirm(`Отключить «${saved.name}» и удалить API-ключ?`))
      return;
    operation = 'disconnect';
    feedback = null;
    try {
      await request<{ deleted: true }>('DELETE');
      if (!alive) return;
      confirmed = {
        ...saved,
        configured: false,
        connection_id: null,
        model: null,
        model_name: null,
        folder_id: null,
        web_search: false,
      };
      reset();
      feedback = { error: false, message: 'Провайдер отключён' };
      await refresh();
    } catch (error) {
      if (alive) showError(error);
    } finally {
      operation = null;
    }
  }

  async function refresh() {
    try {
      await invalidateAll();
      if (
        alive &&
        provider.configured === confirmed?.configured &&
        provider.model === confirmed?.model &&
        provider.web_search === confirmed?.web_search &&
        provider.folder_id === confirmed?.folder_id
      )
        confirmed = null;
    } catch {
      // The completed write remains visible even if refreshing page data fails.
    }
  }
</script>

<article
  class="rounded-lg border border-line bg-panel"
  aria-labelledby={`provider-${provider.id}`}
  data-provider={provider.id}
>
  <button
    type="button"
    class="flex w-full items-center gap-3 rounded-lg px-3 py-3 text-left hover:bg-subtle focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-70"
    aria-expanded={open}
    aria-controls={`provider-fields-${provider.id}`}
    disabled={!!operation && operation !== 'models'}
    onclick={() => {
      reset();
      open = !open;
    }}
  >
    <ProviderLogo id={provider.id} />
    <span class="min-w-0 flex-1">
      <span id={`provider-${provider.id}`} class="block text-sm font-semibold text-ink"
        >{saved.name}</span
      >
      {#if saved.model_name}<span class="block text-xs break-all text-muted"
          >{saved.model_name}</span
        >{/if}
    </span>
    <Badge tone={dirty ? 'warning' : saved.configured ? 'success' : 'neutral'}>
      {dirty ? 'Несохранённые изменения' : saved.configured ? 'Подключён' : 'Не подключён'}
    </Badge>
    <span class="text-muted" aria-hidden="true">{open ? '−' : '+'}</span>
  </button>

  {#if open}
    <div id={`provider-fields-${provider.id}`} class="space-y-3 border-t border-line p-3">
      <fieldset class="space-y-3" disabled={!!operation && operation !== 'models'}>
        <legend class="sr-only">Настройки {saved.name}</legend>
        <label class="block space-y-1 text-sm font-medium">
          <span>API-ключ</span>
          <input
            type="password"
            maxlength={10_000}
            class={field}
            autocomplete="off"
            spellcheck="false"
            placeholder={saved.configured ? 'Используется сохранённый ключ' : 'Введите API-ключ'}
            value={key}
            oninput={(event) => {
              key = event.currentTarget.value;
              changeCredentials();
            }}
          />
        </label>
        {#if saved.requires_folder_id}
          <label class="block space-y-1 text-sm font-medium">
            <span>Folder ID</span>
            <input
              class={field}
              autocomplete="off"
              spellcheck="false"
              value={folder}
              maxlength={50}
              oninput={(event) => {
                folder = event.currentTarget.value;
                changeCredentials();
              }}
            />
          </label>
        {/if}

        <Button
          size="sm"
          loading={operation === 'models'}
          disabled={!ready || !!operation}
          onclick={discover}
        >
          {operation === 'models' ? 'Загрузка моделей…' : 'Показать модели'}
        </Button>

        {#if models?.length}
          <fieldset class="space-y-2">
            <legend class="text-sm font-medium">Модель</legend>
            <label class="block">
              <span class="sr-only">Поиск модели</span>
              <input
                type="search"
                class={field}
                bind:value={filter}
                placeholder="Поиск по названию или идентификатору"
              />
            </label>
            {#if visibleModels.length}
              <div class="max-h-44 overflow-y-auto rounded-lg border border-line">
                {#each visibleModels as item (item.id)}
                  <label
                    class="flex cursor-pointer items-center gap-2 border-b border-line px-3 py-2 text-sm last:border-b-0 hover:bg-subtle"
                  >
                    <input
                      type="radio"
                      name={`provider-model-${provider.id}`}
                      value={item.id}
                      checked={model?.id === item.id}
                      onchange={() => select(item)}
                      class="accent-accent"
                    />
                    <span class="min-w-0 break-all"
                      >{item.name}{#if item.name !== item.id}<span class="block text-xs text-muted"
                          >{item.id}</span
                        >{/if}</span
                    >
                  </label>
                {/each}
              </div>
            {:else}
              <p class="text-sm text-muted">По вашему запросу модели не найдены.</p>
            {/if}
          </fieldset>
        {:else if models}
          <p role="status" class="text-sm text-muted">
            Для этого подключения нет доступных текстовых моделей.
          </p>
        {/if}

        {#if model}
          <p class="text-sm text-muted">
            Выбрана модель <span class="font-medium break-all text-ink">{model.name}</span>
          </p>
          {#if model.search_mode === 'always'}
            <p class="text-sm text-muted">
              {model.search_reason ?? 'Модель всегда использует интернет-поиск.'}
            </p>
          {:else}
            <label class="block space-y-1 text-sm font-medium">
              <span>Интернет-поиск</span>
              <select
                class={field}
                disabled={model.search_mode === 'unsupported'}
                value={search ? 'on' : 'off'}
                onchange={(event) => {
                  search = event.currentTarget.value === 'on';
                  feedback = null;
                }}
              >
                <option value="off">Выключен</option>
                <option value="on">Включён</option>
              </select>
            </label>
            {#if model.search_mode === 'unsupported'}
              <p class="text-xs text-muted">
                {model.search_reason ?? 'Обязательный интернет-поиск недоступен для этой модели.'}
              </p>
            {/if}
          {/if}
        {/if}
      </fieldset>

      <div class="flex flex-wrap gap-2">
        <Button
          size="sm"
          loading={operation === 'test'}
          disabled={!model || !ready || !!operation}
          onclick={() => submit('test')}>Проверить подключение</Button
        >
        <Button
          size="sm"
          variant="primary"
          loading={operation === 'save'}
          disabled={!model || !ready || !dirty || !!operation}
          onclick={() => submit('save')}>Сохранить настройки</Button
        >
        {#if saved.configured}
          <Button
            size="sm"
            variant="danger"
            loading={operation === 'disconnect'}
            disabled={!!operation}
            onclick={disconnect}>Отключить провайдера</Button
          >
        {/if}
      </div>
      {#if feedback}
        <p
          role={feedback.error ? 'alert' : 'status'}
          class={feedback.error ? 'text-sm text-danger' : 'text-sm text-success'}
        >
          {feedback.message}
        </p>
      {/if}
    </div>
  {/if}
</article>
