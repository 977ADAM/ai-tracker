<script lang="ts">
  import { untrack } from 'svelte';
  import Button from '$lib/ui/Button.svelte';
  import Badge from '$lib/ui/Badge.svelte';
  import {
    hasAnalyticsDraftChanges,
    includeSelected,
    modelOptions,
    optionsScope,
    periodPreset,
    periodPresets,
    presetDates,
    promptOptions,
    validateAnalyticsQuery,
    type PeriodPreset,
  } from '$lib/analytics-filters';
  import type {
    AnalyticsModel,
    AnalyticsPrompt,
    AnalyticsQuery,
    AnalyticsSeriesItem,
  } from '$lib/analytics-types';

  let {
    applied,
    series,
    models,
    prompts,
    optionsLoading,
    optionsError,
    onApply,
    onRetry,
  }: {
    applied: AnalyticsQuery;
    series: AnalyticsSeriesItem[];
    models: AnalyticsModel[];
    prompts: AnalyticsPrompt[];
    optionsLoading: boolean;
    optionsError: string;
    onApply: (query: AnalyticsQuery) => void;
    onRetry: () => void;
  } = $props();

  // The parent keys this form by the applied URL, so browser history restores the draft.
  let draft = $state<AnalyticsQuery>(untrack(() => ({ ...applied })));
  let preset = $state<PeriodPreset | null>(untrack(() => periodPreset(applied)));
  let validation = $state('');
  let dirty = $derived(hasAnalyticsDraftChanges(applied, draft));
  let scopeChanged = $derived(
    JSON.stringify(optionsScope(draft)) !== JSON.stringify(optionsScope(applied)),
  );
  let seriesOptions = $derived(
    includeSelected(
      series.map((item) => ({
        value: item.series_key,
        label: `${item.last_created_at.slice(0, 10)} · ${item.completed_count}/${item.measurement_count} завершено · ${item.series_key.slice(0, 8)}`,
      })),
      draft.series_key ?? '',
      `Серия из ссылки: ${draft.series_key ?? ''}`,
    ),
  );
  let modelItems = $derived(
    includeSelected(
      modelOptions(models),
      draft.model_key ?? '',
      `Модель из ссылки: ${draft.model_key?.slice(0, 12) ?? ''}`,
    ),
  );
  let groupItems = $derived(
    includeSelected(
      promptOptions(prompts, 'group', draft.category),
      draft.group ?? '',
      draft.group ?? '',
    ),
  );
  let categoryItems = $derived(
    includeSelected(
      promptOptions(prompts, 'category', draft.group),
      draft.category ?? '',
      draft.category ?? '',
    ),
  );

  function changeScope(next: AnalyticsQuery) {
    draft = {
      ...draft,
      ...next,
      model_key: undefined,
      connection_id: undefined,
      group: undefined,
      category: undefined,
    };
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
      onApply({ ...draft });
    } catch (e) {
      validation = e instanceof Error ? e.message : 'Некорректные фильтры';
    }
  }
</script>

<form
  aria-label="Фильтры аналитики"
  onsubmit={submit}
  class="space-y-3 rounded-lg border border-line bg-panel p-4"
>
  <div>
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 class="text-base font-semibold text-ink">Фильтры аналитики</h2>
      <span aria-live="polite">
        {#if dirty}<Badge tone="warning">Есть неприменённые изменения</Badge>{/if}
      </span>
    </div>
    <p class="mt-1 text-xs text-muted">
      Период и дата замеров определяются в UTC. Фильтры сохраняются в ссылке.
    </p>
    {#if draft.connection_id && draft.model_key}
      <p class="mt-1 text-xs text-muted">
        Дополнительный фильтр подключения из ссылки: {draft.connection_id}
      </p>
    {/if}
  </div>
  <fieldset class="space-y-2">
    <legend class="text-xs font-medium text-muted">Период</legend>
    <div class="flex flex-wrap gap-2">
      {#each periodPresets as days (days)}
        <button
          type="button"
          aria-pressed={preset === days}
          onclick={() => choosePeriod(days)}
          class={`rounded-md border border-line px-3 py-1.5 text-sm focus-visible:outline-2 focus-visible:outline-accent ${preset === days ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-canvas'}`}
          >{days} дней</button
        >
      {/each}
      <button
        type="button"
        aria-pressed={preset === null}
        onclick={() => choosePeriod(null)}
        class={`rounded-md border border-line px-3 py-1.5 text-sm focus-visible:outline-2 focus-visible:outline-accent ${preset === null ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-canvas'}`}
        >Свой период</button
      >
    </div>
    {#if preset === null}
      <div class="grid gap-3 sm:grid-cols-2">
        <label class="flex flex-col gap-1 text-xs font-medium text-muted"
          >Начало периода
          <input
            type="date"
            required
            value={draft.start_date ?? ''}
            onchange={(event) => changeScope({ start_date: event.currentTarget.value })}
            class="min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent"
          />
        </label>
        <label class="flex flex-col gap-1 text-xs font-medium text-muted"
          >Конец периода
          <input
            type="date"
            required
            value={draft.end_date ?? ''}
            onchange={(event) => changeScope({ end_date: event.currentTarget.value })}
            class="min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent"
          />
        </label>
      </div>
    {/if}
  </fieldset>
  <div class="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
    <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted"
      >Серия замеров
      <select
        value={draft.series_key ?? ''}
        onchange={(event) => changeScope({ series_key: event.currentTarget.value || undefined })}
        class="min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent"
      >
        <option value="">Автоматический выбор серии</option>
        {#each seriesOptions as item (item.value)}<option value={item.value}>{item.label}</option
          >{/each}
      </select>
    </label>
    <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted"
      >Модель
      <select
        disabled={scopeChanged || optionsLoading}
        value={draft.model_key ?? (draft.connection_id ? `connection:${draft.connection_id}` : '')}
        onchange={(event) => {
          draft.model_key = event.currentTarget.value || undefined;
          draft.connection_id = undefined;
        }}
        class="min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50"
      >
        <option value="">Все модели</option>
        {#if draft.connection_id && !draft.model_key}<option
            value={`connection:${draft.connection_id}`}
            >Подключение из ссылки: {draft.connection_id}</option
          >{/if}
        {#each modelItems as item (item.value)}<option value={item.value}>{item.label}</option
          >{/each}
      </select>
    </label>
    <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted"
      >Группа промптов
      <select
        disabled={scopeChanged || optionsLoading}
        value={draft.group ?? ''}
        onchange={(event) => {
          draft.group = event.currentTarget.value || undefined;
        }}
        class="min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50"
      >
        <option value="">Все группы</option>
        {#each groupItems as item (item.value)}<option value={item.value}>{item.label}</option
          >{/each}
      </select>
    </label>
    <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted"
      >Категория промптов
      <select
        disabled={scopeChanged || optionsLoading}
        value={draft.category ?? ''}
        onchange={(event) => {
          draft.category = event.currentTarget.value || undefined;
        }}
        class="min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-50"
      >
        <option value="">Все категории</option>
        {#each categoryItems as item (item.value)}<option value={item.value}>{item.label}</option
          >{/each}
      </select>
    </label>
  </div>
  <label class="flex items-center gap-2 text-sm text-ink">
    <input
      type="checkbox"
      checked={draft.complete_only ?? true}
      onchange={(event) => changeScope({ complete_only: event.currentTarget.checked })}
      class="accent-accent"
    />
    Только полные замеры
  </label>
  {#if scopeChanged}<p class="text-xs text-muted">
      Примените новый период, серию или полноту замеров, чтобы получить актуальные модели, группы и
      категории. Детальные фильтры сброшены в черновике.
    </p>{/if}
  {#if optionsLoading}<p class="text-xs text-muted">Загрузка вариантов фильтров…</p>{/if}
  {#if optionsError}
    <p class="text-sm text-danger">{optionsError}</p>
    <button type="button" onclick={onRetry} class="text-sm font-medium text-accent underline"
      >Повторить загрузку вариантов</button
    >
  {/if}
  {#if validation}<p role="alert" class="text-sm text-danger">{validation}</p>{/if}
  <div class="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-3">
    <Button variant="ghost" onclick={() => onApply({})}>Сбросить фильтры</Button>
    <Button variant="primary" type="submit">Применить фильтры</Button>
  </div>
</form>
