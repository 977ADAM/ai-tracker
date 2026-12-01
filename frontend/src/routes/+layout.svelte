<script lang="ts">
  import { base, resolve } from '$app/paths';
  import { tick } from 'svelte';
  import { page } from '$app/state';
  import Sidebar from '$lib/layout/Sidebar.svelte';
  import '../app.css';
  import ThemeSwitcher from '$lib/theme/ThemeSwitcher.svelte';
  import NotificationToast from '$lib/components/NotificationToast.svelte';
  import ConfigPanel from '$lib/components/ConfigPanel.svelte';
  import SettingsPanel from '$lib/components/SettingsPanel.svelte';
  import SearchSettingsPanel from '$lib/components/SearchSettingsPanel.svelte';
  import PricingPanel from '$lib/components/PricingPanel.svelte';
  import SeoSettingsPanel from '$lib/components/SeoSettingsPanel.svelte';

  let { children, data } = $props();

  const FOCUSABLE =
    'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
  type SettingsTab = 'models' | 'search' | 'seo' | 'pricing';
  const SETTINGS_TABS: readonly SettingsTab[] = ['models', 'search', 'seo', 'pricing'];

  let settingsOpen = $state(false);
  let opener = $state<HTMLButtonElement | null>(null);
  let panel = $state<HTMLDivElement | null>(null);
  let configButton = $state<HTMLButtonElement | null>(null);
  let configPanel = $state<HTMLDivElement | null>(null);
  let configWindow = $state(false);
  let activeTab = $state<SettingsTab>('models');
  let modelTab = $state<HTMLButtonElement | null>(null);
  let searchTab = $state<HTMLButtonElement | null>(null);
  let seoTab = $state<HTMLButtonElement | null>(null);
  let pricingTab = $state<HTMLButtonElement | null>(null);
  let pricingVisited = $state(false);
  $effect(() => {
    if (activeTab === 'pricing') pricingVisited = true;
  });

  function resetConfig() {
    configWindow = false;
  }

  function open() {
    resetConfig();
    activeTab = 'models';
    pricingVisited = false;
    settingsOpen = true;
  }

  function tabElement(tab: SettingsTab): HTMLButtonElement | null {
    if (tab === 'models') return modelTab;
    if (tab === 'search') return searchTab;
    return tab === 'seo' ? seoTab : pricingTab;
  }

  function onTabKeydown(event: KeyboardEvent) {
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key))
      return;
    event.preventDefault();
    if (event.key === 'Home') activeTab = SETTINGS_TABS[0];
    else if (event.key === 'End') activeTab = SETTINGS_TABS[SETTINGS_TABS.length - 1];
    else {
      const step = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1 : -1;
      const index = SETTINGS_TABS.indexOf(activeTab);
      activeTab = SETTINGS_TABS[(index + step + SETTINGS_TABS.length) % SETTINGS_TABS.length];
    }
    tabElement(activeTab)?.focus();
  }

  async function close() {
    if (!settingsOpen) return;
    settingsOpen = false;
    resetConfig();
    // Wait until the application header is no longer inert.
    await tick();
    if (!settingsOpen) opener?.focus();
  }

  async function closeConfig() {
    if (!configWindow) return;
    resetConfig();
    // The settings dialog is inert while this window is open, so wait until it is not.
    await tick();
    configButton?.focus();
  }

  function skipToContent(event: MouseEvent) {
    const content = document.getElementById('workspace-content');
    if (!content) return;
    event.preventDefault();
    content.focus();
  }

  function showConfig() {
    configWindow = true;
  }

  function topPanel(): HTMLElement | null {
    return configWindow ? configPanel : panel;
  }

  function focusable(): HTMLElement[] {
    const root = topPanel();
    if (!root) return [];
    return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
      (item) => item.tabIndex >= 0 && item.getClientRects().length > 0,
    );
  }

  function onKeydown(event: KeyboardEvent) {
    if (!settingsOpen) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      if (configWindow) closeConfig();
      else close();
      return;
    }
    if (event.key !== 'Tab') return;
    const items = focusable();
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    const current = document.activeElement as HTMLElement | null;
    const root = topPanel();
    if (!current || !root?.contains(current)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
      return;
    }
    if (event.shiftKey && current === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && current === last) {
      event.preventDefault();
      first.focus();
    }
  }

  // Keyboard focus must stay inside the open dialog, so it starts there too.
  $effect(() => {
    if (!settingsOpen || configWindow) return;
    panel?.querySelector<HTMLElement>(FOCUSABLE)?.focus();
  });
</script>

<svelte:head>
  <link rel="icon" type="image/svg+xml" href={`${base}/logo.svg`} />
</svelte:head>

<svelte:window onkeydown={onKeydown} />

<div class="min-h-screen bg-canvas font-sans text-ink antialiased">
  <header class="sticky top-0 z-30 border-b border-line bg-panel lg:h-14" inert={settingsOpen}>
    <a
      href="#workspace-content"
      onclick={skipToContent}
      class="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-10 focus:rounded-md focus:bg-panel focus:px-3 focus:py-2 focus:text-ink focus:outline-2 focus:outline-accent"
      >Перейти к содержимому</a
    >
    <div
      class="flex min-h-[55px] flex-wrap items-center justify-between gap-2 px-4 py-2 lg:flex-nowrap"
    >
      <div class="inline-flex items-baseline gap-2">
        <a
          href={resolve('/')}
          class="inline-flex items-center gap-2 rounded-lg font-bold tracking-tight text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent"
        >
          <img src={`${base}/logo.svg`} width="30" height="30" class="size-[30px]" alt="" />
          <span class="text-base">ИИ-трекинг</span>
        </a>
        {#if data.version}
          <span class="text-xs font-medium text-muted">{data.version}</span>
        {/if}
      </div>
      <nav
        aria-label="Действия приложения"
        class="flex flex-wrap items-center gap-2 text-xs font-medium"
      >
        <ThemeSwitcher />
        <button
          type="button"
          class="rounded-md border border-line px-3 py-2 text-ink transition hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          bind:this={opener}
          onclick={open}
          aria-expanded={settingsOpen}
          aria-controls="settings-panel"
        >
          Настройки API
        </button>
      </nav>
    </div>
  </header>

  <div class="flex min-w-0 flex-col lg:flex-row" inert={settingsOpen}>
    <Sidebar routeId={page.route?.id ?? null} />
    <div
      id="workspace-content"
      tabindex="-1"
      class="min-w-0 flex-1 scroll-mt-24 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent"
    >
      {@render children()}
    </div>
  </div>
  <NotificationToast />

  {#if settingsOpen}
    <!-- затемнение: клик по нему закрывает панель -->
    <div
      class="fixed inset-0 z-40 bg-black/70"
      data-backdrop
      onclick={close}
      aria-hidden="true"
    ></div>

    <!-- центрирующая обёртка: пропускает клики к затемнению -->
    <div class="pointer-events-none fixed inset-0 z-50 flex items-center justify-center p-2 sm:p-4">
      <div
        id="settings-panel"
        class="pointer-events-auto flex h-full max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-line bg-panel text-ink shadow-xl"
        role="dialog"
        aria-modal={!configWindow}
        aria-labelledby="settings-title"
        inert={configWindow}
        bind:this={panel}
      >
        <div
          class="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3 sm:px-6"
        >
          <div>
            <h2 id="settings-title" class="text-lg font-semibold tracking-tight">Настройки API</h2>
            <p class="text-xs text-muted">Подключения, поиск, служебная модель и тарифы</p>
          </div>
          <div class="ml-auto flex items-center gap-2">
            <button
              type="button"
              class="inline-flex min-h-8 items-center rounded-md border border-line px-3 text-xs font-medium text-ink transition hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-60"
              aria-expanded={configWindow}
              aria-controls="config"
              aria-haspopup="dialog"
              bind:this={configButton}
              onclick={showConfig}>Открыть конфигурацию</button
            >
            <button
              type="button"
              class="grid size-8 shrink-0 place-items-center rounded-lg text-muted transition hover:bg-hover hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
              onclick={close}
              aria-label="Закрыть панель"
            >
              <svg
                viewBox="0 0 20 20"
                fill="none"
                stroke="currentColor"
                stroke-width="1.6"
                class="size-4"
                aria-hidden="true"
              >
                <path d="M5.5 5.5l9 9m0-9l-9 9" stroke-linecap="round" />
              </svg>
            </button>
          </div>
        </div>

        <div class="flex min-h-0 min-w-0 flex-1 flex-col sm:flex-row">
          <div
            role="tablist"
            aria-label="Разделы настроек"
            tabindex="-1"
            class="flex shrink-0 flex-wrap gap-1 border-b border-line bg-canvas p-3 sm:w-52 sm:flex-col sm:flex-nowrap sm:border-r sm:border-b-0"
            onkeydown={onTabKeydown}
          >
            <button
              type="button"
              id="settings-models-tab"
              role="tab"
              aria-controls="settings-models-panel"
              aria-selected={activeTab === 'models'}
              tabindex={activeTab === 'models' ? 0 : -1}
              bind:this={modelTab}
              onclick={() => (activeTab = 'models')}
              class={`inline-flex min-h-9 items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm font-medium transition hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent sm:w-full ${activeTab === 'models' ? 'bg-accent-soft text-accent' : 'text-ink'}`}
            >
              <svg
                viewBox="0 0 20 20"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                class="size-4 shrink-0"
                aria-hidden="true"
              >
                <path d="M4 5.5h12M4 10h12M4 14.5h7" stroke-linecap="round" />
              </svg>
              Модели
            </button>
            <button
              type="button"
              id="settings-search-tab"
              role="tab"
              aria-controls="settings-search-panel"
              aria-selected={activeTab === 'search'}
              tabindex={activeTab === 'search' ? 0 : -1}
              bind:this={searchTab}
              onclick={() => (activeTab = 'search')}
              class={`inline-flex min-h-9 items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm font-medium transition hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent sm:w-full ${activeTab === 'search' ? 'bg-accent-soft text-accent' : 'text-ink'}`}
            >
              <svg
                viewBox="0 0 20 20"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                class="size-4 shrink-0"
                aria-hidden="true"
              >
                <circle cx="8.5" cy="8.5" r="5" /><path
                  d="m12.2 12.2 4.2 4.2"
                  stroke-linecap="round"
                />
              </svg>
              Поисковые системы
            </button>
            <button
              type="button"
              id="settings-seo-tab"
              role="tab"
              aria-controls="settings-seo-panel"
              aria-selected={activeTab === 'seo'}
              tabindex={activeTab === 'seo' ? 0 : -1}
              bind:this={seoTab}
              onclick={() => (activeTab = 'seo')}
              class={`inline-flex min-h-9 items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm font-medium transition hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent sm:w-full ${activeTab === 'seo' ? 'bg-accent-soft text-accent' : 'text-ink'}`}
            >
              <svg
                viewBox="0 0 20 20"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                class="size-4 shrink-0"
                aria-hidden="true"
              >
                <path d="M4 15.5V11m4 4.5V6m4 9.5V8.5m4 7V4.5" stroke-linecap="round" />
              </svg>
              Служебная LLM
            </button>
            <button
              type="button"
              id="settings-pricing-tab"
              role="tab"
              aria-controls="settings-pricing-panel"
              aria-selected={activeTab === 'pricing'}
              tabindex={activeTab === 'pricing' ? 0 : -1}
              bind:this={pricingTab}
              onclick={() => (activeTab = 'pricing')}
              class={`inline-flex min-h-9 items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm font-medium transition hover:bg-hover focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent sm:w-full ${activeTab === 'pricing' ? 'bg-accent-soft text-accent' : 'text-ink'}`}
              >Тарифы</button
            >
          </div>

          <div
            id="settings-models-panel"
            role="tabpanel"
            aria-labelledby="settings-models-tab"
            tabindex="0"
            hidden={activeTab !== 'models'}
            class="min-h-0 min-w-0 flex-1 overflow-y-auto p-4 sm:p-6"
          >
            <SettingsPanel {data} />
          </div>
          <div
            id="settings-search-panel"
            role="tabpanel"
            aria-labelledby="settings-search-tab"
            tabindex="0"
            hidden={activeTab !== 'search'}
            class="min-h-0 min-w-0 flex-1 overflow-y-auto p-4 sm:p-6"
          >
            <SearchSettingsPanel
              settings={data.searchSettings}
              loadError={data.searchSettingsError}
            />
          </div>
          <div
            id="settings-seo-panel"
            role="tabpanel"
            aria-labelledby="settings-seo-tab"
            tabindex="0"
            hidden={activeTab !== 'seo'}
            class="min-h-0 min-w-0 flex-1 overflow-y-auto p-4 sm:p-6"
          >
            <SeoSettingsPanel settings={data.seoSettings} loadError={data.seoSettingsError} />
          </div>
          <div
            id="settings-pricing-panel"
            role="tabpanel"
            aria-labelledby="settings-pricing-tab"
            tabindex="0"
            hidden={activeTab !== 'pricing'}
            class="min-h-0 min-w-0 flex-1 overflow-y-auto p-4 sm:p-6"
          >
            {#if pricingVisited}
              <PricingPanel />
            {/if}
          </div>
        </div>
      </div>
    </div>

    <ConfigPanel bind:panel={configPanel} open={configWindow} onclose={closeConfig} />
  {/if}
</div>
