<script lang="ts">
  import Badge from '$lib/ui/Badge.svelte';
  import { projectRequest, ProjectRequestError } from '$lib/project-client';
  import type { BudgetResponse } from '$lib/project-types';

  let { projectId }: { projectId: string } = $props();
  let saved = $state<BudgetResponse | null>(null);
  let enabled = $state(false);
  let limit = $state('');
  let reserve = $state('');
  let expanded = $state(false);
  let busy = $state(false);
  let error = $state('');
  let conflict = $state(false);
  const path = () => `/api/v1/projects/${encodeURIComponent(projectId)}/budget`;
  const button =
    'rounded-md border border-line bg-panel px-3 py-2 text-sm hover:bg-hover focus-visible:outline-2 focus-visible:outline-accent disabled:opacity-40';
  const field =
    'mt-1 block w-full rounded-md border border-line bg-panel px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-accent';
  const labels = {
    disabled: 'Лимит отключён',
    available: 'Новый запуск разрешён по бюджету',
    warning: 'С учётом резерва достигнут порог 80%',
    blocked: 'Новые запуски заблокированы: недостаточно бюджета',
    unknown: 'Новые запуски заблокированы: неизвестная стоимость',
  };

  function apply(value: BudgetResponse) {
    saved = value;
    enabled = value.monthly_limit_usd !== null;
    limit = value.monthly_limit_usd ?? '';
    reserve = value.measurement_reserve_usd ?? '';
    conflict = false;
  }
  async function load() {
    if (busy) return;
    busy = true;
    error = '';
    try {
      apply(await projectRequest<BudgetResponse>(path()));
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось получить бюджет';
    } finally {
      busy = false;
    }
  }
  function toggle() {
    expanded = !expanded;
    if (expanded && !saved) void load();
  }
  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (busy || !saved || conflict) return;
    busy = true;
    error = '';
    try {
      apply(
        await projectRequest<BudgetResponse>(path(), 'PUT', {
          expected_revision: saved.revision,
          monthly_limit_usd: enabled ? limit.trim() : null,
          measurement_reserve_usd: enabled ? reserve.trim() : null,
        }),
      );
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось сохранить бюджет';
      conflict = e instanceof ProjectRequestError && e.status === 409;
    } finally {
      busy = false;
    }
  }
  // Preserve decimal strings, trimming only insignificant fractional zeros.
  const usd = (value: string | null) =>
    value === null ? '—' : '$' + value.replace(/(\.\d*?[1-9])0+$/, '$1').replace(/\.0+$/, '');
</script>

<section class="mt-4 rounded-lg border border-line bg-panel p-4 sm:p-5" aria-label="Бюджет проекта">
  <div class="flex flex-wrap items-center justify-between gap-3">
    <h2 class="font-semibold">Бюджет проекта (USD)</h2>
    <button type="button" class={button} aria-expanded={expanded} onclick={toggle}>
      {expanded ? 'Свернуть бюджет' : 'Настроить бюджет'}
    </button>
  </div>
  {#if expanded}
    {#if busy && !saved}<p role="status" class="mt-3 text-sm text-muted">Загрузка бюджета…</p>{/if}
    {#if saved}
      <div class="mt-3" role="status">
        <Badge
          tone={saved.status === 'blocked' || saved.status === 'unknown'
            ? 'danger'
            : saved.status === 'warning'
              ? 'warning'
              : saved.status === 'available'
                ? 'success'
                : 'neutral'}>{labels[saved.status]}</Badge
        >
      </div>
      <p class="mt-1 text-xs text-muted">
        Период: {saved.period_start.slice(0, 10)} — до {saved.period_end.slice(0, 10)} (UTC)
      </p>
      <div class="mt-3 grid gap-2 text-sm sm:grid-cols-3">
        <p class="rounded-md bg-canvas p-3 tabular-nums">
          Известные расходы: <strong>{usd(saved.spent_usd)}</strong>
        </p>
        <p class="rounded-md bg-canvas p-3 tabular-nums">
          Остаток по известным расходам: <strong>{usd(saved.remaining_usd)}</strong>
        </p>
        <p class="rounded-md bg-canvas p-3 tabular-nums">
          Вызовы без стоимости: <strong>{saved.unknown_calls}</strong>
        </p>
      </div>
      <p class="mt-3 text-xs text-muted">
        Учтённая стоимость последнего завершённого группового запуска: {usd(
          saved.last_measurement_cost_usd,
        )}. Это ориентир, а не прогноз.
      </p>
      <form class="mt-4 space-y-3" onsubmit={save}>
        <fieldset disabled={busy} class="space-y-3">
          <legend class="sr-only">Настройки бюджета</legend>
          <label class="flex items-center gap-2 text-sm"
            ><input type="checkbox" bind:checked={enabled} /> Ограничивать новые ручные и автоматические
            запуски</label
          >
          {#if enabled}
            <div class="grid gap-3 sm:grid-cols-2">
              <label class="text-sm"
                >Месячный лимит, USD
                <input
                  class={field}
                  inputmode="decimal"
                  required
                  maxlength="14"
                  bind:value={limit}
                  placeholder="50"
                />
              </label>
              <label class="text-sm"
                >Резерв на один запуск, USD
                <input
                  class={field}
                  inputmode="decimal"
                  required
                  maxlength="14"
                  bind:value={reserve}
                  placeholder="2"
                />
              </label>
            </div>
          {/if}
          <p class="text-xs text-muted">
            Резерв — ваша оценка, а не гарантированная цена. Неизвестные расходы текущего месяца
            блокируют новые запуски при включённом лимите. Уже принятые выполнения и генерация
            промптов не останавливаются.
          </p>
          <button type="submit" class={button} disabled={busy || conflict}>Сохранить бюджет</button>
        </fieldset>
      </form>
    {/if}
    {#if error}<p role="alert" class="mt-3 text-sm text-danger">{error}</p>{/if}
    {#if conflict}<p class="mt-2 text-sm text-muted">
        Загрузите сохранённые настройки перед повторным редактированием.
      </p>{/if}
    <button type="button" class={'mt-3 ' + button} onclick={load} disabled={busy}
      >Обновить данные (сбросить черновик)</button
    >
  {/if}
</section>
