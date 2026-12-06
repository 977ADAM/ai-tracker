<script lang="ts">
  import Button from '$lib/ui/Button.svelte';
  import { onMount } from 'svelte';
  import { projectRequest } from '$lib/project-client';
  import { currentUtcMonth, usd } from '$lib/usage-types';
  import type { UsageQuery, UsageReport, UsageGroup, UsageBreakdown } from '$lib/usage-types';

  const operationLabels: Record<string, string> = {
    model: 'Ответ модели',
    sentiment: 'Тональность',
    search_submit: 'Поиск Яндекса',
    generation: 'Генерация',
    connection_test: 'Проверка подключения',
  };
  let start = $state('');
  let end = $state('');
  let scope = $state<UsageQuery['scope']>('all');
  let projectId = $state('');
  let measurementId = $state('');
  let report = $state<UsageReport | null>(null);
  let busy = $state(false);
  let error = $state('');
  const field =
    'rounded-md border border-line bg-panel px-3 py-2 text-sm text-ink focus-visible:outline-2 focus-visible:outline-accent';

  async function load() {
    if (busy) return;
    busy = true;
    error = '';
    report = null;
    try {
      report = await projectRequest<UsageReport>('/api/v1/usage/report', 'POST', {
        start_date: start,
        end_date: end,
        scope,
        project_id: scope === 'project' ? projectId.trim() : null,
        measurement_id: scope !== 'unassigned' ? measurementId.trim() || null : null,
      } satisfies UsageQuery);
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось получить расходы';
    } finally {
      busy = false;
    }
  }
  onMount(() => {
    const period = currentUtcMonth();
    start = period.start_date;
    end = period.end_date;
    void load();
  });
  function drillProject(row: UsageGroup) {
    if (busy || !report) return;
    start = report.query.start_date;
    end = report.query.end_date;
    scope = row.project_id === null ? 'unassigned' : 'project';
    projectId = row.project_id ?? '';
    measurementId = '';
    void load();
  }
  function drillMeasurement(row: UsageGroup) {
    if (busy || !report) return;
    start = report.query.start_date;
    end = report.query.end_date;
    scope = 'project';
    projectId = row.project_id ?? '';
    measurementId = row.measurement_id ?? '';
    void load();
  }
  function projectLabel(row: UsageGroup): string {
    return row.project_id === null
      ? 'Общие расходы'
      : row.project_name || `Удалённый проект (${row.project_id})`;
  }
</script>

<svelte:head><title>Расходы — ИИ-трекинг</title></svelte:head>

{#snippet breakdown(title: string, data: UsageBreakdown, kind: string)}
  <section
    id={`usage-${kind}`}
    class="min-w-0 scroll-mt-24 rounded-lg border border-line bg-panel p-4"
  >
    <h2 class="mb-3 text-base font-semibold">{title}</h2>
    {#if data.items.length < data.total_groups}
      <p class="mb-2 text-xs text-muted">
        Показано {data.items.length} из {data.total_groups} групп по известной стоимости. Сузьте период
        или фильтр.
      </p>
    {/if}
    {#if !data.items.length}
      <p class="text-sm text-muted">Нет зарегистрированных операций.</p>
    {:else}
      <div class="overflow-x-auto">
        <table class="w-full min-w-[640px] text-left text-xs">
          <thead class="border-b border-line bg-canvas text-muted">
            <tr>
              <th scope="col" class="p-2">{title}</th>
              <th scope="col" class="p-2 text-right">Известная стоимость</th>
              <th scope="col" class="p-2 text-right">Вызовы</th>
              <th scope="col" class="p-2 text-right">Без стоимости</th>
              <th scope="col" class="p-2 text-right">Вход</th>
              <th scope="col" class="p-2 text-right">Выход</th>
            </tr>
          </thead>
          <tbody>
            {#each data.items as row (JSON.stringify( [row.period, row.project_id, row.provider, row.model, row.operation, row.measurement_id] ))}
              <tr class="border-b border-line last:border-0 hover:bg-hover">
                <td class="max-w-xs p-2 break-words">
                  {#if kind === 'projects'}
                    <button
                      type="button"
                      class="text-left font-medium text-accent hover:underline focus-visible:outline-2 focus-visible:outline-accent"
                      disabled={busy}
                      onclick={() => drillProject(row)}>{projectLabel(row)}</button
                    >
                  {:else if kind === 'measurements'}
                    <button
                      type="button"
                      class="text-left font-medium text-accent hover:underline focus-visible:outline-2 focus-visible:outline-accent"
                      disabled={busy}
                      onclick={() => drillMeasurement(row)}>{row.measurement_id}</button
                    >
                    <div class="text-muted">{projectLabel(row)}</div>
                  {:else if kind === 'models'}
                    {row.provider} · {row.model || 'Без модели'}
                  {:else if kind === 'operations'}
                    {operationLabels[row.operation ?? ''] ?? row.operation}
                  {:else}
                    {kind === 'monthly' ? row.period?.slice(0, 7) : row.period}
                  {/if}
                </td>
                <td class="p-2 text-right whitespace-nowrap tabular-nums">{usd(row.cost_usd)}</td>
                <td class="p-2 text-right tabular-nums">{row.attempts}</td>
                <td class="p-2 text-right tabular-nums"
                  >{row.unknown_cost_attempts + row.unpriced_attempts}</td
                >
                <td class="p-2 text-right tabular-nums">{row.input_tokens ?? '—'}</td>
                <td class="p-2 text-right tabular-nums">{row.output_tokens ?? '—'}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}
  </section>
{/snippet}

<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6 lg:px-8">
  <h1 class="text-2xl font-semibold tracking-tight">Расходы API</h1>
  <p class="text-sm text-muted">
    Расчётная стоимость в USD по зарегистрированным вызовам, не счёт провайдера. Даты относятся к
    началу вызова (UTC).
  </p>
  <form
    class="flex flex-wrap items-end gap-3 rounded-lg border border-line bg-panel p-4"
    onsubmit={(e) => {
      e.preventDefault();
      void load();
    }}
  >
    <label class="grid gap-1 text-xs"
      >С (UTC)<input type="date" class={field} bind:value={start} required disabled={busy} /></label
    >
    <label class="grid gap-1 text-xs"
      >По (UTC, включительно)<input
        type="date"
        class={field}
        bind:value={end}
        required
        disabled={busy}
      /></label
    >
    <label class="grid gap-1 text-xs"
      >Область<select class={field} bind:value={scope} disabled={busy}>
        <option value="all">Все расходы</option><option value="project">Проект</option><option
          value="unassigned">Общие расходы</option
        >
      </select></label
    >
    {#if scope === 'project'}
      <label class="grid gap-1 text-xs"
        >ID проекта<input
          class={field}
          bind:value={projectId}
          maxlength={128}
          required
          disabled={busy}
        /></label
      >
    {/if}
    {#if scope !== 'unassigned'}
      <label class="grid gap-1 text-xs"
        >ID замера (необязательно)<input
          class={field}
          bind:value={measurementId}
          maxlength={128}
          disabled={busy}
        /></label
      >
    {/if}
    <Button type="submit" variant="primary" loading={busy}
      >{busy ? 'Загрузка…' : 'Обновить отчёт'}</Button
    >
  </form>
  {#if busy}<p role="status" class="rounded-lg border border-line bg-panel p-4 text-sm text-muted">
      Загрузка отчёта…
    </p>{/if}
  {#if error}<p
      role="alert"
      class="rounded-lg border border-danger/30 bg-danger-soft p-4 text-sm text-danger"
    >
      {error}
    </p>{/if}
  {#if report}
    <p class="text-xs text-muted">
      Отчёт за {report.query.start_date} — {report.query.end_date}, UTC. {report.query.scope ===
      'all'
        ? 'Все проекты и общие расходы'
        : report.query.scope === 'unassigned'
          ? 'Общие расходы'
          : `Проект: ${report.query.project_id}`}
      {report.query.measurement_id ? `· Замер: ${report.query.measurement_id}` : ''}
    </p>
    <section class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-label="Итоги отчёта">
      <div class="rounded-lg border border-line bg-panel p-4">
        <p class="text-xs text-muted">Известная стоимость</p>
        <p class="text-2xl font-semibold break-all tabular-nums">{usd(report.totals.cost_usd)}</p>
        <p class="text-xs text-muted">
          Рассчитано {report.totals.priced_attempts} из {report.totals.attempts} вызовов
        </p>
      </div>
      <div class="rounded-lg border border-line bg-panel p-4">
        <p class="text-xs text-muted">Вызовы без стоимости</p>
        <p class="text-2xl font-semibold tabular-nums">
          {report.totals.unknown_cost_attempts + report.totals.unpriced_attempts}
        </p>
        <p class="text-xs text-muted">
          Без тарифа: {report.totals.unpriced_attempts} · Недостаточно данных: {report.totals
            .unknown_cost_attempts}
        </p>
      </div>
      <div class="rounded-lg border border-line bg-panel p-4">
        <p class="text-xs text-muted">Известные токены</p>
        <p class="text-2xl font-semibold break-all tabular-nums">
          {report.totals.total_tokens ?? '—'}
        </p>
        <p class="text-xs text-muted">
          Вход: {report.totals.input_tokens ?? '—'} · Выход: {report.totals.output_tokens ?? '—'}
        </p>
      </div>
      <div class="rounded-lg border border-line bg-panel p-4">
        <p class="text-xs text-muted">Поисковые вызовы</p>
        <p class="text-2xl font-semibold tabular-nums">{report.totals.search_calls ?? '—'}</p>
        <p class="text-xs text-muted">Незавершённые попытки: {report.totals.started_attempts}</p>
      </div>
    </section>
    <p class="text-xs text-muted">
      Статистика: полная {report.totals.reported_attempts}, частичная {report.totals
        .partial_attempts}, неизвестная {report.totals.unknown_usage_attempts}. Чтение кеша: {report
        .totals.cached_tokens ?? '—'} · Создание кеша: {report.totals.cache_creation_tokens ?? '—'} ·
      Рассуждения: {report.totals.reasoning_tokens ?? '—'}. Суммы учитывают только известные
      значения. «—» означает отсутствие данных, не ноль.
    </p>
    <nav
      aria-label="Разделы расходов"
      class="flex flex-wrap gap-2 rounded-lg border border-line bg-panel p-3 text-xs"
    >
      {#each [['daily', 'По дням'], ['monthly', 'По месяцам'], ['projects', 'Проекты'], ['models', 'Модели'], ['operations', 'Операции'], ['measurements', 'Замеры']] as [kind, label] (kind)}
        <a
          href={`#usage-${kind}`}
          class="rounded-md px-2 py-1 font-medium text-accent hover:bg-hover focus-visible:outline-2 focus-visible:outline-accent"
          >{label}</a
        >
      {/each}
    </nav>
    {@render breakdown('По дням', report.daily, 'daily')}
    {@render breakdown('По месяцам', report.monthly, 'monthly')}
    {@render breakdown('По проектам', report.projects, 'projects')}
    {@render breakdown('По моделям и провайдерам', report.models, 'models')}
    {@render breakdown('По типам операций', report.operations, 'operations')}
    {@render breakdown('По замерам', report.measurements, 'measurements')}
  {/if}
</main>
