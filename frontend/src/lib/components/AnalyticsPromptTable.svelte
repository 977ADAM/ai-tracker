<script lang="ts">
  import Badge from '$lib/ui/Badge.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Checkbox from '$lib/ui/Checkbox.svelte';
  import TextInput from '$lib/ui/TextInput.svelte';
  import { analyticsPercent } from '$lib/analytics-format';
  import {
    assessPrompt,
    filterPromptRows,
    defaultWeakThreshold,
    promptCategoryLabel,
    type PromptRow,
    type PromptSort,
  } from '$lib/analytics-prompts';

  let { rows, kind }: { rows: PromptRow[]; kind: 'prompts' | 'groups' } = $props();
  const controlsId = $props.id();
  let term = $state('');
  let sort = $state<PromptSort>('visibility');
  let ascending = $state(true);
  let weakOnly = $state(false);
  let threshold = $state(defaultWeakThreshold);
  let page = $state(1);
  const pageSize = 25;
  const number = new Intl.NumberFormat('ru-RU');
  const columns = [
    { key: 'name', label: 'Название' },
    { key: 'visibility', label: 'Видимость' },
    { key: 'coverage', label: 'Покрытие' },
    { key: 'positive_sentiment', label: 'Позитивная тональность' },
    { key: 'brand_mentions', label: 'Ответы с брендом' },
    { key: 'successful_answers', label: 'Успешные ответы' },
  ] as const;
  let isPrompts = $derived(kind === 'prompts');
  let title = $derived(isPrompts ? 'Эффективность промптов' : 'Эффективность групп');
  let ranked = $derived(filterPromptRows(rows, term, sort, ascending, weakOnly, threshold, kind));
  let weakCount = $derived(rows.filter((row) => assessPrompt(row, threshold) === 'weak').length);
  let insufficientCount = $derived(
    rows.filter((row) => assessPrompt(row, threshold) === 'insufficient').length,
  );
  let pageCount = $derived(Math.max(1, Math.ceil(ranked.length / pageSize)));
  let currentPage = $derived(Math.min(page, pageCount));
  let visible = $derived(ranked.slice((currentPage - 1) * pageSize, currentPage * pageSize));

  function changeSort(key: PromptSort) {
    ascending =
      key === sort
        ? !ascending
        : key === 'name' ||
          key === 'visibility' ||
          key === 'coverage' ||
          key === 'positive_sentiment';
    sort = key;
    page = 1;
  }
</script>

<section aria-label={title} class="space-y-3">
  <h3 class="font-semibold text-ink">{title}</h3>
  {#if rows.length === 0}
    <p class="text-sm text-muted">
      {isPrompts
        ? 'Нет данных по промптам в выбранной выборке.'
        : 'Нет данных по группам в выбранной выборке.'}
    </p>
  {:else}
    {#if isPrompts}
      <div class="space-y-2 rounded-lg border border-line bg-canvas p-3 text-sm">
        <p class="font-medium text-ink">
          Слабые запросы: {number.format(weakCount)} из {number.format(rows.length)}
        </p>
        <p class="text-xs text-muted">
          Недостаточно данных: {number.format(insufficientCount)}. Слабый запрос — видимость ниже
          выбранного порога при покрытии от 80% и минимум трёх успешных ответах. Это ориентир для
          дальнейшего анализа, не статистический тест.
        </p>
        <div class="flex flex-wrap items-end gap-3">
          <label class="flex flex-col gap-1 text-xs font-medium text-muted">
            Порог видимости
            <select
              bind:value={threshold}
              onchange={() => (page = 1)}
              class="rounded-lg border border-line bg-panel px-3 py-2 text-sm text-ink"
            >
              <option value={0.25}>25%</option>
              <option value={0.5}>50%</option>
              <option value={0.75}>75%</option>
            </select>
          </label>
          <label for={`${controlsId}-weak`} class="flex items-center gap-2 py-2 text-sm text-ink">
            <Checkbox
              id={`${controlsId}-weak`}
              bind:checked={weakOnly}
              onchange={() => (page = 1)}
            />
            Только слабые запросы
          </label>
        </div>
      </div>
    {/if}
    <label
      for={`${controlsId}-search`}
      class="flex max-w-md flex-col gap-1 text-xs font-medium text-muted"
    >
      {isPrompts ? 'Поиск промптов' : 'Поиск групп'}
      <TextInput
        id={`${controlsId}-search`}
        type="search"
        bind:value={term}
        oninput={() => (page = 1)}
        placeholder={isPrompts ? 'Текст, группа или категория' : 'Название группы'}
      />
    </label>
    <p class="text-xs text-muted">
      Найдено: {number.format(ranked.length)} из {number.format(rows.length)}
    </p>
    {#if ranked.length === 0}
      <p class="text-sm text-muted">Нет результатов по выбранным условиям.</p>
    {:else}
      <div class="overflow-x-auto rounded-md border border-line">
        <table aria-label={title} class="w-full text-left text-sm">
          <thead class="border-b border-line bg-subtle text-xs text-muted">
            <tr>
              {#each columns as column (column.key)}
                <th
                  scope="col"
                  aria-sort={sort === column.key
                    ? ascending
                      ? 'ascending'
                      : 'descending'
                    : undefined}
                  class="px-3 py-2"
                >
                  <button
                    type="button"
                    onclick={() => changeSort(column.key)}
                    class="font-medium whitespace-nowrap hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
                    >{column.key === 'name'
                      ? isPrompts
                        ? 'Промпт'
                        : 'Группа'
                      : column.label}{sort === column.key ? (ascending ? ' ↑' : ' ↓') : ''}</button
                  >
                </th>
              {/each}
              {#if isPrompts}<th scope="col" class="px-3 py-2">Оценка</th>{/if}
            </tr>
          </thead>
          <tbody>
            {#each visible as row (row.key)}
              {@const assessment = assessPrompt(row, threshold)}
              {@const known =
                row.sentiment.positive + row.sentiment.neutral + row.sentiment.negative}
              <tr class="border-b border-line last:border-0 hover:bg-hover">
                <th
                  scope="row"
                  class="max-w-lg min-w-52 px-3 py-2 text-left font-medium break-words text-ink"
                >
                  {row.name}
                  {#if isPrompts}<span class="mt-1 block text-xs font-normal text-muted"
                      >{row.group || 'Без группы'} · {promptCategoryLabel(row.category)}</span
                    >{/if}
                </th>
                <td class="min-w-24 px-3 py-2 tabular-nums">
                  {analyticsPercent(row.visibility)}
                  {#if row.visibility !== null}<div
                      aria-hidden="true"
                      class="mt-1 h-1.5 overflow-hidden rounded-full bg-canvas"
                    >
                      <div
                        class="h-full rounded-full bg-accent"
                        style:width={`${row.visibility * 100}%`}
                      ></div>
                    </div>{/if}
                </td>
                <td class="px-3 py-2 tabular-nums">{analyticsPercent(row.coverage)}</td>
                <td class="min-w-32 px-3 py-2 tabular-nums">
                  {analyticsPercent(row.positive_sentiment)}
                  <span class="mt-1 block text-xs text-muted"
                    >{number.format(row.sentiment.positive)} из {number.format(known)} известных. Нейтральных:
                    {number.format(row.sentiment.neutral)}, отрицательных: {number.format(
                      row.sentiment.negative,
                    )}, не определено: {number.format(row.sentiment.unknown)}</span
                  >
                </td>
                <td class="px-3 py-2 tabular-nums">{number.format(row.brand_mentions)}</td>
                <td class="px-3 py-2 whitespace-nowrap tabular-nums"
                  >{number.format(row.successful_answers)} / {number.format(
                    row.planned_answers,
                  )}</td
                >
                {#if isPrompts}
                  <td class="min-w-32 px-3 py-2 text-xs">
                    {#if assessment === 'weak'}
                      <Badge tone="warning">Слабый запрос</Badge>
                    {:else if assessment === 'insufficient'}
                      <Badge>Недостаточно данных</Badge>
                    {:else}
                      <Badge>Не ниже порога</Badge>
                    {/if}
                  </td>
                {/if}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      {#if pageCount > 1}
        <nav
          aria-label={isPrompts ? 'Страницы промптов' : 'Страницы групп'}
          class="flex flex-wrap items-center justify-between gap-2 text-sm"
        >
          <Button size="sm" onclick={() => (page = currentPage - 1)} disabled={currentPage === 1}>
            Назад
          </Button>
          <span class="text-muted">{currentPage} / {pageCount}</span>
          <Button
            size="sm"
            onclick={() => (page = currentPage + 1)}
            disabled={currentPage === pageCount}
          >
            Далее
          </Button>
        </nav>
      {/if}
    {/if}
  {/if}
</section>
