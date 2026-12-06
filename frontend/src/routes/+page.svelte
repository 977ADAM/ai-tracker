<script lang="ts">
  import { base } from '$app/paths';
  import { notify } from '$lib/notifications';
  import { onMount, untrack } from 'svelte';
  import ConfirmDialog from '$lib/components/ConfirmDialog.svelte';
  import ProjectCard from '$lib/components/ProjectCard.svelte';
  import ProjectsTable from '$lib/components/ProjectsTable.svelte';
  import Button from '$lib/ui/Button.svelte';
  import TextInput from '$lib/ui/TextInput.svelte';
  import {
    parseProjectView,
    projectSortOptions,
    projectViewKey,
    selectProjects,
    type ProjectSort,
    type ProjectView,
  } from '$lib/projects-workspace';
  import { projectRequest, isActiveMeasurement } from '$lib/project-client';
  import type { ProjectSummary, Page, MeasurementProgress } from '$lib/project-types';
  let { data }: { data: { projects: Page<ProjectSummary>; projectsError: string } } = $props();
  let projects = $state<ProjectSummary[]>(untrack(() => data.projects.items));
  let cursor = $state<string | null>(untrack(() => data.projects.cursor));
  let error = $state(untrack(() => data.projectsError));
  let busy = $state<string | null>(null);
  let deleteId = $state<string | null>(null);
  let pollingError = $state('');
  let view = $state<ProjectView>('table');
  let term = $state('');
  let sort = $state<ProjectSort>('server');
  let visibleProjects = $derived(selectProjects(projects, term, sort));
  let activeCount = $derived(projects.filter((project) => project.active_measurement).length);

  function changeView(next: ProjectView) {
    view = next;
    try {
      localStorage.setItem(projectViewKey, next);
    } catch {
      // Keep the selected view for this session.
    }
  }
  let disposed = false;
  let pending = false;
  let generation = 0;
  $effect(() => {
    generation++;
    projects = data.projects.items;
    cursor = data.projects.cursor;
    error = data.projectsError;
  });
  async function refresh(ticket = generation) {
    try {
      const target = projects.length;
      const page = await projectRequest<Page<ProjectSummary>>('/api/v1/projects');
      while (page.cursor && page.items.length < target) {
        const next = await projectRequest<Page<ProjectSummary>>(
          '/api/v1/projects?cursor=' + encodeURIComponent(page.cursor),
        );
        page.items.push(...next.items);
        page.cursor = next.cursor;
      }
      if (!disposed && ticket === generation) {
        projects = page.items;
        cursor = page.cursor;
        pollingError = '';
      }
    } catch (e) {
      if (!disposed && ticket === generation)
        pollingError = String(e instanceof Error ? e.message : e);
    }
  }
  async function poll() {
    if (disposed || pending || busy) return;
    const ids = projects.flatMap((p) => (p.active_measurement ? [p.active_measurement.id] : []));
    if (!ids.length) return;
    pending = true;
    const ticket = generation;
    try {
      const updates = new Map<string, MeasurementProgress>();
      for (let i = 0; i < ids.length; i += 5) {
        const batch = await Promise.allSettled(
          ids
            .slice(i, i + 5)
            .map((id) =>
              projectRequest<MeasurementProgress>(`/api/v1/measurements/${id}/progress`),
            ),
        );
        if (disposed || ticket !== generation) return;
        for (const result of batch) {
          if (result.status === 'rejected') throw result.reason;
          updates.set(result.value.id, result.value);
        }
      }
      if ([...updates.values()].some((m) => !isActiveMeasurement(m.status))) {
        // Refresh the list so a terminal measurement is no longer shown as active.
        await refresh(ticket);
        return;
      }
      projects = projects.map((p) => {
        const active = p.active_measurement;
        const update = active && updates.get(active.id);
        return active && update
          ? {
              ...p,
              active_measurement: { ...active, status: update.status, progress: update.progress },
            }
          : p;
      });
      pollingError = '';
    } catch {
      // A run might have been deleted in another session. Reconcile the list.
      if (!disposed && ticket === generation) await refresh(ticket);
    } finally {
      pending = false;
    }
  }
  async function start(p: ProjectSummary) {
    if (busy || p.active_measurement) return;
    generation++;
    busy = p.id;
    error = '';
    try {
      const r = await projectRequest<{ status: string }>(
        `/api/v1/projects/${p.id}/measurements`,
        'POST',
      );
      notify(r.status === 'queued' ? 'Замер добавлен в очередь' : 'Замер запущен');
      await refresh();
    } catch (e) {
      error = e instanceof Error ? e.message : 'Ошибка запуска';
    } finally {
      busy = null;
    }
  }
  async function remove() {
    if (!deleteId || busy) return;
    generation++;
    busy = deleteId;
    try {
      await projectRequest(`/api/v1/projects/${deleteId}`, 'DELETE');
      notify('Проект удалён');
      deleteId = null;
      await refresh();
    } catch (e) {
      error = e instanceof Error ? e.message : 'Ошибка удаления';
    } finally {
      busy = null;
    }
  }
  async function more() {
    if (!cursor || busy) return;
    generation++;
    busy = 'more';
    try {
      const page = await projectRequest<Page<ProjectSummary>>(
        '/api/v1/projects?cursor=' + encodeURIComponent(cursor),
      );
      projects = [...projects, ...page.items];
      cursor = page.cursor;
    } catch (e) {
      error = e instanceof Error ? e.message : 'Ошибка загрузки';
    } finally {
      busy = null;
    }
  }
  onMount(() => {
    try {
      view = parseProjectView(localStorage.getItem(projectViewKey));
    } catch {
      // The default table view also works without storage.
    }
    const timer = setInterval(() => {
      void poll();
    }, 5000);
    return () => {
      disposed = true;
      clearInterval(timer);
    };
  });
</script>

<svelte:head><title>Проекты · ИИ-трекинг</title></svelte:head>
<main class="mx-auto max-w-[1600px] min-w-0 px-4 py-6 sm:px-6">
  <div class="mb-5 flex flex-wrap items-center justify-between gap-4">
    <div>
      <h1 class="text-2xl font-semibold tracking-tight">Проекты</h1>
      <p class="mt-1 text-sm text-muted">Мониторинг видимости клиентских брендов в нейросетях.</p>
    </div>
    {#if projects.length || error}
      <a
        href={`${base}/projects/new`}
        class="rounded-md bg-accent px-4 py-2 text-sm font-medium text-on-accent hover:bg-accent-dark"
        >+ Создать проект</a
      >
    {/if}
  </div>
  {#if error}<p role="alert" class="mb-5 rounded-xl bg-danger-soft p-4 text-sm text-danger">
      {error}
    </p>{/if}
  {#if pollingError}<p role="status" class="mb-5 text-sm text-danger">{pollingError}</p>{/if}
  {#if projects.length}
    <div class="mb-4 space-y-3 rounded-lg border border-line bg-panel p-3">
      <div class="flex flex-wrap items-center justify-between gap-3">
        <p class="text-sm font-medium tabular-nums">
          Загружено: {projects.length}
          <span class="ml-2 font-normal text-muted">Активных замеров: {activeCount}</span>
        </p>
        <div class="flex gap-1" role="group" aria-label="Вид проектов">
          <Button
            size="sm"
            variant={view === 'table' ? 'primary' : 'secondary'}
            aria-pressed={view === 'table'}
            onclick={() => changeView('table')}>Таблица</Button
          >
          <Button
            size="sm"
            variant={view === 'cards' ? 'primary' : 'secondary'}
            aria-pressed={view === 'cards'}
            onclick={() => changeView('cards')}>Карточки</Button
          >
        </div>
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <div class="min-w-45 flex-1 sm:max-w-sm">
          <TextInput
            type="search"
            bind:value={term}
            aria-label="Поиск проектов"
            placeholder="Название, бренд или сайт"
          />
        </div>
        <label class="flex flex-wrap items-center gap-2 text-xs text-muted">
          Сортировка
          <select
            bind:value={sort}
            class="min-h-9 rounded-md border border-line bg-panel px-2 text-[13px] text-ink focus-visible:outline-2 focus-visible:outline-accent"
          >
            {#each projectSortOptions as option (option.value)}
              <option value={option.value}>{option.label}</option>
            {/each}
          </select>
        </label>
        {#if term || sort !== 'server'}
          <Button
            size="sm"
            variant="ghost"
            onclick={() => {
              term = '';
              sort = 'server';
            }}>Сбросить</Button
          >
        {/if}
      </div>
      <p class="text-xs text-muted" aria-live="polite">
        Показано: {visibleProjects.length} из {projects.length} загруженных.
        {#if cursor}Поиск и сортировка применяются только к загруженным проектам.{/if}
      </p>
    </div>
    {#if visibleProjects.length === 0}
      <div class="rounded-lg border border-dashed border-line bg-panel px-4 py-10 text-center">
        <h2 class="font-semibold">Проекты не найдены</h2>
        <p class="mt-2 text-sm text-muted">
          Измените запрос{cursor ? ' или загрузите следующую страницу' : ''}.
        </p>
      </div>
    {:else if view === 'table'}
      <ProjectsTable
        projects={visibleProjects}
        {busy}
        onStart={start}
        onDelete={(project) => (deleteId = project.id)}
      />
    {:else}
      <div class="grid items-stretch gap-4 md:grid-cols-2 2xl:grid-cols-3">
        {#each visibleProjects as p (p.id)}
          <ProjectCard
            project={p}
            busy={busy === p.id}
            actionsDisabled={busy !== null}
            onStart={() => start(p)}
            onDelete={() => (deleteId = p.id)}
          />
        {/each}
      </div>
    {/if}
  {:else if !error}<div
      class="rounded-2xl border border-dashed border-line bg-panel px-6 py-20 text-center"
    >
      <h2 class="text-xl font-semibold">Узнайте, видят ли нейросети ваш бренд</h2>
      <ol class="mx-auto mt-8 grid max-w-3xl gap-6 text-left sm:grid-cols-3 sm:gap-8">
        <li>
          <span
            class="mb-3 grid size-8 place-items-center rounded-full bg-accent-soft text-sm font-semibold text-accent"
            aria-hidden="true">1</span
          >
          <h3 class="text-sm font-semibold text-ink">Добавьте бренд и сайт</h3>
          <p class="mt-2 text-sm leading-5 text-muted">Укажите, чей бренд нужно отслеживать.</p>
        </li>
        <li>
          <span
            class="mb-3 grid size-8 place-items-center rounded-full bg-accent-soft text-sm font-semibold text-accent"
            aria-hidden="true">2</span
          >
          <h3 class="text-sm font-semibold text-ink">Подготовьте запросы</h3>
          <p class="mt-2 text-sm leading-5 text-muted">
            Получите предложения автоматически или добавьте свои запросы.
          </p>
        </li>
        <li>
          <span
            class="mb-3 grid size-8 place-items-center rounded-full bg-accent-soft text-sm font-semibold text-accent"
            aria-hidden="true">3</span
          >
          <h3 class="text-sm font-semibold text-ink">Получите первый отчёт</h3>
          <p class="mt-2 text-sm leading-5 text-muted">
            Выберите модели и запустите замер видимости и тональности.
          </p>
        </li>
      </ol>
      <a
        href={`${base}/projects/new`}
        class="mt-6 inline-flex rounded-xl bg-accent px-5 py-3 text-sm font-semibold text-on-accent"
        >Создать проект</a
      >
    </div>{/if}
  {#if cursor}
    <div class="mt-4 flex justify-center">
      <Button loading={busy === 'more'} disabled={busy !== null} onclick={more}>Показать ещё</Button
      >
    </div>
  {/if}
  {#if deleteId}<ConfirmDialog
      title="Удалить проект?"
      description="Проект и все его замеры будут удалены."
      busy={!!busy}
      onConfirm={remove}
      onClose={() => (deleteId = null)}
    />{/if}
</main>
