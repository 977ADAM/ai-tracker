<script lang="ts">
  import { base } from '$app/paths';
  import { notify } from '$lib/notifications';
  import { onMount, untrack } from 'svelte';
  import ConfirmDialog from '$lib/components/ConfirmDialog.svelte';
  import ProjectCard from '$lib/components/ProjectCard.svelte';
  import { projectRequest, isActiveMeasurement } from '$lib/project-client';
  import type { ProjectSummary, Page, MeasurementProgress } from '$lib/project-types';
  let { data }: { data: { projects: Page<ProjectSummary>; projectsError: string } } = $props();
  let projects = $state<ProjectSummary[]>(untrack(() => data.projects.items));
  let cursor = $state<string | null>(untrack(() => data.projects.cursor));
  let error = $state(untrack(() => data.projectsError));
  let busy = $state<string | null>(null);
  let deleteId = $state<string | null>(null);
  let pollingError = $state('');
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
      const page = await projectRequest<Page<ProjectSummary>>('/api/projects');
      while (page.cursor && page.items.length < target) {
        const next = await projectRequest<Page<ProjectSummary>>(
          '/api/projects?cursor=' + encodeURIComponent(page.cursor),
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
            .map((id) => projectRequest<MeasurementProgress>(`/api/measurements/${id}/progress`)),
        );
        if (disposed || ticket !== generation) return;
        for (const result of batch) {
          if (result.status === 'rejected') throw result.reason;
          updates.set(result.value.id, result.value);
        }
      }
      if ([...updates.values()].some((m) => !isActiveMeasurement(m.status))) {
        // Refresh cards only on a terminal transition, including their latest report.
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
    generation++;
    busy = p.id;
    error = '';
    try {
      const r = await projectRequest<{ status: string }>(
        `/api/projects/${p.id}/measurements`,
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
    if (!deleteId) return;
    generation++;
    busy = deleteId;
    try {
      await projectRequest(`/api/projects/${deleteId}`, 'DELETE');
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
    if (!cursor) return;
    generation++;
    busy = 'more';
    try {
      const page = await projectRequest<Page<ProjectSummary>>(
        '/api/projects?cursor=' + encodeURIComponent(cursor),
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
<main class="mx-auto max-w-[1600px] px-4 py-8 sm:px-6 lg:px-8">
  <div class="mb-8 flex flex-wrap items-center justify-between gap-4">
    <div>
      <h1 class="text-3xl font-semibold tracking-tight">Проекты</h1>
      <p class="mt-2 text-sm text-muted">Следите за тем, как модели упоминают ваш бренд.</p>
    </div>
    {#if projects.length || error}
      <a
        href={`${base}/projects/new`}
        class="rounded-xl bg-accent px-5 py-3 text-sm font-semibold text-on-accent hover:bg-accent-dark"
        >+ Создать проект</a
      >
    {/if}
  </div>
  {#if error}<p role="alert" class="mb-5 rounded-xl bg-danger-soft p-4 text-sm text-danger">
      {error}
    </p>{/if}
  {#if pollingError}<p role="status" class="mb-5 text-sm text-danger">{pollingError}</p>{/if}
  {#if projects.length}<div
      class="grid items-stretch gap-4 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4"
    >
      {#each projects as p (p.id)}<ProjectCard
          project={p}
          busy={busy === p.id}
          onStart={() => start(p)}
          onDelete={() => (deleteId = p.id)}
        />{/each}
    </div>{:else if !error}<div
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
  {#if cursor}<button
      class="mt-6 rounded-lg border border-line bg-panel px-5 py-2 text-sm"
      disabled={busy === 'more'}
      onclick={more}>Показать ещё</button
    >{/if}
  {#if deleteId}<ConfirmDialog
      title="Удалить проект?"
      description="Проект и все его замеры будут удалены."
      busy={!!busy}
      onConfirm={remove}
      onClose={() => (deleteId = null)}
    />{/if}
</main>
