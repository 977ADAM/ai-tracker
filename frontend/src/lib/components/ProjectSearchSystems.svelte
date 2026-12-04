<script lang="ts">
  import type { YandexSearchSettings } from '$lib/types';

  let {
    settings = null,
    yandex = $bindable(false),
    depth = $bindable(10),
    disabled = false,
  }: {
    settings?: YandexSearchSettings | null;
    yandex?: boolean;
    depth?: number;
    disabled?: boolean;
  } = $props();
  const depths = [10, 20, 50, 100];
  let available = $derived(!!(settings?.enabled && settings.has_api_key && settings.folder_id));
</script>

<p class="text-sm text-muted">
  Выбор необязателен. Поиск выполняется по тем же промптам, что и замеры нейросетей.
</p>
<div class="mt-3 space-y-3">
  <div class="rounded-lg border border-line bg-panel p-4">
    <label class="flex items-center gap-3 text-sm font-medium">
      <input
        type="checkbox"
        aria-label="Яндекс"
        bind:checked={yandex}
        disabled={disabled || (!available && !yandex)}
        class="size-5 accent-accent"
      />
      Яндекс
    </label>
    <p class="mt-2 text-xs text-muted">
      {available
        ? 'API настроен и включён'
        : 'Настройте и включите API в глобальных настройках → Поисковые системы.'}
    </p>
    {#if yandex}
      {#if !available}
        <p class="mt-2 text-xs text-warning" role="status">
          Поиск недоступен. Снимите выбор или подключите API перед новым замером.
        </p>
      {/if}
      <label class="mt-3 block text-xs font-medium">
        Глубина выдачи
        <select
          bind:value={depth}
          disabled={disabled || !available}
          class="mt-2 block w-full rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink disabled:opacity-50"
        >
          {#each depths as n (n)}<option value={n}>ТОП-{n}</option>{/each}
        </select>
      </label>
    {/if}
  </div>
  {#each ['Google', 'Bing'] as engine (engine)}
    <div class="rounded-lg border border-line bg-subtle p-4 text-muted">
      <label class="flex items-center gap-3 text-sm font-medium">
        <input type="checkbox" aria-label={engine} disabled class="size-5 accent-accent" />
        {engine}
      </label>
      <p class="mt-2 text-xs">Официальный API для мониторинга выдачи пока не подключён.</p>
    </div>
  {/each}
</div>
