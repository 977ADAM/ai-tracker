<script lang="ts">
  import { onMount } from 'svelte';
  import { base } from '$app/paths';
  import { projectRequest, ProjectRequestError } from '$lib/project-client';
  import { notify } from '$lib/notifications';
  import {
    defaultSchedule,
    localDate,
    scheduleDate,
    scheduleOutcomes,
    schedulePayload,
  } from '$lib/schedule-client';
  import type {
    Page,
    ScheduleFrequency,
    ScheduleInput,
    SchedulePreviewResponse,
    ScheduleResponse,
    ScheduleRun,
  } from '$lib/project-types';

  let { projectId }: { projectId: string } = $props();
  let saved = $state<ScheduleResponse | null>(null);
  let draft = $state<ScheduleInput>(defaultSchedule());
  let expanded = $state(false);
  let busy = $state(false);
  let error = $state('');
  let conflict = $state(false);
  let preview = $state<{ key: string; dates: string[] } | null>(null);
  let history = $state<ScheduleRun[]>([]);
  let cursor = $state<string | null>(null);
  let historyBusy = $state(false);
  let historyLoaded = $state(false);
  let historyError = $state('');
  let disposed = false;
  const weekdays = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
  const zones = [
    'UTC',
    'Europe/Moscow',
    'Europe/Paris',
    'Europe/Berlin',
    'Asia/Yekaterinburg',
    'Asia/Almaty',
  ];
  const field =
    'mt-1 block w-full rounded-md border border-line bg-panel px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-accent';
  const button =
    'rounded-md border border-line bg-panel px-3 py-2 text-sm hover:bg-hover focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-40';
  const path = () => `/api/v1/projects/${encodeURIComponent(projectId)}/schedule`;
  let payload = $derived(schedulePayload(draft));
  let payloadKey = $derived(JSON.stringify(payload));
  let changed = $derived(
    saved !== null &&
      (saved.schedule === null || payloadKey !== JSON.stringify(schedulePayload(saved.schedule))),
  );

  function message(e: unknown) {
    return e instanceof Error ? e.message : 'Не удалось выполнить запрос';
  }

  function apply(value: ScheduleResponse) {
    saved = value;
    draft = value.schedule ? schedulePayload(value.schedule) : defaultSchedule();
    preview = null;
    conflict = false;
  }

  async function load() {
    if (busy) return;
    busy = true;
    error = '';
    try {
      const value = await projectRequest<ScheduleResponse>(path());
      if (!disposed) apply(value);
    } catch (e) {
      if (!disposed) error = message(e);
    } finally {
      if (!disposed) busy = false;
    }
  }

  function changeFrequency(frequency: ScheduleFrequency) {
    draft.frequency = frequency;
    if (frequency === 'weekly' && !draft.weekdays?.length) draft.weekdays = [1];
    if (frequency === 'monthly') draft.month_day ??= 1;
    if (frequency === 'interval') {
      draft.interval_days ??= 14;
      if (!draft.anchor_date) {
        try {
          draft.anchor_date = localDate(new Date(), draft.timezone.trim());
        } catch {
          draft.anchor_date = '';
        }
      }
    }
  }

  function toggleDay(day: number, checked: boolean) {
    const days = new Set(draft.weekdays ?? []);
    if (checked) days.add(day);
    else days.delete(day);
    draft.weekdays = [...days];
  }

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (!saved || busy || conflict || !changed) return;
    busy = true;
    error = '';
    try {
      const value = await projectRequest<ScheduleResponse>(path(), 'PUT', {
        expected_revision: saved.revision,
        schedule: payload,
      });
      if (!disposed) {
        apply(value);
        notify('Расписание сохранено');
      }
    } catch (e) {
      if (!disposed) {
        conflict = e instanceof ProjectRequestError && e.status === 409;
        error = conflict ? '' : message(e);
      }
    } finally {
      if (!disposed) busy = false;
    }
  }

  async function showPreview() {
    if (!saved || busy) return;
    busy = true;
    error = '';
    preview = null;
    const key = payloadKey;
    try {
      const value = await projectRequest<SchedulePreviewResponse>(path() + '/preview', 'POST', {
        schedule: payload,
        count: 5,
      });
      if (!disposed && key === payloadKey) preview = { key, dates: value.occurrences };
    } catch (e) {
      if (!disposed) error = message(e);
    } finally {
      if (!disposed) busy = false;
    }
  }

  async function loadHistory(more = false) {
    if (historyBusy || (more && !cursor)) return;
    historyBusy = true;
    historyError = '';
    try {
      const suffix = more && cursor ? '&cursor=' + encodeURIComponent(cursor) : '';
      const value = await projectRequest<Page<ScheduleRun>>(path() + '/runs?limit=20' + suffix);
      if (!disposed) {
        const items = new Map((more ? history : []).map((run) => [run.scheduled_for, run]));
        for (const run of value.items) items.set(run.scheduled_for, run);
        history = [...items.values()];
        cursor = value.cursor;
        historyLoaded = true;
      }
    } catch (e) {
      if (!disposed) historyError = message(e);
    } finally {
      if (!disposed) historyBusy = false;
    }
  }

  function toggleExpanded() {
    expanded = !expanded;
    if (expanded) void loadHistory();
  }

  onMount(() => {
    void load();
    return () => {
      disposed = true;
    };
  });
</script>

<section
  class="mt-4 rounded-lg border border-line bg-panel p-4 sm:p-5"
  aria-label="Расписание выполнений"
>
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div>
      <h2 class="font-semibold">Расписание выполнений</h2>
      {#if saved}
        <p class="mt-1 text-sm text-muted">
          {saved.schedule?.enabled ? 'Автоматические запуски включены' : 'Только ручные запуски'}
          {#if !saved.scheduler_enabled}
            · Планировщик выключен на сервере{/if}
        </p>
        {#if saved.schedule?.enabled && saved.schedule.next_run_at}
          <p class="mt-1 text-xs text-muted">
            {saved.scheduler_enabled
              ? 'Следующий запланированный запуск'
              : 'Дата по сохранённому расписанию'}:
            {scheduleDate(saved.schedule.next_run_at, saved.schedule.timezone)} · {saved.schedule
              .timezone}
          </p>
        {/if}
      {:else if busy}
        <p class="mt-1 text-sm text-muted" role="status">Загрузка расписания…</p>
      {/if}
    </div>
    <div class="flex flex-wrap gap-2">
      {#if saved && !changed && !conflict}
        <button type="button" class={button} onclick={load} disabled={busy}
          >Обновить расписание</button
        >
      {/if}
      <button type="button" class={button} aria-expanded={expanded} onclick={toggleExpanded}>
        {expanded ? 'Свернуть расписание' : 'Настроить расписание'}
      </button>
    </div>
  </div>
  {#if !saved && error}
    <p role="alert" class="mt-3 text-sm text-danger">{error}</p>
    <button type="button" class={button} onclick={load} disabled={busy}>Повторить загрузку</button>
  {/if}
  {#if expanded && saved}
    {#if !saved.scheduler_enabled}
      <p class="mt-4 rounded-lg bg-canvas p-3 text-sm text-muted">
        Общий планировщик отключён. Настройки можно сохранить, но автоматические запуски не будут
        создаваться, пока он выключен.
      </p>
    {/if}
    <form class="mt-4" onsubmit={save}>
      <fieldset disabled={busy} class="min-w-0 space-y-4">
        <legend class="sr-only">Настройки расписания</legend>
        <label class="flex items-center gap-2 text-sm font-medium">
          <input type="checkbox" bind:checked={draft.enabled} />Автоматические запуски
        </label>
        <div class="grid gap-4 sm:grid-cols-3">
          <label class="text-sm font-medium"
            >Периодичность
            <select
              class={field}
              value={draft.frequency}
              onchange={(e) => changeFrequency(e.currentTarget.value as ScheduleFrequency)}
            >
              <option value="daily">Ежедневно</option>
              <option value="weekly">По дням недели</option>
              <option value="monthly">Ежемесячно</option>
              <option value="interval">Через интервал</option>
            </select>
          </label>
          <label class="text-sm font-medium"
            >Время запуска
            <input type="time" required class={field} bind:value={draft.time} />
          </label>
          <label class="text-sm font-medium"
            >Часовой пояс (IANA)
            <input
              required
              maxlength="128"
              class={field}
              bind:value={draft.timezone}
              list="schedule-zones"
              placeholder="Europe/Moscow"
            />
            <datalist id="schedule-zones">
              {#each zones as zone (zone)}<option value={zone}></option>{/each}
            </datalist>
          </label>
        </div>
        {#if draft.frequency === 'weekly'}
          <fieldset>
            <legend class="text-sm font-medium">Дни недели</legend>
            <div class="mt-2 flex flex-wrap gap-2">
              {#each weekdays as day, i (day)}
                <label
                  class="flex items-center gap-2 rounded-lg border border-line px-3 py-2 text-sm"
                >
                  <input
                    type="checkbox"
                    checked={draft.weekdays?.includes(i + 1) ?? false}
                    onchange={(e) => toggleDay(i + 1, e.currentTarget.checked)}
                  />{day}
                </label>
              {/each}
            </div>
          </fieldset>
        {:else if draft.frequency === 'monthly'}
          <label class="block max-w-48 text-sm font-medium"
            >День месяца (1–28)
            <input
              type="number"
              min="1"
              max="28"
              step="1"
              required
              class={field}
              bind:value={draft.month_day}
            />
          </label>
        {:else if draft.frequency === 'interval'}
          <div class="grid gap-4 sm:grid-cols-2">
            <label class="text-sm font-medium"
              >Интервал в днях (1–365)
              <input
                type="number"
                min="1"
                max="365"
                step="1"
                required
                class={field}
                bind:value={draft.interval_days}
              />
            </label>
            <label class="text-sm font-medium"
              >Опорная дата
              <input
                type="date"
                required
                class={field}
                value={draft.anchor_date ?? ''}
                onchange={(e) => (draft.anchor_date = e.currentTarget.value)}
              />
            </label>
          </div>
        {/if}
        <p class="text-xs text-muted">
          Пропущенные во время простоя запуски не выполняются задним числом. Отключение расписания
          не отменяет уже созданные выполнения.
        </p>
        <div class="flex flex-wrap items-center gap-2">
          <button
            type="submit"
            disabled={conflict || !changed}
            class="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-on-accent disabled:opacity-40"
            >Сохранить расписание</button
          >
          <button type="button" class={button} onclick={showPreview}>Предпросмотр 5 запусков</button
          >
          {#if conflict}
            <button type="button" class={button} onclick={load}
              >Загрузить актуальные настройки (сбросить правки)</button
            >
          {/if}
        </div>
      </fieldset>
    </form>
    {#if conflict}
      <p role="alert" class="mt-3 text-sm text-danger">
        Расписание изменено другим сотрудником. Ваши правки сохранены в форме. Загрузите актуальные
        настройки перед повторным сохранением.
      </p>
    {/if}
    {#if error}<p role="alert" class="mt-3 text-sm text-danger">{error}</p>{/if}
    {#if preview && preview.key === payloadKey}
      <div class="mt-4 rounded-lg border border-line p-3">
        <h3 class="text-sm font-semibold">Ближайшие запланированные даты</h3>
        <p class="mt-1 text-xs text-muted">
          Предпросмотр настроек · {payload.timezone}. Не создаёт выполнения.
        </p>
        <ol class="mt-2 space-y-1 text-sm">
          {#each preview.dates as date (date)}<li>{scheduleDate(date, payload.timezone)}</li>{/each}
        </ol>
      </div>
    {/if}
    <div class="mt-5 border-t border-line pt-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="font-semibold">История автоматических запусков</h3>
        <button type="button" class={button} disabled={historyBusy} onclick={() => loadHistory()}
          >Обновить историю</button
        >
      </div>
      {#if historyError}<p role="alert" class="mt-2 text-sm text-danger">{historyError}</p>{/if}
      {#if historyBusy}<p role="status" class="mt-2 text-sm text-muted">Загрузка истории…</p>{/if}
      {#if historyLoaded && !history.length}<p class="mt-2 text-sm text-muted">
          Автоматических запусков пока нет.
        </p>{/if}
      {#if history.length}
        <p class="mt-2 text-xs text-muted">
          Время событий — UTC. Пропущенный период может быть представлен одной записью.
        </p>
        <ul class="mt-2 divide-y divide-line">
          {#each history as run (run.scheduled_for)}
            <li class="flex flex-wrap justify-between gap-2 py-2 text-sm">
              <div>
                {scheduleOutcomes[run.outcome]}
                <p class="text-xs text-muted">Версия расписания: {run.schedule_revision}</p>
                {#if run.batch_id}<a
                    class="text-xs text-accent"
                    href={`${base}/projects/${encodeURIComponent(projectId)}/batches/${encodeURIComponent(run.batch_id)}`}
                    >Открыть запуск</a
                  >{/if}
              </div>
              <div class="text-xs text-muted">{scheduleDate(run.scheduled_for, 'UTC')} UTC</div>
            </li>
          {/each}
        </ul>
      {/if}
      {#if cursor}<button
          type="button"
          class={button}
          disabled={historyBusy}
          onclick={() => loadHistory(true)}>Показать ещё запуски</button
        >{/if}
    </div>
  {/if}
</section>
