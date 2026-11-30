<script lang="ts">
  import { base } from '$app/paths';
  import { onMount } from 'svelte';
  import { getAnalyticsOverview } from '$lib/analytics-client';
  import { analyticsKpis, analyticsWarning } from '$lib/analytics-format';
  import type { AnalyticsOverview } from '$lib/analytics-types';
  import type { Project } from '$lib/project-types';
  import AnalyticsTimeline from './AnalyticsTimeline.svelte';

  let { project }: { project: Pick<Project, 'id' | 'name' | 'brand'> } = $props();
  let report = $state<AnalyticsOverview | null>(null);
  let loading = $state(true);
  let error = $state('');
  let disposed = false;
  let pending = false;
  let cards = $derived(report ? analyticsKpis(report) : []);

  async function load() {
    if (pending || disposed) return;
    pending = true;
    loading = true;
    error = '';
    report = null;
    try {
      const result = await getAnalyticsOverview(project.id);
      if (!disposed) report = result;
    } catch (e) {
      if (!disposed) error = e instanceof Error ? e.message : 'Не удалось загрузить аналитику';
    } finally {
      pending = false;
      if (!disposed) loading = false;
    }
  }

  onMount(() => {
    void load();
    return () => {
      disposed = true;
    };
  });
</script>

<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <nav
    aria-label="Хлебные крошки"
    class="mb-6 flex min-w-0 items-center gap-3 rounded-lg bg-slate-50 px-3 py-3 text-xs text-slate-500"
  >
    <a href={`${base}/`} class="shrink-0 hover:text-accent">Трекер ИИ</a>
    <span aria-hidden="true">›</span>
    <a href={`${base}/projects/${project.id}`} class="truncate hover:text-accent">{project.name}</a>
    <span aria-hidden="true">›</span>
    <span aria-current="page" class="shrink-0 text-slate-600">Аналитика</span>
  </nav>

  <header class="rounded-2xl border border-line bg-white px-4 py-5 sm:px-6">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <div class="min-w-0 flex-[1_1_280px]">
        <h1 class="text-2xl font-semibold tracking-tight text-ink">Аналитика проекта</h1>
        <p class="mt-2 text-sm break-words text-muted">{project.name} · Бренд: «{project.brand}»</p>
      </div>
      <button
        type="button"
        onclick={load}
        disabled={loading}
        class="rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-white hover:bg-accent-dark focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-40"
      >
        Обновить отчёт
      </button>
    </div>
    <nav aria-label="Разделы проекта" class="mt-5 flex flex-wrap gap-2 border-t border-line pt-4">
      <a
        href={`${base}/projects/${project.id}`}
        class="rounded-lg px-3 py-2 text-sm font-medium text-muted hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
      >Замеры</a>
      <span aria-current="page" class="rounded-lg bg-accent-soft px-3 py-2 text-sm font-medium text-accent">
        Аналитика
      </span>
      <a
        href={`${base}/projects/${project.id}/settings`}
        class="rounded-lg px-3 py-2 text-sm font-medium text-muted hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
      >Настройки</a>
    </nav>
  </header>

  <section aria-label="Отчёт аналитики" aria-busy={loading} class="space-y-4">
    {#if loading}
      <p role="status" class="rounded-xl border border-line bg-white p-4 text-sm text-muted">
        Загрузка аналитики…
      </p>
    {:else if error}
      <div class="rounded-xl border border-line bg-white p-4">
        <p role="alert" class="text-sm text-red-700">{error}</p>
        <button
          type="button"
          onclick={load}
          class="mt-3 rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
        >Повторить запрос</button>
      </div>
    {:else if report}
      <section aria-label="Параметры отчёта" class="rounded-xl border border-line bg-white p-4">
        <h2 class="text-sm font-semibold">Период отчёта</h2>
        <p class="mt-1 text-sm text-ink">{report.period.start_date} — {report.period.end_date}, {report.period.timezone}</p>
        <p class="mt-1 text-xs text-muted">
          {report.series_key ? 'Последняя завершённая серия' : 'Нет завершённой серии'} ·
          {report.filters.complete_only ? 'Только полные замеры' : 'Все завершённые и неполные замеры'}.
          Включено: {report.measurements.included} из {report.measurements.total}. Исключено: {report.measurements.excluded}.
        </p>
      </section>
      {#if report.warnings.length}
        <section aria-label="Предупреждения аналитики" class="rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
          <h2 class="font-semibold">Особенности отчёта</h2>
          <ul class="mt-1 list-disc space-y-1 pl-5">
            {#each report.warnings as warning, index (index)}
              <li>{analyticsWarning(warning)}</li>
            {/each}
          </ul>
        </section>
      {/if}
      {#if report.measurements.included === 0}
        <div class="rounded-xl border border-line bg-white p-6 text-center">
          <h2 class="font-semibold">Нет данных для аналитики</h2>
          <p class="mt-2 text-sm text-muted">В этом периоде нет полных замеров выбранной серии. Перейдите к истории замеров.</p>
          <a href={`${base}/projects/${project.id}`} class="mt-3 inline-block text-sm font-medium text-accent underline">К замерам</a>
        </div>
      {:else}
        {#if report.metrics.successful_answers === 0}
          <p role="status" class="text-sm text-muted">В выбранных замерах нет успешных ответов моделей.</p>
        {/if}
        <section aria-label="Ключевые показатели" class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {#each cards as card (card.label)}
            <article class="min-w-0 rounded-xl border border-line bg-white p-4">
              <h2 class="text-xs font-medium text-muted">{card.label}</h2>
              <p class="mt-2 text-2xl font-semibold break-all text-ink tabular-nums">{card.value}</p>
              <p class="mt-2 text-xs break-words text-muted">{card.detail}</p>
            </article>
          {/each}
        </section>
        <p class="text-xs text-muted">
          «—» означает отсутствие данных, а не ноль. Расходы — расчётная стоимость в USD, не счёт
          провайдера. Доля присутствия относится только к отслеживаемым брендам.
        </p>
        <AnalyticsTimeline overview={report} />
      {/if}
    {/if}
  </section>
</main>
