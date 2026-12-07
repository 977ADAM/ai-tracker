<script lang="ts">
  import { base, resolve } from '$app/paths';
  import { goto, invalidateAll } from '$app/navigation';
  import { page } from '$app/state';
  import AnalyticsFilters from './AnalyticsFilters.svelte';
  import MetricCard from './MetricCard.svelte';
  import ProjectVisibilityTimeline from './ProjectVisibilityTimeline.svelte';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import PromptAnalyticsDetails from './PromptAnalyticsDetails.svelte';
  import { promptKpis, promptVisibilityHistory, promptSearch } from '$lib/prompt-dashboard';
  import type { AnalyticsQuery } from '$lib/analytics-types';
  import type { PromptDashboardReport, PromptDetailsReport } from '$lib/prompt-analytics-types';
  let {
    project,
    filters,
    dashboard,
    details,
    filterError,
    detailsError,
    seriesRemoved,
    detailed = false,
  }: {
    project: { id: string; name: string };
    filters: AnalyticsQuery;
    dashboard: PromptDashboardReport | null;
    details: PromptDetailsReport | null;
    filterError: string;
    detailsError: string;
    seriesRemoved: boolean;
    detailed?: boolean;
  } = $props();
  let hidden = $state(false);
  let navigationError = $state('');
  let kpis = $derived(dashboard ? promptKpis(dashboard) : []);
  let history = $derived(dashboard ? promptVisibilityHistory(dashboard) : null);
  let root = $derived(`${base}/projects/${encodeURIComponent(project.id)}`);
  let filterSearch = $derived(promptSearch('', filters));
  let exportRoot = $derived(
    `${base}/api/v1/projects/${encodeURIComponent(project.id)}/analytics/prompt-export${filterSearch}`,
  );
  function apply(query: AnalyticsQuery) {
    navigationError = '';
    const route = detailed ? '/projects/[id]/analytics' : '/projects/[id]';
    const search = promptSearch(page.url.search, query);
    const target = search ? (`${route}?${search.slice(1)}` as const) : route;
    void goto(resolve(target, { id: encodeURIComponent(project.id) }), {
      keepFocus: true,
      noScroll: true,
    }).catch(() => (navigationError = 'Не удалось применить фильтры.'));
  }
  const warningLabels: Record<string, string> = {
    legacy_measurement_date_used:
      'Для импортированных ответов используется дата исторического замера, а не точная дата ответа.',
    no_terminal_results: 'Нет завершённых результатов за выбранный период.',
    search_ignores_model_filters: 'Поисковая выдача не ограничена выбранными моделями LLM.',
    mixed_prompt_revisions_or_contexts:
      'В выборке есть разные версии промптов или настройки определения бренда.',
  };
  let warnings = $derived([
    ...new Set([...(dashboard?.warnings ?? []), ...(details?.warnings ?? [])]),
  ]);
</script>

<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <header class="rounded-lg border border-line bg-panel px-4 py-4 sm:px-5">
    <a class="text-xs text-muted hover:text-accent" href={`${base}/`}>Проекты</a>
    <h1 class="mt-2 text-2xl font-semibold text-ink">
      {project.name}{detailed ? ' — аналитика' : ''}
    </h1>
    {#if detailed}<a class="text-sm text-accent" href={`${root}${filterSearch}`}>К обзору проекта</a
      >{/if}
    <ProjectNavigation
      projectId={project.id}
      {filterSearch}
      current={detailed ? 'analytics' : undefined}
    />
  </header>
  {#if seriesRemoved}<p role="status" class="text-sm text-muted">
      Фильтр старой серии замеров не применяется к аналитике промптов.
    </p>{/if}
  {#if navigationError}<p role="alert" class="text-sm text-danger">{navigationError}</p>{/if}
  {#key page.url.search}
    <AnalyticsFilters
      label={detailed ? 'Фильтры аналитики' : 'Фильтры главного экрана'}
      applied={filters}
      series={[]}
      models={[]}
      prompts={[]}
      promptMode
      promptOptionsData={dashboard?.options}
      optionsLoading={false}
      optionsError={filterError}
      onApply={apply}
      onRetry={() => {
        void invalidateAll();
      }}
    >
      {#snippet actions()}
        <button
          type="button"
          disabled={!dashboard}
          aria-pressed={hidden}
          onclick={() => (hidden = !hidden)}
          class="min-h-11 rounded-lg px-2 text-sm font-medium text-accent hover:bg-hover disabled:opacity-50"
          >{hidden ? 'Показать график' : 'Скрыть график'}</button
        >
      {/snippet}
    </AnalyticsFilters>
  {/key}
  {#if dashboard && history}
    <p class="text-sm text-muted">
      Выполнено промптов: {dashboard.metrics.executed_prompts} · выполнений: {dashboard.metrics
        .executions} · успешных ответов: {dashboard.metrics.successful_answers}
    </p>
    <div class="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label="Ключевые показатели проекта">
      {#each kpis as metric (metric.label)}<MetricCard {metric} />{/each}
    </div>
    {#each warnings as warning (warning)}<p class="text-xs text-muted" role="status">
        {warningLabels[warning] ?? warning}
      </p>{/each}
    <div {hidden}>
      {#key history}<ProjectVisibilityTimeline {history} {hidden} daily />{/key}
    </div>
    {#if detailed}
      {#if details}<PromptAnalyticsDetails report={details} />{:else}<p
          role="alert"
          class="text-sm text-danger"
        >
          {detailsError || 'Детализация недоступна.'}
        </p>{/if}
      {#if details}<section class="rounded-lg border border-line bg-panel p-4">
          <h2 class="text-lg font-semibold text-ink">Экспорт аналитики</h2>
          <p class="mt-1 text-xs text-muted">
            Детализация по применённым фильтрам. Отчёт рассчитывается заново; динамика и сравнение
            периодов не входят в экспорт.
          </p>
          <div class="mt-3 flex gap-3">
            <a
              class="rounded-md border border-line px-3 py-2 text-sm text-accent"
              href={`${exportRoot}&format=csv`}
              download>Скачать CSV</a
            ><a
              class="rounded-md border border-line px-3 py-2 text-sm text-accent"
              href={`${exportRoot}&format=xlsx`}
              download>Скачать XLSX</a
            >
          </div>
        </section>{/if}
    {/if}
  {:else}<p role="alert" class="text-sm text-danger">
      Не удалось загрузить показатели промптов.
    </p>{/if}
</main>
