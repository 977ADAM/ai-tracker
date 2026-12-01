<script lang="ts">
  import { measurementDate } from '$lib/measurement-date';
  import { isActiveMeasurement, measurementLabels, percent } from '$lib/project-client';
  import type { Measurement } from '$lib/project-types';
  import Badge from '$lib/ui/Badge.svelte';
  import Button from '$lib/ui/Button.svelte';

  let {
    history,
    selectedId,
    hasMore = false,
    busy = false,
    loading = false,
    onChoose,
    onDelete,
    onMore,
  }: {
    history: Measurement[];
    selectedId: string | null;
    hasMore?: boolean;
    busy?: boolean;
    loading?: boolean;
    onChoose: (measurement: Measurement) => void;
    onDelete: (id: string) => void;
    onMore: () => void;
  } = $props();
</script>

<aside class="min-w-0 rounded-lg border border-line bg-panel" aria-label="История замеров">
  <div class="flex items-center justify-between gap-2 border-b border-line px-3 py-3">
    <h2 class="text-sm font-semibold text-ink">История замеров</h2>
    <span class="text-xs text-muted" title="Загружено замеров"
      >{history.length}{hasMore ? '+' : ''}</span
    >
  </div>
  {#if history.length}
    <ul class="max-h-80 divide-y divide-line overflow-y-auto xl:max-h-[65vh]">
      {#each history as m (m.id)}
        <li class="flex items-center gap-1 p-2" class:bg-accent-soft={selectedId === m.id}>
          <button
            type="button"
            class="min-w-0 flex-1 rounded-md p-1.5 text-left hover:bg-subtle focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50"
            aria-pressed={selectedId === m.id}
            disabled={busy}
            onclick={() => onChoose(m)}
          >
            <time class="block text-xs text-muted" datetime={m.created_at}
              >{measurementDate(m.created_at)} МСК</time
            >
            <span class="mt-1.5 flex flex-wrap items-center justify-between gap-1">
              <Badge
                tone={m.status === 'completed'
                  ? 'success'
                  : isActiveMeasurement(m.status)
                    ? 'info'
                    : 'warning'}
              >
                {measurementLabels[m.status] ?? m.status}
              </Badge>
              <span class="text-sm font-semibold text-ink tabular-nums"
                >{percent(m.aggregates.visibility)}</span
              >
            </span>
          </button>
          {#if !isActiveMeasurement(m.status)}
            <Button
              size="sm"
              variant="ghost"
              aria-label="Удалить замер"
              title="Удалить замер"
              disabled={busy}
              onclick={() => onDelete(m.id)}
            >
              <span aria-hidden="true">×</span>
            </Button>
          {/if}
        </li>
      {/each}
    </ul>
  {:else}
    <p class="p-3 text-sm text-muted">Замеров пока нет.</p>
  {/if}
  {#if hasMore}
    <div class="border-t border-line p-2">
      <Button size="sm" class="w-full" disabled={busy} {loading} onclick={onMore}
        >Показать ещё</Button
      >
    </div>
  {/if}
</aside>
