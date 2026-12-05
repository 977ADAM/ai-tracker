<script lang="ts">
  import type { SettingsProvider } from '$lib/types';
  import {
    configuredConnectionIds,
    PROJECT_PROVIDER_LIMIT,
    unavailableConnectionIds,
  } from '$lib/project-providers';
  import Badge from '$lib/ui/Badge.svelte';
  import ProviderLogo from './ProviderLogo.svelte';

  let {
    providers,
    ids = $bindable(),
    disabled = false,
    loadError = '',
    bulk = false,
  }: {
    providers: SettingsProvider[];
    ids: string[];
    disabled?: boolean;
    loadError?: string;
    bulk?: boolean;
  } = $props();

  const unavailable = $derived(loadError ? [] : unavailableConnectionIds(ids, providers));
  const configured = $derived(configuredConnectionIds(providers));
  const capacity = $derived(Math.max(0, PROJECT_PROVIDER_LIMIT - unavailable.length));
  const allSelected = $derived(
    capacity > 0 &&
      configured.length > 0 &&
      ids.length - unavailable.length === Math.min(capacity, configured.length),
  );

  function setSelected(id: string, checked: boolean) {
    if (!checked) ids = ids.filter((selected) => selected !== id);
    else if (!ids.includes(id) && ids.length < PROJECT_PROVIDER_LIMIT) ids = [...ids, id];
  }

  function selectAll() {
    // Bulk selection must not silently remove unavailable connections.
    ids = allSelected ? [...unavailable] : [...unavailable, ...configured.slice(0, capacity)];
  }
</script>

{#if loadError}
  <p role="status" class="mt-3 rounded-lg bg-warning-soft p-3 text-sm text-warning">{loadError}</p>
{:else}
  {#if providers.some((provider) => !provider.configured)}
    <p class="mt-2 text-sm text-muted">
      Для неподключённых нейросетей настройте API-ключ в глобальных настройках → Модели.
    </p>
  {/if}

  {#if bulk}
    <label class="mt-3 inline-flex items-center gap-2 text-sm">
      <input
        type="checkbox"
        aria-label="Выбрать все нейросети"
        checked={allSelected}
        disabled={disabled || !configured.length || !capacity}
        onchange={selectAll}
        class="accent-accent"
      />
      {configured.length > capacity
        ? `Все доступные (до ${PROJECT_PROVIDER_LIMIT})`
        : 'Все подключённые'}
    </label>
  {/if}

  <div class="mt-3 grid gap-2 sm:grid-cols-2">
    {#each providers as provider (provider.id)}
      {@const id = provider.connection_id}
      <label
        class="flex min-w-0 items-center gap-3 rounded-lg border border-line bg-panel p-3 text-sm"
      >
        <input
          type="checkbox"
          aria-label={provider.name}
          checked={id !== null && ids.includes(id)}
          disabled={disabled ||
            !provider.configured ||
            !id ||
            (ids.length >= PROJECT_PROVIDER_LIMIT && !ids.includes(id))}
          onchange={(event) => {
            if (id) setSelected(id, event.currentTarget.checked);
          }}
          class="shrink-0 accent-accent"
        />
        <ProviderLogo id={provider.id} />
        <span class="min-w-0 flex-1">
          <span class="block font-medium break-words">{provider.name}</span>
          {#if provider.model_name}<span class="block text-xs break-all text-muted"
              >{provider.model_name}</span
            >{/if}
          {#if provider.configured}
            <span class="mt-1 block text-xs text-muted" title={provider.search_reason ?? undefined}>
              {provider.search_mode === 'always'
                ? 'Интернет-поиск всегда включён'
                : provider.web_search
                  ? 'Интернет-поиск включён'
                  : provider.search_mode === 'unsupported'
                    ? 'Интернет-поиск недоступен'
                    : 'Интернет-поиск выключен'}
            </span>
          {/if}
          <Badge class="mt-1" tone={provider.configured ? 'success' : 'neutral'}>
            {provider.configured ? 'Подключён' : 'Не подключён'}
          </Badge>
        </span>
      </label>
    {/each}
  </div>

  {#if unavailable.length}
    <div
      class="mt-3 space-y-2 rounded-lg border border-warning/30 bg-warning-soft p-3 text-sm text-warning"
    >
      <p role="status">
        В проекте есть недоступные подключения. Настройте нейросети заново и снимите выбор со старых
        подключений для запуска замеров.
      </p>
      {#each unavailable as id (id)}
        <label class="flex items-start gap-2">
          <input
            type="checkbox"
            checked
            {disabled}
            onchange={() => setSelected(id, false)}
            class="mt-1 shrink-0 accent-accent"
          />
          <span class="break-all">Недоступное подключение ({id})</span>
        </label>
      {/each}
    </div>
  {/if}
{/if}
