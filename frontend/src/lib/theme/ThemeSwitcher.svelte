<script lang="ts">
  import { onMount } from 'svelte';
  import { mountTheme } from './controller';
  import { parseThemePreference, type ThemePreference } from './preference';

  let preference = $state<ThemePreference>('system');
  let controller: ReturnType<typeof mountTheme> | undefined;

  onMount(() => {
    controller = mountTheme(window, (value) => (preference = value));
    return () => controller?.destroy();
  });
</script>

<select
  aria-label="Тема оформления"
  class="rounded-full border border-line bg-panel px-3 py-2 text-xs text-ink focus-visible:outline-2 focus-visible:outline-accent"
  value={preference}
  onchange={(event) => controller?.setPreference(parseThemePreference(event.currentTarget.value))}
>
  <option value="system">Системная</option>
  <option value="light">Светлая</option>
  <option value="dark">Тёмная</option>
</select>
