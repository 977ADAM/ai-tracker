<script lang="ts">
  import { base } from '$app/paths';
  import type { ProviderId } from '$lib/types';

  const logos: Record<ProviderId, string> = {
    openai: 'openai.svg',
    google: 'gemini-color.svg',
    'google-ai-overviews': 'google-color.svg',
    deepseek: 'deepseek-color.svg',
    anthropic: 'claude-color.svg',
    xai: 'grok.svg',
    perplexity: 'perplexity-color.svg',
    yandex: 'yandex-alice-chat.svg',
    'yandex-gensearch': 'yandex-alice-search.svg',
    mistral: 'mistral-color.svg',
  };
  let { id }: { id: ProviderId } = $props();
</script>

<span class="grid size-8 shrink-0 place-items-center rounded-lg border border-line bg-white">
  <img src={`${base}/providers/${logos[id]}`} alt="" width="20" height="20" />
</span>
