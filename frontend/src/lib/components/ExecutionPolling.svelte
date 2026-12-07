<script lang="ts">
  import { invalidateAll } from '$app/navigation';
  let { active, paused = false }: { active: boolean; paused?: boolean } = $props();
  let failed = $state(false);
  let inFlight = false;
  $effect(() => {
    if (!active || paused) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      if (stopped) return;
      if (!document.hidden && !inFlight) {
        inFlight = true;
        try {
          await invalidateAll();
          if (!stopped) failed = false;
        } catch {
          if (!stopped) failed = true;
        } finally {
          inFlight = false;
        }
      }
      if (!stopped) timer = setTimeout(tick, 5000);
    };
    timer = setTimeout(tick, 5000);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  });
</script>

{#if active}<p class="text-xs text-muted" role="status">
    {failed
      ? 'Не удалось обновить статусы. Повторим автоматически.'
      : paused
        ? 'Автообновление приостановлено'
        : 'Статусы обновляются автоматически каждые 5 секунд'}
  </p>{/if}
