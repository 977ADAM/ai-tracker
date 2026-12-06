<script lang="ts">
  import { percent } from '$lib/project-client';
  let {
    visibility = null,
    measurementCount = 0,
  }: { visibility?: number | null; measurementCount?: number } = $props();
</script>

<section class="rounded-lg border border-line bg-panel px-4 py-4" aria-label="Видимость бренда">
  <h2 class="text-sm font-semibold text-ink">Видимость бренда</h2>
  {#if measurementCount === 0}
    <p class="mt-2 text-sm text-muted">Завершённых замеров пока нет.</p>
  {:else}
    <p class="mt-2 text-2xl font-semibold text-ink tabular-nums">{percent(visibility)}</p>
  {/if}
</section>
