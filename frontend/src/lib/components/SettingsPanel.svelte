<script lang="ts">
  import type { SettingsProvider } from '$lib/types';
  import ProviderSettingsCard from './ProviderSettingsCard.svelte';

  let { data }: { data: { settingsProviders?: SettingsProvider[]; loadError: string } } = $props();
</script>

{#if data.loadError}
  <p role="alert" class="rounded-lg bg-danger-soft p-3 text-sm text-danger">{data.loadError}</p>
{/if}
<div class="space-y-2">
  {#each data.settingsProviders ?? [] as provider (provider.id)}
    <ProviderSettingsCard {provider} />
  {/each}
</div>
