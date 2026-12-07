<script lang="ts">
  import { onDestroy } from 'svelte';
  import { base } from '$app/paths';
  import type { ProjectQuery } from '$lib/project-types';
  import { parseQueryList, readFileBase64 } from '$lib/project-setup';
  import { projectRequest } from '$lib/project-client';
  import Button from '$lib/ui/Button.svelte';
  import Badge from '$lib/ui/Badge.svelte';
  let {
    queries = $bindable([]),
    valid = $bindable(true),
    generating = false,
    uploading = $bindable(false),
    onGenerate,
  }: {
    queries: ProjectQuery[];
    valid?: boolean;
    generating?: boolean;
    uploading?: boolean;
    onGenerate: (count: number) => void;
  } = $props();
  let tab = $state<'generation' | 'list'>('generation'),
    text = $state(''),
    error = $state(''),
    newGroup = $state(''),
    extras = $state<string[]>([]),
    menu = $state(false);
  let metadata = $state<ProjectQuery[]>([]);
  let disposed = false;
  onDestroy(() => (disposed = true));
  $effect(() => {
    if (tab === 'generation') valid = true;
  });
  let groups = $derived([
    ...new Set([...extras, ...queries.map((q) => q.group).filter((g): g is string => !!g)]),
  ]);
  async function upload(event: Event) {
    const input = event.target as HTMLInputElement,
      file = input.files?.[0];
    input.value = '';
    if (!file) return;
    uploading = true;
    error = '';
    try {
      const result = await projectRequest<{ queries: ProjectQuery[] }>(
        '/api/v1/projects/import-prompts',
        'POST',
        { filename: file.name, content: await readFileBase64(file) },
      );
      if (disposed) return;
      queries = result.queries;
      metadata = queries.map((q) => ({ ...q }));
      valid = true;
      text = queries.map((q) => q.text).join('\n');
    } catch (e) {
      error = e instanceof Error ? e.message : 'Не удалось импортировать файл';
    } finally {
      uploading = false;
    }
  }
  function listMetadata() {
    // The latest server-issued IDs take priority over metadata captured on tab entry.
    return [
      ...queries,
      ...metadata.filter((q) => !queries.some((current) => current.text === q.text)),
    ];
  }
  function switchTab(value: 'generation' | 'list') {
    error = '';
    if (value === 'list') {
      text = queries.map((q) => q.text).join('\n');
      metadata = queries.map((q) => ({ ...q }));
    } else if (tab === 'list') {
      try {
        queries = parseQueryList(text, listMetadata());
      } catch (e) {
        error = e instanceof Error ? e.message : 'Некорректный список';
        return;
      }
    }
    tab = value;
  }
  function editList() {
    try {
      queries = parseQueryList(text, listMetadata());
      valid = true;
      error = '';
    } catch (e) {
      valid = false;
      error = e instanceof Error ? e.message : 'Некорректный список';
    }
  }
  function addGroup() {
    const name = newGroup.trim();
    if (!name) return;
    extras = [...extras, name];
    newGroup = '';
    if (queries.length && queries[queries.length - 1].group == null)
      queries[queries.length - 1].group = name;
  }
  function add() {
    queries = [...queries, { text: '', category: null, group: null }];
  }
  function generate(count: number) {
    menu = false;
    error = '';
    onGenerate(count);
  }
</script>

<p class="mt-4 text-sm leading-relaxed text-muted">
  Введите или сгенерируйте автоматически промпты для проверки упоминаний и цитируемости.<br
  />Распределяйте их в группы по продуктам или сценариям.
</p>
<div class="mt-4 flex flex-wrap items-center justify-between gap-2">
  <div class="flex items-center gap-2">
    <Badge tone="info">{queries.length} / 20 промптов</Badge>
    <Badge>{groups.length} групп</Badge>
  </div>
  <span class="text-xs text-muted">До 400 символов и 40 слов</span>
</div>
<div
  role="tablist"
  aria-label="Способ добавления промптов"
  class="mt-3 inline-flex gap-1 rounded-lg border border-line bg-panel p-1"
>
  <button
    role="tab"
    aria-selected={tab === 'generation'}
    onclick={() => switchTab('generation')}
    class={`rounded-md px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-accent ${tab === 'generation' ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-subtle'}`}
    >Генерация</button
  ><button
    role="tab"
    aria-selected={tab === 'list'}
    onclick={() => switchTab('list')}
    class={`rounded-md px-4 py-2 text-sm font-medium focus-visible:outline-2 focus-visible:outline-accent ${tab === 'list' ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-subtle'}`}
    >Из списка</button
  >
</div>
{#if error}<p role="alert" class="mt-4 rounded-lg bg-danger-soft p-3 text-sm text-danger">
    {error}
  </p>{/if}
{#if tab === 'generation'}
  {#if !queries.length}
    <p class="mt-4 rounded-lg border border-dashed border-line bg-panel p-4 text-sm text-muted">
      Пока нет промптов. Добавьте первый вручную, сгенерируйте список или импортируйте файл на
      вкладке «Из списка».
    </p>
  {/if}
  <div class="mt-4 space-y-3">
    {#each queries as q, i (q)}<div class="rounded-lg border border-line bg-panel p-3">
        <label class="block text-sm text-muted"
          ><span class="flex justify-between"
            ><span>Промпт {i + 1}</span><span class="text-xs">{q.text.length} / 400</span></span
          ><textarea
            aria-label={`Промпт ${i + 1}`}
            bind:value={q.text}
            rows="2"
            maxlength="400"
            class="mt-2 w-full rounded-lg border border-line bg-panel px-3 py-2.5 text-sm text-ink outline-none focus:border-accent focus:ring-1 focus:ring-accent"
            placeholder="Введите текст промпта или сгенерируйте по сайту"></textarea></label
        >
        <div class="mt-2 flex flex-wrap items-center gap-2 text-xs text-muted">
          <span>Группы:</span><select
            aria-label={`Группа промпта ${i + 1}`}
            bind:value={q.group}
            class="min-w-0 flex-1 rounded-md border border-line bg-panel px-3 py-2 text-sm"
            ><option value={null}>Выберите группу</option>{#each groups as group (group)}<option
                value={group}>{group}</option
              >{/each}</select
          ><button
            aria-label={`Удалить промпт ${i + 1}`}
            class="size-8 text-xl text-muted"
            onclick={() => (queries = queries.filter((_, n) => n !== i))}>×</button
          >
        </div>
      </div>{/each}
  </div>
  <div class="mt-4 flex flex-wrap items-center gap-2 rounded-lg border border-line bg-panel p-3">
    <input
      aria-label="Новая группа промптов"
      bind:value={newGroup}
      maxlength="100"
      class="min-w-32 flex-1 rounded-md border border-line bg-panel px-3 py-2 text-sm focus:border-accent"
      placeholder="Новая группа: продукт или сценарий"
    /><Button disabled={!newGroup.trim()} onclick={addGroup}>Добавить группу</Button>
  </div>
  <div class="mt-6 flex flex-wrap items-center justify-between gap-3">
    <Button disabled={queries.length >= 20 || generating} onclick={add}>Добавить ещё</Button>
    <div class="relative flex gap-1">
      <Button variant="primary" loading={generating} onclick={() => generate(10)}
        >✧ Сгенерировать</Button
      ><button
        aria-label="Количество промптов для генерации"
        aria-expanded={menu}
        disabled={generating}
        onclick={() => (menu = !menu)}
        class="rounded-lg bg-subtle px-4 py-3 text-ink">⌄</button
      >{#if menu}<div
          class="absolute top-full right-0 z-10 mt-2 w-48 rounded-lg border border-line bg-panel p-1 shadow-lg"
        >
          {#each [5, 10, 20] as count (count)}<button
              class="block w-full rounded px-3 py-2 text-left text-sm hover:bg-subtle"
              onclick={() => generate(count)}>Сгенерировать {count}</button
            >{/each}
        </div>{/if}
    </div>
  </div>
{:else}
  <div class="mt-4 flex flex-wrap items-start gap-4 rounded-lg border border-line bg-panel p-4">
    <label
      class="cursor-pointer rounded-md border border-line bg-subtle px-4 py-2.5 text-sm font-medium text-ink focus-within:outline-2 focus-within:outline-accent"
      >↑ {uploading ? 'Загружаем…' : 'Загрузить файлом'}<input
        aria-label="Загрузить промпты файлом"
        type="file"
        accept=".txt,.csv,.xlsx"
        disabled={uploading}
        onchange={upload}
        class="sr-only"
      /></label
    >
    <div class="flex-1 text-xs leading-relaxed text-muted">
      <p>Загрузите TXT, CSV или XLSX, каждый промпт с новой строки.</p>
      <p>Для групп используйте CSV или XLSX с колонками «Промпт» и «Группа». До 256 КБ.</p>
      <p class="mt-1">
        Примеры файлов: <a href={`${base}/templates/prompts.txt`} download class="ml-2 text-accent"
          >▧ txt</a
        ><a href={`${base}/templates/prompts.csv`} download class="ml-2 text-accent">▧ csv</a><a
          href={`${base}/templates/prompts.xlsx`}
          download
          class="ml-2 text-accent">▧ xlsx</a
        >
      </p>
    </div>
  </div>
  <label class="mt-6 block text-sm text-muted"
    ><span class="flex justify-between"
      ><span>Список промптов, каждый с новой строки</span><span class="text-xs"
        >{queries.length} / 20</span
      ></span
    ><textarea
      aria-label="Список промптов"
      aria-invalid={!valid}
      bind:value={text}
      oninput={editList}
      rows="8"
      class="mt-2 w-full rounded-lg border border-line bg-panel px-3 py-2.5 text-sm text-ink outline-none focus:border-accent focus:ring-1 focus:ring-accent"
    ></textarea></label
  >
  <p class="mt-2 text-xs text-muted">
    Максимальная длина одного промпта — 400 символов, до 40 слов.
  </p>
  {#if groups.length}<p class="mt-3 text-xs text-muted">
      Группы из файла: {groups.join(', ')}
    </p>{/if}
{/if}
