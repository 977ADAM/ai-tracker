<script lang="ts">
  import { executionActive, executionLabel, utcTime } from '$lib/prompt-execution-view';
  import ExecutionPolling from './ExecutionPolling.svelte';
  import type { ExecutionSummary } from '$lib/server/prompt-executions-api';
  let {
    items,
    cursor,
    root,
    projectRoot,
  }: { items: ExecutionSummary[]; cursor: string | null; root: string; projectRoot: string } =
    $props();
</script>

<section class="rounded-lg border border-line bg-panel p-4">
  <div class="flex flex-wrap items-center justify-between gap-2">
    <h2 class="font-semibold">История выполнений</h2>
    <a href={root} class="text-sm text-accent">Обновить / первая страница</a>
  </div>
  <ExecutionPolling active={items.some((item) => executionActive(item.status))} />
  {#if !items.length}<p class="mt-3 text-sm text-muted">Выполнений пока нет.</p>{/if}
  {#each items as item (item.id)}
    <div
      class="flex flex-wrap items-center justify-between gap-3 border-b border-line py-3 last:border-0"
    >
      <div class="min-w-0 flex-1">
        <a class="font-medium break-words text-accent" href={`${projectRoot}/executions/${item.id}`}
          >{item.text}</a
        >
        <p class="text-xs text-muted">
          Версия {item.prompt_revision} · {utcTime(item.created_at)}{item.legacy_imported
            ? ' · Импортировано'
            : ''}
        </p>
      </div>
      <span class="text-sm">{executionLabel(item.status)}</span>
    </div>
  {/each}
  {#if cursor}<a
      class="mt-3 inline-block text-sm text-accent"
      href={`${root}?cursor=${encodeURIComponent(cursor)}`}>Следующая страница →</a
    >{/if}
</section>
