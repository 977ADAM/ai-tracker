<script lang="ts">
  import type { HTMLButtonAttributes } from 'svelte/elements';

  type Props = HTMLButtonAttributes & {
    variant?: 'primary' | 'secondary' | 'ghost' | 'danger';
    size?: 'sm' | 'md' | 'icon';
    loading?: boolean;
  };

  let {
    variant = 'secondary',
    size = 'md',
    loading = false,
    disabled = false,
    type = 'button',
    children,
    'aria-busy': ariaBusy,
    ...rest
  }: Props = $props();
</script>

<button
  {...rest}
  {type}
  data-variant={variant}
  data-size={size}
  disabled={disabled || loading}
  aria-busy={loading ? true : ariaBusy}
>
  {#if loading}<span class="spinner" aria-hidden="true"></span>{/if}
  {@render children?.()}
</button>

<style>
  button {
    display: inline-flex;
    min-height: 36px;
    max-width: 100%;
    align-items: center;
    justify-content: center;
    gap: 6px;
    padding: 6px 12px;
    border: 1px solid var(--ui-line);
    border-radius: 6px;
    background: var(--ui-panel);
    color: var(--ui-ink);
    font-size: 13px;
    font-weight: 500;
    line-height: 20px;
    cursor: pointer;
  }
  button[data-size='sm'] {
    min-height: 30px;
    padding: 4px 10px;
    font-size: 12px;
  }
  button[data-size='icon'] {
    width: 36px;
    padding: 0;
    flex-shrink: 0;
  }
  button[data-variant='primary'] {
    border-color: transparent;
    background: var(--ui-accent);
    color: var(--ui-on-accent);
  }
  button[data-variant='ghost'] {
    border-color: transparent;
    background: transparent;
    color: var(--ui-muted);
  }
  button[data-variant='danger'] {
    border-color: transparent;
    background: var(--ui-danger);
    color: var(--ui-on-danger);
  }
  button:not(:disabled):hover {
    background: var(--ui-hover);
  }
  button[data-variant='primary']:not(:disabled):hover {
    background: var(--ui-accent-hover);
  }
  button[data-variant='danger']:not(:disabled):hover {
    filter: brightness(0.9);
    background: var(--ui-danger);
  }
  button:focus-visible {
    outline: 2px solid var(--ui-focus);
    outline-offset: 2px;
  }
  button:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .spinner {
    width: 12px;
    height: 12px;
    flex-shrink: 0;
    border: 1.5px solid currentColor;
    border-right-color: transparent;
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .spinner {
      animation: none;
    }
  }
</style>
