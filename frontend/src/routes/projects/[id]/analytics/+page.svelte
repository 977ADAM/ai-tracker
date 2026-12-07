<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { resolve } from '$app/paths';
  import type { PageData } from './$types';
  import PromptDashboard from '$lib/components/PromptDashboard.svelte';
  import AnalyticsDashboard from '$lib/components/AnalyticsDashboard.svelte';

  let { data }: { data: PageData } = $props();
  let navigationError = $state('');

  function changeSearch(search: string) {
    navigationError = '';
    const route = '/projects/[id]/analytics';
    const target = search
      ? (`${route}?${search.slice(1)}${page.url.hash}` as const)
      : page.url.hash
        ? (`${route}#${page.url.hash.slice(1)}` as const)
        : route;

    void goto(resolve(target, { id: data.project.id }), {
      keepFocus: true,
      noScroll: true,
    }).catch(() => {
      navigationError = 'Не удалось обновить ссылку аналитики. Повторите попытку.';
    });
  }
</script>

<svelte:head>
  <title>Аналитика — {data.project.name} — ИИ-трекинг</title>
</svelte:head>

{#if navigationError}
  <p role="alert" class="p-4 text-sm text-danger">{navigationError}</p>
{/if}

{#if data.prompt}
  <PromptDashboard project={data.project} {...data.prompt} detailed/>
{:else}
{#key data.project.id}
  <AnalyticsDashboard project={data.project} search={page.url.search} onSearch={changeSearch} />
{/key}

{/if}
