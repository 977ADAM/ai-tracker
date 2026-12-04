<script lang="ts">
  import { notify } from '$lib/notifications';
  import { base } from '$app/paths';
  import { invalidateAll } from '$app/navigation';
  import type { SettingsProvider } from '$lib/types';

  type PanelData = { settingsProviders?: SettingsProvider[]; loadError: string };
  let { data }: { data: PanelData } = $props();

  type DraftModel = { id: string | null; model: string; name: string };
  type Draft = {
    name: string;
    endpoint: string;
    apiKey: string;
    answerMode: string;
    models: DraftModel[];
    advanced: boolean;
  };
  type Kind = 'error' | 'notice';
  /** `form: true` belongs to the creation card; otherwise it belongs to a provider. */
  type Feedback = { kind: Kind; text: string; providerId: string | null; form: boolean };

  const SETTINGS_PATH = `${base}/api/settings/providers`;

  const field =
    'block w-full min-h-9 rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink outline-none transition placeholder:text-muted/80 focus:border-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-60';
  const label = 'mb-1.5 block text-xs font-semibold text-ink';
  const hint = 'mt-1.5 text-xs leading-5 text-muted';
  const quiet =
    'min-h-9 rounded-lg px-4 py-1.5 text-xs font-semibold text-muted transition hover:bg-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50';
  const primary =
    'min-h-9 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-on-accent transition hover:bg-accent-dark focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-60';

  function emptyModel(): DraftModel {
    return { id: null, model: '', name: '' };
  }

  function emptyDraft(): Draft {
    return {
      name: '',
      endpoint: '',
      apiKey: '',
      answerMode: 'text',
      models: [emptyModel()],
      advanced: false,
    };
  }

  let providers = $derived(data.settingsProviders ?? []);
  let editing = $state<string | null>(null);
  let creating = $state(false);
  let draft = $state<Draft>(emptyDraft());
  let busy = $state(false);
  let feedback = $state<Feedback | null>(null);

  let onCard = $derived(feedback !== null && !feedback.form);
  let detached = $derived(
    onCard && !providers.some((provider) => provider.id === feedback!.providerId) ? feedback : null,
  );
  let attached = $derived(onCard && !detached ? feedback : null);

  function modelCountLabel(count: number): string {
    const tens = count % 100;
    const ones = count % 10;
    if (ones === 1 && tens !== 11) return `${count} модель`;
    if (ones >= 2 && ones <= 4 && (tens < 12 || tens > 14)) return `${count} модели`;
    return `${count} моделей`;
  }

  function readJson(response: Response): Promise<unknown> {
    return response.json().catch(() => {
      throw new Error('Некорректный ответ сервиса');
    });
  }

  function detail(value: unknown, fallback: string): string {
    if (value && typeof value === 'object' && 'detail' in value && typeof value.detail === 'string')
      return value.detail;
    return fallback;
  }

  function startEdit(provider: SettingsProvider) {
    creating = false;
    editing = provider.id;
    feedback = null;
    draft = {
      name: provider.name,
      endpoint: provider.endpoint,
      apiKey: '',
      answerMode: provider.answer_mode ?? 'text',
      models: provider.models.map((model) => ({
        id: model.id,
        model: model.model,
        name: model.name,
      })),
      advanced: false,
    };
  }

  function startCreate() {
    editing = null;
    creating = true;
    feedback = null;
    draft = { ...emptyDraft(), advanced: true };
  }

  function closeDraft() {
    editing = null;
    creating = false;
    draft = emptyDraft();
    feedback = null;
  }

  function addModel() {
    draft.models = [...draft.models, emptyModel()];
  }

  function removeModel(index: number) {
    // A provider must always keep at least one model.
    if (draft.models.length < 2) return;
    draft.models = draft.models.filter((_, position) => position !== index);
  }

  function payload(): Record<string, unknown> {
    const models = draft.models.map((row) => {
      const entry: Record<string, string> = { model: row.model.trim(), name: row.name.trim() };
      if (row.id) entry.id = row.id;
      return entry;
    });
    const body: Record<string, unknown> = {
      name: draft.name.trim(),
      endpoint: draft.endpoint.trim(),
      models,
      answer_mode: draft.answerMode,
    };
    // An omitted key means "keep the one already stored".
    const key = draft.apiKey.trim();
    if (key) body.api_key = key;
    return body;
  }

  async function save(event: SubmitEvent) {
    event.preventDefault();
    const isCreate = creating;
    const target = editing;
    const fallback = isCreate
      ? 'Не удалось добавить провайдера'
      : 'Не удалось сохранить провайдера';
    busy = true;
    feedback = null;
    try {
      const body = payload();
      draft.apiKey = '';
      const response = await fetch(
        isCreate ? SETTINGS_PATH : `${SETTINGS_PATH}/${encodeURIComponent(target ?? '')}`,
        {
          method: isCreate ? 'POST' : 'PUT',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify(body),
        },
      );
      const value = await readJson(response);
      if (!response.ok) throw new Error(detail(value, fallback));
      notify(isCreate ? 'Провайдер добавлен' : 'Настройки провайдера сохранены');
      const saved = value as SettingsProvider;
      closeDraft();
      feedback = {
        kind: 'notice',
        text: isCreate ? 'Провайдер добавлен' : 'Провайдер сохранён',
        providerId: saved?.id ?? target ?? null,
        form: false,
      };
      await invalidateAll();
    } catch (cause) {
      feedback = {
        kind: 'error',
        text: cause instanceof Error ? cause.message : fallback,
        providerId: target,
        form: isCreate,
      };
    } finally {
      busy = false;
    }
  }

  async function removeProvider(provider: SettingsProvider) {
    if (!confirm(`Удалить провайдера «${provider.name}», его ключ и все его модели?`)) return;
    busy = true;
    feedback = null;
    try {
      const response = await fetch(`${SETTINGS_PATH}/${encodeURIComponent(provider.id)}`, {
        method: 'DELETE',
      });
      const value = await readJson(response);
      if (!response.ok) throw new Error(detail(value, 'Не удалось удалить провайдера'));
      closeDraft();
      feedback = { kind: 'notice', text: 'Провайдер удалён', providerId: provider.id, form: false };
      await invalidateAll();
    } catch (cause) {
      feedback = {
        kind: 'error',
        text: cause instanceof Error ? cause.message : 'Не удалось удалить провайдера',
        providerId: provider.id,
        form: false,
      };
    } finally {
      busy = false;
    }
  }
</script>

{#snippet feedbackBox(where: 'banner' | 'card' | 'form', providerId: string | null)}
  {@const shown =
    where === 'card' ? attached : where === 'form' ? (feedback?.form ? feedback : null) : detached}
  {#if shown && (where !== 'card' || shown.providerId === providerId)}
    {#if shown.kind === 'error'}
      <p
        role="alert"
        class="rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-xs leading-5 text-danger"
      >
        {shown.text}
      </p>
    {:else}
      <p
        role="status"
        class="rounded-lg border border-success/30 bg-success-soft px-4 py-3 text-xs leading-5 text-success"
      >
        {shown.text}
      </p>
    {/if}
  {/if}
{/snippet}

{#snippet answerModeField()}
  <div>
    <label class={label} for="provider-answer-mode">Интернет-поиск</label>
    <select id="provider-answer-mode" class={field} bind:value={draft.answerMode}>
      <option value="text">Выключен — обычный ответ</option>
      <option value="openai_web_auto">OpenAI — автоматический поиск</option>
      <option value="openai_web_required">OpenAI — обязательный поиск</option>
      <option value="deepseek_web">DeepSeek — веб-поиск</option>
    </select>
    <p class={hint}>
      Режим применяется ко всем моделям этого провайдера. Для OpenAI используйте
      https://api.openai.com/v1 и модель с поддержкой Responses Web Search. Поисковые вызовы
      оплачиваются отдельно. Для сравнения режимов создайте отдельные подключения.
    </p>
  </div>
{/snippet}

{#snippet modelRows()}
  <div data-models class="mt-1.5">
    <div class="space-y-2">
      {#each draft.models as row, index (index)}
        <!-- A phone stacks the two fields; a wider pane puts them side by side.
             `minmax(0, 1fr)` and `min-w-0` keep a long model ID from widening
             the dialog instead of shrinking its own column. -->
        <div
          data-model-row
          class="grid grid-cols-[minmax(0,1fr)_2.75rem] items-center gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_2.75rem]"
        >
          <input
            aria-label="ID модели"
            class={`${field} col-span-2 min-w-0 sm:col-span-1`}
            bind:value={row.model}
            placeholder="ID модели в API"
          />
          <input
            aria-label="Название модели"
            class={`${field} min-w-0`}
            bind:value={row.name}
            placeholder="Название в интерфейсе"
          />
          <button
            type="button"
            class="grid size-8 shrink-0 place-items-center rounded-lg text-muted transition hover:bg-hover hover:text-danger focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-40"
            aria-label="Удалить модель"
            disabled={busy || draft.models.length < 2}
            onclick={() => removeModel(index)}
          >
            <svg
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              stroke-width="1.5"
              class="size-4"
              aria-hidden="true"
            >
              <path
                d="M3.5 5.5h13M8 5.5V4a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1v1.5M6 5.5l.7 9a1 1 0 0 0 1 .9h4.6a1 1 0 0 0 1-.9l.7-9"
                stroke-linecap="round"
                stroke-linejoin="round"
              />
            </svg>
          </button>
        </div>
      {/each}
    </div>
    <button
      type="button"
      class={`${quiet} mt-1.5 border border-line`}
      disabled={busy}
      onclick={addModel}
    >
      <span aria-hidden="true">+</span> Добавить модель
    </button>
  </div>
{/snippet}

<h3 class="text-base font-semibold tracking-tight text-ink">Модели</h3>
<p class="mt-1.5 text-xs leading-5 text-muted">
  Введите ключи API, чтобы использовать модели этих провайдеров.
</p>

{#if data.loadError && providers.length === 0}
  <p
    role="alert"
    class="mt-1.5 rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-xs leading-5 text-danger"
  >
    {data.loadError}
  </p>
{:else}
  <div class="mt-1.5 space-y-3">
    {#if detached}
      {@render feedbackBox('banner', null)}
    {/if}

    {#each providers as provider (provider.id)}
      <article
        class="rounded-lg border border-line bg-panel"
        data-provider={provider.id}
        aria-labelledby={`provider-name-${provider.id}`}
      >
        <div class="flex flex-wrap items-center gap-2 px-3 py-3">
          <h4
            id={`provider-name-${provider.id}`}
            class="min-w-0 truncate text-sm font-semibold text-ink"
          >
            {provider.name}
          </h4>
          <span
            role="img"
            class={`size-2 shrink-0 rounded-full ${provider.configured ? 'bg-success' : 'bg-warning'}`}
            aria-label={provider.configured ? 'Настроен' : 'Ключ не задан'}
          ></span>
          {#if editing !== provider.id}
            <button
              type="button"
              class={`${quiet} ml-auto border border-line`}
              disabled={busy}
              onclick={() => startEdit(provider)}>Настроить</button
            >
          {/if}
        </div>

        {#if attached && attached.providerId === provider.id}
          <div class="px-3 pb-4">{@render feedbackBox('card', provider.id)}</div>
        {/if}

        {#if editing === provider.id}
          <form
            class="mx-3 mb-1.5 rounded-xl bg-canvas px-3 py-3"
            data-editor
            novalidate
            onsubmit={save}
          >
            <p class="flex flex-wrap items-baseline gap-x-2 text-xs">
              <span class="font-semibold text-ink">{provider.name}</span>
              <span class="text-muted">{modelCountLabel(draft.models.length)}</span>
            </p>

            <div class="mt-2">
              <label class={label} for={`key-${provider.id}`}>API-ключ</label>
              <input
                id={`key-${provider.id}`}
                class={field}
                type="password"
                autocomplete="new-password"
                bind:value={draft.apiKey}
                placeholder={provider.configured
                  ? 'Ключ сохранён — введите новое значение, чтобы заменить'
                  : 'Введите ключ'}
              />
              <p class={hint}>
                Пустое поле оставляет сохранённый ключ. Ключ не показывается после сохранения.
              </p>
            </div>

            <div class="mt-2 flex justify-start">
              <button
                type="button"
                class="inline-flex min-h-9 items-center gap-1 rounded-lg px-2 text-xs font-semibold text-muted transition hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
                aria-expanded={draft.advanced}
                onclick={() => (draft.advanced = !draft.advanced)}
              >
                <svg
                  viewBox="0 0 20 20"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.8"
                  class={`size-4 transition-transform ${draft.advanced ? 'rotate-90' : ''}`}
                  aria-hidden="true"
                >
                  <path d="M7.5 5l5 5-5 5" stroke-linecap="round" stroke-linejoin="round" />
                </svg>
                Дополнительные настройки
              </button>
            </div>

            {#if draft.advanced}
              <div class="mt-1.5 space-y-3 border-t border-line pt-3">
                <div>
                  <label class={label} for={`name-${provider.id}`}>Название провайдера</label>
                  <input
                    id={`name-${provider.id}`}
                    class={field}
                    bind:value={draft.name}
                    placeholder="Например, Моя модель"
                  />
                </div>
                <div>
                  <label class={label} for={`endpoint-${provider.id}`}>Адрес API</label>
                  <input
                    id={`endpoint-${provider.id}`}
                    class={field}
                    type="url"
                    bind:value={draft.endpoint}
                    placeholder="https://api.deepseek.com/v1"
                  />
                  <p class={hint}>
                    Публичный HTTPS-адрес API. Приложение добавит /chat/completions, если его нет.
                    Ключ передаётся этому API.
                  </p>
                </div>
                {@render answerModeField()}
                <div class="border-t border-line pt-3">
                  <p class="text-xs font-semibold text-ink">Модели</p>
                  <p class={hint}>ID модели из API и её название в интерфейсе.</p>
                  {@render modelRows()}
                </div>
              </div>
            {/if}

            <div
              class="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3"
            >
              <button
                type="button"
                class="min-h-9 rounded-lg px-3 text-xs font-semibold text-danger transition hover:bg-danger-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-danger disabled:opacity-50"
                disabled={busy}
                onclick={() => removeProvider(provider)}>Удалить провайдера</button
              >
              <div class="flex flex-wrap justify-end gap-2">
                <button
                  type="button"
                  class={`${quiet} border border-line`}
                  disabled={busy}
                  onclick={closeDraft}>Отмена</button
                >
                <button type="submit" class={primary} disabled={busy}
                  >{busy ? 'Сохраняем…' : 'Применить'}</button
                >
              </div>
            </div>
          </form>
        {/if}
      </article>
    {/each}

    {#if creating}
      <article
        class="rounded-lg border border-line bg-panel"
        aria-labelledby="settings-create-title"
      >
        <h4 id="settings-create-title" class="px-3 pt-2.5 pb-1 text-xs font-semibold text-ink">
          Новый провайдер
        </h4>
        <form class="px-3 pb-3" novalidate onsubmit={save}>
          <div class="rounded-xl bg-canvas px-3 py-3">
            {#if feedback?.form}
              <div class="mb-1.5">{@render feedbackBox('form', null)}</div>
            {/if}

            <div class="space-y-3">
              <div>
                <label class={label} for="create-name">Название провайдера</label>
                <input
                  id="create-name"
                  class={field}
                  bind:value={draft.name}
                  placeholder="Например, Моя модель"
                />
              </div>
              <div>
                <label class={label} for="create-endpoint">Адрес API</label>
                <input
                  id="create-endpoint"
                  class={field}
                  type="url"
                  bind:value={draft.endpoint}
                  placeholder="https://api.deepseek.com/v1"
                />
                <p class={hint}>
                  Публичный HTTPS-адрес API. Приложение добавит /chat/completions, если его нет.
                  Ключ передаётся этому API.
                </p>
              </div>
              {@render answerModeField()}
              <div>
                <label class={label} for="create-key">API-ключ</label>
                <input
                  id="create-key"
                  class={field}
                  type="password"
                  autocomplete="new-password"
                  bind:value={draft.apiKey}
                  placeholder="Введите ключ"
                />
                <p class={hint}>
                  Ключ хранится в системном хранилище и не показывается после сохранения.
                </p>
              </div>
              <div class="border-t border-line pt-3">
                <p class="text-xs font-semibold text-ink">Модели</p>
                <p class={hint}>ID модели из API и её название в интерфейсе.</p>
                {@render modelRows()}
              </div>
            </div>

            <div class="mt-3 flex flex-wrap justify-end gap-2 border-t border-line pt-3">
              <button
                type="button"
                class={`${quiet} border border-line`}
                disabled={busy}
                onclick={closeDraft}>Отмена</button
              >
              <button type="submit" class={primary} disabled={busy}
                >{busy ? 'Создаём…' : 'Создать'}</button
              >
            </div>
          </div>
        </form>
      </article>
    {/if}

    {#if providers.length === 0 && !creating}
      <p
        class="rounded-xl border border-dashed border-line px-3 py-5 text-center text-xs text-muted"
      >
        Провайдеры пока не добавлены. Добавьте первый, чтобы выбрать его модели при проверке.
      </p>
    {/if}

    {#if !creating}
      <button
        type="button"
        class="flex min-h-9 w-full items-center justify-center gap-2 rounded-xl border border-dashed border-line px-3 py-2 text-xs font-semibold text-muted transition hover:border-muted hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50"
        disabled={busy}
        onclick={startCreate}
      >
        <span aria-hidden="true">+</span> Добавить провайдера
      </button>
    {/if}
  </div>
{/if}
