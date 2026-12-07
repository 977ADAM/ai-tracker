<script lang="ts">
  import { untrack } from 'svelte';
  import FilterToolbar from './FilterToolbar.svelte';
  import type { Snippet } from 'svelte';
  import {
    hasAnalyticsDraftChanges,
    includeSelected,
    modelOptions,
    optionsScope,
    periodPreset,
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

  import type { PromptOptions } from '$lib/prompt-analytics-types';

  let {
    applied,
    series,
    models,
    prompts,
    optionsLoading,
    optionsError,
    onApply,
    onRetry,
    actions,
    promptMode = false,
    promptOptionsData,
    label = 'Фильтры аналитики',
  }: {
    applied: AnalyticsQuery;
    series: AnalyticsSeriesItem[];
    models: AnalyticsModel[];
    prompts: AnalyticsPrompt[];
    optionsLoading: boolean;
    optionsError: string;
    onApply: (query: AnalyticsQuery) => void;
    onRetry: () => void;
    actions?: Snippet;
    promptMode?: boolean;
    promptOptionsData?: PromptOptions;
    label?: string;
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
  let sourceValues = $derived(
    draft.model_keys ??
      (draft.model_key
        ? [draft.model_key]
        : draft.connection_id
          ? (promptOptionsData?.models ?? models).some(
              (m) => m.connection_id === draft.connection_id,
            )
            ? [
                ...new Set(
                  (promptOptionsData?.models ?? models)
                    .filter((m) => m.connection_id === draft.connection_id)
                    .map((m) => m.model_key),
                ),
              ]
            : [`connection:${draft.connection_id}`]
          : undefined),
  );
  let groupValues = $derived(draft.groups ?? (draft.group ? [draft.group] : undefined));
  let modelItems = $derived.by(() => {
    let items = promptMode
      ? (promptOptionsData?.models ?? []).map((m) => ({
          value: m.model_key,
          label: `${m.name} · ${m.model} · ${m.model_key.slice(0, 8)}`,
          kind: undefined as string | undefined,
        }))
      : modelOptions(models).map((item) => ({
          ...item,
          kind: models.find((model) => model.model_key === item.value)?.kind,
        }));
    for (const key of sourceValues ?? []) {
      if (!items.some((item) => item.value === key))
        items = [
          ...items,
          {
            value: key,
            label: key.startsWith('connection:')
              ? `Подключение из ссылки: ${key.slice(11)}`
              : `Модель из ссылки: ${key.slice(0, 12)}`,
            kind: undefined,
          },
        ];
    }
    return items;
  });
  let groupItems = $derived.by(() => {
    let items = promptMode
      ? (promptOptionsData?.groups ?? []).map((value) => ({ value, label: value }))
      : promptOptions(prompts, 'group', draft.category);
    for (const value of groupValues ?? []) items = includeSelected(items, value, value);
    return items;
  });
  let categoryItems = $derived(
    includeSelected(
      promptMode
        ? (promptOptionsData?.categories ?? []).map((value) => ({ value, label: value }))
        : promptOptions(prompts, 'category', groupValues),
      draft.category ?? '',
      draft.category ?? '',
    ),
  );

  function changeScope(next: AnalyticsQuery) {
    draft = {
      ...draft,
      ...next,
      ...(promptMode
        ? {}
        : {
            model_key: undefined,
            model_keys: undefined,
            groups: undefined,
            connection_id: undefined,
            group: undefined,
            category: undefined,
          }),
    };
    validation = '';
  }

  function choosePeriod(days: PeriodPreset | null) {
    preset = days;
    if (days !== null) changeScope(presetDates(days));
    else if (!draft.start_date || !draft.end_date) changeScope(presetDates(30));
  }

  function reset() {
    draft = { complete_only: false };
    preset = 30;
    validation = '';
    onApply({});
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

<FilterToolbar
  {label}
  {draft}
  {preset}
  {dirty}
  {actions}
  {promptMode}
  disabled={scopeChanged || optionsLoading}
  {sourceValues}
  {groupValues}
  sources={modelItems}
  groups={groupItems}
  onSource={(values) => {
    const keys = values?.filter((value) => !value.startsWith('connection:'));
    if (values?.length && !keys?.length) {
      draft.model_key = undefined;
      draft.model_keys = undefined;
      draft.connection_id = values[0].slice(11);
    } else {
      draft.model_key = undefined;
      draft.model_keys = keys?.length ? keys : undefined;
      draft.connection_id = undefined;
    }
    validation = '';
  }}
  onGroup={(values) => {
    draft.group = undefined;
    draft.groups = values;
    validation = '';
  }}
  onPeriod={choosePeriod}
  onDates={changeScope}
  onSubmit={submit}
  onReset={reset}
>
  {#snippet extra()}
    {#if !promptMode}
      <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted"
        >Серия замеров
        <select
          value={draft.series_key ?? ''}
          onchange={(e) => changeScope({ series_key: e.currentTarget.value || undefined })}
          class="min-h-9 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink"
        >
          <option value="">Автоматический выбор серии</option>
          {#each seriesOptions as item (item.value)}<option value={item.value}>{item.label}</option
            >{/each}
        </select>
      </label>
    {:else}
      <label class="flex items-center gap-2 text-sm text-ink"
        ><input
          type="checkbox"
          checked={draft.complete_only ?? false}
          onchange={(e) => {
            draft.complete_only = e.currentTarget.checked;
          }}
        /> Только полные выполнения</label
      >
    {/if}
    <label class="flex min-w-0 flex-col gap-1 text-xs font-medium text-muted"
      >Категория промптов
      <select
        disabled={scopeChanged || optionsLoading}
        value={draft.category ?? ''}
        onchange={(e) => {
          draft.category = e.currentTarget.value || undefined;
        }}
        class="min-h-9 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink disabled:opacity-50"
      >
        <option value="">Все категории</option>
        {#each categoryItems as item (item.value)}<option value={item.value}>{item.label}</option
          >{/each}
      </select>
    </label>
  {/snippet}
  {#snippet messages()}
    {#if scopeChanged}<p class="text-xs text-muted">
        {promptMode
          ? 'Примените новый период или полноту выполнений, чтобы получить актуальные варианты фильтров.'
          : 'Примените новый период или серию, чтобы получить актуальные варианты фильтров.'}
      </p>{/if}
    {#if optionsLoading}<p class="text-xs text-muted">Загрузка вариантов фильтров…</p>{/if}
    {#if optionsError}<p class="text-sm text-danger">{optionsError}</p>
      <button type="button" onclick={onRetry} class="text-sm font-medium text-accent underline"
        >Повторить загрузку вариантов</button
      >{/if}
    {#if draft.connection_id && (draft.model_key || draft.model_keys?.length)}<p
        class="text-xs text-muted"
      >
        Дополнительный фильтр подключения из ссылки: {draft.connection_id}
      </p>{/if}
    {#if validation}<p role="alert" class="text-sm text-danger">{validation}</p>{/if}
  {/snippet}
</FilterToolbar>
