<script lang="ts">
  import { onMount } from 'svelte';
  import {
    competitorGeometry,
    competitorRows,
    competitorValue,
    getAnalyticsCompetitors,
    sameCompetitorScope,
    sortCompetitors,
    type AnalyticsCompetitors,
    type CompetitorMetric,
    type CompetitorSort,
  } from '$lib/analytics-competitors';
  import { analyticsPercent } from '$lib/analytics-format';
  import {
    chartBounds,
    formatTimelineDelta,
    timelineAxisDate,
    timelineDate,
    timelineTickIndices,
    timelineX,
  } from '$lib/analytics-timeline';
  import type { AnalyticsOverview, AnalyticsTimeline } from '$lib/analytics-types';

  let {
    overview,
    timeline,
    timelineLoading,
    initial,
    onReload,
  }: {
    overview: AnalyticsOverview;
    timeline: AnalyticsTimeline | null;
    timelineLoading: boolean;
    initial?: AnalyticsCompetitors;
    onReload?: () => void;
  } = $props();

  let report = $state<AnalyticsCompetitors | null>(null);
  let loading = $state(true);
  let error = $state('');
  let sort = $state<CompetitorSort>('visibility');
  let ascending = $state(false);
  let metric = $state<CompetitorMetric>('visibility');
  let selectedKeys = $state<string[]>([]);
  let selectedIndex = $state<number | undefined>(undefined);
  let controller: AbortController | undefined;
  let disposed = false;
  let pending = false;

  const maxBrands = 6;
  const colors = [
    'var(--ui-accent)',
    'var(--ui-chart-competitor-2)',
    'var(--ui-chart-competitor-3)',
    'var(--ui-chart-competitor-4)',
    'var(--ui-chart-competitor-5)',
    'var(--ui-chart-competitor-6)',
  ];
  const ticks = [0, 25, 50, 75, 100];
  const columns = [
    { key: 'brand', label: 'Бренд' },
    { key: 'visibility', label: 'Видимость' },
    { key: 'share_of_voice', label: 'Share of Voice' },
    { key: 'brand_mentions', label: 'Ответы с брендом' },
    { key: 'competitive_gap_pp', label: 'Разрыв, п.п.' },
  ] as const;

  let rows = $derived(report ? competitorRows(overview, report) : []);
  let sorted = $derived(sortCompetitors(rows, sort, ascending));
  let points = $derived(
    report && timeline && sameCompetitorScope(report, timeline) ? timeline.timeline : [],
  );
  let index = $derived(Math.min(selectedIndex ?? points.length - 1, points.length - 1));
  let selected = $derived(points[index]);
  let lines = $derived(
    rows
      .filter((row) => selectedKeys.includes(row.key))
      .map((row, i) => ({
        row,
        color: colors[i],
        dash: ['', '8 4', '3 3', '10 3 2 3', '2 4', '6 3 2 3'][i],
        geometry: competitorGeometry(points, row, metric),
      })),
  );
  let hasValues = $derived(lines.some((line) => line.geometry.dots.some((dot) => dot.y !== null)));

  async function load() {
    if (pending || disposed) return;
    pending = true;
    controller = new AbortController();
    loading = true;
    error = '';
    report = null;
    selectedIndex = undefined;
    try {
      const result = initial ?? (await getAnalyticsCompetitors(overview, controller.signal));
      if (disposed) return;
      const available = competitorRows(overview, result);
      selectedKeys = [
        'project',
        ...sortCompetitors(
          available.filter((row) => !row.own),
          'visibility',
          false,
        )
          .slice(0, 3)
          .map((row) => row.key),
      ];
      report = result;
    } catch (e) {
      if (!disposed) error = e instanceof Error ? e.message : 'Не удалось загрузить конкурентов';
    } finally {
      pending = false;
      if (!disposed) loading = false;
    }
  }

  function changeSort(key: CompetitorSort) {
    ascending = sort === key ? !ascending : key === 'brand';
    sort = key;
  }

  function toggle(key: string) {
    if (selectedKeys.includes(key)) selectedKeys = selectedKeys.filter((item) => item !== key);
    else if (selectedKeys.length < maxBrands) selectedKeys = [...selectedKeys, key];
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
  id="analytics-competitors"
  aria-label="Конкурентная аналитика"
  aria-busy={loading}
  class="scroll-mt-24 space-y-3 rounded-lg border border-line bg-panel p-4"
>
  <div>
    <h2 class="text-lg font-semibold text-ink">Конкурентная аналитика</h2>
    <p class="mt-1 text-xs text-muted">Сравнение брендов в выбранной серии и выборке ответов.</p>
  </div>
  {#if loading}
    <p role="status" class="text-sm text-muted">Загрузка конкурентов…</p>
  {:else if error}
    <p role="alert" class="text-sm text-danger">{error}</p>
    <button
      type="button"
      onclick={initial && onReload ? onReload : load}
      class="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
    >
      Повторить загрузку конкурентов
    </button>
  {:else if report}
    {#if !report.competitors.length}
      <p class="text-sm text-muted">В выбранной выборке нет отслеживаемых конкурентов.</p>
    {:else}
      <div class="overflow-x-auto rounded-md border border-line">
        <table class="w-full min-w-[700px] text-left text-sm">
          <caption class="sr-only">Сравнение брендов</caption>
          <thead class="border-b border-line bg-subtle text-xs text-muted">
            <tr>
              <th scope="col" class="px-2 py-2">График</th>
              {#each columns as column (column.key)}
                <th
                  scope="col"
                  aria-sort={sort === column.key
                    ? ascending
                      ? 'ascending'
                      : 'descending'
                    : 'none'}
                  class="px-2 py-2"
                >
                  <button
                    type="button"
                    onclick={() => changeSort(column.key)}
                    class="text-left font-medium hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
                  >
                    {column.label}{sort === column.key ? (ascending ? ' ↑' : ' ↓') : ''}
                  </button>
                </th>
              {/each}
            </tr>
          </thead>
          <tbody>
            {#each sorted as row (row.key)}
              {@const line = lines.find((item) => item.row.key === row.key)}
              <tr
                class={`border-b border-line last:border-0 ${row.own ? 'bg-accent-soft' : 'hover:bg-hover'}`}
              >
                <td class="px-2 py-2">
                  <input
                    type="checkbox"
                    aria-label={`Показать на графике: ${row.brand}`}
                    checked={selectedKeys.includes(row.key)}
                    disabled={!selectedKeys.includes(row.key) && selectedKeys.length >= maxBrands}
                    onchange={() => toggle(row.key)}
                    class="accent-accent"
                  />
                </td>
                <th scope="row" class="px-2 py-2 font-medium break-words text-ink">
                  <span class="flex items-center gap-2">
                    {#if line}
                      <svg aria-hidden="true" viewBox="0 0 24 10" class="h-2.5 w-6 shrink-0">
                        <line
                          x1="0"
                          x2="24"
                          y1="5"
                          y2="5"
                          stroke={line.color}
                          stroke-width="2"
                          stroke-dasharray={line.dash || undefined}
                        />
                      </svg>
                    {/if}
                    <span class="min-w-0 break-words">{row.brand}</span>
                  </span>
                  {#if row.site_url}
                    <span class="block text-xs font-normal break-all text-muted"
                      >{row.site_url}</span
                    >
                  {/if}
                </th>
                <td class="px-2 py-2 tabular-nums">{analyticsPercent(row.visibility)}</td>
                <td class="px-2 py-2 tabular-nums">
                  {analyticsPercent(row.share_of_voice)}
                  {#if row.share_of_voice !== null}
                    <div
                      class="mt-1 h-1.5 w-20 overflow-hidden rounded-full bg-canvas"
                      aria-hidden="true"
                    >
                      <div
                        class="h-full rounded-full bg-accent"
                        style:width={`${Math.min(1, Math.max(0, row.share_of_voice)) * 100}%`}
                      ></div>
                    </div>
                  {/if}
                </td>
                <td class="px-2 py-2 whitespace-nowrap tabular-nums">
                  {row.brand_mentions} / {row.successful_answers}
                </td>
                <td
                  class="px-2 py-2 tabular-nums"
                  class:text-danger={(row.competitive_gap_pp ?? 0) < 0}
                >
                  {formatTimelineDelta(row.competitive_gap_pp)}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      <p class="text-xs text-muted">
        Share of Voice — доля среди всех отслеживаемых брендов, а не только выбранных для графика.
        Разрыв — видимость бренда проекта минус видимость конкурента. «—» — нет данных.
      </p>
      <div class="flex flex-wrap items-start justify-between gap-3 border-t border-line pt-4">
        <div>
          <h3 class="font-semibold text-ink">Динамика конкурентов</h3>
          <p class="mt-1 text-xs text-muted">
            Выберите до {maxBrands} брендов в таблице ({selectedKeys.length} выбрано).
          </p>
        </div>
        <label class="flex flex-col gap-1 text-xs font-medium text-muted">
          Метрика конкурентов
          <select
            bind:value={metric}
            class="rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent"
          >
            <option value="visibility">Видимость</option>
            <option value="share_of_voice">Share of Voice</option>
          </select>
        </label>
      </div>
      {#if timelineLoading}
        <p role="status" class="text-sm text-muted">Загрузка истории конкурентов…</p>
      {:else if !points.length}
        <p class="text-sm text-muted">
          История недоступна. Проверьте раздел исторической динамики.
        </p>
      {:else if !lines.length}
        <p class="text-sm text-muted">Выберите бренды для сравнения.</p>
      {:else if !hasValues}
        <p class="text-sm text-muted">Нет значений для выбранных брендов и метрики.</p>
      {:else}
        <div class="overflow-x-auto rounded-md border border-line bg-canvas px-2 py-2">
          <svg
            role="img"
            aria-label="График динамики конкурентов"
            viewBox={`0 0 ${chartBounds.width} ${chartBounds.height}`}
            class="block h-auto w-full min-w-[480px]"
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
            <line
              x1={timelineX(index, points.length)}
              x2={timelineX(index, points.length)}
              y1={chartBounds.top}
              y2={chartBounds.bottom}
              stroke-dasharray="4 4"
              class="stroke-muted opacity-60"
            />
            {#each lines as line (line.row.key)}
              <path
                d={line.geometry.path}
                fill="none"
                stroke={line.color}
                stroke-dasharray={line.dash || undefined}
                stroke-width="2"
                stroke-linejoin="round"
                vector-effect="non-scaling-stroke"
              />
              {#each line.geometry.dots as dot, i (dot.id)}
                {#if dot.y !== null}
                  <circle
                    cx={dot.x}
                    cy={dot.y}
                    r={i === index ? 5 : 3}
                    fill={dot.complete ? line.color : 'var(--ui-canvas)'}
                    stroke={line.color}
                  >
                    <title
                      >{line.row.brand}: {analyticsPercent(
                        competitorValue(points[i], line.row, metric),
                      )}</title
                    >
                  </circle>
                {/if}
              {/each}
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
        {#if points.length > 1}
          <label class="flex flex-col gap-1 text-xs font-medium text-muted">
            Замер конкурентов: {index + 1} из {points.length}
            <input
              aria-label="Выбрать замер конкурентов"
              type="range"
              min="0"
              max={points.length - 1}
              step="1"
              value={index}
              oninput={(event) => (selectedIndex = event.currentTarget.valueAsNumber)}
              class="w-full accent-accent"
            />
          </label>
        {/if}
        {#if selected}
          <div class="rounded-lg border border-line bg-canvas p-3 text-sm">
            <p class="font-medium text-ink">
              {timelineDate(selected.created_at)} · {selected.complete
                ? 'Полный замер'
                : 'Неполный замер'}
            </p>
            <dl class="mt-2 space-y-1">
              {#each lines as line (line.row.key)}
                <div class="flex items-center justify-between gap-3">
                  <dt class="flex min-w-0 items-center gap-2 break-words">
                    <svg aria-hidden="true" viewBox="0 0 24 10" class="h-2.5 w-6 shrink-0">
                      <line
                        x1="0"
                        x2="24"
                        y1="5"
                        y2="5"
                        stroke={line.color}
                        stroke-width="2"
                        stroke-dasharray={line.dash || undefined}
                      />
                    </svg>
                    {line.row.brand}
                  </dt>
                  <dd class="font-medium tabular-nums">
                    {analyticsPercent(competitorValue(selected, line.row, metric))}
                  </dd>
                </div>
              {/each}
            </dl>
          </div>
        {/if}
        <p class="text-xs text-muted">
          По горизонтали — порядок замеров, не шкала времени. Пропуски и неполные замеры разрывают
          линии.
        </p>
      {/if}
    {/if}
  {/if}
</section>
