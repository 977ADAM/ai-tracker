<script lang="ts">
  import { onMount } from 'svelte';
  import type { ModelRow } from '$lib/project-types';
  import {
    answerDisplayText,
    highlightedAnswer,
    safeCitationUrl,
    yandexCitationSources,
    type BrandContext,
  } from '$lib/answer-preview';
  import { sentimentLabels } from '$lib/project-client';
  import Badge from '$lib/ui/Badge.svelte';
  import Button from '$lib/ui/Button.svelte';

  let { row, project, onClose }: { row: ModelRow; project: BrandContext; onClose: () => void } =
    $props();
  let dialog: HTMLDialogElement;
  let mounted = $state(false);
  const sources = $derived(yandexCitationSources(row));
  const sourceNumbers = $derived(
    new Map([...sources].map(([number, source]) => [source.url, number])),
  );
  const html = $derived(mounted ? highlightedAnswer(answerDisplayText(row), project, sources) : '');
  let highlight = $state(true);
  const sentimentTones = {
    positive: 'success',
    neutral: 'warning',
    negative: 'danger',
  } as const;
  let label = $derived(row.sentiment?.label ?? 'unknown');
  let tone = $derived(sentimentTones[label as keyof typeof sentimentTones] ?? 'neutral');
  onMount(() => {
    mounted = true;
    dialog.showModal();
  });
</script>

<dialog
  bind:this={dialog}
  onclose={onClose}
  class="fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-[800px] border-0 border-l border-line bg-canvas p-0 text-ink shadow-2xl backdrop:bg-black/45"
  aria-labelledby="answer-title"
>
  <div class="flex h-full min-h-0 flex-col">
    <header class="shrink-0 border-b border-line bg-panel px-5 py-4 sm:px-8 sm:py-5">
      <div class="flex items-start justify-between gap-4">
        <div class="min-w-0">
          <h2 id="answer-title" class="text-lg font-semibold">Ответ нейросети</h2>
          <p class="mt-1 text-sm break-words text-muted">{row.provider_name}</p>
        </div>
        <Button size="sm" onclick={() => dialog.close()}>Закрыть</Button>
      </div>
      <div class="mt-3 flex flex-wrap gap-2">
        {#if row.status === 'success'}
          <Badge tone={row.brand_mentioned ? 'success' : 'neutral'}>
            {row.brand_mentioned ? 'Бренд упомянут' : 'Бренд не назван'}
          </Badge>
          {#if row.brand_mentioned}<Badge {tone}
              >{sentimentLabels[label] ?? sentimentLabels.unknown}</Badge
            >{/if}
        {:else}
          <Badge tone="warning">Ответ не завершён успешно</Badge>
        {/if}
        {#if row.search_status === 'not_used'}<Badge tone="neutral">Поиск не использован</Badge
          >{/if}
        {#if row.search_status === 'completed'}<Badge tone="info">Поиск выполнен</Badge>{/if}
      </div>
    </header>
    <div class="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-4 py-5 sm:px-8">
      <section class="border-l-2 border-line py-1 pl-4">
        <h3 class="text-xs font-medium text-muted">Запрос</h3>
        <p class="mt-1 text-base font-semibold break-words">{row.query}</p>
        {#if row.group}<p class="mt-1 text-xs text-muted">{row.group}</p>{/if}
      </section>
      <section class="rounded-xl border border-line bg-panel px-4 py-4 sm:px-6 sm:py-5">
        <div
          class="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-line pb-3"
        >
          <h3 class="text-sm font-semibold">Полный ответ</h3>
          <label class="flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" bind:checked={highlight} class="accent-accent" />
            Подсветка названий
          </label>
        </div>
        {#if highlight && row.answer}<div class="mb-4 flex flex-wrap gap-2 text-xs">
            <span class="rounded bg-accent-soft px-2 py-1 text-accent"
              >Бренд и варианты названия</span
            >
            <span class="rounded bg-warning-soft px-2 py-1 text-warning">Конкуренты</span>
          </div>{/if}
        {#if row.answer}
          {#if row.connection_id === 'catalog:yandex-gensearch' && !sources.size && /\[\d+\]/.test(row.answer)}
            <p class="mb-3 text-xs text-muted">
              Номера в квадратных скобках — ссылки Яндекса на источники.
            </p>
          {/if}
          <div
            class="answer-content prose prose-sm max-w-none break-words dark:prose-invert"
            class:highlight
          >
            {@html html}
          </div>
        {:else}
          <p class="text-sm text-muted">{row.error ?? 'Ответ недоступен.'}</p>
        {/if}
      </section>
      {#if row.brand_mentioned}
        <section class="rounded-lg border border-line bg-canvas p-4">
          <div class="flex flex-wrap items-center justify-between gap-2">
            <h3 class="text-sm font-semibold">Тональность</h3>
            <Badge {tone}>{sentimentLabels[label] ?? sentimentLabels.unknown}</Badge>
          </div>
          <p class="mt-1 text-xs text-muted">Оценка служебной модели</p>
          {#if row.sentiment}<blockquote
              class="mt-3 border-l-2 border-line pl-3 text-sm break-words"
            >
              «{row.sentiment.evidence}»
            </blockquote>{:else}<p class="mt-2 text-sm">
              {row.sentiment_error ?? 'Оценка недоступна'}
            </p>{/if}
        </section>
      {/if}
      {#if row.citations.length}
        <section>
          <h3 class="text-sm font-semibold">Цитированные источники ({row.citations.length})</h3>
          <ol class="mt-3 divide-y divide-line rounded-xl border border-line bg-panel">
            {#each row.citations as citation (citation)}
              {@const url = safeCitationUrl(citation.url)}
              {@const number = url ? sourceNumbers.get(url) : undefined}
              <li class="flex items-start gap-3 px-4 py-3 text-sm">
                {#if number !== undefined}<Badge tone="info">[{number}]</Badge>{/if}
                <div class="min-w-0 space-y-1">
                  {#if url}
                    <a
                      class="font-medium break-words text-ink hover:text-accent hover:underline"
                      href={url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      {citation.title ?? new URL(url).hostname} <span aria-hidden="true">↗</span>
                    </a>
                    <p class="text-xs break-all text-muted">{new URL(url).hostname}</p>
                  {:else}
                    <p class="break-all text-muted">
                      {citation.title ?? citation.url} (некорректная ссылка)
                    </p>
                  {/if}
                  {#if citation.cited_text}<p
                      class="text-xs leading-relaxed break-words text-muted"
                    >
                      {citation.cited_text}
                    </p>{/if}
                </div>
              </li>
            {/each}
          </ol>
        </section>
      {:else if row.search_status === 'completed'}
        <p class="text-sm text-muted">Ответ не содержит цитат.</p>
      {/if}
      {#if row.search_calls != null || row.search_queries?.length || row.search_results?.length}
        <details class="rounded-xl border border-line bg-panel">
          <summary class="cursor-pointer px-4 py-3 text-sm font-medium">Детали веб-поиска</summary>
          <div class="space-y-4 border-t border-line px-4 py-3 text-sm">
            {#if row.search_calls != null}<p class="text-muted">
                Поисковые вызовы: {row.search_calls}
              </p>{/if}
            {#if row.search_queries?.length}
              <div>
                <h3 class="font-medium">Поисковые запросы модели</h3>
                <ul class="mt-2 list-disc space-y-1 pl-5">
                  {#each row.search_queries as query, index (index)}
                    <li class="break-words">{query}</li>
                  {/each}
                </ul>
              </div>
            {/if}
            {#if row.search_results?.length}
              <div>
                <h3 class="font-medium">Найденные источники ({row.search_results.length})</h3>
                <ul class="mt-2 space-y-2">
                  {#each row.search_results as source (source)}
                    {@const url = safeCitationUrl(source.url)}
                    <li class="break-words">
                      {#if url}<a
                          class="text-accent underline"
                          href={url}
                          target="_blank"
                          rel="noopener noreferrer">{source.title ?? source.url}</a
                        >{:else}{source.title ?? source.url}{/if}
                    </li>
                  {/each}
                </ul>
              </div>
            {/if}
          </div>
        </details>
      {/if}
    </div>
  </div>
</dialog>

<style>
  .answer-content {
    font-size: 15px;
    line-height: 1.75;
  }
  .answer-content :global(a.answer-citation) {
    display: inline-block;
    max-width: 100%;
    padding: 1px 7px;
    border-radius: 9999px;
    background: var(--ui-subtle);
    color: var(--ui-muted);
    font-size: 12px;
    font-weight: 500;
    line-height: 1.55;
    text-decoration: none;
  }
  .answer-content :global(a.answer-citation:hover),
  .answer-content :global(a.answer-citation:focus-visible) {
    background: var(--ui-accent-soft);
    color: var(--ui-accent);
  }
  .answer-content :global(mark) {
    background: transparent;
    color: inherit;
  }
  .answer-content.highlight :global(.answer-match-brand) {
    background: var(--ui-accent-soft);
    color: var(--ui-accent);
    border-radius: 2px;
  }
  .answer-content.highlight :global(.answer-match-competitor) {
    background: var(--ui-warning-soft);
    color: var(--ui-warning);
    border-radius: 2px;
  }
  .answer-content :global(pre) {
    overflow-x: auto;
  }
</style>
