<script lang="ts">
  import { onDestroy } from 'svelte';
  import { getAnalyticsExport, saveAnalyticsExport } from '$lib/analytics-export';
  import type { AnalyticsExportFormat } from '$lib/analytics-export-types';
  import type { AnalyticsOverview } from '$lib/analytics-types';

  let { overview }: { overview: AnalyticsOverview } = $props();
  let pending = $state<AnalyticsExportFormat | null>(null);
  let error = $state('');
  let controller: AbortController | undefined;
  const formats: AnalyticsExportFormat[] = ['csv', 'xlsx'];

  onDestroy(() => controller?.abort());

  async function download(format: AnalyticsExportFormat) {
    if (pending) return;
    const request = new AbortController();
    controller = request;
    pending = format;
    error = '';
    try {
      const blob = await getAnalyticsExport(overview, format, request.signal);
      if (!request.signal.aborted) saveAnalyticsExport(blob, overview, format);
    } catch (e) {
      if (!request.signal.aborted)
        error = e instanceof Error ? e.message : 'Не удалось экспортировать отчёт';
    } finally {
      if (!request.signal.aborted) pending = null;
    }
  }
</script>

<section
  aria-label="Экспорт аналитики"
  aria-busy={pending !== null}
  class="rounded-xl border border-line bg-white p-4"
>
  <div class="flex flex-wrap items-start justify-between gap-3">
    <div class="min-w-0 flex-[1_1_280px]">
      <h2 class="text-lg font-semibold text-ink">Экспорт аналитики</h2>
      <p class="mt-1 text-xs text-muted">
        Все разделы за выбранный период и серию с применёнными фильтрами. Локальный поиск,
        сортировка и выбор линий не ограничивают выгрузку. Данные читаются заново, без новых
        замеров.
      </p>
      <p class="mt-1 text-xs text-muted">
        CSV: доли от 0 до 1, точные суммы USD; при импорте в Excel задайте денежным столбцам тип
        «Текст». XLSX сохраняет денежные значения текстом.
      </p>
    </div>
    <div class="flex flex-wrap gap-2">
      {#each formats as format (format)}
        <button
          type="button"
          disabled={pending !== null || !overview.series_key}
          onclick={() => download(format)}
          class="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-40"
          >Скачать {format.toUpperCase()}</button
        >
      {/each}
    </div>
  </div>
  {#if !overview.series_key}
    <p class="mt-2 text-sm text-muted">Нет выбранной серии замеров для экспорта.</p>
  {/if}
  {#if pending}
    <p role="status" class="mt-2 text-sm text-muted">Подготовка {pending.toUpperCase()}…</p>
  {/if}
  {#if error}
    <p role="alert" class="mt-2 text-sm text-red-700">{error}</p>
  {/if}
</section>
