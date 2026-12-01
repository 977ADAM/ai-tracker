<script lang="ts">
  import type { HTMLAttributes } from 'svelte/elements';

  type Props = HTMLAttributes<HTMLSpanElement> & {
    tone?: 'neutral' | 'info' | 'success' | 'warning' | 'danger';
  };

  let { tone = 'neutral', children, ...rest }: Props = $props();
</script>

<span {...rest} data-tone={tone}>{@render children?.()}</span>

<style>
  span {
    display: inline-flex;
    max-width: 100%;
    align-items: center;
    gap: 4px;
    padding: 2px 6px;
    border-radius: 4px;
    background: var(--ui-subtle);
    color: var(--ui-muted);
    font-size: 12px;
    font-weight: 500;
    line-height: 16px;
  }
  span[data-tone='info'] {
    background: var(--ui-accent-soft);
    color: var(--ui-accent);
  }
  span[data-tone='success'] {
    background: var(--ui-success-soft);
    color: var(--ui-success);
  }
  span[data-tone='warning'] {
    background: var(--ui-warning-soft);
    color: var(--ui-warning);
  }
  span[data-tone='danger'] {
    background: var(--ui-danger-soft);
    color: var(--ui-danger);
  }
</style>
