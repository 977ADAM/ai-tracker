<script lang="ts">
  import Button from './Button.svelte';
  import Checkbox from './Checkbox.svelte';
  import TextInput from './TextInput.svelte';

  let { onSubmit, onInput }: { onSubmit: () => void; onInput: () => void } = $props();
  let term = $state('initial');
  let checked = $state(false);
</script>

<form
  onsubmit={(event) => {
    event.preventDefault();
    onSubmit();
  }}
>
  <label for="ui-test-search">Поиск</label>
  <TextInput id="ui-test-search" type="search" bind:value={term} oninput={onInput} />
  <label for="ui-test-checked">Только слабые</label>
  <Checkbox id="ui-test-checked" bind:checked />
  <p>{term} / {checked ? 'yes' : 'no'}</p>
  <Button onclick={() => (term = 'reset')}>Сбросить</Button>
  <Button type="submit" variant="primary">Применить</Button>
</form>
