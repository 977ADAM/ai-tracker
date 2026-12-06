<script lang="ts">
  import { base, resolve } from '$app/paths';
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import PromptMentions from '$lib/components/PromptMentions.svelte';
  import BrandVisibility from '$lib/components/BrandVisibility.svelte';
  import ProjectFilters from '$lib/components/ProjectFilters.svelte';
  import { analyticsSearch } from '$lib/analytics-filters';
  import type { AnalyticsQuery } from '$lib/analytics-types';
  let { data } = $props();
  function applyFilters(query: AnalyticsQuery) {
    const search = analyticsSearch(page.url.search, query);
    const route = '/projects/[id]';
    const target = search ? (`${route}?${search.slice(1)}` as const) : route;
    void goto(resolve(target, { id: data.project.id }));
  }
</script>

<svelte:head><title>{data.project.name} · ИИ-трекинг</title></svelte:head>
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
    <ProjectNavigation projectId={data.project.id} />
  </header>
  {#key page.url.search}
    <ProjectFilters
      applied={data.filters}
      options={data.options}
      error={data.filterError}
      onApply={applyFilters}
    />
  {/key}
  <div class="mt-4 grid gap-4 sm:grid-cols-2">
    <PromptMentions mentions={data.mentions} measurementCount={data.measurementCount} />
    <BrandVisibility visibility={data.visibility} measurementCount={data.measurementCount} />
  </div>
</main>
