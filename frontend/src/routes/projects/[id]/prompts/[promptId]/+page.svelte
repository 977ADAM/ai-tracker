<script lang="ts">
  import { base } from '$app/paths';
  import { enhance } from '$app/forms';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import ExecutionHistory from '$lib/components/ExecutionHistory.svelte';
  let { data, form } = $props();
  let busy = $state(false);
  let root = $derived(`${base}/projects/${encodeURIComponent(data.project.id)}`);
</script>

<svelte:head><title>{data.project.name} · История промпта</title></svelte:head>
<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <header class="rounded-lg border border-line bg-panel p-4">
    <a href={`${root}/prompts`} class="text-sm text-accent">Все промпты</a>
    <h1 class="mt-2 text-xl font-semibold break-words">{data.prompt?.text ?? 'Архивный промпт'}</h1>
    <ProjectNavigation projectId={data.project.id} current="prompts" />
  </header>
  {#if data.prompt}
    <form
      method="POST"
      action="?/start"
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
      class="space-y-3 rounded-lg border border-line bg-panel p-4"
    >
      <h2 class="font-semibold">Выполнить промпт · версия {data.prompt.revision}</h2>
      <fieldset disabled={busy} class="space-y-2">
        <legend class="text-sm text-muted">Подключения моделей</legend>
        {#each data.project.connections as model (model.connection_id)}<label
            class="flex items-center gap-2 text-sm"
            ><input type="checkbox" name="connection" value={model.connection_id} checked />
            {model.name}</label
          >{/each}
        {#if data.project.search_engines.length}<label class="flex items-center gap-2 text-sm"
            ><input type="checkbox" name="search" value="yes" checked /> Включить поиск</label
          >{/if}
        <label class="flex items-center gap-2 text-sm"
          ><input type="checkbox" name="confirm" value="yes" required /> Подтверждаю возможные расходы
          API</label
        >
        <button
          class="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          disabled={busy || !data.project.connections.length}
          >{busy ? 'Запуск…' : 'Выполнить'}</button
        >
      </fieldset>
    </form>
  {/if}
  {#if form?.message}<p role="alert" class="text-sm text-danger">
      {form.message} Проверьте историю перед повторным запуском.
    </p>{/if}
  <ExecutionHistory
    items={data.history.items}
    cursor={data.history.cursor}
    root={`${root}/prompts/${data.promptId}`}
    projectRoot={root}
  />
</main>
