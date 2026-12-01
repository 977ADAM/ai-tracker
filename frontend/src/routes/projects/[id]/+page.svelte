<script lang="ts">
  import { notify } from '$lib/notifications';
  import { countLabel } from '$lib/count';
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import ProjectHeader from '$lib/components/ProjectHeader.svelte';
  import ProjectBudget from '$lib/components/ProjectBudget.svelte';
  import ProjectSchedule from '$lib/components/ProjectSchedule.svelte';
  import { onMount, untrack } from 'svelte';
  import type {
    Project,
    Measurement,
    MeasurementProgress,
    ModelRow,
    SearchRow,
    Page,
  } from '$lib/project-types';
  import {
    projectRequest,
    measurementLabels,
    percent,
    sameProgress,
    isActiveMeasurement,
  } from '$lib/project-client';
  import ConfirmDialog from '$lib/components/ConfirmDialog.svelte';
  import MeasurementReport from '$lib/components/MeasurementReport.svelte';
  let { data }: { data: { project: Project; history: Page<Measurement> } } = $props();
  let project = $state(untrack(() => data.project));
  let history = $state<Measurement[]>(untrack(() => data.history.items));
  let historyCursor = $state<string | null>(untrack(() => data.history.cursor));
  let selected = $state<Measurement | null>(
    untrack(
      () =>
        data.history.items.find((r) => isActiveMeasurement(r.status)) ??
        data.history.items[0] ??
        null,
    ),
  );
  let modelRows = $state<ModelRow[]>([]),
    searchRows = $state<SearchRow[]>([]);
  let modelCursor = $state<string | null>(null),
    searchCursor = $state<string | null>(null);
  let loading = $state(false),
    busy = $state(false),
    error = $state('');
  let deleteRun = $state<string | null>(null);
  let deleteProject = $state(false);
  let view = $state<'mentions' | 'sources'>('mentions');
  let loadedProject = untrack(() => data.project);
  let mutation = 0;
  let epoch = 0,
    disposed = false;
  let active = $derived(history.find((r) => isActiveMeasurement(r.status)));
  let ready = $derived(project.queries.length > 0 && project.connection_ids.length > 0);
  const rowKey = (r: ModelRow) => `${r.query_index}:${r.connection_id}`;
  async function rows(m: Measurement, more: 'model' | 'search' | null = null) {
    const ticket = epoch;
    const id = m.id;
    loading = true;
    try {
      if (more !== 'search') {
        const page = await projectRequest<Page<ModelRow>>(
          `/api/measurements/${id}/rows?kind=model&limit=100${more === 'model' && modelCursor ? '&cursor=' + encodeURIComponent(modelCursor) : ''}`,
        );
        if (ticket !== epoch || disposed) return;
        const map = new Map(modelRows.map((r) => [rowKey(r), r]));
        for (const r of page.items) map.set(rowKey(r), r);
        modelRows = [...map.values()];
        if (more === 'model' || modelRows.length <= 100) modelCursor = page.cursor;
      }
      if (m.snapshot.project.yandex_enabled && more !== 'model') {
        const page = await projectRequest<Page<SearchRow>>(
          `/api/measurements/${id}/rows?kind=search${more === 'search' && searchCursor ? '&cursor=' + encodeURIComponent(searchCursor) : ''}`,
        );
        if (ticket !== epoch || disposed) return;
        const map = new Map(searchRows.map((r) => [r.query_index, r]));
        for (const r of page.items) map.set(r.query_index, r);
        searchRows = [...map.values()];
        searchCursor = page.cursor;
      }
    } catch (e) {
      if (ticket === epoch && !disposed)
        error = e instanceof Error ? e.message : 'Не удалось загрузить ответы';
    } finally {
      if (ticket === epoch && !disposed) loading = false;
    }
  }
  async function choose(m: Measurement) {
    epoch++;
    selected = m;
    modelRows = [];
    searchRows = [];
    modelCursor = null;
    searchCursor = null;
    error = '';
    await rows(m);
  }
  async function refreshHistory() {
    const ticket = epoch;
    const page = await projectRequest<Page<Measurement>>(
      `/api/projects/${project.id}/measurements`,
    );
    if (disposed || ticket !== epoch) return;
    const map = new Map(history.map((r) => [r.id, r]));
    for (const r of page.items) map.set(r.id, r);
    history = [...map.values()].sort((a, b) => b.created_at.localeCompare(a.created_at));
    if (history.length <= 20) historyCursor = page.cursor;
  }
  async function start() {
    mutation++;
    busy = true;
    error = '';
    try {
      const r = await projectRequest<{ id: string; status: string }>(
        `/api/projects/${project.id}/measurements`,
        'POST',
      );
      notify(r.status === 'queued' ? 'Замер добавлен в очередь' : 'Замер запущен');
      await refreshHistory();
      const m = await projectRequest<Measurement>(`/api/measurements/${r.id}`);
      await choose(m);
    } catch (e) {
      error = e instanceof Error ? e.message : 'Ошибка запуска';
    } finally {
      busy = false;
    }
  }
  async function cancel() {
    if (!active) return;
    mutation++;
    busy = true;
    try {
      const m = await projectRequest<Measurement>(`/api/measurements/${active.id}/cancel`, 'POST');
      notify('Замер отменён');
      if (selected?.id === m.id) selected = m;
      await refreshHistory();
    } catch (e) {
      error = e instanceof Error ? e.message : 'Ошибка отмены';
    } finally {
      busy = false;
    }
  }
  async function remove() {
    if (!deleteRun) return;
    mutation++;
    busy = true;
    try {
      await projectRequest(`/api/measurements/${deleteRun}`, 'DELETE');
      notify('Замер удалён');
      history = history.filter((r) => r.id !== deleteRun);
      if (selected?.id === deleteRun) {
        selected = null;
        modelRows = [];
        searchRows = [];
      }
      deleteRun = null;
      await refreshHistory();
      if (!selected && history[0]) await choose(history[0]);
    } catch (e) {
      error = e instanceof Error ? e.message : 'Ошибка удаления';
    } finally {
      busy = false;
    }
  }
  async function renameProject(name: string, revision: number, id: string) {
    if (busy) return;
    if (project.id !== id || project.revision !== revision)
      throw new Error('Проект уже изменён. Сохраните свои правки отдельно и обновите страницу');
    mutation++;
    busy = true;
    try {
      const payload = {
        expected_revision: revision,
        name,
        brand: project.brand,
        site_url: project.site_url,
        include_subdomains: project.include_subdomains,
        brand_description: project.brand_description,
        brand_aliases: project.brand_aliases,
        queries: project.queries,
        competitors: project.competitors,
        connection_ids: project.connection_ids,
        yandex_enabled: project.yandex_enabled,
        yandex_region: project.yandex_region,
      };
      project = await projectRequest<Project>(`/api/projects/${project.id}`, 'PUT', payload);
      notify('Название проекта сохранено');
    } finally {
      busy = false;
    }
  }
  async function removeProject() {
    mutation++;
    busy = true;
    try {
      await projectRequest(`/api/projects/${project.id}`, 'DELETE');
      notify('Проект удалён');
      await goto(resolve('/'));
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось удалить проект';
      deleteProject = false;
    } finally {
      busy = false;
    }
  }
  async function moreHistory() {
    if (!historyCursor) return;
    const page = await projectRequest<Page<Measurement>>(
      `/api/projects/${project.id}/measurements?cursor=${encodeURIComponent(historyCursor)}`,
    );
    history = [...history, ...page.items];
    historyCursor = page.cursor;
  }
  $effect(() => {
    const incoming = data.project;
    if (incoming !== loadedProject) {
      loadedProject = incoming;
      epoch++;
      project = data.project;
      history = data.history.items;
      historyCursor = data.history.cursor;
      selected =
        data.history.items.find((r) => isActiveMeasurement(r.status)) ??
        data.history.items[0] ??
        null;
      modelRows = [];
      searchRows = [];
      if (selected) void rows(selected);
    }
  });
  onMount(() => {
    if (selected) void rows(selected);
    let pending = false;
    const timer = setInterval(async () => {
      if (pending || busy || loading) return;
      pending = true;
      const ticket = epoch;
      const action = mutation;
      const previous = active;
      const current = () => !disposed && ticket === epoch && action === mutation;
      try {
        if (!previous) {
          const page = await projectRequest<Page<Measurement>>(
            `/api/projects/${project.id}/measurements`,
          );
          if (!current()) return;
          const known = new Set(history.map((m) => m.id));
          const fresh = page.items.find((m) => !known.has(m.id));
          // Idle history is immutable until a new measurement is admitted.
          // Avoid rebuilding the report and list on every idle tick.
          if (!fresh) return;
          const map = new Map(history.map((m) => [m.id, m]));
          for (const m of page.items) map.set(m.id, m);
          history = [...map.values()].sort((a, b) => b.created_at.localeCompare(a.created_at));
          if (history.length <= 20) historyCursor = page.cursor;
          if (!selected) await choose(fresh);
          return;
        }
        const id = previous.id;
        const update = await projectRequest<MeasurementProgress>(
          `/api/measurements/${id}/progress`,
        );
        if (!current()) return;
        if (update.status === previous.status && sameProgress(previous.progress, update.progress))
          return;
        // Keep live analytics, but do not rebuild them on idle polling ticks.
        const m = await projectRequest<Measurement>(`/api/measurements/${id}`);
        if (!current()) return;
        history = history.map((r) => (r.id === m.id ? m : r));
        if (selected?.id === m.id) {
          selected = m;
          await rows(m);
        }
        if (current() && !isActiveMeasurement(m.status)) await refreshHistory();
      } catch (e) {
        if (current()) error = e instanceof Error ? e.message : 'Ошибка обновления';
      } finally {
        pending = false;
      }
    }, 5000);
    return () => {
      disposed = true;
      epoch++;
      clearInterval(timer);
    };
  });
</script>

<svelte:head><title>{project.name} · ИИ-трекинг</title></svelte:head>
<main class="mx-auto max-w-[1920px] px-4 py-5 sm:px-6">
  <ProjectHeader
    {project}
    bind:view
    {ready}
    active={!!active}
    {busy}
    onStart={start}
    onRename={renameProject}
  />
  <div class="mt-4 flex flex-wrap items-center justify-between gap-3">
    <p class="text-xs text-muted">
      {countLabel(project.queries.length, 'запрос', 'запроса', 'запросов')} × {countLabel(
        project.connection_ids.length,
        'модель',
        'модели',
        'моделей',
      )} = {countLabel(
        project.queries.length * project.connection_ids.length,
        'ответ',
        'ответа',
        'ответов',
      )}; до {countLabel(
        project.queries.length * project.connection_ids.length,
        'оценки',
        'оценок',
        'оценок',
      )} тональности{project.yandex_enabled ? `; ${project.queries.length} поисков Яндекса` : ''}.
    </p>
    <a href={resolve('/projects/[id]/setup', { id: project.id })} class="text-xs text-accent"
      >Мастер настройки</a
    >
  </div>
  {#key project.id}
    <ProjectSchedule projectId={project.id} />
    <ProjectBudget projectId={project.id} />
  {/key}
  {#if !ready}<div class="mt-6 rounded-xl border border-line bg-panel p-6">
      <h2 class="font-semibold">Проект создан</h2>
      <p class="mt-2 text-sm text-muted">
        Добавьте запросы и выберите модели внутри проекта, чтобы запустить первый замер.
      </p>
      <a
        href={resolve('/projects/[id]/setup', { id: project.id })}
        class="mt-4 inline-flex rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent"
        >Продолжить настройку</a
      >
    </div>{/if}
  {#if error}<p role="alert" class="mt-5 rounded-xl bg-danger-soft p-4 text-sm text-danger">
      {error}
    </p>{/if}
  {#if active}<div
      class="mt-6 flex flex-wrap items-center justify-between gap-4 rounded-xl bg-accent-soft p-4"
    >
      <div role="status">
        <strong class="text-sm">
          {active.status === 'queued' ? 'Замер в очереди' : 'Замер выполняется'}
        </strong>
        <p class="mt-1 text-xs">
          Ответы: {active.progress.model_done}/{active.progress.model_total} · Тональность: {active
            .progress.sentiment_done}/{active.progress.sentiment_total} · Яндекс: {active.progress
            .search_done}/{active.progress.search_total}
        </p>
      </div>
      <button
        disabled={busy}
        class="rounded-lg border border-line bg-panel px-4 py-2 text-sm"
        onclick={cancel}>Отменить замер</button
      >
    </div>{/if}
  <div class="mt-8 grid items-start gap-6 lg:grid-cols-[240px_minmax(0,1fr)]">
    <aside class="rounded-xl border border-line bg-panel p-4">
      <h2 class="font-semibold">История замеров</h2>
      <div class="mt-4 space-y-2">
        {#each history as m (m)}<div
            class="rounded-lg border p-3"
            class:border-accent={selected?.id === m.id}
            class:border-line={selected?.id !== m.id}
          >
            <button class="w-full text-left" onclick={() => choose(m)}
              ><span class="block text-xs text-muted"
                >{m.created_at.slice(0, 19).replace('T', ' ')} UTC</span
              ><span class="mt-1 block text-sm font-medium"
                >{measurementLabels[m.status] ?? m.status} · {percent(
                  m.aggregates.visibility,
                )}</span
              ></button
            >{#if !isActiveMeasurement(m.status)}<button
                aria-label="Удалить замер"
                class="mt-2 text-xs text-danger"
                onclick={() => (deleteRun = m.id)}>Удалить</button
              >{/if}
          </div>{/each}{#if !history.length}<p class="text-sm text-muted">
            Замеров пока нет.
          </p>{/if}{#if historyCursor}<button
            class="text-sm text-accent"
            onclick={() => moreHistory().catch((e) => (error = e.message))}>Показать ещё</button
          >{/if}
      </div>
    </aside>
    <div class="min-w-0">
      {#if selected}<div class="mb-4 flex flex-wrap justify-between gap-2">
          <h2 class="text-lg font-semibold">
            {measurementLabels[selected.status] ?? selected.status}
          </h2>
          <p class="text-xs text-muted">
            Снимок: {selected.snapshot.project.brand} · {countLabel(
              selected.snapshot.project.queries.length,
              'запрос',
              'запроса',
              'запросов',
            )}
          </p>
        </div>
        <MeasurementReport
          snapshot={selected}
          {view}
          {modelRows}
          {searchRows}
          {modelCursor}
          {searchCursor}
          {loading}
          onMore={(kind) => selected && rows(selected, kind)}
        />{:else}<div
          class="rounded-xl border border-dashed border-line p-10 text-center text-sm text-muted"
        >
          Результат появится здесь после запуска замера.
        </div>{/if}
    </div>
  </div>
  <section
    class="mt-12 flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-danger/30 bg-panel p-5"
    aria-labelledby="delete-project-title"
  >
    <div>
      <h2 id="delete-project-title" class="text-sm font-semibold text-ink">Удаление проекта</h2>
      <p class="mt-1 text-sm text-muted">Будут удалены проект и все его замеры.</p>
    </div>
    <button
      type="button"
      disabled={busy || !!active}
      onclick={() => (deleteProject = true)}
      class="rounded-xl border border-danger/50 px-4 py-2.5 text-sm font-medium text-danger transition hover:bg-danger-soft focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-danger disabled:opacity-40"
      >Удалить проект</button
    >
  </section>
  {#if deleteRun}<ConfirmDialog
      title="Удалить замер?"
      description="Ответы и отчёт этого замера будут удалены."
      {busy}
      onConfirm={remove}
      onClose={() => (deleteRun = null)}
    />{/if}
  {#if deleteProject}<ConfirmDialog
      title="Удалить проект?"
      description="Проект и все его замеры будут удалены."
      {busy}
      onConfirm={removeProject}
      onClose={() => (deleteProject = false)}
    />{/if}
</main>
