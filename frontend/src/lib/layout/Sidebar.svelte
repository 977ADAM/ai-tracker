<script lang="ts">
  import { base } from '$app/paths';
  import { onMount } from 'svelte';

  let { routeId }: { routeId: string | null } = $props();
  const storageKey = 'ai-tracker.sidebar-collapsed';
  let collapsed = $state(false);
  let projectsActive = $derived(routeId === '/' || Boolean(routeId?.startsWith('/projects/')));
  let usageActive = $derived(routeId === '/usage');
  let databaseActive = $derived(routeId === '/database');

  onMount(() => {
    try {
      collapsed = localStorage.getItem(storageKey) === 'true';
    } catch {
      // Navigation remains usable when browser storage is disabled.
    }
  });

  function toggle() {
    collapsed = !collapsed;
    try {
      localStorage.setItem(storageKey, String(collapsed));
    } catch {
      // Keep the new state for this session.
    }
  }
</script>

<aside class="sidebar" class:collapsed>
  <div class="sidebar-heading">
    <span class="section-label">Рабочая область</span>
    <button
      type="button"
      class="toggle"
      aria-label={collapsed ? 'Развернуть меню' : 'Свернуть меню'}
      aria-expanded={!collapsed}
      aria-controls="workspace-navigation"
      title={collapsed ? 'Развернуть меню' : 'Свернуть меню'}
      onclick={toggle}
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        aria-hidden="true"
      >
        <rect x="3" y="4" width="18" height="16" rx="2" />
        <path d="M9 4v16" />
      </svg>
    </button>
  </div>
  <nav id="workspace-navigation" aria-label="Основная навигация">
    <a
      href={`${base}/`}
      class:active={projectsActive}
      aria-current={routeId === '/' ? 'page' : projectsActive ? 'location' : undefined}
      title="Все проекты"
      aria-label="Все проекты"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        aria-hidden="true"
      >
        <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
      </svg>
      <span class="nav-label">Все проекты</span>
    </a>
    <a
      href={`${base}/usage`}
      class:active={usageActive}
      aria-current={usageActive ? 'page' : undefined}
      title="Расходы"
      aria-label="Расходы"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        aria-hidden="true"
      >
        <rect x="3" y="5" width="18" height="14" rx="2" />
        <path d="M3 9h18M7 15h4" stroke-linecap="round" />
      </svg>
      <span class="nav-label">Расходы</span>
    </a>
    <a
      href={`${base}/database`}
      class:active={databaseActive}
      aria-current={databaseActive ? 'page' : undefined}
      title="База данных"
      aria-label="База данных"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="1.5"
        aria-hidden="true"
      >
        <ellipse cx="12" cy="5.5" rx="8" ry="3" />
        <path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" />
      </svg>
      <span class="nav-label">База данных</span>
    </a>
  </nav>
</aside>

<style>
  .sidebar {
    min-width: 0;
    padding: 8px 12px;
    border-bottom: 1px solid var(--ui-line);
    background: var(--ui-panel);
  }
  .sidebar-heading {
    display: none;
  }
  nav {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  nav a,
  .toggle {
    display: flex;
    min-height: 36px;
    align-items: center;
    gap: 10px;
    padding: 6px 10px;
    border-radius: 6px;
    color: var(--ui-muted);
    font-size: 13px;
    font-weight: 500;
    text-decoration: none;
  }
  nav a.active {
    background: var(--ui-accent-soft);
    color: var(--ui-accent);
  }
  nav a:hover,
  .toggle:hover {
    background: var(--ui-hover);
  }
  nav a:focus-visible,
  .toggle:focus-visible {
    outline: 2px solid var(--ui-focus);
    outline-offset: 2px;
  }
  svg {
    width: 18px;
    height: 18px;
    flex-shrink: 0;
  }
  @media (min-width: 1024px) {
    .sidebar {
      position: sticky;
      top: 56px;
      width: 224px;
      min-height: calc(100dvh - 56px);
      align-self: flex-start;
      flex-shrink: 0;
      padding: 12px;
      border-right: 1px solid var(--ui-line);
      border-bottom: 0;
    }
    .sidebar-heading {
      display: flex;
      min-height: 36px;
      align-items: center;
      justify-content: space-between;
      gap: 4px;
      margin-bottom: 8px;
    }
    .section-label {
      padding-left: 8px;
      color: var(--ui-muted);
      font-size: 11px;
      font-weight: 600;
    }
    .toggle {
      justify-content: center;
      width: 32px;
      min-height: 32px;
      padding: 0;
      cursor: pointer;
    }
    nav {
      flex-direction: column;
    }
    .collapsed {
      width: 56px;
      padding-inline: 8px;
    }
    .collapsed .sidebar-heading,
    .collapsed nav a {
      justify-content: center;
    }
    .collapsed nav a {
      padding-inline: 0;
    }
    .collapsed .section-label,
    .collapsed .nav-label {
      display: none;
    }
  }
</style>
