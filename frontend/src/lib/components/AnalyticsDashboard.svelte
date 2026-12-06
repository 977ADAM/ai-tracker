<script lang="ts">
  import { base } from '$app/paths';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import { onMount, untrack } from 'svelte';
  import Button from '$lib/ui/Button.svelte';
  import {
    getAnalyticsDashboard,
    getAnalyticsModels,
    getAnalyticsOverview,
    getAnalyticsPrompts,
    getAnalyticsSeries,
  } from '$lib/analytics-client';
  import { analyticsKpis, analyticsWarning } from '$lib/analytics-format';
  import { analyticsSearch, optionsScope, parseAnalyticsQuery } from '$lib/analytics-filters';
  import { timelineQuery } from '$lib/analytics-timeline';
  import type {
    AnalyticsDashboardReport,
    AnalyticsModel,
    AnalyticsOverview,
    AnalyticsPrompt,
    AnalyticsQuery,
    AnalyticsSeriesItem,
  } from '$lib/analytics-types';
  import type { Project } from '$lib/project-types';
  import AnalyticsTimeline from './AnalyticsTimeline.svelte';
  import AnalyticsSourcesSearch from './AnalyticsSourcesSearch.svelte';
  import AnalyticsPrompts from './AnalyticsPrompts.svelte';
  import AnalyticsExport from './AnalyticsExport.svelte';
  import AnalyticsFilters from './AnalyticsFilters.svelte';

  let {
    project,
    search = '',
    onSearch,
  }: {
    project: Pick<Project, 'id' | 'name' | 'brand'>;
    search?: string;
    onSearch?: (search: string) => void;
  } = $props();
  let localSearch = $state<string | null>(null);
  let currentSearch = $derived(onSearch ? search : (localSearch ?? search));
  let report = $state<AnalyticsOverview | null>(null);
  let bundle = $state<AnalyticsDashboardReport | undefined>(undefined);
  let loading = $state(true);
  let error = $state('');
  let series = $state<AnalyticsSeriesItem[]>([]);
  let models = $state<AnalyticsModel[]>([]);
  let prompts = $state<AnalyticsPrompt[]>([]);
  let optionsLoading = $state(true);
  let optionsError = $state('');
  let revision = $state(0);
  let formRevision = $state(0);
  let parsed = $derived.by(() => {
    try {
      return { query: parseAnalyticsQuery(currentSearch), error: '' };
    } catch (e) {
      return { query: {}, error: e instanceof Error ? e.message : 'Некорректная ссылка' };
    }
  });
  let cards = $derived(report ? analyticsKpis(report) : []);
  // Completeness filtering is gone from the UI: analytics always counts every measurement.
  let requestQuery = $derived({ ...parsed.query, complete_only: false });

  function load() {
    revision += 1;
  }

  function apply(query: AnalyticsQuery) {
    const next = analyticsSearch(currentSearch, query);
    if (next === currentSearch) {
      formRevision += 1;
      load();
    } else if (onSearch) onSearch(next);
    else localSearch = next;
  }

  async function loadOptions(id: string, query: AnalyticsQuery, signal: AbortSignal) {
    try {
      const [modelReport, promptReport] = await Promise.all([
        getAnalyticsModels(id, optionsScope(query), signal),
        getAnalyticsPrompts(id, optionsScope(query), signal),
      ]);
      if (signal.aborted) return;
      if (
        modelReport.series_key !== promptReport.series_key ||
        (query.series_key !== undefined && modelReport.series_key !== query.series_key) ||
        [modelReport, promptReport].some(
          (item) =>
            (query.start_date !== undefined && item.period.start_date !== query.start_date) ||
            (query.end_date !== undefined && item.period.end_date !== query.end_date) ||
            item.filters.complete_only !== (query.complete_only ?? true) ||
            item.filters.model_key !== null ||
            item.filters.connection_id !== null ||
            item.filters.group !== null ||
            item.filters.category !== null,
        )
      )
        throw new Error('Серия изменилась. Обновите варианты фильтров.');
      models = modelReport.models;
      prompts = promptReport.prompts;
    } catch (e) {
      if (!signal.aborted)
        optionsError = e instanceof Error ? e.message : 'Не удалось загрузить варианты фильтров';
    }
  }

  async function loadReport(
    id: string,
    query: AnalyticsQuery,
    invalid: string,
    signal: AbortSignal,
  ) {
    loading = true;
    error = '';
    report = null;
    bundle = undefined;
    series = [];
    models = [];
    prompts = [];
    optionsLoading = true;
    optionsError = '';
    if (!invalid) {
      try {
        const result = await getAnalyticsDashboard(id, query, signal);
        if (signal.aborted) return;
        if (result) {
          bundle = result;
          report = result;
          series = result.series;
          models = result.option_models;
          prompts = result.option_prompts;
          optionsError = result.option_error ?? '';
          loading = false;
          optionsLoading = false;
          return;
        }
      } catch (e) {
        if (!signal.aborted) {
          error = e instanceof Error ? e.message : 'Не удалось загрузить аналитику';
          loading = false;
          optionsLoading = false;
        }
        return;
      }
    }
    // Series are independent of the selected date range. A failure must not hide KPIs.
    const seriesTask = getAnalyticsSeries(id, signal)
      .then((result) => {
        if (!signal.aborted) series = result.items;
      })
      .catch((e: unknown) => {
        if (!signal.aborted)
          optionsError = e instanceof Error ? e.message : 'Не удалось загрузить серии';
      });
    let scope = query;
    try {
      if (invalid) throw new Error(invalid);
      const result = await getAnalyticsOverview(id, query, signal);
      if (signal.aborted) return;
      report = result;
      scope = timelineQuery(result);
    } catch (e) {
      if (!signal.aborted)
        error = e instanceof Error ? e.message : 'Не удалось загрузить аналитику';
    } finally {
      if (!signal.aborted) loading = false;
    }
    if (signal.aborted) return;
    await Promise.all([seriesTask, ...(invalid ? [] : [loadOptions(id, scope, signal)])]);
    if (!signal.aborted) optionsLoading = false;
  }

  onMount(() =>
    $effect.root(() => {
      $effect(() => {
        const id = project.id;
        const { error: invalid } = parsed;
        const query = requestQuery;
        // Refresh and URL navigation both invalidate the previous request generation.
        void revision;
        const controller = new AbortController();
        untrack(() => {
          void loadReport(id, query, invalid, controller.signal);
        });
        return () => controller.abort();
      });
    }),
  );
</script>

<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <nav aria-label="Хлебные крошки" class="mb-3 flex min-w-0 items-center gap-2 text-xs text-muted">
    <a href={`${base}/`} class="shrink-0 hover:text-accent">Трекер ИИ</a>
    <span aria-hidden="true">›</span>
    <a href={`${base}/projects/${project.id}`} class="truncate hover:text-accent">{project.name}</a>
    <span aria-hidden="true">›</span>
    <span aria-current="page" class="shrink-0 text-muted">Аналитика</span>
  </nav>

  <header class="rounded-lg border border-line bg-panel px-4 py-4 sm:px-5">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div class="min-w-0 flex-[1_1_280px]">
        <h1 class="text-2xl font-semibold tracking-tight text-ink">Аналитика проекта</h1>
        <p class="mt-2 text-sm break-words text-muted">{project.name} · Бренд: «{project.brand}»</p>
      </div>
      <Button variant="primary" {loading} onclick={load}>Обновить отчёт</Button>
    </div>
    <ProjectNavigation projectId={project.id} current="analytics" />
  </header>

  {#key `${currentSearch}:${formRevision}`}
    <AnalyticsFilters
      applied={{ ...parsed.query, complete_only: false }}
      {series}
      {models}
      {prompts}
      {optionsLoading}
      {optionsError}
      onApply={apply}
      onRetry={load}
    />
  {/key}

  <section aria-label="Отчёт аналитики" aria-busy={loading} class="space-y-4">
    {#if loading}
      <p role="status" class="rounded-xl border border-line bg-panel p-4 text-sm text-muted">
        Загрузка аналитики…
      </p>
    {:else if error}
      <div class="rounded-xl border border-line bg-panel p-4">
        <p role="alert" class="text-sm text-danger">{error}</p>
        <button
          type="button"
          onclick={load}
          class="mt-3 rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
          >Повторить запрос</button
        >
      </div>
    {:else if report}
      <section aria-label="Параметры отчёта" class="rounded-lg border border-line bg-panel p-4">
        <h2 class="text-sm font-semibold">Период отчёта</h2>
        <p class="mt-1 text-sm text-ink">
          {report.period.start_date} — {report.period.end_date}, {report.period.timezone}
        </p>
        <p class="mt-1 text-xs text-muted">
          {report.series_key ? `Серия: ${report.series_key.slice(0, 12)}` : 'Нет выбранной серии'} ·
          {report.filters.complete_only
            ? 'Только полные замеры'
            : 'Все завершённые и неполные замеры'}. Включено: {report.measurements.included} из {report
            .measurements.total}. Исключено: {report.measurements.excluded}.
        </p>
      </section>
      {#if report.measurements.included > 0}
        <nav
          aria-label="Разделы отчёта"
          class="flex flex-wrap gap-1 rounded-lg border border-line bg-panel p-2"
        >
          {#each [['analytics-kpis', 'Показатели'], ['analytics-timeline', 'Динамика'], ['analytics-competitors', 'Конкуренты'], ['analytics-prompts', 'Промпты'], ['analytics-sources', 'Источники'], ['analytics-search', 'Яндекс'], ['analytics-export', 'Экспорт']] as [id, label] (id)}
            <a
              href={`#${id}`}
              class="rounded-md px-3 py-1.5 text-sm font-medium text-muted hover:bg-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-accent"
              >{label}</a
            >
          {/each}
        </nav>
      {/if}
      {#if report.warnings.length}
        <section
          aria-label="Предупреждения аналитики"
          class="rounded-xl border border-warning/30 bg-warning-soft p-4 text-sm text-warning"
        >
          <h2 class="font-semibold">Особенности отчёта</h2>
          <ul class="mt-1 list-disc space-y-1 pl-5">
            {#each report.warnings as warning, index (index)}
              <li>{analyticsWarning(warning)}</li>
            {/each}
          </ul>
        </section>
      {/if}
      {#if report.measurements.included === 0}
        <div class="rounded-xl border border-line bg-panel p-6 text-center">
          <h2 class="font-semibold">Нет данных для аналитики</h2>
          <p class="mt-2 text-sm text-muted">
            Нет замеров, соответствующих выбранным фильтрам. Измените фильтры или перейдите к
            истории замеров.
          </p>
          <a
            href={`${base}/projects/${project.id}/measurements`}
            class="mt-3 inline-block text-sm font-medium text-accent underline">К замерам</a
          >
        </div>
      {:else}
        {#if report.metrics.successful_answers === 0}
          <p role="status" class="text-sm text-muted">
            В выбранных замерах нет успешных ответов моделей.
          </p>
        {/if}
        <section
          id="analytics-kpis"
          aria-label="Ключевые показатели"
          class="grid scroll-mt-24 gap-3 sm:grid-cols-2 xl:grid-cols-4"
        >
          {#each cards as card, index (card.label)}
            <article
              class="min-w-0 rounded-lg border border-line bg-panel p-4"
              class:border-t-2={index === 0}
              class:border-t-accent={index === 0}
            >
              <h2 class="text-xs font-medium text-muted">{card.label}</h2>
              <p
                class={`mt-2 text-2xl font-semibold break-words tabular-nums ${index === 0 ? 'text-accent' : 'text-ink'}`}
              >
                {card.value}
              </p>
              <p class="mt-2 text-xs break-words text-muted">{card.detail}</p>
            </article>
          {/each}
        </section>
        <p class="text-xs text-muted">
          «—» означает отсутствие данных, а не ноль. Расходы — расчётная стоимость в USD, не счёт
          провайдера. Доля присутствия относится только к отслеживаемым брендам.
        </p>
        {#key report}
          <AnalyticsTimeline overview={report} showCompetitors initial={bundle} onReload={load} />
          <AnalyticsPrompts overview={report} initial={bundle} onReload={load} />
          <AnalyticsSourcesSearch overview={report} initial={bundle} onReload={load} />
        {/key}
      {/if}
      {#key report}
        <AnalyticsExport overview={report} />
      {/key}
    {/if}
  </section>
</main>
