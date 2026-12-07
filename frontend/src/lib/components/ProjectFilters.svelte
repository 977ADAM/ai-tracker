<script lang="ts">
  import AnalyticsFilters from './AnalyticsFilters.svelte';
  import type { ComponentProps } from 'svelte';
  let props: Omit<ComponentProps<typeof AnalyticsFilters>, 'label'> = $props();
</script>
<AnalyticsFilters {...props} label="Фильтры главного экрана" />
