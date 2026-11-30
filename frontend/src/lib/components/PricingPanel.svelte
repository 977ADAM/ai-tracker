<script lang="ts">
  import { base } from '$app/paths';
  import { onMount } from 'svelte';
  import type { PricingRates, PricingRecord } from '$lib/types';

  const fields: { key: keyof PricingRates; label: string }[] = [
    { key: 'input_per_million', label: 'Входные токены' },
    { key: 'output_per_million', label: 'Выходные токены' },
    { key: 'cached_per_million', label: 'Чтение кеша' },
    { key: 'creation_per_million', label: 'Создание кеша' },
    { key: 'search_per_thousand', label: 'Поисковые запросы' },
  ];
  const empty = () => ({
    input_per_million: '',
    output_per_million: '',
    cached_per_million: '',
    creation_per_million: '',
    search_per_thousand: '',
  });
  let items = $state<PricingRecord[]>([]);
  let provider = $state('');
  let model = $state('');
  let revision = $state(0);
  let searchOnly = $state(false);
  let rates = $state(empty());
  let busy = $state(false);
  let ready = $state(false);
  let feedback = $state('');
  let error = $state(false);

  const field =
    'block min-h-8 w-full rounded-lg border border-shell-line bg-shell-inset px-3 py-1.5 text-xs text-shell-ink outline-none focus-visible:outline-2 focus-visible:outline-shell-accent disabled:opacity-60';

  async function load() {
    busy = true;
    feedback = '';
    try {
      const response = await fetch(`${base}/api/pricing`);
      if (!response.ok) throw new Error();
      const result = (await response.json()) as { items: PricingRecord[] };
      items = result.items;
      ready = true;
    } catch {
      error = true;
      feedback = 'Не удалось загрузить тарифы';
    } finally {
      busy = false;
    }
  }
  onMount(() => {
    void load();
  });

  function edit(item: PricingRecord) {
    provider = item.provider;
    model = item.model;
    searchOnly = item.model === '';
    revision = item.revision;
    for (const { key } of fields) rates[key] = item[key] ?? '';
    feedback = '';
  }
  function reset() {
    provider = '';
    model = '';
    revision = 0;
    searchOnly = false;
    rates = empty();
    feedback = '';
  }
  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (busy || !ready) return;
    const values = Object.fromEntries(
      fields.map(({ key }) => [
        key,
        searchOnly && key !== 'search_per_thousand' ? null : rates[key].trim() || null,
      ]),
    );
    busy = true;
    feedback = '';
    try {
      const response = await fetch(`${base}/api/pricing`, {
        method: 'PUT',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          provider: provider.trim().toLowerCase(),
          model: searchOnly ? '' : model.trim(),
          expected_revision: revision,
          ...values,
        }),
      });
      if (!response.ok) {
        error = true;
        feedback =
          response.status === 409
            ? 'Тариф изменён. Обновите список, затем выберите актуальную версию. Черновик сохранён.'
            : 'Не удалось сохранить тариф. Проверьте поля и формат цен.';
        return;
      }
      const item = (await response.json()) as PricingRecord;
      items = [
        ...items.filter((x) => x.provider !== item.provider || x.model !== item.model),
        item,
      ];
      edit(item);
      error = false;
      feedback = 'Тариф сохранён. Историческая стоимость не изменена.';
    } catch {
      error = true;
      feedback = 'Не удалось сохранить тариф';
    } finally {
      busy = false;
    }
  }
</script>

<section class="space-y-3 text-xs">
  <h3 class="font-semibold text-shell-ink">Тарифы API (USD)</h3>
  <p class="text-shell-muted">
    Цены задаются вручную. Укажите точный хост провайдера без URL и имя модели из подключения.
  </p>
  <div class="flex flex-wrap gap-2">
    <button
      type="button"
      class="rounded-lg border border-shell-line px-3 py-1.5"
      disabled={busy}
      onclick={load}>Обновить список</button
    >
    <button
      type="button"
      class="rounded-lg border border-shell-line px-3 py-1.5"
      disabled={busy}
      onclick={reset}>Новый тариф</button
    >
  </div>
  {#each items as item (item.id)}
    <button
      type="button"
      disabled={busy}
      onclick={() => edit(item)}
      class="block w-full rounded-lg border border-shell-line p-2 text-left break-all hover:bg-white/5"
    >
      {item.provider} · {item.model || 'Поиск'} · v{item.revision}
    </button>
  {/each}
  {#if ready && items.length === 0}<p class="text-shell-muted">Тарифы пока не настроены.</p>{/if}
  <form class="space-y-3" onsubmit={save}>
    <label class="block"
      >Хост провайдера
      <input
        class={field}
        bind:value={provider}
        disabled={busy || revision > 0}
        required
        placeholder="api.deepseek.com"
        maxlength="255"
      />
    </label>
    <label class="flex items-center gap-2">
      <input type="checkbox" bind:checked={searchOnly} disabled={busy || revision > 0} /> Только отдельный
      поиск (Яндекс)
    </label>
    {#if !searchOnly}
      <label class="block"
        >Модель
        <input
          class={field}
          bind:value={model}
          disabled={busy || revision > 0}
          required
          maxlength="255"
        />
      </label>
    {/if}
    {#each fields as item (item.key)}
      {#if !searchOnly || item.key === 'search_per_thousand'}
        <label class="block"
          >{item.label} · USD за {item.key === 'search_per_thousand' ? '1 000' : '1 млн'}
          <input
            class={field}
            bind:value={rates[item.key]}
            disabled={busy}
            inputmode="decimal"
            maxlength="16"
            required={item.key === 'input_per_million' ||
              item.key === 'output_per_million' ||
              searchOnly}
            placeholder="0.00000000"
          />
        </label>
      {/if}
    {/each}
    <p class="text-shell-muted">
      Пустая цена кеша означает обычную цену входных токенов. Пустая цена поиска означает
      неизвестный тариф; 0 — явно без дополнительной платы. Хост Яндекса:
      searchapi.api.cloud.yandex.net.
    </p>
    <p class="text-shell-muted">
      Изменение применяется только к новым вызовам. Все цены — USD, без автоматической конвертации.
    </p>
    <button
      type="submit"
      disabled={busy || !ready}
      class="rounded-lg bg-shell-accent px-3 py-2 font-semibold text-white disabled:opacity-50"
      >Сохранить тариф</button
    >
    {#if feedback}<p role={error ? 'alert' : 'status'} class="break-words">{feedback}</p>{/if}
  </form>
</section>
