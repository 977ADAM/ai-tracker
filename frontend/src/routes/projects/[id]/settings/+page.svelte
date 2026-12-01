<script lang="ts">
  import { resolve } from '$app/paths';
  import ProjectForm from '$lib/components/ProjectForm.svelte';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  let { data } = $props();
</script>

<svelte:head><title>Настройки проекта · ИИ-трекинг</title></svelte:head>
<main class="mx-auto max-w-4xl px-4 py-8 sm:px-6">
  <a href={resolve('/projects/[id]', { id: data.project.id })} class="text-sm text-muted"
    >← {data.project.name}</a
  >
  <h1 class="mt-4 text-2xl font-semibold">Настройки проекта</h1>
  <div class="mb-6">
    <ProjectNavigation projectId={data.project.id} current="settings" />
  </div>
  <ProjectForm initial={data.project} providers={data.providers} />
</main>
