<script lang="ts">
  import { onMount } from 'svelte';
  import { getPromptReport, promptRows, validatePromptReport } from '$lib/analytics-prompts';
  import type { AnalyticsOverview, AnalyticsPrompts } from '$lib/analytics-types';
  import AnalyticsPromptTable from './AnalyticsPromptTable.svelte';

  let {
    overview,
    initial,
    onReload,
  }: { overview: AnalyticsOverview; initial?: AnalyticsPrompts; onReload?: () => void } = $props();
  let report = $state<AnalyticsPrompts | null>(null);
  let loading = $state(true);
  let error = $state('');
  let controller: AbortController | undefined;

  async function load() {
    controller?.abort();
    const request = new AbortController();
    controller = request;
    report = null;
    loading = true;
    error = '';
    try {
      const result = initial
        ? validatePromptReport(overview, initial)
        : await getPromptReport(overview, request.signal);
      if (!request.signal.aborted) report = result;
    } catch (e) {
      if (!request.signal.aborted)
        error = e instanceof Error ? e.message : 'Не удалось загрузить аналитику промптов';
    } finally {
      if (!request.signal.aborted) loading = false;
    }
  }

  // Dashboard remounts this section for every actual overview response.
  onMount(() => {
    void load();
    return () => controller?.abort();
  });
</script>

<section
  id="analytics-prompts"
  aria-label="Аналитика промптов"
  aria-busy={loading}
  class="scroll-mt-24 space-y-3 rounded-lg border border-line bg-panel p-4"
>
  <div>
    <h2 class="text-lg font-semibold text-ink">Аналитика промптов</h2>
    <p class="mt-1 text-xs text-muted">
      Видимость — доля успешных ответов с брендом, покрытие — доля успешных ответов от
      запланированных. Положительная тональность рассчитана только по ответам с известной
      тональностью. «—» означает отсутствие данных.
    </p>
  </div>
  {#if loading}
    <p role="status" class="text-sm text-muted">Загрузка аналитики промптов…</p>
  {:else if error}
    <p role="alert" class="text-sm text-danger">{error}</p>
    <button
      type="button"
      onclick={initial && onReload ? onReload : load}
      class="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
      >Повторить загрузку промптов</button
    >
  {:else if report}
    <AnalyticsPromptTable rows={promptRows(report, 'groups')} kind="groups" />
    <div class="border-t border-line pt-4">
      <AnalyticsPromptTable rows={promptRows(report, 'prompts')} kind="prompts" />
    </div>
  {/if}
</section>
