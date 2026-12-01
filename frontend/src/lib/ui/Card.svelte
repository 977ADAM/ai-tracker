<script lang="ts">
  import type { HTMLAttributes } from 'svelte/elements';

  type Props = HTMLAttributes<HTMLDivElement> & {
    padding?: 'none' | 'sm' | 'md' | 'lg';
  };

  let { padding = 'md', children, ...rest }: Props = $props();
</script>

<div {...rest} data-padding={padding}>
  {@render children?.()}
</div>

<style>
  div {
    min-width: 0;
    border: 1px solid var(--ui-line);
    border-radius: 8px;
    background: var(--ui-panel);
  }
  div[data-padding='sm'] {
    padding: 12px;
  }
  div[data-padding='md'] {
    padding: 16px;
  }
  div[data-padding='lg'] {
    padding: 24px;
  }
</style>
