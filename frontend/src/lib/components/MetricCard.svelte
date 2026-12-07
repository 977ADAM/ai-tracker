<script lang="ts">
  import { sparkline, type ProjectKpi } from '$lib/project-kpis';
  let { metric }: { metric: ProjectKpi } = $props();
  let segments = $derived(sparkline(metric.points));
</script>

<section
  class="flex min-w-0 flex-col gap-2 rounded-lg border border-line bg-panel p-4"
  aria-label={metric.label}
>
  <h2 class="text-sm font-semibold text-ink">{metric.label}</h2>
  <div class="flex flex-wrap items-baseline gap-2">
    <span class="text-2xl font-semibold text-ink tabular-nums">{metric.value}</span>
    {#if metric.delta !== null}
      <span
        class="rounded px-1.5 py-0.5 text-xs font-medium tabular-nums"
        class:text-success={metric.direction === 'positive'}
        class:bg-success-soft={metric.direction === 'positive'}
        class:text-danger={metric.direction === 'negative'}
        class:text-muted={metric.direction === 'neutral'}>{metric.delta}</span
      >
    {/if}
  </div>
  <p class="text-xs text-muted">{metric.detail}</p>
  {#if segments.length}
    <svg
      viewBox="0 0 140 44"
      preserveAspectRatio="none"
      class="mt-auto h-11 w-full text-accent"
      aria-hidden="true"
    >
      {#each segments as segment, i (i)}
        <polyline
          points={segment}
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
          stroke-linejoin="round"
          vector-effect="non-scaling-stroke"
        />
      {/each}
    </svg>
  {/if}
  <p class="mt-auto text-xs text-muted">
    {metric.delta === null ? 'Нет сопоставимых данных' : 'К предыдущему периоду'}
  </p>
</section>
