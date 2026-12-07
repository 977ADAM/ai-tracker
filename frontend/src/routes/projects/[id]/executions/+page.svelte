<script lang="ts">
  import { base } from '$app/paths';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  import ExecutionHistory from '$lib/components/ExecutionHistory.svelte';
  let { data } = $props();
  let root = $derived(`${base}/projects/${encodeURIComponent(data.project.id)}`);
</script>

<svelte:head><title>{data.project.name} · Выполнения</title></svelte:head>
<main class="mx-auto max-w-[1920px] space-y-4 px-4 py-5 sm:px-6">
  <header class="rounded-lg border border-line bg-panel p-4">
    <a href={root} class="text-sm text-accent">{data.project.name}</a>
    <h1 class="mt-2 text-2xl font-semibold">Выполнения</h1>
    <ProjectNavigation projectId={data.project.id} current="executions" />
  </header>
  <ExecutionHistory
    items={data.history.items}
    cursor={data.history.cursor}
    root={`${root}/executions`}
    projectRoot={root}
  />
</main>
