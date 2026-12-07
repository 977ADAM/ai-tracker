<script lang="ts">
  import PromptDashboard from '$lib/components/PromptDashboard.svelte';
  import type { PageData } from './$types';
  let { data }: { data: PageData } = $props();
</script>

<svelte:head><title>{data.project.name} · ИИ-трекинг</title></svelte:head>
<PromptDashboard project={data.project} {...data.prompt} />
