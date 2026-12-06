<script lang="ts">
  import { base } from '$app/paths';
  import { onMount } from 'svelte';
  const FOCUSABLE = 'button:not([disabled]), [tabindex]:not([tabindex="-1"])';

  type Config = { directory: string; exists: boolean; content: string | null };

  let {
    open,
    onclose,
    panel = $bindable(null),
  }: {
    open: boolean;
    onclose: () => void;
    panel?: HTMLDivElement | null;
  } = $props();

  let config = $state<Config | null>(null);
  let error = $state('');
  let busy = $state(false);

  async function load(isCurrent: () => boolean) {
    busy = true;
    error = '';
    config = null;
    try {
      const response = await fetch(`${base}/api/v1/config`);
      const value: unknown = await response.json().catch(() => {
        throw new Error('Некорректный ответ сервиса');
      });
      if (!isCurrent()) return;
      if (!response.ok) {
        const detail =
          value &&
          typeof value === 'object' &&
          'detail' in value &&
          typeof value.detail === 'string'
            ? value.detail
            : 'Не удалось прочитать конфигурацию';
        throw new Error(detail);
      }
      if (
        !value ||
        typeof value !== 'object' ||
        !('directory' in value) ||
        typeof value.directory !== 'string'
      ) {
        throw new Error('Некорректный ответ сервиса');
      }
      const loaded = value as Config;
      config = {
        directory: loaded.directory,
        exists: loaded.exists === true,
        content: typeof loaded.content === 'string' ? loaded.content : null,
      };
    } catch (cause) {
      if (!isCurrent()) return;
      config = null;
      error = cause instanceof Error ? cause.message : 'Не удалось прочитать конфигурацию';
    } finally {
      if (isCurrent()) busy = false;
    }
  }

  onMount(() =>
    $effect.root(() => {
      $effect(() => {
        if (!open) return;
        let current = true;
        void load(() => current);
        return () => {
          current = false;
        };
      });
    }),
  );

  $effect(() => {
    if (!open || !panel) return;
    panel.querySelector<HTMLElement>(FOCUSABLE)?.focus();
  });
</script>

{#if open}
  <div
    class="fixed inset-0 z-[60] bg-black/50"
    data-config-backdrop
    onclick={onclose}
    aria-hidden="true"
  ></div>
  <div class="pointer-events-none fixed inset-0 z-[70] flex items-center justify-center p-2 sm:p-4">
    <div
      id="config"
      class="pointer-events-auto flex h-full max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-line bg-panel text-ink shadow-xl"
      role="dialog"
      aria-modal="true"
      aria-labelledby="config-title"
      bind:this={panel}
    >
      <div class="flex items-start justify-between gap-2 border-b border-line px-4 py-3">
        <div class="min-w-0">
          <h2 id="config-title" class="text-lg font-semibold tracking-tight">Конфигурация</h2>
          {#if config}
            <p class="mt-1 font-mono text-xs leading-5 break-all text-muted">
              {config.directory}
            </p>
          {/if}
        </div>
        <button
          type="button"
          class="grid size-8 shrink-0 place-items-center rounded-lg text-muted transition hover:bg-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          onclick={onclose}
          aria-label="Закрыть конфигурацию"
        >
          <svg
            viewBox="0 0 20 20"
            fill="none"
            stroke="currentColor"
            stroke-width="1.6"
            class="size-4"
            aria-hidden="true"
          >
            <path d="M5.5 5.5l9 9m0-9l-9 9" stroke-linecap="round" />
          </svg>
        </button>
      </div>
      <div class="min-h-0 flex-1 overflow-auto p-4 sm:p-6">
        {#if error}
          <p
            role="alert"
            class="rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-xs leading-5 text-danger"
          >
            {error}
          </p>
        {:else if busy || !config}
          <p class="text-xs text-muted">Читаем настройки…</p>
        {:else if config.exists && config.content !== null}
          <p class="mb-1.5 text-xs leading-5 text-muted">
            Провайдеры, поисковая система и служебная LLM в одном документе. Ключи API в файлы не
            записываются: они лежат в системном хранилище ключей.
          </p>
          <pre
            class="overflow-x-auto rounded-md border border-line bg-canvas p-3 text-xs leading-5 whitespace-pre-wrap text-ink">{config.content}</pre>
        {:else}
          <p class="text-xs leading-5 text-muted">
            Настройки ещё не сохранены. Документ появится после первого сохранения провайдера,
            поисковой системы или служебной LLM.
          </p>
        {/if}
      </div>
    </div>
  </div>
{/if}
