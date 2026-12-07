<script lang="ts">
  import { base } from '$app/paths';
  import { enhance } from '$app/forms';
  import { invalidateAll } from '$app/navigation';
  import {
    canRetry,
    costLabel,
    executionActive,
    executionLabel,
    utcTime,
  } from '$lib/prompt-execution-view';
  import ExecutionPolling from '$lib/components/ExecutionPolling.svelte';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  let { data, form } = $props();
  let root = $derived(`${base}/projects/${encodeURIComponent(data.projectId)}`);
  let run = $derived(data.execution);
  let busy = $state(false);
  let active = $derived(executionActive(run.status));
  const submit = () => {
    busy = true;
    return async ({ update }: { update: () => Promise<void> }) => {
      try {
        await update();
      } finally {
        busy = false;
      }
    };
  };
</script>

<svelte:head><title>Результаты выполнения</title></svelte:head>
<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <header class="rounded-lg border border-line bg-panel p-4">
    <a href={`${root}/executions`} class="text-sm text-accent">Все выполнения</a>
    <h1 class="mt-2 text-xl font-semibold break-words">{run.text}</h1>
    <p class="mt-1 text-sm text-muted">
      Версия {run.prompt_revision} · {executionLabel(run.status)} · {utcTime(run.created_at)}
    </p>
    <a class="text-sm text-accent" href={`${root}/prompts/${run.prompt_id}`}>История промпта</a
    ><ProjectNavigation projectId={data.projectId} current="executions" />
  </header>
  <ExecutionPolling {active} paused={busy} />
  <p class="text-sm text-muted">
    Учтённые расходы: {costLabel(run.cost)}. Неизвестные и ещё не записанные расходы не включены.
  </p>
  {#if run.legacy_imported}<p class="text-sm text-muted">
      Импортированная история. Точные даты отдельных ответов могут быть неизвестны.
    </p>{/if}
  {#if form?.message}<p role="alert" class="text-sm text-danger">
      {form.message} Обновите результаты перед повторным действием.
    </p>{/if}
  <section class="space-y-3 rounded-lg border border-line bg-panel p-4">
    <div class="flex items-center justify-between gap-2">
      <h2 class="font-semibold">Управление выполнением</h2>
      <button
        type="button"
        class="text-sm text-accent"
        disabled={busy}
        onclick={() => {
          void invalidateAll();
        }}>Обновить</button
      >
    </div>
    {#if !run.legacy_imported || !active}
      <form
        method="POST"
        action="?/change"
        use:enhance={submit}
        class="flex flex-wrap items-center gap-3 text-sm"
      >
        <input type="hidden" name="operation" value={active ? 'cancel' : 'rerun'} />
        <label
          ><input type="checkbox" name="confirm" value="yes" required />
          {active
            ? 'Подтверждаю отмену (отправленные запросы могут быть оплачены)'
            : 'Подтверждаю новый запуск с актуальной версией и возможными расходами'}</label
        >
        <button
          disabled={busy}
          class="rounded border border-line px-3 py-2 text-accent disabled:opacity-50"
          >{active ? 'Отменить' : 'Выполнить заново'}</button
        >
      </form>
    {/if}
  </section>
  {#each [{ kind: 'model', title: 'Ответы моделей', rows: run.model_results }, { kind: 'search', title: 'Поисковая выдача', rows: run.search_results }] as section (section.kind)}
    <section class="space-y-3 rounded-lg border border-line bg-panel p-4">
      <h2 class="font-semibold">{section.title}</h2>
      {#each section.rows as row (row.id)}
        <article class="space-y-2 rounded-lg border border-line p-3">
          <h3 class="font-medium">
            {row.provider}{'model' in row ? ` · ${row.model}` : ''} · попытка {row.attempt}
          </h3>
          <p class="text-sm text-muted">
            {executionLabel(row.status)} · {utcTime(row.finished_at)}
          </p>
          <p class="text-xs text-muted">Расходы: {costLabel(row.cost)}</p>
          {#if row.error}<p class="text-sm break-words text-danger">{row.error}</p>{/if}
          {#if 'answer' in row}
            {#if row.brand_mentioned !== null}<p class="text-sm">
                {row.brand_mentioned ? 'Бренд упомянут' : 'Бренд не упомянут'} · Тональность: {row.sentiment ??
                  row.sentiment_status}
              </p>{/if}
            {#if row.sentiment_error}<p class="text-sm text-danger">{row.sentiment_error}</p>{/if}
            {#if row.answer !== null}<details>
                <summary class="cursor-pointer text-sm text-accent">Читать ответ</summary>
                <p class="mt-2 text-sm break-words whitespace-pre-wrap">{row.answer}</p>
              </details>{/if}
            {#each row.citations as citation, index (index)}<p class="text-xs break-all text-muted">
                {citation.title ?? ''}
                {citation.url}
              </p>{/each}
          {:else}
            {#each row.documents as document, index (index)}<p class="text-sm break-all">
                {index + 1}. {document.title ?? ''}
                {document.url}
              </p>{/each}
          {/if}
          {#if canRetry(run, row, section.rows)}
            <form
              method="POST"
              action="?/change"
              use:enhance={submit}
              class="flex flex-wrap items-center gap-2 text-sm"
            >
              <input type="hidden" name="operation" value="retry" /><input
                type="hidden"
                name="kind"
                value={section.kind}
              /><input type="hidden" name="attempt" value={row.id} />
              <label
                ><input type="checkbox" name="confirm" value="yes" required /> Возможна повторная оплата</label
              ><button
                disabled={busy}
                class="rounded border border-line px-3 py-1 text-accent disabled:opacity-50"
                >Повторить попытку</button
              >
            </form>
          {/if}
        </article>
      {:else}<p class="text-sm text-muted">Нет результатов.</p>{/each}
    </section>
  {/each}
</main>
