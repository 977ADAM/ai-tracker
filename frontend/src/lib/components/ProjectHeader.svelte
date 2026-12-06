<script lang="ts">
  import { base } from '$app/paths';
  import Button from '$lib/ui/Button.svelte';
  import Badge from '$lib/ui/Badge.svelte';
  import TextInput from '$lib/ui/TextInput.svelte';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import type { Project } from '$lib/project-types';
  let {
    project,
    view = $bindable('mentions'),
    ready = false,
    active = false,
    busy = false,
    onStart,
    onRename,
  }: {
    project: Pick<Project, 'id' | 'name' | 'brand' | 'revision'> &
      Partial<Pick<Project, 'site_url'>>;
    view?: 'mentions' | 'sources';
    ready?: boolean;
    active?: boolean;
    busy?: boolean;
    onStart: () => void;
    onRename: (name: string, revision: number, id: string) => Promise<void>;
  } = $props();
  let editing = $state(false),
    name = $state(''),
    error = $state('');
  let editRevision = 0;
  let editId = '';
  async function rename(e: SubmitEvent) {
    e.preventDefault();
    if (busy) return;
    error = '';
    if (!name.trim()) {
      error = 'Укажите название проекта';
      return;
    }
    try {
      await onRename(name.trim(), editRevision, editId);
      editing = false;
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось изменить название';
    }
  }
  function edit() {
    name = project.name;
    editRevision = project.revision;
    editId = project.id;
    editing = true;
    error = '';
  }
</script>

<nav aria-label="Хлебные крошки" class="mb-3 flex min-w-0 items-center gap-2 text-xs text-muted">
  <a href={`${base}/`} aria-label="Главная" class="hover:text-accent">⌂</a><span aria-hidden="true"
    >›</span
  ><a href={`${base}/`} aria-label="Проекты" class="shrink-0 hover:text-accent">Проекты</a><span
    aria-hidden="true">›</span
  ><span aria-current="page" class="truncate text-muted">{project.name}</span>
</nav>
<header class="rounded-lg border border-line bg-panel px-4 py-4 sm:px-5">
  <div class="flex flex-wrap items-start justify-between gap-4">
    <div class="min-w-0 flex-[1_1_280px]">
      {#if editing}<form onsubmit={rename} class="flex flex-wrap items-center gap-2">
          <div class="min-w-40 flex-1">
            <TextInput aria-label="Название проекта" bind:value={name} maxlength={100} required />
          </div>
          <Button type="submit" variant="primary" disabled={busy}>Сохранить</Button>
          <Button variant="ghost" disabled={busy} onclick={() => (editing = false)}>Отмена</Button>
        </form>
        {#if error}<p role="alert" class="mt-2 text-xs text-danger">{error}</p>{/if}{:else}<div
          class="flex min-w-0 items-start gap-2"
        >
          <h1
            class="min-w-0 text-2xl font-semibold tracking-tight break-words text-ink"
            title={project.name}
          >
            {project.name}
          </h1>
          <button
            aria-label="Изменить название проекта"
            disabled={busy}
            onclick={edit}
            class="mt-0.5 grid size-7 shrink-0 place-items-center rounded-lg text-lg text-muted hover:bg-accent-soft hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
            >✎</button
          >
        </div>{/if}
      <div class="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
        <p>Бренд: <strong class="font-medium text-ink">«{project.brand}»</strong></p>
        {#if project.site_url}
          <span class="min-w-0 break-all" title={project.site_url}>{project.site_url}</span>
        {/if}
        {#if active}<Badge tone="info">Есть активный замер</Badge>
        {:else if !ready}<Badge tone="warning">Требуется настройка</Badge>{/if}
      </div>
    </div>
    <div class="flex flex-wrap items-center gap-2">
      <a
        href={`${base}/projects/${encodeURIComponent(project.id)}/setup`}
        class="inline-flex min-h-9 items-center justify-center rounded-md border border-line bg-panel px-3 py-1.5 text-[13px] font-medium text-ink transition hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
        >Мастер настройки</a
      >
      <Button
        variant="primary"
        aria-label="Запустить замер"
        title="Запустить новый замер"
        disabled={busy || active || !ready}
        onclick={onStart}><span aria-hidden="true">↻</span>Запустить замер</Button
      >
    </div>
  </div>
  <ProjectNavigation projectId={project.id} current="measurements" />
  <div role="group" aria-label="Разделы отчёта" class="mt-3 flex flex-wrap items-center gap-2">
    <button
      aria-pressed={view === 'mentions'}
      onclick={() => (view = 'mentions')}
      class={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition focus-visible:outline-2 focus-visible:outline-accent ${view === 'mentions' ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-canvas'}`}
      ><span aria-hidden="true">▦</span>Все упоминания</button
    ><button
      aria-pressed={view === 'sources'}
      onclick={() => (view = 'sources')}
      class={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition focus-visible:outline-2 focus-visible:outline-accent ${view === 'sources' ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-canvas'}`}
      ><span aria-hidden="true">↗</span>Источники упоминаний</button
    >
  </div>
</header>
