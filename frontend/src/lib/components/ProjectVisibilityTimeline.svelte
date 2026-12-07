<script lang="ts">
  import { untrack } from 'svelte';
  import { analyticsPercent } from '$lib/analytics-format';
  import {
    nearestTimelineIndex,
    timelineAxisDate,
    timelineDate,
    timelineTickIndices,
    timelineX,
  } from '$lib/analytics-timeline';
  import {
    chartBounds,
    visibilityGeometry,
    visibilityTicks,
    type VisibilityHistory,
  } from '$lib/project-visibility';

  let {
    history,
    hidden = false,
    daily = false,
  }: { history: VisibilityHistory; hidden?: boolean; daily?: boolean } = $props();
  let selectedIndex = $state(untrack(() => Math.max(0, history.measurements.length - 1)));
  let index = $derived(Math.min(selectedIndex, Math.max(0, history.measurements.length - 1)));
  let selected = $derived(history.measurements[index]);
  let lines = $derived(visibilityGeometry(history));
  let hasValues = $derived(lines.some((line) => line.dots.some((dot) => dot.y !== null)));

  const dateLabel = (value: string) =>
    daily ? value.slice(0, 10).split('-').reverse().join('.') : timelineDate(value);
  function selectPoint(event: PointerEvent & { currentTarget: SVGSVGElement }) {
    if (event.pointerType === 'touch') return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0) return;
    selectedIndex = nearestTimelineIndex(
      ((event.clientX - rect.left) / rect.width) * chartBounds.width,
      history.measurements.length,
    );
  }
</script>

<section
  id="project-visibility-timeline"
  {hidden}
  aria-labelledby="project-visibility-heading"
  class="space-y-4 rounded-lg border border-line bg-panel p-4 sm:p-5"
>
  <div>
    <h2 id="project-visibility-heading" class="text-lg font-semibold text-ink">
      Динамика видимости
    </h2>
    <p class="mt-1 text-xs text-muted">
      {daily
        ? 'Взвешенная видимость по источникам и календарным дням (UTC).'
        : 'Доля успешных ответов с упоминанием бренда по каждому источнику и замеру.'}
    </p>
  </div>
  {#if !history.measurements.length}
    <p class="rounded-lg bg-canvas p-4 text-sm text-muted">
      {daily ? 'Нет дней для построения графика.' : 'Нет замеров для построения графика.'}
    </p>
  {:else if !hasValues}
    <p class="rounded-lg bg-canvas p-4 text-sm text-muted">
      Нет успешных ответов для построения графика.
    </p>
  {:else}
    <div class="flex flex-wrap gap-x-4 gap-y-2" role="group" aria-label="Источники графика">
      {#each lines as line (line.key)}
        <div class="flex min-w-0 items-center gap-2 text-xs text-ink">
          <svg
            aria-hidden="true"
            viewBox="0 0 30 12"
            class="series-color h-3 w-8 shrink-0"
            style:--series-light={line.light}
            style:--series-dark={line.dark}
          >
            <path
              d="M1 6 H29"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
              stroke-dasharray={line.dash || undefined}
            />
            <circle cx="15" cy="6" r="3" fill="currentColor" />
          </svg>
          <span class="min-w-0 break-all">{line.label}</span>
        </div>
      {/each}
    </div>
    <div class="overflow-x-auto rounded-lg border border-line bg-canvas px-2 py-3">
      <svg
        role="img"
        aria-label="График динамики видимости по источникам, шкала от 0 до 100 процентов"
        viewBox={`0 0 ${chartBounds.width} ${chartBounds.height}`}
        class="block h-auto w-full min-w-[480px]"
        onpointermove={selectPoint}
      >
        {#each visibilityTicks as tick (tick.value)}
          <line
            x1={chartBounds.left}
            x2={chartBounds.right}
            y1={tick.y}
            y2={tick.y}
            stroke-dasharray="3 4"
            class="stroke-line"
          />
          <text
            x={chartBounds.left - 10}
            y={tick.y}
            text-anchor="end"
            dominant-baseline="middle"
            class="fill-muted text-xs">{tick.value}%</text
          >
        {/each}
        <line
          x1={timelineX(index, history.measurements.length)}
          x2={timelineX(index, history.measurements.length)}
          y1={chartBounds.top}
          y2={chartBounds.bottom}
          stroke-dasharray="4 4"
          class="stroke-muted opacity-60"
        />
        {#each lines as line (line.key)}
          <g class="series-color" style:--series-light={line.light} style:--series-dark={line.dark}>
            <path
              d={line.path}
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linejoin="round"
              stroke-linecap="round"
              stroke-dasharray={line.dash || undefined}
              vector-effect="non-scaling-stroke"
            />
            {#each line.dots as dot, i (history.measurements[i].id)}
              {#if dot.y !== null}
                <circle
                  cx={dot.x}
                  cy={dot.y}
                  r={i === index ? 4.5 : 2.8}
                  stroke-width="1.5"
                  fill={dot.complete ? 'currentColor' : 'var(--ui-canvas)'}
                  stroke={dot.complete ? 'var(--ui-canvas)' : 'currentColor'}
                >
                  <title
                    >{line.label} — {dateLabel(history.measurements[i].createdAt)}: {analyticsPercent(
                      line.observations[i]?.value ?? null,
                    )}</title
                  >
                </circle>
              {/if}
            {/each}
          </g>
        {/each}
        {#each timelineTickIndices(history.measurements.length) as tick (tick)}
          <text
            x={timelineX(tick, history.measurements.length)}
            y={chartBounds.height - 8}
            text-anchor={history.measurements.length === 1
              ? 'middle'
              : tick === 0
                ? 'start'
                : tick === history.measurements.length - 1
                  ? 'end'
                  : 'middle'}
            class="fill-muted text-xs"
            >{timelineAxisDate(history.measurements[tick].createdAt)}</text
          >
        {/each}
      </svg>
    </div>
    <p class="text-xs text-muted">
      {daily
        ? 'Ось X — календарные дни UTC. Дни без успешных ответов не соединяются. Состав выполненных промптов может различаться между днями.'
        : 'Ось X — замеры через равные интервалы на графике (не календарная шкала), даты UTC. Пустая точка — неполный замер; пропуски не соединяются.'}
    </p>
    {#if history.measurements.length > 1}
      <label class="flex flex-col gap-1 text-xs font-medium text-muted">
        {daily ? 'Выбранный день:' : 'Выбранный замер:'}
        {index + 1} из {history.measurements.length}
        <input
          type="range"
          min="0"
          max={history.measurements.length - 1}
          step="1"
          value={index}
          oninput={(event) => (selectedIndex = Number(event.currentTarget.value))}
          aria-label={daily
            ? 'Выбрать день динамики видимости'
            : 'Выбрать замер динамики видимости'}
          aria-valuetext={selected ? dateLabel(selected.createdAt) : ''}
          class="w-full accent-accent"
        />
      </label>
    {/if}
    {#if selected}
      <div
        role="group"
        aria-label={daily
          ? 'Значения видимости выбранного дня'
          : 'Значения видимости выбранного замера'}
        class="rounded-lg border border-line bg-canvas p-3"
      >
        <p class="text-sm font-medium text-ink">{dateLabel(selected.createdAt)}</p>
        {#if !daily}<p class="mt-1 text-xs text-muted">
            {selected.complete ? 'Полный замер' : 'Неполный замер'}
          </p>{/if}
        <dl class="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
          {#each lines as line (line.key)}
            {@const observation = line.observations[index]}
            <div class="min-w-0 rounded-md border border-line bg-panel p-2">
              <dt class="flex items-start gap-2 text-xs text-muted">
                <span
                  aria-hidden="true"
                  class="series-color mt-1 size-2 shrink-0 rounded-full bg-current"
                  style:--series-light={line.light}
                  style:--series-dark={line.dark}
                ></span>
                <span class="min-w-0 break-all">{line.label}</span>
              </dt>
              <dd class="mt-1 font-semibold text-ink tabular-nums">
                {analyticsPercent(observation?.value ?? null)}
              </dd>
              <dd class="text-xs text-muted">
                {observation
                  ? `${observation.mentions} из ${observation.successful} успешных ответов`
                  : daily
                    ? 'Нет результатов источника за день'
                    : 'Источник отсутствует в замере'}
              </dd>
            </div>
          {/each}
        </dl>
      </div>
    {/if}
  {/if}
</section>

<style>
  .series-color {
    color: var(--series-light);
  }
  :global([data-theme='dark']) .series-color {
    color: var(--series-dark);
  }
</style>
