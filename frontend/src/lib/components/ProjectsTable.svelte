<script lang="ts">
  import { base } from '$app/paths';
  import { measurementLabels } from '$lib/project-client';
  import type { ProjectSummary } from '$lib/project-types';
  import Badge from '$lib/ui/Badge.svelte';
  import Button from '$lib/ui/Button.svelte';

  let {
    projects,
    busy = null,
    onStart,
    onDelete,
  }: {
    projects: ProjectSummary[];
    busy?: string | null;
    onStart: (project: ProjectSummary) => void;
    onDelete: (project: ProjectSummary) => void;
  } = $props();
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex (Keyboard focus is needed to scroll the wide table.) -->
<div
  class="overflow-x-auto rounded-lg border border-line bg-panel focus-visible:outline-2 focus-visible:outline-accent"
  role="region"
  aria-label="Таблица проектов"
  tabindex="0"
>
  <table class="w-full min-w-[580px] text-left text-[13px]">
    <caption class="sr-only">Загруженные проекты</caption>
    <thead class="border-b border-line bg-subtle text-xs text-muted">
      <tr>
        <th scope="col" class="px-4 py-3 font-medium">Проект</th>
        <th scope="col" class="px-3 py-3 text-right font-medium">Модели</th>
        <th scope="col" class="px-3 py-3 font-medium">Статус</th>
        <th scope="col" class="px-4 py-3 text-right font-medium">Действия</th>
      </tr>
    </thead>
    <tbody class="divide-y divide-line">
      {#each projects as project (project.id)}
        {@const active = project.active_measurement}
        <tr data-project-row class="hover:bg-subtle">
          <th scope="row" class="max-w-[260px] px-4 py-3 font-normal">
            <a
              href={`${base}/projects/${project.id}`}
              class="block font-semibold break-words text-ink hover:text-accent hover:underline"
              >{project.name}</a
            >
            {#if project.brand !== project.name}
              <div class="mt-0.5 truncate text-xs text-muted" title={project.brand}>
                {project.brand}
              </div>
            {/if}
            <a
              href={project.site_url}
              target="_blank"
              rel="noopener noreferrer"
              class="mt-0.5 block truncate text-xs text-muted hover:text-accent"
              title={project.site_url}
              >{project.site_url.replace(/^https?:\/\//, '').replace(/\/$/, '')}</a
            >
          </th>
          <td class="px-3 py-3 text-right tabular-nums">
            <span title={project.connections.map((connection) => connection.name).join(', ')}>
              {project.connections.length}
            </span>
          </td>
          <td class="px-3 py-3 whitespace-nowrap">
            {#if active}
              <Badge tone="info">{measurementLabels[active.status] ?? active.status}</Badge>
              <div class="mt-1 text-xs text-muted" role="status">
                {active.progress.model_done} / {active.progress.model_total} ответов
              </div>
            {:else}
              <Badge>Нет активного замера</Badge>
            {/if}
          </td>
          <td class="px-4 py-3">
            <div class="flex justify-end gap-1 whitespace-nowrap">
              <Button
                size="sm"
                variant="secondary"
                disabled={busy !== null || !!active}
                onclick={() => onStart(project)}
                aria-label={`Запустить замер ${project.name}`}>Запустить</Button
              >
              <Button
                size="sm"
                variant="ghost"
                disabled={busy !== null || !!active}
                onclick={() => onDelete(project)}
                aria-label={`Удалить проект ${project.name}`}>Удалить</Button
              >
            </div>
          </td>
        </tr>
      {/each}
    </tbody>
  </table>
</div>
