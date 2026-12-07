<script lang="ts">
  import { resolve } from '$app/paths';
  import { page } from '$app/state';
</script>

<svelte:head>
  <title>База данных</title>
</svelte:head>

<main class="mx-auto max-w-[1600px] min-w-0 px-4 py-6 sm:px-6">
  <h1 class="text-2xl font-semibold tracking-tight">База данных</h1>
  <iframe
    title="Таблицы PostgreSQL"
    src={`${resolve('/api/v1/database/[...path]', { path: 'browser' })}${page.url.search}`}
    sandbox=""
    class="mt-5 h-[calc(100dvh-9rem)] min-h-96 w-full border-0"
  ></iframe>
</main>
