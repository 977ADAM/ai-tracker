<script lang="ts">
  import { onMount } from 'svelte';
  import { analyticsPercent } from '$lib/analytics-format';
  import {
    filterSources,
    getAnalyticsSearch,
    getAnalyticsSources,
    sortSearchSites,
    sourceFrequency,
    validateSources,
    validateSearch,
    type AnalyticsSearch,
    type AnalyticsSources,
    type SearchSort,
    type SourceSort,
  } from '$lib/analytics-sources';
  import type { AnalyticsDashboardReport, AnalyticsOverview } from '$lib/analytics-types';

  let {
    overview,
    initial,
    onReload,
  }: { overview: AnalyticsOverview; initial?: AnalyticsDashboardReport; onReload?: () => void } =
    $props();
  let sources = $state<AnalyticsSources | null>(null);
  let search = $state<AnalyticsSearch | null>(null);
  let sourcesLoading = $state(true);
  let searchLoading = $state(true);
  let sourcesError = $state('');
  let searchError = $state('');
  let term = $state('');
  let sourceSort = $state<SourceSort>('answers');
  let sourceAscending = $state(false);
  let searchSort = $state<SearchSort>('visibility');
  let searchAscending = $state(false);
  let page = $state(1);
  const pageSize = 25;
  const number = new Intl.NumberFormat('ru-RU');
  const position = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
  let sourceController: AbortController | undefined;
  let searchController: AbortController | undefined;
  let denominator = $derived(overview.metrics.citation.denominator);
  let ranked = $derived(
    filterSources(sources?.sources ?? [], term, sourceSort, sourceAscending, denominator),
  );
  let pageCount = $derived(Math.max(1, Math.ceil(ranked.length / pageSize)));
  let currentPage = $derived(Math.min(page, pageCount));
  let visible = $derived(ranked.slice((currentPage - 1) * pageSize, currentPage * pageSize));
  let sites = $derived(sortSearchSites(search?.search ?? [], searchSort, searchAscending));
  let modelFiltered = $derived(
    overview.filters.model_key !== null || overview.filters.connection_id !== null || !!overview.filters.model_keys?.length,
  );

  const sourceColumns = [
    { key: 'domain', label: 'Домен' },
    { key: 'answers', label: 'Ответы' },
    { key: 'citations', label: 'Цитирования' },
    { key: 'frequency', label: 'Частота' },
  ] as const;
  const searchColumns = [
    { key: 'brand', label: 'Бренд / сайт' },
    { key: 'found', label: 'В выдаче' },
    { key: 'visibility', label: 'Видимость' },
    { key: 'average_position', label: 'Средняя позиция' },
  ] as const;

  function changeSourceSort(key: SourceSort) {
    sourceAscending = key === sourceSort ? !sourceAscending : key === 'domain';
    sourceSort = key;
    page = 1;
  }

  function changeSearchSort(key: SearchSort) {
    searchAscending =
      key === searchSort ? !searchAscending : key === 'brand' || key === 'average_position';
    searchSort = key;
  }

  async function loadSources() {
    sourceController?.abort();
    const controller = new AbortController();
    sourceController = controller;
    sourcesLoading = true;
    sourcesError = '';
    sources = null;
    page = 1;
    try {
      const result = initial
        ? validateSources(overview, initial)
        : await getAnalyticsSources(overview, controller.signal);
      if (!controller.signal.aborted) sources = result;
    } catch (e) {
      if (!controller.signal.aborted)
        sourcesError = e instanceof Error ? e.message : 'Не удалось загрузить источники';
    } finally {
      if (!controller.signal.aborted) sourcesLoading = false;
    }
  }

  async function loadSearch() {
    searchController?.abort();
    const controller = new AbortController();
    searchController = controller;
    searchLoading = true;
    searchError = '';
    search = null;
    try {
      const result = initial
        ? validateSearch(initial)
        : await getAnalyticsSearch(overview, controller.signal);
      if (!controller.signal.aborted) search = result;
    } catch (e) {
      if (!controller.signal.aborted)
        searchError = e instanceof Error ? e.message : 'Не удалось загрузить поисковую выдачу';
    } finally {
      if (!controller.signal.aborted) searchLoading = false;
    }
  }

  // Dashboard keys this component by the actual overview response.
  onMount(() => {
    void loadSources();
    void loadSearch();
    return () => {
      sourceController?.abort();
      searchController?.abort();
    };
  });
</script>

<section
  id="analytics-sources"
  aria-label="Источники цитирования"
  aria-busy={sourcesLoading}
  class="scroll-mt-24 space-y-3 rounded-lg border border-line bg-panel p-4"
>
  <div>
    <h2 class="text-lg font-semibold text-ink">Источники цитирования</h2>
    <p class="mt-1 text-xs text-muted">
      Внешние домены из сохранённых ответов. Сайт проекта исключён согласно настройкам замеров.
      Частота — доля ответов с доменом среди ответов с завершённым веб-поиском ({number.format(
        denominator,
      )}). Один ответ может содержать несколько доменов, поэтому сумма долей может превышать 100%.
    </p>
  </div>
  {#if sourcesLoading}
    <p role="status" class="text-sm text-muted">Загрузка источников…</p>
  {:else if sourcesError}
    <p role="alert" class="text-sm text-danger">{sourcesError}</p>
    <button
      type="button"
      onclick={initial && onReload ? onReload : loadSources}
      class="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
      >Повторить загрузку источников</button
    >
  {:else if sources}
    {#if sources.sources.length === 0}
      <p class="text-sm text-muted">
        {denominator === 0
          ? 'Нет ответов с завершённым веб-поиском.'
          : 'В выбранной выборке нет внешних цитирований.'}
      </p>
    {:else}
      <div class="flex flex-wrap items-end justify-between gap-3">
        <label class="block min-w-0 flex-[1_1_220px] text-sm font-medium text-ink">
          Поиск домена
          <input
            type="search"
            bind:value={term}
            oninput={() => (page = 1)}
            placeholder="example.ru"
            class="mt-1 block w-full rounded-lg border border-line px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-accent"
          />
        </label>
        <p class="text-xs text-muted">
          Найдено: {number.format(ranked.length)} из {number.format(sources.sources.length)}
        </p>
      </div>
      {#if ranked.length === 0}
        <p class="text-sm text-muted">Нет доменов по этому запросу.</p>
      {:else}
        <div class="overflow-x-auto rounded-md border border-line">
          <table aria-label="Рейтинг источников" class="w-full text-left text-sm">
            <thead class="border-b border-line bg-subtle text-xs text-muted">
              <tr>
                {#each sourceColumns as column (column.key)}
                  <th
                    scope="col"
                    aria-sort={sourceSort === column.key
                      ? sourceAscending
                        ? 'ascending'
                        : 'descending'
                      : undefined}
                    class="px-3 py-2"
                  >
                    <button
                      type="button"
                      onclick={() => changeSourceSort(column.key)}
                      class="font-medium whitespace-nowrap hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
                      >{column.label}{sourceSort === column.key
                        ? sourceAscending
                          ? ' ↑'
                          : ' ↓'
                        : ''}</button
                    >
                  </th>
                {/each}
              </tr>
            </thead>
            <tbody>
              {#each visible as row (row.domain)}
                {@const frequency = sourceFrequency(row, denominator)}
                <tr class="border-b border-line last:border-0 hover:bg-hover">
                  <th
                    scope="row"
                    class="max-w-xs px-3 py-2 text-left font-medium break-all text-ink"
                    >{row.domain}</th
                  >
                  <td class="px-3 py-2 tabular-nums">{number.format(row.answers)}</td>
                  <td class="px-3 py-2 tabular-nums">{number.format(row.citations)}</td>
                  <td class="min-w-28 px-3 py-2 tabular-nums">
                    {analyticsPercent(frequency)}
                    {#if frequency !== null}
                      <div
                        aria-hidden="true"
                        class="mt-1 h-1.5 overflow-hidden rounded-full bg-canvas"
                      >
                        <div
                          class="h-full rounded-full bg-accent"
                          style:width={`${frequency * 100}%`}
                        ></div>
                      </div>
                    {/if}
                  </td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
        {#if pageCount > 1}
          <nav
            aria-label="Страницы источников"
            class="flex flex-wrap items-center justify-between gap-2 text-sm"
          >
            <button
              type="button"
              onclick={() => (page = currentPage - 1)}
              disabled={currentPage === 1}
              class="rounded-lg border border-line px-3 py-2 hover:bg-canvas disabled:opacity-40"
              >Назад</button
            >
            <span class="text-muted">{currentPage} / {pageCount}</span>
            <button
              type="button"
              onclick={() => (page = currentPage + 1)}
              disabled={currentPage === pageCount}
              class="rounded-lg border border-line px-3 py-2 hover:bg-canvas disabled:opacity-40"
              >Далее</button
            >
          </nav>
        {/if}
      {/if}
    {/if}
  {/if}
</section>

<section
  id="analytics-search"
  aria-label="Поисковая выдача Яндекса"
  aria-busy={searchLoading}
  class="scroll-mt-24 space-y-3 rounded-lg border border-line bg-panel p-4"
>
  <div>
    <h2 class="text-lg font-semibold text-ink">Поисковая выдача Яндекса</h2>
    <p class="mt-1 text-xs text-muted">
      Видимость — доля успешных поисковых запросов с попаданием сайта в выбранную глубину выдачи
      (ТОП-10/20/50/100). Средняя позиция рассчитана только по найденным результатам. Меньшая
      позиция лучше.
    </p>
  </div>
  {#if modelFiltered}
    <p class="rounded-lg border border-warning/30 bg-warning-soft p-3 text-xs text-warning">
      Фильтр модели определяет выборку замеров, но не фильтрует запросы Яндекса внутри них. Фильтры
      промптов учитываются.
    </p>
  {/if}
  {#if searchLoading}
    <p role="status" class="text-sm text-muted">Загрузка поисковой выдачи…</p>
  {:else if searchError}
    <p role="alert" class="text-sm text-danger">{searchError}</p>
    <button
      type="button"
      onclick={initial && onReload ? onReload : loadSearch}
      class="rounded-lg border border-line px-3 py-2 text-sm font-medium hover:bg-canvas focus-visible:outline-2 focus-visible:outline-accent"
      >Повторить загрузку выдачи</button
    >
  {:else if search}
    {#if sites.length === 0}
      <p class="text-sm text-muted">Нет сохранённых данных выдачи Яндекса в выбранной выборке.</p>
    {:else}
      {#if sites.every((site) => site.successful === 0)}
        <p class="text-sm text-muted">В выбранных замерах нет успешных поисковых запросов.</p>
      {/if}
      <div class="overflow-x-auto rounded-md border border-line">
        <table aria-label="Видимость сайтов в Яндексе" class="w-full text-left text-sm">
          <thead class="border-b border-line bg-subtle text-xs text-muted">
            <tr>
              {#each searchColumns as column (column.key)}
                <th
                  scope="col"
                  aria-sort={searchSort === column.key
                    ? searchAscending
                      ? 'ascending'
                      : 'descending'
                    : undefined}
                  class="px-3 py-2"
                >
                  <button
                    type="button"
                    onclick={() => changeSearchSort(column.key)}
                    class="font-medium whitespace-nowrap hover:text-accent focus-visible:outline-2 focus-visible:outline-accent"
                    >{column.label}{searchSort === column.key
                      ? searchAscending
                        ? ' ↑'
                        : ' ↓'
                      : ''}</button
                  >
                </th>
              {/each}
            </tr>
          </thead>
          <tbody>
            {#each sites as site (JSON.stringify( [site.is_project_site, site.brand, site.site_url] ))}
              <tr
                class="border-b border-line last:border-0 hover:bg-hover"
                class:bg-accent-soft={site.is_project_site}
              >
                <th scope="row" class="max-w-xs px-3 py-2 text-left font-medium break-all text-ink">
                  {site.brand}{site.is_project_site ? ' (проект)' : ''}
                  <span class="block text-xs font-normal text-muted">{site.site_url}</span>
                </th>
                <td class="px-3 py-2 whitespace-nowrap tabular-nums"
                  >{number.format(site.found)} / {number.format(site.successful)}</td
                >
                <td class="px-3 py-2 tabular-nums">{analyticsPercent(site.visibility)}</td>
                <td class="px-3 py-2 tabular-nums"
                  >{site.average_position === null
                    ? '—'
                    : position.format(site.average_position)}</td
                >
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  {/if}
</section>
