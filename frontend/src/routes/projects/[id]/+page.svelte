<script lang="ts">
  import { base, resolve } from '$app/paths';
  import { goto, invalidateAll } from '$app/navigation';
  import { page } from '$app/state';
  import PromptDashboard from '$lib/components/PromptDashboard.svelte';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import PromptMentions from '$lib/components/PromptMentions.svelte';
  import ProjectVisibilityTimeline from '$lib/components/ProjectVisibilityTimeline.svelte';
  import MetricCard from '$lib/components/MetricCard.svelte';
  import ProjectFilters from '$lib/components/ProjectFilters.svelte';
  import { analyticsSearch } from '$lib/analytics-filters';
  import type { AnalyticsQuery } from '$lib/analytics-types';
  let { data } = $props();
  let navigationError = $state('');
  let chartHidden = $state(false);
  function applyFilters(query: AnalyticsQuery) {
    navigationError = '';
    const search = analyticsSearch(page.url.search, query);
    const route = '/projects/[id]';
    const target = search ? (`${route}?${search.slice(1)}` as const) : route;
    void goto(resolve(target, { id: data.project.id }), { keepFocus: true, noScroll: true }).catch(() => { navigationError = 'Не удалось применить фильтры. Повторите попытку.'; });
  }
</script>

<svelte:head><title>{data.project.name} · ИИ-трекинг</title></svelte:head>
{#if data.prompt}
  <PromptDashboard project={data.project} {...data.prompt}/>
{:else}
<main class="mx-auto max-w-[1920px] px-4 py-5 sm:px-6">
  <nav aria-label="Хлебные крошки" class="mb-3 flex min-w-0 items-center gap-2 text-xs text-muted">
    <a href={`${base}/`} aria-label="Главная" class="hover:text-accent">⌂</a><span
      aria-hidden="true">›</span
    ><a href={`${base}/`} aria-label="Проекты" class="shrink-0 hover:text-accent">Проекты</a><span
      aria-hidden="true">›</span
    ><span aria-current="page" class="truncate text-muted">{data.project.name}</span>
  </nav>
  <header class="rounded-lg border border-line bg-panel px-4 py-4 sm:px-5">
    <h1 class="min-w-0 text-2xl font-semibold tracking-tight break-words text-ink">
      {data.project.name}
    </h1>
    <ProjectNavigation projectId={data.project.id} filterSearch={page.url.search} />
  </header>
  {#if navigationError}<p role="alert" class="mt-3 text-sm text-danger">{navigationError}</p>{/if}
  {#key page.url.search}
    <div class="mt-4">
      <ProjectFilters applied={data.filters}
        series={data.options.series} models={data.options.models} prompts={data.options.prompts}
        optionsLoading={false} optionsError={data.filterError || data.options.error}
        onApply={applyFilters} onRetry={() => { void invalidateAll(); }}>
        {#snippet actions()}
          <button type="button" disabled={!data.reportLoaded} aria-pressed={chartHidden}
            aria-controls={data.reportLoaded ? 'project-visibility-timeline' : undefined}
            onclick={() => chartHidden = !chartHidden}
            class="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-lg px-2 text-sm font-medium text-accent hover:bg-hover focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50">
            <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" class="size-5"><path d="M3 3v18h18M7 16v-5M12 16V6M17 16v-8"/></svg>
            {chartHidden ? 'Показать график' : 'Скрыть график'}
          </button>
        {/snippet}
      </ProjectFilters>
    </div>
  {/key}
  {#if data.reportLoaded && data.mentions}
    {#if data.comparisonError}<p role="status" class="mt-3 text-sm text-muted">{data.comparisonError}</p>{/if}
    <div class="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="Ключевые показатели проекта">
      {#each data.kpis as metric (metric.label)}
        <MetricCard {metric} />
      {/each}
    </div>
    {#if data.measurementCount === 0}
      <p class="mt-3 text-sm text-muted">За выбранный период нет подходящих замеров.</p>
    {/if}
    {#if data.visibilityHistory}
      <div class="mt-4" hidden={chartHidden}>
        {#key data.visibilityHistory}
          <ProjectVisibilityTimeline history={data.visibilityHistory} hidden={chartHidden} />
        {/key}
      </div>
    {/if}
    <div class="mt-4"><PromptMentions mentions={data.mentions} measurementCount={data.measurementCount} /></div>
  {:else}
    <p role="alert" class="mt-4 text-sm text-danger">Не удалось загрузить показатели проекта.</p>
  {/if}
</main>

{/if}
