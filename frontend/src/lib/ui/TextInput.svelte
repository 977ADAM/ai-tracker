<script lang="ts">
  import type { HTMLInputAttributes } from 'svelte/elements';

  type Props = Omit<HTMLInputAttributes, 'type' | 'value'> & {
    type?: 'text' | 'search' | 'email' | 'password' | 'tel' | 'url';
    value?: string;
  };

  let { type = 'text', value = $bindable(''), ...rest }: Props = $props();
</script>

<input {...rest} {type} bind:value />

<style>
  input {
    width: 100%;
    min-width: 0;
    min-height: 36px;
    padding: 6px 10px;
    border: 1px solid var(--ui-line);
    border-radius: 6px;
    background: var(--ui-panel);
    color: var(--ui-ink);
    font-size: 13px;
    line-height: 20px;
  }
  input::placeholder {
    color: var(--ui-muted);
    opacity: 1;
  }
  input:focus-visible {
    outline: 2px solid var(--ui-focus);
    outline-offset: 2px;
  }
  input[aria-invalid='true'] {
    border-color: var(--ui-danger);
  }
  input:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
</style>
