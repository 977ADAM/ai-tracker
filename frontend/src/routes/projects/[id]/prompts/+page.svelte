<script lang="ts">
  import { base } from '$app/paths';
  import { enhance } from '$app/forms';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import ProjectSchedule from '$lib/components/ProjectSchedule.svelte';
  import ProjectBudget from '$lib/components/ProjectBudget.svelte';
  let { data, form } = $props();
  let root = $derived(`${base}/projects/${encodeURIComponent(data.project.id)}`);
  let selected = $state<string[]>([]);
  let busy = $state(false);
  let eligible = $derived(data.project.queries.flatMap((p) => (p.id ? [p.id] : [])));
  let groups = $derived([
    ...new Set(data.project.queries.map((p) => p.group).filter((g): g is string => Boolean(g))),
  ]);
  let chosen = $derived(selected.filter((id) => eligible.includes(id)));
  function selectGroup(group: string) {
    selected = [
      ...new Set([
        ...chosen,
        ...data.project.queries.flatMap((p) => (p.id && p.group === group ? [p.id] : [])),
      ]),
    ];
  }
</script>

<svelte:head><title>{data.project.name} · Промпты</title></svelte:head>
<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <header class="rounded-lg border border-line bg-panel p-4">
    <a class="text-sm text-accent" href={root}>{data.project.name}</a>
    <h1 class="mt-2 text-2xl font-semibold">Промпты</h1>
    <ProjectNavigation projectId={data.project.id} current="prompts" />
  </header>
  {#if form?.message}<p role="alert" class="text-sm text-danger">
      {form.message} Проверьте историю запусков перед повтором.
    </p>{/if}
  <form
    method="POST"
    action="?/start"
    use:enhance={() => {
      busy = true;
      return async ({ update }) => {
        try {
          await update({ reset: false });
        } finally {
          busy = false;
        }
      };
    }}
    class="space-y-4 rounded-lg border border-line bg-panel p-4"
  >
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h2 class="font-semibold">Активные промпты ({data.project.queries.length})</h2>
      <a href={`${root}/setup`} class="text-sm text-accent">Редактировать проект</a>
    </div>
    <fieldset disabled={busy} class="space-y-3">
      <legend class="text-sm text-muted">Выбрано: {chosen.length}</legend>
      <div class="flex flex-wrap gap-2 text-sm">
        <button
          type="button"
          class="rounded border border-line px-3 py-1 text-accent"
          onclick={() => (selected = [...eligible])}>Выбрать все</button
        ><button
          type="button"
          class="rounded border border-line px-3 py-1 text-accent"
          onclick={() => (selected = [])}>Снять выбор</button
        >{#each groups as group (group)}<button
            type="button"
            class="rounded border border-line px-3 py-1 text-accent"
            onclick={() => selectGroup(group)}>{group}</button
          >{/each}
      </div>
      {#each data.project.queries as prompt (prompt.id ?? prompt.text)}
        <div class="flex items-start gap-3 border-b border-line py-3 last:border-0">
          {#if prompt.id}<input
              aria-label={`Выбрать: ${prompt.text}`}
              type="checkbox"
              name="prompt"
              value={prompt.id}
              bind:group={selected}
              class="mt-1"
            />{/if}
          <div class="min-w-0 flex-1">
            {#if prompt.id}<a
                class="font-medium break-words text-accent"
                href={`${root}/prompts/${encodeURIComponent(prompt.id)}`}>{prompt.text}</a
              >{:else}<span>{prompt.text}</span>{/if}
            <p class="text-xs text-muted">
              Версия {prompt.revision ?? '—'} · {prompt.group ?? 'Без группы'} · {prompt.category ??
                'Без категории'}
            </p>
          </div>
        </div>
      {:else}<p class="text-sm text-muted">Добавьте промпты в настройках проекта.</p>{/each}
    </fieldset>
    <fieldset disabled={busy} class="space-y-2 border-t border-line pt-3">
      <legend class="text-sm font-medium">Модели для группового запуска</legend>
      {#each data.project.connections as model (model.connection_id)}<label
          class="flex items-center gap-2 text-sm"
          ><input type="checkbox" name="connection" value={model.connection_id} checked />
          {model.name}</label
        >{/each}
      {#if data.project.search_engines.length}<label class="flex items-center gap-2 text-sm"
          ><input type="checkbox" name="search" value="yes" checked /> Включить поиск</label
        >{/if}
      <label class="flex items-center gap-2 text-sm"
        ><input type="checkbox" name="confirm" value="yes" required /> Подтверждаю возможные расходы API</label
      >
      {#if chosen.length > 500}<p class="text-sm text-danger">
          Выберите не более 500 промптов за запуск.
        </p>{/if}
      <button
        class="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
        disabled={busy || !chosen.length || chosen.length > 500 || !data.project.connections.length}
        >{busy ? 'Запуск…' : `Выполнить выбранные (${chosen.length})`}</button
      >
    </fieldset>
  </form>
  <ProjectSchedule projectId={data.project.id} />
  <ProjectBudget projectId={data.project.id} />
</main>
