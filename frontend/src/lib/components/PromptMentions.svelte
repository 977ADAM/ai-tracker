<script lang="ts">
  import type { MentionTotals } from '$lib/project-prompts';
  let {
    mentions = {
      mentioned: 0,
      successful: 0,
      positive: 0,
      neutral: 0,
      negative: 0,
      unknown: 0,
    },
    measurementCount = 0,
  }: { mentions?: MentionTotals; measurementCount?: number } = $props();
</script>

<section
  class="rounded-lg border border-line bg-panel px-4 py-4"
  aria-label="Упоминаний по промптам"
>
  <h2 class="text-sm font-semibold text-ink">Упоминаний по промптам</h2>
  {#if measurementCount === 0}
    <p class="mt-2 text-sm text-muted">Завершённых замеров пока нет.</p>
  {:else}
    <p class="mt-2 text-2xl font-semibold text-ink tabular-nums">
      {mentions.mentioned} из {mentions.successful}
    </p>
    <div class="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2 text-sm text-muted">
      <span class="inline-flex items-center gap-1.5"
        ><span class="size-2 rounded-full" style:background="var(--ui-chart-positive)"
        ></span>Положительных: {mentions.positive}</span
      >
      <span class="inline-flex items-center gap-1.5"
        ><span class="size-2 rounded-full" style:background="var(--ui-chart-neutral)"
        ></span>Нейтральных: {mentions.neutral}</span
      >
      <span class="inline-flex items-center gap-1.5"
        ><span class="size-2 rounded-full" style:background="var(--ui-chart-negative)"
        ></span>Отрицательных: {mentions.negative}</span
      >
    </div>
  {/if}
</section>
