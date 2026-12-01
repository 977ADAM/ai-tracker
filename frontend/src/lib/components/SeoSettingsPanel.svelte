<script lang="ts">
  import { notify } from '$lib/notifications';
  import { base } from '$app/paths';
  import { invalidateAll } from '$app/navigation';
  import type { SeoSettings, SeoSource } from '$lib/types';

  let { settings, loadError }: { settings: SeoSettings | null; loadError: string } = $props();

  let current = $state<SeoSettings | null>(null);
  let endpoint = $state('');
  let model = $state('');
  let apiKey = $state('');
  let busy = $state(false);
  let feedback = $state<{ kind: 'error' | 'notice'; text: string } | null>(null);

  $effect(() => {
    current = settings;
    endpoint = settings?.endpoint ?? '';
    model = settings?.model ?? '';
  });

  const field =
    'block min-h-9 w-full rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink outline-none placeholder:text-muted/80 focus:border-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-60';
  const label = 'mb-1.5 block text-xs font-semibold text-ink';
  const hint = 'mt-1.5 text-xs leading-5 text-muted';

  function sourceLabel(source: SeoSource): string {
    if (source === 'ui') return 'из интерфейса';
    if (source === 'env') return 'из окружения';
    return 'не задан';
  }

  function apply(next: SeoSettings) {
    current = next;
    endpoint = next.endpoint ?? '';
    model = next.model ?? '';
  }

  async function publicState(response: Response): Promise<SeoSettings> {
    if (!response.ok) throw new Error('request failed');
    const value: unknown = await response.json();
    if (!value || typeof value !== 'object' || !('has_api_key' in value))
      throw new Error('invalid response');
    return value as SeoSettings;
  }

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (!current || busy || loadError) return;
    const body: { endpoint: string; model: string; api_key?: string } = {
      endpoint: endpoint.trim(),
      model: model.trim(),
    };
    // An empty field keeps the stored key; the key itself is never sent back.
    const newKey = apiKey.trim();
    if (newKey) body.api_key = newKey;
    busy = true;
    feedback = null;
    try {
      const response = await fetch(`${base}/api/seo/settings`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(body),
      });
      apply(await publicState(response));
      apiKey = '';
      await invalidateAll();
      feedback = { kind: 'notice', text: 'Настройки служебной LLM сохранены' };
      notify('Настройки служебной LLM сохранены');
    } catch {
      feedback = {
        kind: 'error',
        text: 'Не удалось сохранить настройки служебной LLM. Попробуйте ещё раз.',
      };
    } finally {
      busy = false;
    }
  }

  async function testConnection() {
    if (!current || busy || loadError) return;
    busy = true;
    feedback = null;
    try {
      const response = await fetch(`${base}/api/seo/settings/test`, { method: 'POST' });
      if (!response.ok) throw new Error('request failed');
      const value = (await response.json()) as {
        ok?: unknown;
        model?: unknown;
        error?: unknown;
      };
      if (value.ok === true) {
        const model = typeof value.model === 'string' && value.model ? `: ${value.model}` : '';
        feedback = { kind: 'notice', text: `Подключение работает${model}` };
      } else {
        feedback = {
          kind: 'error',
          text:
            typeof value.error === 'string' && value.error
              ? value.error
              : 'Не удалось подключиться к служебной LLM',
        };
      }
    } catch {
      feedback = { kind: 'error', text: 'Не удалось проверить подключение. Попробуйте ещё раз.' };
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
      const response = await fetch(`${base}/api/seo/settings/credentials`, { method: 'DELETE' });
      apply(await publicState(response));
      await invalidateAll();
      feedback = {
        kind: 'notice',
        text: 'Ключ удалён, значения возвращены к переменным окружения',
      };
    } catch {
      feedback = { kind: 'error', text: 'Не удалось сбросить ключ. Попробуйте ещё раз.' };
    } finally {
      busy = false;
    }
  }
</script>

<h3 class="text-base font-semibold tracking-tight text-ink">Служебная LLM</h3>
<p class="mt-1.5 text-xs leading-5 text-muted">
  Для генерации описания, промптов и конкурентов используется встроенный веб-поиск DeepSeek. Укажите
  служебную модель DeepSeek и адрес api.deepseek.com. Эта же модель оценивает тональность ответов.
</p>

{#if loadError}
  <p
    role="alert"
    class="mt-2.5 rounded-lg border border-danger/30 bg-danger-soft px-3 py-2 text-xs leading-5 text-danger"
  >
    {loadError}
  </p>
{/if}

<article class="mt-1.5 rounded-lg border border-line bg-panel" aria-labelledby="seo-settings-title">
  <div class="border-b border-line px-3 py-1.5">
    <h4 id="seo-settings-title" class="text-[13px] font-semibold text-ink">Подключение</h4>
  </div>
  <form class="space-y-3 px-3 py-3" onsubmit={save}>
    <div>
      <label for="seo-endpoint" class={label}>Адрес (OpenAI Chat Completions)</label>
      <input
        id="seo-endpoint"
        type="text"
        class={field}
        bind:value={endpoint}
        disabled={busy || !current || !!loadError}
        placeholder="https://api.example.com/v1/chat/completions"
      />
      <p class={hint}>
        Удалённый адрес должен использовать HTTPS; HTTP разрешён только для loopback. Пустое поле
        оставляет сохранённый адрес без изменений.
      </p>
    </div>

    <div>
      <label for="seo-model" class={label}>Модель</label>
      <input
        id="seo-model"
        type="text"
        class={field}
        bind:value={model}
        disabled={busy || !current || !!loadError}
        placeholder="Название модели"
      />
      <p class={hint}>Пустое поле оставляет сохранённую модель без изменений.</p>
    </div>

    <div>
      <label for="seo-api-key" class={label}>Новый API-ключ</label>
      <input
        id="seo-api-key"
        type="password"
        autocomplete="new-password"
        class={field}
        bind:value={apiKey}
        disabled={busy || !current || !!loadError}
        placeholder="Введите новый ключ"
      />
      <p class={hint}>
        Пустое поле оставляет сохранённый ключ без изменений. Ключ не показывается после сохранения
        и никогда не возвращается на клиент.
      </p>
    </div>

    {#if current}
      <div
        class="rounded-lg bg-canvas px-4 py-3 text-xs leading-5 text-muted"
        aria-label="Состояние подключения"
      >
        <p class="font-semibold text-ink">
          {current.has_api_key && current.endpoint && current.model
            ? 'Подключение настроено'
            : 'Для работы нужны адрес, модель и API-ключ'}
        </p>
        <p>
          Ключ {current.has_api_key ? 'задан' : 'не задан'} — {sourceLabel(current.api_key_source)}
        </p>
        <p>Адрес: {sourceLabel(current.endpoint_source)}</p>
        <p>Модель: {sourceLabel(current.model_source)}</p>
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
      <div class="flex flex-wrap items-center gap-2">
        <button
          type="button"
          class="min-h-9 rounded-lg border border-line px-4 text-xs font-semibold text-ink hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50"
          disabled={busy || !current || !!loadError}
          onclick={testConnection}>Проверить подключение</button
        >
        <button
          type="button"
          class="min-h-9 rounded-lg px-3 text-xs font-semibold text-danger hover:bg-danger-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-danger disabled:opacity-50"
          disabled={busy || !current || !!loadError}
          onclick={resetCredentials}>Сбросить учётные данные</button
        >
      </div>
      <button
        type="submit"
        class="min-h-9 rounded-lg bg-accent px-3 py-2 text-sm font-semibold text-on-accent hover:bg-accent-dark focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-60"
        disabled={busy || !current || !!loadError}
        >{busy ? 'Сохраняем…' : 'Сохранить настройки'}</button
      >
    </div>
  </form>
</article>
