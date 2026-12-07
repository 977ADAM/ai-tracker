<script lang="ts">
  import { base } from '$app/paths';

  type Section = 'measurements' | 'analytics' | 'prompts' | 'executions' | 'batches';
  let { projectId, current, filterSearch = '', promptMode = false }: { projectId: string; current?: Section; filterSearch?: string; promptMode?: boolean } = $props();
  let root = $derived(`${base}/projects/${encodeURIComponent(projectId)}`);
  let items = $derived([
    ...(promptMode ? [{ id: 'prompts', label: 'Промпты', href: `${root}/prompts` }, { id: 'executions', label: 'Выполнения', href: `${root}/executions` }, { id: 'batches', label: 'Групповые запуски', href: `${root}/batches` }] : [{ id: 'measurements', label: 'Замеры', href: `${root}/measurements` }]),
    { id: 'analytics', label: 'Аналитика', href: `${root}/analytics${filterSearch}` },
  ]);
</script>

<nav aria-label="Разделы проекта" class="project-navigation">
  {#each items as item (item.id)}
    <a href={item.href} aria-current={item.id === current ? 'page' : undefined}>
      {item.label}
    </a>
  {/each}
</nav>

<style>
  .project-navigation {
    display: flex;
    flex-wrap: wrap;
    gap: 16px;
    margin-top: 16px;
    border-bottom: 1px solid var(--ui-line);
  }
  a {
    display: inline-flex;
    min-height: 38px;
    align-items: center;
    padding: 0 4px;
    border-bottom: 2px solid transparent;
    color: var(--ui-muted);
    font-size: 13px;
    font-weight: 500;
    text-decoration: none;
  }
  a:hover {
    color: var(--ui-ink);
  }
  a[aria-current='page'] {
    border-bottom-color: var(--ui-accent);
    color: var(--ui-accent);
    font-weight: 600;
  }
  a:focus-visible {
    outline: 2px solid var(--ui-focus);
    outline-offset: 2px;
  }
</style>
