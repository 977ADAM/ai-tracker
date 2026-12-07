<script lang="ts">
  import { base } from '$app/paths';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import ExecutionPolling from '$lib/components/ExecutionPolling.svelte';
  import { executionActive, executionLabel, utcTime } from '$lib/prompt-execution-view';
  let { data } = $props();
  let root = $derived(`${base}/projects/${encodeURIComponent(data.project.id)}`);
</script>

<svelte:head><title>{data.project.name} · Групповые запуски</title></svelte:head>
<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <header class="rounded-lg border border-line bg-panel p-4">
    <a class="text-sm text-accent" href={root}>{data.project.name}</a>
    <h1 class="mt-2 text-2xl font-semibold">Групповые запуски</h1>
    <ProjectNavigation projectId={data.project.id} current="batches" />
  </header>
  <section class="space-y-3 rounded-lg border border-line bg-panel p-4">
    <div class="flex flex-wrap justify-between gap-2">
      <h2 class="font-semibold">История запусков</h2>
      <a href={`${root}/prompts`} class="text-sm text-accent">Запустить промпты</a>
    </div>
    <ExecutionPolling active={data.history.items.some((item) => executionActive(item.status))} />
    {#each data.history.items as item (item.id)}
      <div
        class="flex flex-wrap items-center justify-between gap-2 border-b border-line py-3 last:border-0"
      >
        <div>
          <a class="font-medium text-accent" href={`${root}/batches/${item.id}`}
            >{utcTime(item.created_at)}</a
          >
          <p class="text-xs text-muted">
            {item.trigger_type}{item.legacy_imported ? ' · Импортировано' : ''}
          </p>
        </div>
        <span class="text-sm">{executionLabel(item.status)}</span>
      </div>
    {:else}<p class="text-sm text-muted">Групповых запусков пока нет.</p>{/each}
    {#if data.history.cursor}<a
        class="text-sm text-accent"
        href={`${root}/batches?cursor=${encodeURIComponent(data.history.cursor)}`}
        >Следующая страница →</a
      >{/if}
    <a class="text-sm text-accent" href={`${root}/batches`}>Первая страница</a>
  </section>
</main>
