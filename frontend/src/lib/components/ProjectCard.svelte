<script lang="ts">
  import { base } from '$app/paths';
  import { providerIcon } from '$lib/provider-icon';
  import type { ProjectSummary } from '$lib/project-types';
  let {
    project,
    busy = false,
    actionsDisabled = false,
    onStart = () => {},
    onDelete = () => {},
  }: {
    project: ProjectSummary;
    busy?: boolean;
    actionsDisabled?: boolean;
    onStart?: () => void;
    onDelete?: () => void;
  } = $props();
  let active = $derived(project.active_measurement);
</script>

<article
  class="project-card flex flex-col rounded-2xl border border-line bg-panel shadow-sm transition-shadow hover:shadow-md"
  data-project-card
>
  <header>
    <div class="flex items-center justify-between gap-2">
      <a
        href={`${base}/projects/${project.id}`}
        class="min-w-0 flex-1 text-[22px] font-semibold tracking-tight text-ink hover:text-accent"
        title={project.name}><h2 class="truncate">{project.name}</h2></a
      >
      <div class="flex shrink-0 items-center gap-1">
        <button
          class="grid size-8 place-items-center rounded-lg text-danger hover:bg-danger-soft disabled:opacity-40"
          aria-label={`Удалить проект ${project.name}`}
          title="Удалить проект"
          disabled={actionsDisabled || busy || !!project.active_measurement}
          onclick={onDelete}
        >
          <svg
            width="21"
            height="21"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.7"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
            ><path
              d="M3 6h18M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7M14 10v7"
            /></svg
          >
        </button>
      </div>
    </div>
    <p class="mt-1 truncate text-sm text-muted" title={project.brand}>
      Бренд: <strong class="font-semibold">«{project.brand}»</strong>
    </p>
    <div class="mt-3 flex min-h-7 items-center gap-2">
      <div class="flex min-w-0 items-center gap-1" aria-label="Подключённые модели">
        {#each project.connections as c (c.connection_id)}<span
            class="grid size-7 shrink-0 place-items-center rounded-full bg-panel text-[11px] font-bold text-accent"
            title={c.name}
            aria-label={c.name}
          >
            {#if providerIcon(c.name)}
              <img
                src={`${base}/providers/${providerIcon(c.name)}.svg`}
                width="24"
                height="24"
                alt=""
              />
            {:else}{c.name.split(' · ')[0].slice(0, 2).toUpperCase()}{/if}
          </span>{/each}
        {#if !project.connections.length}<span class="text-xs text-muted">Модели не выбраны</span
          >{/if}
      </div>
    </div>
    <a
      href={project.site_url}
      target="_blank"
      rel="noopener noreferrer"
      class="mt-2 block truncate text-xs text-muted hover:text-accent"
      >{project.site_url.replace(/^https?:\/\//, '').replace(/\/$/, '')}</a
    >
  </header>
  <footer class="mt-4 border-t border-line pt-3">
    {#if active}
      <p
        class="rounded-lg bg-secondary-soft px-3 py-2 text-xs font-medium text-secondary"
        role="status"
      >
        {active.status === 'queued' ? 'Замер в очереди' : 'Замер выполняется'}
        · Получено {active.progress.model_done} из {active.progress.model_total} ответов
      </p>
    {:else}
      <button
        type="button"
        onclick={onStart}
        disabled={actionsDisabled || busy}
        class="rounded-xl bg-accent px-4 py-2 text-sm font-semibold text-on-accent transition hover:bg-accent-dark focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-wait disabled:opacity-50"
      >
        {busy ? 'Запускаем…' : 'Запустить замер'}
      </button>
    {/if}
  </footer>
</article>

<style>
  .project-card {
    padding: 18px;
    min-width: 0;
  }
</style>
