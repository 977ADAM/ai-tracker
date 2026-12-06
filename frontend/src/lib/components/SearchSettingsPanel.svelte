<script lang="ts">
  import { notify } from '$lib/notifications';
  import { base } from '$app/paths';
  import { invalidateAll } from '$app/navigation';
  import type { YandexSearchSettings } from '$lib/types';

  let { settings, loadError }: { settings: YandexSearchSettings | null; loadError: string } =
    $props();

  let current = $state<YandexSearchSettings | null>(null);
  let enabled = $state(true);
  let folderId = $state('');
  let apiKey = $state('');
  let busy = $state(false);
  let feedback = $state<{ kind: 'error' | 'notice'; text: string } | null>(null);

  $effect(() => {
    current = settings;
    enabled = settings?.enabled ?? true;
    folderId = settings?.folder_id ?? '';
  });

  const field =
    'block min-h-9 w-full rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink outline-none placeholder:text-muted/80 focus:border-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-60';
  const label = 'mb-1.5 block text-xs font-semibold text-ink';
  const hint = 'mt-1.5 text-xs leading-5 text-muted';

  function sourceLabel(source: YandexSearchSettings['api_key_source']): string {
    if (source === 'ui') return 'из интерфейса';
    if (source === 'env') return 'из окружения';
    return 'не задан';
  }

  async function publicState(response: Response): Promise<YandexSearchSettings> {
    if (!response.ok) throw new Error('request failed');
    const value: unknown = await response.json();
    if (!value || typeof value !== 'object' || !('yandex' in value))
      throw new Error('invalid response');
    return (value as { yandex: YandexSearchSettings }).yandex;
  }

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (!current || busy || loadError) return;
    const body: { enabled: boolean; api_key?: string; folder_id?: string } = { enabled };
    const newKey = apiKey.trim();
    const newFolder = folderId.trim();
    if (newKey) body.api_key = newKey;
    if (newFolder && newFolder !== (current.folder_id ?? '')) body.folder_id = newFolder;
    busy = true;
    feedback = null;
    try {
      const response = await fetch(`${base}/api/v1/settings/search`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      });
      current = await publicState(response);
      enabled = current.enabled;
      folderId = current.folder_id ?? '';
      apiKey = '';
      await invalidateAll();
      feedback = { kind: 'notice', text: 'Настройки Яндекса сохранены' };
      notify('Настройки Яндекса сохранены');
    } catch {
      feedback = {
        kind: 'error',
        text: 'Не удалось сохранить настройки Яндекса. Попробуйте ещё раз.',
      };
    } finally {
      busy = false;
    }
  }

  async function resetCredentials() {
    if (!current || busy || loadError) return;
    busy = true;
    feedback = null;
    apiKey = '';
    try {
      const response = await fetch(`${base}/api/v1/settings/search/credentials`, {
        method: 'DELETE',
      });
      current = await publicState(response);
      enabled = current.enabled;
      folderId = current.folder_id ?? '';
      await invalidateAll();
      feedback = { kind: 'notice', text: 'Учётные данные сброшены к значениям окружения' };
    } catch {
      feedback = { kind: 'error', text: 'Не удалось сбросить учётные данные. Попробуйте ещё раз.' };
    } finally {
      busy = false;
    }
  }
</script>

<h3 class="text-base font-semibold tracking-tight text-ink">Поисковые системы</h3>
<p class="mt-1.5 text-xs leading-5 text-muted">
  Управляйте доступностью и подключением поисковых систем.
</p>

{#if loadError}
  <p
    role="alert"
    class="mt-2.5 rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs leading-5 text-danger"
  >
    {loadError}
  </p>
{/if}

<article
  class="mt-1.5 rounded-lg border border-line bg-panel"
  aria-labelledby="yandex-settings-title"
>
  <div class="border-b border-line px-3 py-1.5">
    <h4 id="yandex-settings-title" class="text-[13px] font-semibold text-ink">Яндекс</h4>
  </div>
  <form class="space-y-3 px-3 py-3" onsubmit={save}>
    <label class="flex min-h-9 items-center gap-2 text-xs font-medium text-ink">
      <input
        type="checkbox"
        bind:checked={enabled}
        disabled={busy || !current || !!loadError}
        class="size-4 accent-accent"
      />
      <span>Яндекс включён</span>
    </label>

    <div>
      <label for="yandex-api-key" class={label}>Новый API-ключ</label>
      <input
        id="yandex-api-key"
        type="password"
        autocomplete="new-password"
        class={field}
        bind:value={apiKey}
        disabled={busy || !current || !!loadError}
        placeholder="Введите новый ключ"
      />
      <p class={hint}>
        Пустое поле оставляет сохранённый ключ без изменений. Ключ не показывается после сохранения.
      </p>
    </div>

    <div>
      <label for="yandex-folder-id" class={label}>ID каталога</label>
      <input
        id="yandex-folder-id"
        type="text"
        class={field}
        bind:value={folderId}
        disabled={busy || !current || !!loadError}
        placeholder="ID каталога Yandex Cloud"
      />
      <p class={hint}>Пустое поле оставляет сохранённый ID каталога без изменений.</p>
    </div>

    {#if current}
      <div
        class="rounded-lg bg-canvas px-4 py-3 text-xs leading-5 text-muted"
        aria-label="Состояние подключения"
      >
        <p class="font-semibold text-ink">
          {current.has_api_key && current.folder_id
            ? 'Подключение настроено'
            : 'Для подключения нужны API-ключ и ID каталога'}
        </p>
        <p>
          Ключ {current.has_api_key ? 'задан' : 'не задан'} — {sourceLabel(current.api_key_source)}
        </p>
        <p>ID каталога: {sourceLabel(current.folder_id_source)}</p>
      </div>
    {/if}

    {#if feedback}
      <p
        role={feedback.kind === 'error' ? 'alert' : 'status'}
        class={feedback.kind === 'error'
          ? 'rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-xs text-danger'
          : 'rounded-lg border border-success/30 bg-success-soft px-4 py-3 text-xs text-success'}
      >
        {feedback.text}
      </p>
    {/if}

    <div class="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
      <button
        type="button"
        class="min-h-9 rounded-lg px-3 text-xs font-semibold text-danger hover:bg-danger-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-danger disabled:opacity-50"
        disabled={busy || !current || !!loadError}
        onclick={resetCredentials}>Сбросить учётные данные</button
      >
      <button
        type="submit"
        class="min-h-9 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-on-accent hover:bg-accent-dark focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-60"
        disabled={busy || !current || !!loadError}
        >{busy ? 'Сохраняем…' : 'Сохранить настройки'}</button
      >
    </div>
  </form>
</article>

{#each ['Google', 'Bing'] as engine (engine)}
  <article class="mt-3 rounded-lg border border-line bg-subtle px-3 py-3 text-muted">
    <h4 class="text-[13px] font-semibold">{engine}</h4>
    <p class="mt-1 text-xs">Недоступно: подходящий официальный API пока не подключён.</p>
  </article>
{/each}
