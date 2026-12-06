<script lang="ts">
  import { onMount } from 'svelte';
  import type { ModelRow } from '$lib/project-types';
  import { highlightedAnswer, safeCitationUrl, type BrandContext } from '$lib/answer-preview';
  import { sentimentLabels } from '$lib/project-client';
  import Badge from '$lib/ui/Badge.svelte';
  import Button from '$lib/ui/Button.svelte';

  let { row, project, onClose }: { row: ModelRow; project: BrandContext; onClose: () => void } =
    $props();
  let dialog: HTMLDialogElement;
  let mounted = $state(false);
  let html = $derived(mounted ? highlightedAnswer(row.answer ?? '', project) : '');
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
  class="answer-drawer fixed inset-y-0 right-0 left-auto m-0 h-dvh max-h-none w-full max-w-[760px] border-0 border-l border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/40"
  aria-labelledby="answer-title"
>
  <div class="flex h-full min-h-0 flex-col">
    <header class="shrink-0 border-b border-line bg-panel px-4 py-3 sm:px-6">
      <div class="flex items-center justify-between gap-3">
        <h2 id="answer-title" class="text-base font-semibold">Ответ нейросети</h2>
        <Button size="sm" onclick={() => dialog.close()}>Закрыть</Button>
      </div>
      <p class="mt-1 text-xs text-muted">
        {row.provider_name} · {row.answer_mode !== 'text' ? 'Веб-поиск' : 'Текстовый ответ'}
      </p>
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
        {#if row.search_calls != null}<Badge tone="neutral"
            >Поисковые вызовы: {row.search_calls}</Badge
          >{/if}
        {#if row.answer_mode !== 'text'}<Badge tone="info">Цитаты: {row.citations.length}</Badge
          >{/if}
      </div>
    </header>
    <div class="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-4 py-5 sm:px-6">
      <section class="rounded-lg border border-line bg-canvas p-4">
        <h3 class="text-xs font-medium text-muted">Промпт</h3>
        <p class="mt-2 text-sm leading-6 break-words">{row.query}</p>
        {#if row.group}<p class="mt-2 text-xs text-muted">Группа: {row.group}</p>{/if}
      </section>
      <section>
        <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-sm font-semibold">Полный ответ</h3>
          <label class="flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" bind:checked={highlight} class="accent-accent" />
            Подсветка названий
          </label>
        </div>
        {#if highlight}<div class="mb-3 flex flex-wrap gap-2 text-xs">
            <span class="rounded bg-accent-soft px-2 py-1 text-accent"
              >Бренд и варианты названия</span
            >
            <span class="rounded bg-warning-soft px-2 py-1 text-warning">Конкуренты</span>
            <p class="w-full text-muted">Подсветка справочная; показатели рассчитаны сервером.</p>
          </div>{/if}
        <div
          class="answer-content prose prose-sm max-w-none break-words dark:prose-invert"
          class:highlight
        >
          {@html html}
        </div>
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
      {#if row.search_queries?.length}
        <section>
          <h3 class="text-sm font-semibold">Поисковые запросы модели</h3>
          <ul class="mt-2 list-disc space-y-1 pl-5 text-sm">
            {#each row.search_queries as query, index (index)}<li class="break-words">
                {query}
              </li>{/each}
          </ul>
        </section>
      {/if}
      {#if row.search_results?.length}
        <section>
          <h3 class="text-sm font-semibold">Найденные источники ({row.search_results.length})</h3>
          <ul class="mt-2 space-y-2 text-sm">
            {#each row.search_results as source (source)}
              {@const url = safeCitationUrl(source.url)}
              <li class="break-all">
                {#if url}<a
                    class="text-accent underline"
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer">{source.title ?? source.url}</a
                  >{:else}{source.title ?? source.url}{/if}
              </li>
            {/each}
          </ul>
        </section>
      {/if}
      <section>
        <h3 class="text-sm font-semibold">Цитированные источники</h3>
        {#if row.answer_mode === 'text'}
          <p class="mt-2 text-sm text-muted">Веб-поиск не запрашивался.</p>
        {:else if row.search_status === 'not_used'}
          <p class="mt-2 text-sm text-muted">Модель ответила без веб-поиска.</p>
        {:else if !row.citations.length}
          <p class="mt-2 text-sm text-muted">Ответ не содержит цитат.</p>
        {:else}
          <ol class="mt-3 divide-y divide-line rounded-lg border border-line">
            {#each row.citations as citation (citation)}
              {@const url = safeCitationUrl(citation.url)}
              <li class="space-y-1 p-3 text-sm">
                {#if url}<a
                    class="font-medium break-words text-accent underline"
                    href={url}
                    target="_blank"
                    rel="noopener noreferrer">{citation.title ?? citation.url}</a
                  >
                  <p class="text-xs break-all text-muted">{citation.url}</p>{:else}<p
                    class="break-all text-muted"
                  >
                    {citation.title ?? citation.url} (некорректная ссылка)
                  </p>{/if}
                {#if citation.cited_text}<p class="text-xs leading-relaxed break-words text-muted">
                    {citation.cited_text}
                  </p>{/if}
              </li>
            {/each}
          </ol>
        {/if}
      </section>
    </div>
  </div>
</dialog>

<style>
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
