<script lang="ts">
  import { resolve } from '$app/paths';
  import ProjectForm from '$lib/components/ProjectForm.svelte';
  import ProjectNavigation from '$lib/layout/ProjectNavigation.svelte';
  let { data } = $props();
</script>

<svelte:head><title>Настройки проекта · ИИ-трекинг</title></svelte:head>
<main class="mx-auto max-w-5xl px-4 py-5 sm:px-6">
  <a href={resolve('/projects/[id]', { id: data.project.id })} class="text-sm text-muted"
    >← {data.project.name}</a
  >
  <h1 class="mt-3 text-2xl font-semibold">Настройки проекта</h1>
  <p class="mt-1 mb-4 text-sm text-muted">
    Бренд, промпты, конкуренты, нейросети и поисковые системы для будущих замеров.
  </p>
  <div class="mb-4">
    <ProjectNavigation projectId={data.project.id} current="settings" />
  </div>
  <ProjectForm
    initial={data.project}
    providers={data.providers}
    providerLoadError={data.providerLoadError}
    searchSettings={data.searchSettings}
  />
</main>
