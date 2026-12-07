<script lang="ts">
  import { notify } from '$lib/notifications';
  import { countLabel } from '$lib/count';
  import PromptSetup from './PromptSetup.svelte';
  import Button from '$lib/ui/Button.svelte';
  import Badge from '$lib/ui/Badge.svelte';
  import { normalizeSiteInput, parseCompetitorInput } from '$lib/project-setup';
  import { onMount, untrack } from 'svelte';
  import { resolve } from '$app/paths';
  import { goto } from '$app/navigation';
  import type { Project, ProjectInput, ProjectQuery, Competitor } from '$lib/project-types';
  import type { SettingsProvider, YandexSearchSettings } from '$lib/types';
  import { PROJECT_PROVIDER_LIMIT, unavailableConnectionIds } from '$lib/project-providers';
  import ProjectProviders from './ProjectProviders.svelte';
  import ProjectSearchSystems from './ProjectSearchSystems.svelte';
  import { projectRequest } from '$lib/project-client';
  let {
    initial = null,
    providers = [],
    providerLoadError = '',
    searchSettings = null,
  }: {
    initial?: Project | null;
    providers?: SettingsProvider[];
    providerLoadError?: string;
    searchSettings?: YandexSearchSettings | null;
  } = $props();
  let id = $state<string | null>(untrack(() => initial?.id ?? null));
  let revision = $state<number | null>(untrack(() => initial?.revision ?? null));
  let name = $state(untrack(() => initial?.name ?? ''));
  let brand = $state(untrack(() => initial?.brand ?? ''));
  let site = $state(untrack(() => initial?.site_url.replace(/^https?:\/\//, '') ?? ''));
  let subdomains = $state(untrack(() => initial?.include_subdomains ?? false));
  let competitorInput = $state('');
  let promptValid = $state(true);
  let importing = $state(false);
  let description = $state(untrack(() => initial?.brand_description ?? ''));
  let aliases = $state(untrack(() => initial?.brand_aliases?.join('\n') ?? ''));
  let queries = $state<ProjectQuery[]>(
    untrack(() => initial?.queries.map((q) => ({ ...q })) ?? []),
  );
  let competitors = $state<Competitor[]>(
    untrack(() => initial?.competitors.map((c) => ({ ...c })) ?? []),
  );
  const initialIds = untrack(
    () => initial?.connections.map((connection) => connection.connection_id) ?? [],
  );
  let ids = $state<string[]>(initialIds);
  const initialYandex = untrack(() =>
    initial?.search_engines.find((engine) => engine.provider === 'yandex'),
  );
  let yandex = $state(initialYandex !== undefined);
  const region = initialYandex?.region ?? 213;
  let depth = $state(initialYandex?.depth ?? 10);
  let step = $state(
    untrack(() =>
      !initial
        ? 1
        : !initial.brand_description
          ? 2
          : !initial.queries.length
            ? 3
            : !initialIds.length || unavailableConnectionIds(initialIds, providers).length
              ? 5
              : 7,
    ),
  );
  let reached = $state(untrack(() => step));
  let busy = $state(false),
    generating = $state(false),
    error = $state('');
  let warning = $state('');
  let sources = $state<{ url: string; title: string }[]>([]);
  let dialog: HTMLDialogElement;
  const labels = [
    'Бренд и сайт',
    'Описание',
    'Промпты',
    'Конкуренты',
    'Нейросети',
    'Поисковые системы',
    'Запуск',
  ];
  let locked = $derived(busy || generating || importing);
  const input =
    'mt-2 w-full rounded-lg border border-line bg-panel px-3 py-2.5 text-sm text-ink outline-none focus:border-accent focus:ring-1 focus:ring-accent';
  const unavailable = $derived(unavailableConnectionIds(ids, providers));
  const estimate = $derived(queries.length * (ids.length - unavailable.length));
  onMount(() => {
    dialog.showModal();
    if (step === 2 && !description) void generate('description');
    else if (step === 3 && !queries.length) void generate('queries');
  });
  async function leave() {
    await goto(id ? resolve('/projects/[id]', { id }) : resolve('/'));
  }
  function payload(): ProjectInput {
    return {
      name: name || brand,
      brand,
      site_url: normalizeSiteInput(site),
      include_subdomains: subdomains,
      brand_description: description,
      brand_aliases: aliases
        .split('\n')
        .map((a) => a.trim())
        .filter(Boolean),
      queries,
      competitors,
      connections: ids.map((connection_id) => ({ connection_id })),
      search_engines: yandex ? [{ provider: 'yandex', region, depth }] : [],
    };
  }
  async function save() {
    if (id && revision === null) throw new Error('Обновите страницу проекта');
    const p = await projectRequest<Project>(
      id ? `/api/v1/projects/${id}` : '/api/v1/projects',
      id ? 'PUT' : 'POST',
      id ? { ...payload(), expected_revision: revision } : payload(),
    );
    id = p.id;
    revision = p.revision;
    name = p.name;
    queries = p.queries.map((q) => ({ ...q }));
  }
  async function pause() {
    if (busy || generating || importing) return;
    busy = true;
    error = '';
    try {
      if (id) {
        await save();
        notify('Настройки проекта сохранены');
      }
      await leave();
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось сохранить черновик';
    } finally {
      busy = false;
    }
  }
  function validate() {
    if (step === 1) {
      if (!brand.trim()) throw new Error('Укажите бренд');
      normalizeSiteInput(site);
    }
    if (step === 3 && !promptValid) throw new Error('Исправьте список промптов');
    if (step === 2 && !description.trim()) throw new Error('Добавьте описание бренда');
    if (step === 3 && (!queries.length || queries.some((q) => !q.text.trim())))
      throw new Error('Добавьте хотя бы один заполненный промпт');
    if (step === 5) validateProviders();
  }
  function validateProviders() {
    if (providerLoadError) throw new Error(providerLoadError);
    if (unavailable.length) throw new Error('Снимите выбор с недоступных подключений');
    if (!ids.length) throw new Error('Выберите хотя бы одну нейросеть');
  }
  async function generate(kind: 'description' | 'queries' | 'competitors', count = 10) {
    if (!id || generating || importing) return;
    generating = true;
    error = '';
    warning = '';
    sources = [];
    try {
      await save();
      const value = await projectRequest<{
        kind: string;
        warning?: string | null;
        sources?: { url: string; title: string }[];
        proposal: {
          brand_description?: string;
          brand_aliases?: string[];
          queries?: ProjectQuery[];
          competitors?: Competitor[];
        };
      }>(`/api/v1/projects/${id}/generate`, 'POST', { kind, count });
      warning = value.warning ?? '';
      sources = value.sources ?? [];
      if (kind === 'description') {
        description = value.proposal.brand_description ?? '';
        aliases = value.proposal.brand_aliases?.join('\n') ?? '';
      } else if (kind === 'queries') {
        queries = value.proposal.queries ?? [];
        promptValid = true;
      } else competitors = value.proposal.competitors ?? [];
    } catch (e) {
      error =
        (e instanceof Error ? e.message : 'Не удалось создать предложение') +
        '. Можно заполнить поля вручную.';
    } finally {
      generating = false;
    }
  }
  async function next() {
    if (busy || generating || importing) return;
    error = '';
    busy = true;
    try {
      validate();
      await save();
      step++;
      reached = Math.max(reached, step);
      warning = '';
      sources = [];
      if (step === 2 && !description) await generate('description');
      else if (step === 3 && !queries.length) await generate('queries');
      else if (step === 4 && !competitors.length) await generate('competitors');
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось сохранить шаг';
    } finally {
      busy = false;
    }
  }
  async function start() {
    if (!id || locked || providerLoadError || unavailable.length || !ids.length) return;
    error = '';
    busy = true;
    try {
      await save();
      const result = await projectRequest<{ status: string }>(
        `/api/v1/projects/${id}/measurements`,
        'POST',
      );
      notify(result.status === 'queued' ? 'Замер добавлен в очередь' : 'Замер запущен');
      await goto(resolve('/projects/[id]/measurements', { id }));
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось запустить замер';
    } finally {
      busy = false;
    }
  }
  function addCompetitor() {
    error = '';
    try {
      const c = parseCompetitorInput(competitorInput);
      if (
        competitors.some(
          (r) =>
            r.brand.toLocaleLowerCase() === c.brand.toLocaleLowerCase() &&
            r.site_url === c.site_url,
        )
      )
        throw new Error('Этот конкурент уже добавлен');
      if (competitors.length >= 10) throw new Error('Добавьте не более 10 конкурентов');
      competitors = [...competitors, c];
      competitorInput = '';
    } catch (e) {
      error = e instanceof Error ? e.message : 'Некорректный конкурент';
    }
  }
  function savedHost() {
    try {
      return new URL(normalizeSiteInput(site)).hostname.replace(/^www\./, '');
    } catch {
      return site.trim();
    }
  }
  function back() {
    if (!busy && !generating) {
      step = Math.max(1, step - 1);
      error = '';
    }
  }
</script>

<dialog
  bind:this={dialog}
  oncancel={(e) => {
    e.preventDefault();
    void leave();
  }}
  class="wizard-dialog m-auto max-h-[95vh] w-[calc(100%_-_1rem)] max-w-5xl rounded-xl border border-line bg-panel p-0 text-ink shadow-2xl backdrop:bg-black/40"
  aria-labelledby="wizard-title"
>
  <header class="shrink-0 border-b border-line bg-panel px-5 pt-5 pb-3 sm:px-7">
    <div class="flex items-start justify-between gap-4">
      <div class="min-w-0">
        <p class="text-xs font-medium text-muted">
          Проекты / {initial ? 'Настройка' : 'Новый проект'}
        </p>
        <h1 id="wizard-title" class="mt-1 text-lg font-semibold tracking-tight">
          {initial ? 'Настройка проекта в Трекере ИИ' : 'Создание проекта в Трекере ИИ'}
        </h1>
        <div class="mt-2 flex flex-wrap items-center gap-2">
          <Badge tone="info">Шаг {step} из {labels.length}</Badge>
          {#if id}<Badge>Проект создан</Badge>{/if}
          {#if brand.trim()}<span class="min-w-0 truncate text-xs text-muted">{brand}</span>{/if}
        </div>
      </div>
      <Button size="icon" variant="ghost" aria-label="Закрыть мастер" onclick={leave}>×</Button>
    </div>
    <nav
      aria-label="Шаги создания проекта"
      class="mt-4 grid grid-cols-3 gap-1.5 sm:grid-cols-4 lg:grid-cols-7"
    >
      {#each labels as label, i (label)}
        <button
          type="button"
          disabled={i + 1 > reached || locked}
          onclick={() => {
            step = i + 1;
            error = '';
          }}
          aria-current={step === i + 1 ? 'step' : undefined}
          class={`flex min-w-0 items-center gap-1.5 rounded-md border px-2 py-2 text-left text-xs focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:cursor-not-allowed ${step === i + 1 ? 'border-accent bg-accent-soft font-semibold text-accent' : 'border-transparent text-muted hover:bg-subtle'} ${i + 1 > reached ? 'opacity-50' : ''}`}
        >
          <span
            aria-hidden="true"
            class={`grid size-5 shrink-0 place-items-center rounded border text-[11px] tabular-nums ${step === i + 1 ? 'border-accent bg-accent text-on-accent' : 'border-line bg-panel'}`}
            >{i + 1}</span
          >
          <span class="min-w-0 break-words">{label}</span>
        </button>
      {/each}
    </nav>
    <div class="mt-3 h-1 overflow-hidden rounded-full bg-subtle" aria-hidden="true">
      <div
        class="h-full rounded-full bg-accent"
        style:width={`${(step / labels.length) * 100}%`}
      ></div>
    </div>
  </header>
  <div class="min-h-0 flex-1 overflow-y-auto bg-canvas px-5 py-5 sm:px-7">
    <h2 class="text-xl font-semibold tracking-tight">
      {step === 4 ? 'Бренды конкурентов' : labels[step - 1]}
    </h2>
    {#if error}<p role="alert" class="mt-4 rounded-lg bg-danger-soft p-3 text-sm text-danger">
        {error}
      </p>{/if}
    {#if warning}<p role="status" class="mt-4 rounded-lg bg-warning-soft p-3 text-sm text-warning">
        {warning}
      </p>{/if}
    {#if sources.length}<details open class="mt-4 rounded-lg bg-subtle p-3 text-sm">
        <summary class="cursor-pointer font-semibold"
          >Источники поиска DeepSeek ({sources.length})</summary
        >
        <ul class="mt-2 max-h-28 space-y-1 overflow-y-auto">
          {#each sources as source (source.url)}<li>
              <a
                href={source.url}
                target="_blank"
                rel="noopener noreferrer"
                class="text-accent underline">{source.title}</a
              >
            </li>{/each}
        </ul>
        <p class="mt-2 text-xs text-muted">Проверьте предложение перед сохранением.</p>
      </details>{/if}
    {#if generating}<p
        role="status"
        class="mt-4 rounded-lg bg-accent-soft p-3 text-sm text-accent-dark"
      >
        DeepSeek ищет сведения и готовит предложения…
      </p>{/if}
    {#if step === 1}<p class="mt-4 text-sm text-muted">
        Укажите название бренда для поиска упоминаний, а сайт — для проверки цитируемости в ИИ.
      </p>
      <div class="mt-5 space-y-5 rounded-lg border border-line bg-panel p-4 sm:p-5">
        <label class="block text-sm text-muted"
          ><span class="flex justify-between"
            ><span>Бренд <span class="text-danger">*</span></span><span class="text-xs"
              >{brand.length} / 100</span
            ></span
          ><input
            aria-label="Название бренда"
            bind:value={brand}
            maxlength="100"
            required
            class={input}
            placeholder="Например, Додо Пицца"
          /></label
        >
        <p class="-mt-3 text-xs text-muted">Пример: Додо Пицца</p>
        <label class="block text-sm text-muted"
          ><span class="flex justify-between"
            ><span>Сайт</span><span class="text-xs">{site.length} / 2048</span></span
          ><input
            aria-label="Сайт"
            bind:value={site}
            maxlength="2048"
            class={input}
            placeholder="dodopizza.ru"
          /></label
        >
        <p class="-mt-3 text-xs text-muted">
          Сохраним как {savedHost() || 'example.ru'}, {subdomains ? 'с учётом' : 'без учёта'} поддоменов
        </p>
        <label class="flex items-center gap-3 text-sm text-muted"
          ><input type="checkbox" bind:checked={subdomains} class="size-5 accent-accent" />Учитывать
          поддомены сайта</label
        >
      </div>
    {:else if step === 2}<p class="mt-4 max-w-2xl text-sm leading-relaxed text-muted">
        Добавьте описание бренда и варианты его названия — синонимы и сокращения.<br />Так проверка
        упоминаний будет точнее. DeepSeek использует встроенный веб-поиск. Генерация новых
        предложений выполняется при переходе на шаг и расходует токены служебной модели. Приложение
        не загружает ваш сайт напрямую.
      </p>
      <div class="mt-5 space-y-5 rounded-lg border border-line bg-panel p-4 sm:p-5">
        <label class="block text-sm text-muted"
          ><span class="flex justify-between"
            ><span>Описание бренда <span class="text-danger">*</span></span><span class="text-xs"
              >{description.length} / 500</span
            ></span
          ><textarea
            bind:value={description}
            maxlength="500"
            rows="3"
            class={input}
            placeholder="Введите описание бренда"></textarea></label
        >
        <p class="-mt-3 text-xs text-muted">
          Пример: Международная сеть пиццерий. Пицца и доставка — основной продукт.
        </p>
        <label class="block text-sm text-muted"
          >Варианты названия бренда: синонимы/сокращения<textarea
            bind:value={aliases}
            rows="3"
            class={input}
            placeholder="Введите варианты названия бренда, каждый с новой строки"></textarea></label
        >
        <p class="-mt-3 text-xs text-muted">
          Пример:<br />Додо Пицца<br />Додопицца<br />Dodo Pizza
        </p>
      </div>
      <div class="mt-7 flex justify-end">
        <button
          disabled={busy || generating || importing}
          onclick={() => generate('description')}
          class="rounded-lg bg-subtle px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
          >✧ Сгенерировать</button
        >
      </div>
    {:else if step === 3}<PromptSetup
        bind:uploading={importing}
        bind:queries
        bind:valid={promptValid}
        {generating}
        onGenerate={(count) => generate('queries', count)}
      />
    {:else if step === 4}<p class="mt-4 text-sm text-muted">
        Выберите конкурентов, чтобы видеть их упоминания по вашим промптам и сравнить видимость
        брендов.
      </p>
      <div class="mt-5 rounded-lg border border-line bg-panel p-4">
        <label class="block text-sm"
          ><span class="flex justify-between"
            ><span>Бренд</span><span class="text-xs text-muted">{competitorInput.length} / 100</span
            ></span
          >
          <div class="mt-2 flex gap-4">
            <input
              aria-label="Бренд или сайт конкурента"
              disabled={busy || generating || importing}
              bind:value={competitorInput}
              maxlength="100"
              class="min-w-0 flex-1 rounded-lg border border-line px-3 py-3 text-sm outline-none focus:border-accent"
              placeholder="Введите бренд или сайт конкурента"
            /><button
              disabled={busy ||
                generating ||
                importing ||
                !competitorInput.trim() ||
                competitors.length >= 10}
              onclick={addCompetitor}
              class="rounded-lg bg-subtle px-5 py-3 text-sm font-semibold text-ink disabled:opacity-40"
              >＋ Добавить</button
            >
          </div></label
        >
        <p class="mt-2 text-xs text-muted">
          Например, бренд конкурента или competitor.ru. Сайт необязателен для проверки упоминаний.
        </p>
      </div>
      <div class="mt-4 flex items-center justify-between">
        <h3 class="text-sm font-medium">Список конкурентов</h3>
        <Badge>{competitors.length} / 10</Badge>
      </div>
      {#if !competitors.length}
        <p class="mt-3 rounded-lg border border-dashed border-line bg-panel p-4 text-sm text-muted">
          Конкуренты не добавлены. Этот шаг можно пропустить.
        </p>
      {/if}
      <div class="mt-4 flex flex-wrap gap-2">
        {#each competitors as c, i (c)}<span
            class="inline-flex max-w-full flex-wrap items-center gap-2 rounded-md border border-line bg-panel px-3 py-2 text-sm break-all"
            >{c.brand}{#if c.site_url}<span class="text-xs text-muted"
                >{c.site_url.replace(/^https?:\/\//, '')}</span
              >{/if}<button
              aria-label={`Удалить конкурента ${i + 1}`}
              disabled={busy || generating || importing}
              onclick={() => (competitors = competitors.filter((_, n) => n !== i))}
              class="text-lg text-muted">×</button
            ></span
          >{/each}
      </div>
      <div class="mt-6 flex justify-end">
        <button
          disabled={busy || generating || importing}
          onclick={() => generate('competitors')}
          class="rounded-lg bg-subtle px-5 py-3 text-sm font-semibold text-ink disabled:opacity-50"
          >✧ Сгенерировать</button
        >
      </div>
    {:else if step === 5}
      <p class="text-sm text-muted">
        Выберите до {PROJECT_PROVIDER_LIMIT} нейросетей для проверки промптов.
      </p>
      <ProjectProviders {providers} bind:ids disabled={locked} loadError={providerLoadError} bulk />
      <p class="mt-4 rounded-lg border border-line bg-panel p-3 text-xs text-muted">
        Выбрано нейросетей: {ids.length - unavailable.length} · В проекте {countLabel(
          queries.length,
          'промпт',
          'промпта',
          'промптов',
        )} · За проверку: {countLabel(estimate, 'вызов', 'вызова', 'вызовов')}
      </p>
    {:else if step === 6}
      <ProjectSearchSystems settings={searchSettings} bind:yandex bind:depth disabled={locked} />
      <p class="mt-3 text-xs text-muted">
        Выбрано систем: {yandex ? 1 : 0} из 3.
        {#if yandex}До {queries.length * depth} результатов за замер ({queries.length} поисковых запросов).{/if}
      </p>
    {:else}<p class="mt-4 text-sm text-muted">
        Проверьте настройки проекта и запустите первую проверку.
      </p>
      {#if providerLoadError || unavailable.length || !ids.length}
        <p role="status" class="mt-3 rounded-lg bg-warning-soft p-3 text-sm text-warning">
          {providerLoadError || 'Проверьте подключения на шаге «Нейросети», чтобы запустить замер.'}
        </p>
      {/if}
      <div class="mt-5 rounded-lg border border-line bg-panel p-4">
        <h3 class="text-sm font-semibold">Параметры проекта</h3>
        <dl class="mt-3 grid gap-3 text-sm sm:grid-cols-2">
          <div class="min-w-0">
            <dt class="text-xs text-muted">Бренд</dt>
            <dd class="mt-1 font-medium break-words">{brand}</dd>
          </div>
          <div class="min-w-0">
            <dt class="text-xs text-muted">Сайт</dt>
            <dd class="mt-1 font-medium break-all">{savedHost()}</dd>
          </div>
          <div>
            <dt class="text-xs text-muted">Конкуренты</dt>
            <dd class="mt-1 font-medium tabular-nums">{competitors.length}</dd>
          </div>
          <div>
            <dt class="text-xs text-muted">Модели</dt>
            <dd class="mt-1 font-medium tabular-nums">{ids.length} из {providers.length}</dd>
          </div>
        </dl>
      </div>
      <div class="mt-3 grid grid-cols-2 gap-3">
        <div class="rounded-lg border border-line bg-panel p-4">
          <p class="text-xs text-muted">Промпты</p>
          <p class="mt-1 text-2xl font-semibold tabular-nums">{queries.length}</p>
        </div>
        <div class="rounded-lg border border-line bg-accent-soft p-4">
          <p class="text-xs text-accent">Запросы к моделям за замер</p>
          <p class="mt-1 text-2xl font-semibold text-accent tabular-nums">{estimate}</p>
          <p class="mt-1 text-xs text-muted">{queries.length} × {ids.length}</p>
        </div>
      </div>
    {/if}
  </div>
  <footer
    class="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-line bg-panel px-5 py-3 sm:px-7"
  >
    <div class="flex flex-wrap items-center gap-2">
      {#if step > 1}
        <Button aria-label="Назад" disabled={locked} onclick={back}>‹ Назад</Button>
      {/if}
      {#if step === 6}
        <Button
          disabled={locked}
          onclick={() => {
            yandex = false;
            void next();
          }}>Пропустить</Button
        >
      {/if}
      {#if step < 7}
        <Button variant="primary" disabled={locked} onclick={next}>✓ Далее</Button>
      {:else}
        <Button disabled={locked} onclick={pause}
          >{initial ? 'Сохранить проект' : 'Создать проект'} ›</Button
        >
        <Button
          variant="primary"
          disabled={locked || !!providerLoadError || unavailable.length > 0 || !ids.length}
          onclick={start}
          >↻ {initial ? 'Сохранить и запустить проверку' : 'Создать и запустить проверку'}</Button
        >
      {/if}
    </div>
    {#if step < 7}
      <Button variant="ghost" disabled={locked} onclick={pause}
        >{id ? 'Продолжить позже' : 'Отмена'}</Button
      >
    {/if}
  </footer>
</dialog>

<style>
  .wizard-dialog[open] {
    display: flex;
    flex-direction: column;
    height: min(820px, 95dvh);
    max-height: 95dvh;
    overflow: hidden;
  }
</style>
