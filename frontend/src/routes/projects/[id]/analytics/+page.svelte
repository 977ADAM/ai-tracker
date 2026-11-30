<script lang="ts">
  import type { PageData } from './$types';
  import AnalyticsDashboard from '$lib/components/AnalyticsDashboard.svelte';

  let { data }: { data: PageData } = $props();
</script>

<svelte:head><title>Аналитика — {data.project.name} — ИИ-трекинг</title></svelte:head>

{#key data.project.id}
  <AnalyticsDashboard project={data.project} />
{/key}
