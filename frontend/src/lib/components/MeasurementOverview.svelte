<script lang="ts">
  import Card from '$lib/ui/Card.svelte';
  import type { Aggregates, Comparison } from '$lib/project-types';
  import { percent } from '$lib/project-client';
  let { aggregates: a, comparison }: { aggregates: Aggregates; comparison: Comparison } = $props();
  const categories = [
    { key: 'positive', label: 'Положительная', color: 'var(--ui-chart-positive)' },
    { key: 'neutral', label: 'Нейтральная', color: 'var(--ui-chart-neutral)' },
    { key: 'negative', label: 'Отрицательная', color: 'var(--ui-chart-negative)' },
    { key: 'unknown', label: 'Не определена', color: 'var(--ui-chart-unknown)' },
  ] as const;
  let distribution = $derived([
    ...categories.map((row) => ({ ...row, value: a.sentiment[row.key] })),
    {
      key: 'absent',
      label: 'Без упоминания бренда',
      color: 'var(--ui-chart-track)',
      value: Math.max(0, a.successful - a.mentioned),
    },
  ]);
</script>

<div class="space-y-4">
  <div class="grid grid-cols-1 gap-3 sm:grid-cols-3">
    <Card>
      <p class="text-xs text-muted">Видимость в ИИ</p>
      <strong class="mt-2 block text-3xl font-semibold text-ink tabular-nums"
        >{percent(a.visibility)}</strong
      >
      {#if comparison.visibility_delta != null}
        <p
          class="mt-1 text-xs font-medium"
          class:text-danger={comparison.visibility_delta < 0}
          class:text-success={comparison.visibility_delta > 0}
          class:text-muted={comparison.visibility_delta === 0}
        >
          {comparison.visibility_delta > 0 ? '+' : ''}{comparison.visibility_delta} п.п.
          <span class="mt-1 block font-normal text-muted">к предыдущему замеру</span>
        </p>
      {/if}
    </Card>
    <Card>
      <p class="text-xs text-muted">Упоминания бренда</p>
      <strong class="mt-2 block text-3xl font-semibold text-ink tabular-nums"
        >{a.mentioned}<span class="text-base font-normal text-muted">
          / {a.successful}</span
        ></strong
      >
      <p class="mt-1 text-xs text-muted">среди успешных ответов</p>
    </Card>
    <Card>
      <p class="text-xs text-muted">Получено ответов</p>
      <strong class="mt-2 block text-3xl font-semibold text-ink tabular-nums"
        >{a.successful}<span class="text-base font-normal text-muted"> / {a.planned}</span></strong
      >
      <p class="mt-1 text-xs text-muted">из запланированных</p>
      {#if a.model_errors > 0}
        <p class="mt-1 text-xs text-danger">Ошибок или прерванных: {a.model_errors}</p>
      {/if}
    </Card>
  </div>
  <div
    class="grid grid-cols-2 gap-3 lg:grid-cols-4"
    aria-label="Тональность упоминаний"
    role="group"
  >
    {#each categories as row (row.key)}
      <Card>
        <p class="flex items-center gap-2 text-xs text-muted">
          <span class="size-2 shrink-0 rounded-full" style:background={row.color} aria-hidden="true"
          ></span>{row.label}
        </p>
        <strong class="mt-2 block text-xl font-semibold text-ink tabular-nums"
          >{a.sentiment[row.key]}</strong
        >
        <p class="mt-1 text-xs text-muted">тональность</p>
      </Card>
    {/each}
  </div>
  <section
    class="rounded-lg border border-line bg-panel p-4 sm:p-5"
    aria-label="Распределение ответов"
  >
    <h2 class="font-semibold text-ink">Распределение ответов</h2>
    <p class="mt-1 text-xs leading-5 text-muted">Доля каждой категории среди успешных ответов.</p>
    {#if a.successful > 0}
      <dl class="mt-4 grid gap-3 lg:grid-cols-2">
        {#each distribution as row (row.key)}
          <div>
            <div class="mb-1.5 flex items-center justify-between gap-3 text-xs">
              <dt class="text-muted">{row.label}</dt>
              <dd class="shrink-0 font-semibold text-ink tabular-nums">
                {row.value}
                <span class="font-normal text-muted">· {percent(row.value / a.successful)}</span>
              </dd>
            </div>
            <div class="h-2.5 overflow-hidden rounded-full bg-canvas" aria-hidden="true">
              <div
                class="h-full rounded-full"
                style:width={`${Math.min(100, (row.value / a.successful) * 100)}%`}
                style:background={row.color}
              ></div>
            </div>
          </div>
        {/each}
      </dl>
    {:else}
      <p class="mt-4 rounded-lg bg-canvas p-4 text-sm text-muted">
        График появится после получения успешных ответов.
      </p>
    {/if}
  </section>
</div>
