<script lang="ts">
  let {
    title,
    headings,
    rows,
  }: { title: string; headings: string[]; rows: (string | number)[][] } = $props();
  let expanded = $state(false);
  let visible = $derived(expanded ? rows : rows.slice(0, 20));
</script>

<section class="rounded-lg border border-line bg-panel p-4">
  <h2 class="text-lg font-semibold text-ink">{title}</h2>
  {#if rows.length}
    <div class="mt-3 overflow-x-auto">
      <table class="w-full text-left text-sm text-ink">
        <thead
          ><tr
            >{#each headings as h (h)}<th
                scope="col"
                class="border-b border-line p-2 text-xs text-muted">{h}</th
              >{/each}</tr
          ></thead
        >
        <tbody
          >{#each visible as cells, rowIndex (rowIndex)}<tr
              >{#each cells as cell, columnIndex (columnIndex)}<td
                  class="max-w-[32rem] border-b border-line p-2 break-words tabular-nums">{cell}</td
                >{/each}</tr
            >{/each}</tbody
        >
      </table>
    </div>
    {#if rows.length > 20}<button
        type="button"
        class="mt-3 text-sm text-accent underline"
        onclick={() => (expanded = !expanded)}
        >{expanded ? 'Свернуть' : `Показать все (${rows.length})`}</button
      >{/if}
  {:else}<p class="mt-2 text-sm text-muted">Нет данных за выбранный период.</p>{/if}
</section>
