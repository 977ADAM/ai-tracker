<script lang="ts">
  import { onMount } from 'svelte';
  import AnalyticsCompetitors from './AnalyticsCompetitors.svelte';
  import { getAnalyticsTimeline } from '$lib/analytics-client';
  import { analyticsPercent } from '$lib/analytics-format';
  import {
    chartBounds,
    formatTimelineDelta,
    hasTimelineDelta,
    nearestTimelineIndex,
    sameTimelineScope,
    timelineAxisDate,
    timelineDate,
    timelineTickIndices,
    timelineDelta,
    timelineGeometry,
    timelineMetrics,
    timelineQuery,
    timelineValue,
    timelineX,
    type TimelineMetric,
  } from '$lib/analytics-timeline';
  import type {
    AnalyticsDashboardReport,
    AnalyticsOverview,
    AnalyticsTimeline,
  } from '$lib/analytics-types';
  import { measurementLabels } from '$lib/project-client';

  let {
    overview,
    showCompetitors = false,
    chartHidden = false,
    initial,
    onReload,
  }: {
    overview: AnalyticsOverview;
    showCompetitors?: boolean;
    chartHidden?: boolean;
    initial?: AnalyticsDashboardReport;
    onReload?: () => void;
  } = $props();
  let report = $state<AnalyticsTimeline | null>(null);
  let loading = $state(true);
  let error = $state('');
  let metric = $state<TimelineMetric>('visibility');
  let selectedIndex = $state(0);
  let disposed = false;
  let pending = false;
  let controller: AbortController | undefined;
  let points = $derived(report?.timeline ?? []);
  let geometry = $derived(timelineGeometry(points, metric));
  let selected = $derived(points[selectedIndex]);
  let selectedDot = $derived(geometry.dots[selectedIndex]);
  let metricLabel = $derived(timelineMetrics.find((item) => item.key === metric)?.label ?? '');
  let hasValues = $derived(geometry.dots.some((dot) => dot.y !== null));
  const ticks = [0, 25, 50, 75, 100];
  const comparisonReasons: Record<string, string> = {
    first_measurement_in_period: 'Первый замер в периоде.',
    incomplete_measurement: 'Сравнение с неполным замером недоступно.',
    no_successful_answers: 'Недостаточно успешных ответов для сравнения.',
  };

  async function load() {
    if (pending || disposed) return;
    pending = true;
    controller = new AbortController();
    loading = true;
    error = '';
    report = null;
    try {
      const result =
        initial ??
        (await getAnalyticsTimeline(
          overview.project_id,
          timelineQuery(overview),
          controller.signal,
        ));
      if (disposed) return;
      if (!sameTimelineScope(overview, result)) {
        throw new Error('Данные замеров изменились. Обновите отчёт целиком.');
      }
      selectedIndex = Math.max(0, result.timeline.length - 1);
      report = result;
    } catch (e) {
      if (!disposed) error = e instanceof Error ? e.message : 'Не удалось загрузить динамику';
    } finally {
      pending = false;
      if (!disposed) loading = false;
    }
  }

  function selectPoint(event: PointerEvent & { currentTarget: SVGSVGElement }) {
    if (event.pointerType === 'touch') return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return;
    const x = ((event.clientX - rect.left) / rect.width) * chartBounds.width;
    selectedIndex = nearestTimelineIndex(x, points.length);
  }

  onMount(() => {
    void load();
    return () => {
      disposed = true;
      controller?.abort();
    };
  });
</script>

<section
  hidden={chartHidden}
  id="analytics-timeline"
  aria-label="Историческая динамика"
  aria-busy={loading}
  class="scroll-mt-24 space-y-3 rounded-lg border border-line bg-panel p-4"
>
  <div class="flex flex-wrap items-start justify-between gap-3">
    <div>
      <h2 class="text-lg font-semibold text-ink">Историческая динамика</h2>
      <p class="mt-1 text-xs text-muted">Показатели по отдельным замерам выбранной серии.</p>
    </div>
    {#if report && points.length}
      <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted">
        Метрика графика
        <select
          bind:value={metric}
          class="max-w-full rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent"
        >
          {#each timelineMetrics as item (item.key)}
            <option value={item.key}>{item.label}</option>
          {/each}
        </select>
      </label>
    {/if}
  </div>

  {#if loading}
    <p role="status" class="text-sm text-muted">Загрузка динамики…</p>
  {:else if error}
    <p role="alert" class="text-sm text-danger">{error}</p>
    <button
      type="button"
      onclick={initial && onReload ? onReload : load}
      class="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
    >
      Повторить загрузку динамики
    </button>
  {:else if report}
    {#if !points.length}
      <p class="text-sm text-muted">Нет замеров для построения графика.</p>
    {:else}
      {#if hasValues}
        <div class="overflow-x-auto rounded-md border border-line bg-canvas px-2 py-3">
          <svg
            role="img"
            aria-label={`График: ${metricLabel}, ${points.length} замеров, шкала от 0 до 100 процентов`}
            viewBox={`0 0 ${chartBounds.width} ${chartBounds.height}`}
            class="block h-auto w-full min-w-[480px]"
            onpointermove={selectPoint}
          >
            {#each ticks as tick (tick)}
              {@const y =
                chartBounds.bottom - (tick / 100) * (chartBounds.bottom - chartBounds.top)}
              <line
                x1={chartBounds.left}
                x2={chartBounds.right}
                y1={y}
                y2={y}
                stroke-dasharray="3 4"
                class="stroke-line"
              />
              <text
                x={chartBounds.left - 10}
                {y}
                text-anchor="end"
                dominant-baseline="middle"
                class="fill-muted text-xs">{tick}%</text
              >
            {/each}
            <path
              d={geometry.path}
              fill="none"
              stroke-width="2"
              stroke-linejoin="round"
              stroke-linecap="round"
              vector-effect="non-scaling-stroke"
              class="stroke-accent"
            />
            {#if selectedDot}
              <line
                x1={selectedDot.x}
                x2={selectedDot.x}
                y1={chartBounds.top}
                y2={chartBounds.bottom}
                stroke-dasharray="4 4"
                class="stroke-muted opacity-60"
              />
            {/if}
            {#each geometry.dots as dot, index (dot.id)}
              {#if dot.y !== null}
                <circle
                  cx={dot.x}
                  cy={dot.y}
                  r={selectedIndex === index ? 5 : 3}
                  stroke-width="1.5"
                  class={dot.complete ? 'fill-accent stroke-canvas' : 'fill-canvas stroke-accent'}
                >
                  <title
                    >{timelineDate(points[index].created_at)}: {analyticsPercent(
                      timelineValue(points[index], metric),
                    )}</title
                  >
                </circle>
              {/if}
            {/each}
            {#each timelineTickIndices(points.length) as tickIndex (tickIndex)}
              <text
                x={timelineX(tickIndex, points.length)}
                y={chartBounds.height - 8}
                text-anchor={points.length === 1
                  ? 'middle'
                  : tickIndex === 0
                    ? 'start'
                    : tickIndex === points.length - 1
                      ? 'end'
                      : 'middle'}
                class="fill-muted text-xs">{timelineAxisDate(points[tickIndex].created_at)}</text
              >
            {/each}
          </svg>
        </div>
      {:else}
        <p class="rounded-lg bg-canvas p-3 text-sm text-muted">
          Нет значений для выбранной метрики.
        </p>
      {/if}
      {#if points.length > 1}
        <label class="flex flex-col gap-1 text-xs font-medium text-muted">
          Выбранный замер: {selectedIndex + 1} из {points.length}
          <input
            aria-label="Выбрать замер на графике"
            aria-valuetext={selected
              ? `${selectedIndex + 1} из ${points.length}: ${timelineDate(selected.created_at)}, ${analyticsPercent(timelineValue(selected, metric))}`
              : ''}
            type="range"
            min="0"
            max={points.length - 1}
            step="1"
            bind:value={selectedIndex}
            class="w-full accent-accent"
          />
        </label>
      {/if}
      {#if selected}
        <div
          role="group"
          aria-label="Подсказка графика"
          class="rounded-lg border border-line bg-canvas p-3 text-sm"
        >
          <p class="font-medium text-ink">{timelineDate(selected.created_at)}</p>
          <p class="mt-1 text-xs text-muted">
            {measurementLabels[selected.status]} · {selected.complete
              ? 'Полный замер'
              : 'Неполный замер'}
          </p>
          <p class="mt-1 text-xs break-all text-muted">ID: {selected.measurement_id}</p>
          <dl class="mt-3 grid gap-2 sm:grid-cols-2">
            <div>
              <dt class="text-xs text-muted">{metricLabel}</dt>
              <dd class="font-semibold text-ink tabular-nums">
                {analyticsPercent(timelineValue(selected, metric))}
              </dd>
            </div>
            <div>
              <dt class="text-xs text-muted">Успешные ответы</dt>
              <dd class="tabular-nums">
                {selected.metrics.successful_answers} / {selected.metrics.planned_answers}
              </dd>
            </div>
            {#if hasTimelineDelta(metric)}
              <div>
                <dt class="text-xs text-muted">Изменение к предыдущему замеру</dt>
                <dd class="font-medium tabular-nums">
                  {formatTimelineDelta(timelineDelta(selected, metric))}
                  {#if timelineDelta(selected, metric) === null}
                    <p class="text-xs font-normal text-muted">
                      {comparisonReasons[selected.comparison_reason ?? ''] ??
                        'Сопоставимое изменение недоступно.'}
                    </p>
                  {/if}
                </dd>
              </div>
            {/if}
          </dl>
        </div>
      {/if}
      <p class="text-xs text-muted">
        По горизонтали — порядок замеров (равные интервалы, не шкала времени). «—» — нет данных,
        пропуски не заменяются нулём. Пустые маркеры — неполные замеры. Изменения в п.п. рассчитаны
        API.
      </p>
    {/if}
  {/if}
</section>

{#if showCompetitors}
  <AnalyticsCompetitors
    {overview}
    timeline={report}
    timelineLoading={loading}
    {initial}
    {onReload}
  />
{/if}
