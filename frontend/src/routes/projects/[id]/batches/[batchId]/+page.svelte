<script lang="ts">
  import { base } from '$app/paths';
  import { enhance } from '$app/forms';
  import { invalidateAll } from '$app/navigation';
  import ExecutionPolling from '$lib/components/ExecutionPolling.svelte';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import { costLabel, executionActive, executionLabel, utcTime } from '$lib/prompt-execution-view';
  let { data, form } = $props();
  let root = $derived(`${base}/projects/${encodeURIComponent(data.projectId)}`);
  let batch = $derived(data.batch);
  let active = $derived(executionActive(batch.status));
  let finished = $derived(batch.executions.filter((e) => !executionActive(e.status)).length);
  let busy = $state(false);
</script>

<svelte:head><title>Групповой запуск</title></svelte:head>
<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <header class="rounded-lg border border-line bg-panel p-4">
    <a href={`${root}/batches`} class="text-sm text-accent">Все групповые запуски</a>
    <h1 class="mt-2 text-xl font-semibold">Групповой запуск</h1>
    <p class="text-sm text-muted">
      {utcTime(batch.created_at)} · {executionLabel(batch.status)}{batch.legacy_imported
        ? ' · Импортировано'
        : ''}
    </p>
    <ProjectNavigation projectId={data.projectId} current="batches" />
  </header>
  <section class="space-y-3 rounded-lg border border-line bg-panel p-4">
    <div class="flex justify-between gap-2">
      <h2 class="font-semibold">Прогресс</h2>
      <button
        type="button"
        disabled={busy}
        onclick={() => {
          void invalidateAll();
        }}
        class="text-sm text-accent">Обновить</button
      >
    </div>
    <ExecutionPolling {active} paused={busy} />
    <p class="text-sm">Завершено или остановлено: {finished} из {batch.executions.length}</p>
    {#if batch.executions.length}<progress
        class="w-full"
        aria-label="Прогресс группового запуска"
        max={batch.executions.length}
        value={finished}
      ></progress>{/if}
    <p class="text-sm text-muted">
      Учтённые расходы: {costLabel(batch.cost)}. Неизвестные и ещё не записанные расходы не
      включены.
    </p>
    {#if active && !batch.legacy_imported}<form
        method="POST"
        action="?/cancel"
        use:enhance={() => {
          busy = true;
          return async ({ update }) => {
            try {
              await update();
            } finally {
              busy = false;
            }
          };
        }}
        class="flex flex-wrap items-center gap-3 text-sm"
      >
        <label
          ><input type="checkbox" name="confirm" value="yes" required /> Подтверждаю отмену (отправленные
          запросы могут быть оплачены)</label
        ><button
          class="rounded border border-line px-3 py-2 text-accent disabled:opacity-50"
          disabled={busy}>Отменить запуск</button
        >
      </form>{/if}
    {#if form?.message}<p role="alert" class="text-sm text-danger">{form.message}</p>{/if}
  </section>
  <section class="space-y-2 rounded-lg border border-line bg-panel p-4">
    <h2 class="font-semibold">Выполнения промптов</h2>
    {#each batch.executions as item (item.id)}<div
        class="flex flex-wrap items-center justify-between gap-2 border-b border-line py-3 last:border-0"
      >
        <div class="min-w-0 flex-1">
          <a
            class="text-sm font-medium break-words text-accent"
            href={`${root}/executions/${item.id}`}>{item.text}</a
          >
          <p class="text-xs text-muted">
            Версия {item.prompt_revision} · {utcTime(item.created_at)}
          </p>
        </div>
        <span class="text-sm">{executionLabel(item.status)}</span>
      </div>{:else}<p class="text-sm text-muted">Нет выполнений.</p>{/each}
  </section>
</main>
