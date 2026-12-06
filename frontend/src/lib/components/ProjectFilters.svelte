<script lang="ts">
  import { untrack } from 'svelte';
  import Button from '$lib/ui/Button.svelte';
  import Badge from '$lib/ui/Badge.svelte';
  import {
    hasAnalyticsDraftChanges,
    periodPreset,
    periodPresets,
    presetDates,
    validateAnalyticsQuery,
    type PeriodPreset,
  } from '$lib/analytics-filters';
  import type { AnalyticsQuery } from '$lib/analytics-types';
  import type { MentionFilterOptions } from '$lib/project-prompts';

  let {
    applied,
    options,
    error = '',
    onApply,
  }: {
    applied: AnalyticsQuery;
    options: MentionFilterOptions;
    error?: string;
    onApply: (query: AnalyticsQuery) => void;
  } = $props();

  // The parent keys this form by the applied URL, so browser history restores the draft.
  let draft = $state<AnalyticsQuery>(untrack(() => ({ ...applied })));
  let preset = $state<PeriodPreset | null>(untrack(() => periodPreset(applied)));
  let validation = $state('');
  let dirty = $derived(hasAnalyticsDraftChanges(applied, draft));

  const selectClass =
    'min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent';
  const fieldClass = 'flex min-w-0 flex-col gap-1 text-xs font-medium text-muted';
  const presetClass = (active: boolean) =>
    `rounded-md border border-line px-3 py-1.5 text-sm focus-visible:outline-2 focus-visible:outline-accent ${active ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-canvas'}`;

  /** Period, series and completeness change the option scope, so detail filters reset. */
  function changeScope(next: AnalyticsQuery) {
    draft = { ...draft, ...next, connection_id: undefined, group: undefined, category: undefined };
    validation = '';
  }

  function changeDetail(next: AnalyticsQuery) {
    draft = { ...draft, ...next };
    validation = '';
  }

  function choosePeriod(days: PeriodPreset | null) {
    preset = days;
    if (days !== null) changeScope(presetDates(days));
    else if (!draft.start_date || !draft.end_date) changeScope(presetDates(30));
  }

  function submit(event: SubmitEvent) {
    event.preventDefault();
    try {
      validateAnalyticsQuery(draft);
      validation = '';
      onApply({ ...draft, model_key: undefined });
    } catch (e) {
      validation = e instanceof Error ? e.message : 'Некорректные фильтры';
    }
  }
</script>

<form
  aria-label="Фильтры главного экрана"
  onsubmit={submit}
  class="mt-4 space-y-3 rounded-lg border border-line bg-panel p-4"
>
  <div class="flex flex-wrap items-center justify-between gap-2">
    <div>
      <h2 class="text-base font-semibold text-ink">Фильтры</h2>
      <p class="mt-1 text-xs text-muted">Период и дата замеров определяются в UTC.</p>
    </div>
    <span aria-live="polite">
      {#if dirty}<Badge tone="warning">Есть неприменённые изменения</Badge>{/if}
    </span>
  </div>
  <fieldset class="space-y-2">
    <legend class="text-xs font-medium text-muted">Период</legend>
    <div class="flex flex-wrap gap-2">
      {#each periodPresets as days (days)}
        <button
          type="button"
          aria-pressed={preset === days}
          onclick={() => choosePeriod(days)}
          class={presetClass(preset === days)}>{days} дней</button
        >
      {/each}
      <button
        type="button"
        aria-pressed={preset === null}
        onclick={() => choosePeriod(null)}
        class={presetClass(preset === null)}>Свой период</button
      >
    </div>
    {#if preset === null}
      <div class="grid gap-3 sm:grid-cols-2">
        <label class={fieldClass}
          >Начало периода
          <input
            type="date"
            required
            value={draft.start_date ?? ''}
            onchange={(event) => changeScope({ start_date: event.currentTarget.value })}
            class={selectClass}
          />
        </label>
        <label class={fieldClass}
          >Конец периода
          <input
            type="date"
            required
            value={draft.end_date ?? ''}
            onchange={(event) => changeScope({ end_date: event.currentTarget.value })}
            class={selectClass}
          />
        </label>
      </div>
    {/if}
  </fieldset>
  <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
    <label class={fieldClass}
      >Серия замеров
      <select
        value={draft.series_key ?? ''}
        onchange={(event) => changeScope({ series_key: event.currentTarget.value || undefined })}
        class={selectClass}
      >
        <option value="">Все серии</option>
        {#each options.series as item (item.value)}<option value={item.value}>{item.label}</option
          >{/each}
      </select>
    </label>
    <label class={fieldClass}
      >Модель
      <select
        value={draft.connection_id ?? ''}
        onchange={(event) =>
          changeDetail({
            connection_id: event.currentTarget.value || undefined,
            group: undefined,
            category: undefined,
          })}
        class={selectClass}
      >
        <option value="">Все модели</option>
        {#each options.connections as item (item.value)}<option value={item.value}
            >{item.label}</option
          >{/each}
      </select>
    </label>
    <label class={fieldClass}
      >Группа промптов
      <select
        value={draft.group ?? ''}
        onchange={(event) =>
          changeDetail({ group: event.currentTarget.value || undefined, connection_id: undefined })}
        class={selectClass}
      >
        <option value="">Все группы</option>
        {#each options.groups as group (group)}<option value={group}>{group}</option>{/each}
      </select>
    </label>
    <label class={fieldClass}
      >Категория промптов
      <select
        value={draft.category ?? ''}
        onchange={(event) =>
          changeDetail({
            category: event.currentTarget.value || undefined,
            connection_id: undefined,
          })}
        class={selectClass}
      >
        <option value="">Все категории</option>
        {#each options.categories as category (category)}<option value={category}>{category}</option
          >{/each}
      </select>
    </label>
  </div>
  {#if error}<p role="alert" class="text-sm text-danger">{error}</p>{/if}
  {#if validation}<p role="alert" class="text-sm text-danger">{validation}</p>{/if}
  <div class="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-3">
    <Button variant="ghost" onclick={() => onApply({})}>Сбросить фильтры</Button>
    <Button variant="primary" type="submit">Применить фильтры</Button>
  </div>
</form>
