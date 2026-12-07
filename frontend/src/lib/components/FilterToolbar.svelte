<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { AnalyticsQuery } from '$lib/analytics-types';
  import { presetDates, periodPresets, type PeriodPreset } from '$lib/analytics-filters';
  import type { ProviderId } from '$lib/types';
  import ProviderLogo from './ProviderLogo.svelte';
  import Button from '$lib/ui/Button.svelte';

  type Option = { value: string; label: string; kind?: string };
  let {
    label,
    draft,
    sourceValues,
    groupValues,
    sources,
    groups,
    preset,
    dirty,
    disabled = false,
    onSource,
    onGroup,
    onPeriod,
    onDates,
    onSubmit,
    onReset,
    extra,
    messages,
    actions,
    promptMode = false,
  }: {
    label: string;
    draft: AnalyticsQuery;
    sourceValues: string[] | undefined;
    groupValues: string[] | undefined;
    sources: Option[];
    groups: Option[];
    preset: PeriodPreset | null;
    dirty: boolean;
    disabled?: boolean;
    onSource: (value: string[] | undefined) => void;
    onGroup: (value: string[] | undefined) => void;
    onPeriod: (value: PeriodPreset | null) => void;
    onDates: (value: AnalyticsQuery) => void;
    onSubmit: (event: SubmitEvent) => void;
    onReset: () => void;
    extra: Snippet;
    messages?: Snippet;
    actions?: Snippet;
    promptMode?: boolean;
  } = $props();
  let panel = $state<'date' | 'extra' | 'sources' | 'groups' | null>(null);
  const known = new Set<string>([
    'openai',
    'google',
    'google-ai-overviews',
    'deepseek',
    'anthropic',
    'xai',
    'perplexity',
    'yandex',
    'yandex-gensearch',
    'mistral',
  ]);
  let selected = $derived(
    sourceValues ? sources.filter((s) => sourceValues?.includes(s.value)) : sources,
  );
  let selectedGroups = $derived(
    groupValues ? groups.filter((g) => groupValues?.includes(g.value)) : groups,
  );
  function toggleSelection(
    items: Option[],
    values: string[] | undefined,
    value: string,
    update: (values: string[] | undefined) => void,
  ) {
    const current = values ?? items.map((item) => item.value);
    const next = current.includes(value) ? current.filter((v) => v !== value) : [...current, value];
    if (next.length && next.length <= 50)
      update(
        next.length === items.length && items.every((item) => next.includes(item.value))
          ? undefined
          : next,
      );
  }
  let logos = $derived(
    [
      ...new Set(
        selected.map((s) => s.kind).filter((kind): kind is ProviderId => !!kind && known.has(kind)),
      ),
    ].slice(0, 3),
  );
  let dates = $derived(
    draft.start_date !== undefined || draft.end_date !== undefined ? draft : presetDates(30),
  );
  const formatDate = (date: string | undefined) =>
    date ? date.split('-').reverse().join('.') : '—';
  const countLabel = (n: number) =>
    `${n} ${n % 100 >= 11 && n % 100 <= 14 ? 'источников' : n % 10 === 1 ? 'источник' : n % 10 >= 2 && n % 10 <= 4 ? 'источника' : 'источников'}`;
  const control =
    'relative flex min-h-11 min-w-0 items-center gap-2 rounded-lg border border-line bg-panel px-3 text-sm text-ink focus-within:outline-2 focus-within:outline-accent';
  const input =
    'min-h-9 min-w-0 rounded-md border border-line bg-panel px-3 py-1.5 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent';
  function toggle(value: 'date' | 'extra' | 'sources' | 'groups') {
    panel = panel === value ? null : value;
  }
</script>

{#snippet chevron()}
  <svg
    aria-hidden="true"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="2"
    class="size-4 shrink-0 text-muted"><path d="m6 9 6 6 6-6" /></svg
  >
{/snippet}
<form aria-label={label} onsubmit={onSubmit} class="space-y-2">
  <div class="flex flex-wrap items-center gap-3 rounded-xl bg-subtle p-3">
    <button
      type="button"
      aria-label="Модель"
      aria-expanded={panel === 'sources'}
      {disabled}
      onclick={() => toggle('sources')}
      class={`${control} min-w-[min(100%,15rem)] flex-[1_1_15rem] hover:bg-hover disabled:opacity-50`}
    >
      {#if logos.length}
        <span class="flex shrink-0 items-center gap-1" aria-hidden="true">
          {#each logos as kind (kind)}<ProviderLogo id={kind} />{/each}
        </span>
      {/if}
      <span class="shrink-0 rounded-md bg-success-soft px-2 py-1.5 font-medium text-success"
        >{countLabel(selected.length)}</span
      >
      <span class="ml-auto">{@render chevron()}</span>
    </button>
    <button
      type="button"
      aria-label="Группа промптов"
      aria-expanded={panel === 'groups'}
      {disabled}
      onclick={() => toggle('groups')}
      class={`${control} min-w-[min(100%,12rem)] flex-[1_1_15rem] hover:bg-hover disabled:opacity-50`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        class="size-5 shrink-0 text-muted"
        ><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect
          x="14"
          y="3"
          width="7"
          height="7"
          rx="1.5"
        /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect
          x="14"
          y="14"
          width="7"
          height="7"
          rx="1.5"
        /></svg
      >
      <span class="truncate"
        >{!groupValues
          ? 'Все группы'
          : selectedGroups.length === 1
            ? selectedGroups[0].label
            : `Группы: ${selectedGroups.length}`}</span
      ><span class="ml-auto">{@render chevron()}</span>
    </button>
    <button
      type="button"
      aria-label="Выбрать период"
      aria-expanded={panel === 'date'}
      title="Период (UTC)"
      onclick={() => toggle('date')}
      class={`${control} flex-[0_1_auto] justify-between gap-4 hover:bg-hover`}
    >
      <span class="whitespace-nowrap tabular-nums"
        >{formatDate(dates.start_date)} – {formatDate(dates.end_date)}</span
      >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        class="size-5 shrink-0 text-muted"
        ><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M16 3v4M8 3v4M3 10h18" /></svg
      >
    </button>
    {@render actions?.()}
    <button
      type="button"
      aria-label="Дополнительные фильтры"
      title="Дополнительные фильтры"
      aria-expanded={panel === 'extra'}
      onclick={() => toggle('extra')}
      class={`${control} shrink-0 hover:bg-hover`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.7"
        class="size-5 text-muted"
        ><path d="M4 7h16M4 12h16M4 17h16" /><circle
          cx="8"
          cy="7"
          r="2"
          fill="var(--ui-panel)"
        /><circle cx="16" cy="12" r="2" fill="var(--ui-panel)" /><circle
          cx="10"
          cy="17"
          r="2"
          fill="var(--ui-panel)"
        /></svg
      >
      {#if draft.series_key || draft.category || (promptMode && draft.complete_only)}<span
          class="size-2 rounded-full bg-accent"
          aria-label="Дополнительные фильтры активны"
        ></span>{/if}
    </button>
    {#if dirty}<Button variant="primary" type="submit">Применить фильтры</Button>{/if}
  </div>
  {#if (panel === 'sources' || panel === 'groups') && !disabled}
    {@const items = panel === 'sources' ? sources : groups}
    {@const values = panel === 'sources' ? sourceValues : groupValues}
    {@const update = panel === 'sources' ? onSource : onGroup}
    <fieldset class="space-y-2 rounded-lg border border-line bg-panel p-3">
      <legend class="px-1 text-xs text-muted"
        >{panel === 'sources' ? 'Источники' : 'Группы промптов'}</legend
      >
      <div class="flex items-center justify-between gap-2">
        <button
          type="button"
          class="text-sm text-accent underline"
          onclick={() => update(undefined)}>Выбрать все</button
        >
        <button type="button" class="text-sm text-accent" onclick={() => (panel = null)}
          >Готово</button
        >
      </div>
      <div class="max-h-64 space-y-1 overflow-y-auto">
        {#each items as item (item.value)}
          {@const checked = !values || values.includes(item.value)}
          <div class="flex items-center gap-2 rounded-md p-2 text-sm hover:bg-hover">
            <label class="flex min-w-0 flex-1 items-center gap-2">
              <input
                type="checkbox"
                {checked}
                disabled={checked
                  ? (values?.length ?? items.length) <= 1 || (values?.length ?? items.length) > 51
                  : (values?.length ?? items.length) >= 50}
                onchange={() => toggleSelection(items, values, item.value, update)}
              />
              {#if item.kind && known.has(item.kind)}<ProviderLogo
                  id={item.kind as ProviderId}
                />{/if}
              <span class="min-w-0 flex-1 break-words">{item.label}</span>
            </label>
            <button
              type="button"
              aria-label={`Только ${item.label}`}
              class="shrink-0 text-xs text-accent"
              onclick={() => update([item.value])}>Только этот</button
            >
          </div>
        {:else}<p class="text-sm text-muted">Нет доступных вариантов</p>{/each}
      </div>
      <p class="text-xs text-muted">
        Оставьте хотя бы один вариант. До 50 отдельных значений или все.
      </p>
    </fieldset>
  {/if}
  {#if panel === 'date'}
    <fieldset class="space-y-3 rounded-lg border border-line bg-panel p-3">
      <legend class="px-1 text-xs text-muted">Период (UTC)</legend>
      <div class="flex flex-wrap gap-2">
        {#each periodPresets as days (days)}
          <button
            type="button"
            aria-pressed={preset === days}
            onclick={() => onPeriod(days)}
            class={`rounded-md border border-line px-3 py-1.5 text-sm ${preset === days ? 'bg-accent-soft text-accent' : 'hover:bg-hover'}`}
            >{days} дней</button
          >
        {/each}
        <button
          type="button"
          aria-pressed={preset === null}
          onclick={() => onPeriod(null)}
          class={`rounded-md border border-line px-3 py-1.5 text-sm ${preset === null ? 'bg-accent-soft text-accent' : 'hover:bg-hover'}`}
          >Свой период</button
        >
      </div>
      {#if preset === null}
        <div class="grid gap-3 sm:grid-cols-2">
          <label class="flex flex-col gap-1 text-xs text-muted"
            >Начало периода<input
              type="date"
              required
              value={draft.start_date ?? ''}
              onchange={(e) => onDates({ start_date: e.currentTarget.value })}
              class={input}
            /></label
          >
          <label class="flex flex-col gap-1 text-xs text-muted"
            >Конец периода<input
              type="date"
              required
              value={draft.end_date ?? ''}
              onchange={(e) => onDates({ end_date: e.currentTarget.value })}
              class={input}
            /></label
          >
        </div>
      {/if}
    </fieldset>
  {/if}
  {#if panel === 'extra'}
    <div class="rounded-lg border border-line bg-panel p-3">
      <div class="grid gap-3 sm:grid-cols-2">{@render extra()}</div>
      <div class="mt-3 flex justify-end">
        <Button variant="ghost" onclick={onReset}>Сбросить фильтры</Button>
      </div>
    </div>
  {/if}
  {#if dirty}<p aria-live="polite" class="text-xs text-warning">
      Есть неприменённые изменения
    </p>{/if}
  {@render messages?.()}
</form>
