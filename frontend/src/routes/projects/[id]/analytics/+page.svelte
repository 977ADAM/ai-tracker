<script lang="ts">
  import type { PageData } from './$types';
  import PromptDashboard from '$lib/components/PromptDashboard.svelte';
  let { data }: { data: PageData } = $props();
</script>

<svelte:head><title>Аналитика — {data.project.name} — ИИ-трекинг</title></svelte:head>
<PromptDashboard project={data.project} {...data.prompt} detailed />
