<script lang="ts">
  import type { HTMLInputAttributes } from 'svelte/elements';

  type Props = Omit<HTMLInputAttributes, 'type' | 'checked'> & {
    checked?: boolean;
  };

  let { checked = $bindable(false), ...rest }: Props = $props();
</script>

<input {...rest} type="checkbox" bind:checked />

<style>
  input {
    width: 16px;
    height: 16px;
    flex-shrink: 0;
    accent-color: var(--ui-accent);
    cursor: pointer;
  }
  input:focus-visible {
    outline: 2px solid var(--ui-focus);
    outline-offset: 2px;
  }
  input:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
</style>
