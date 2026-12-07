<script lang="ts">
  import type { PromptDetailsReport, PromptDetailedMetrics } from '$lib/prompt-analytics-types';
  import { analyticsPercent as percent } from '$lib/analytics-format';
  import PromptAnalyticsTable from './PromptAnalyticsTable.svelte';
  let { report }: { report: PromptDetailsReport } = $props();
  const metricCells = (m: PromptDetailedMetrics) => [
    m.successful_answers,
    m.brand_mentions,
    percent(m.visibility),
    percent(m.sentiment.positive_sentiment),
  ];
  const columns = ['Успешные ответы', 'Упоминания', 'Видимость', 'Положительная тональность'];
  const number = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
  const n = (value: number | null) => (value === null ? '—' : number.format(value));
</script>

<div class="space-y-4">
  <section class="rounded-lg border border-line bg-panel p-4">
    <h2 class="text-lg font-semibold text-ink">Тональность упоминаний</h2>
    <dl class="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
      {#each [['Положительная', report.sentiment.positive], ['Нейтральная', report.sentiment.neutral], ['Отрицательная', report.sentiment.negative], ['Не определена', report.sentiment.unknown]] as item (item[0])}
        <div>
          <dt class="text-muted">{item[0]}</dt>
          <dd class="mt-1 text-lg font-semibold text-ink">{item[1]}</dd>
        </div>
      {/each}
    </dl>
    <p class="mt-2 text-sm text-muted">
      Доля положительных среди классифицированных: {percent(report.sentiment.positive_sentiment)}
    </p>
  </section>
  <PromptAnalyticsTable
    title="Промпты и версии"
    headings={['Промпт', 'Версия', 'Группа', 'Категория', ...columns]}
    rows={report.prompts.map((p) => [
      p.text,
      p.revision,
      p.group,
      p.category ?? '—',
      ...metricCells(p),
    ])}
  />
  <PromptAnalyticsTable
    title="Группы"
    headings={['Группа', ...columns]}
    rows={report.groups.map((p) => [p.group, ...metricCells(p)])}
  />
  <PromptAnalyticsTable
    title="Модели"
    headings={['Модель', ...columns]}
    rows={report.models.map((p) => [
      `${p.name} · ${p.model} · ${p.model_key.slice(0, 8)}`,
      ...metricCells(p),
    ])}
  />
  <PromptAnalyticsTable
    title="Конкуренты"
    headings={['Бренд', 'Сайт', 'Успешные ответы', 'Упоминания', 'Видимость', 'Разрыв, п.п.']}
    rows={report.competitors.map((p) => [
      p.brand,
      p.site_url,
      p.successful_answers,
      p.brand_mentions,
      percent(p.visibility),
      n(p.competitive_gap_pp),
    ])}
  />
  <PromptAnalyticsTable
    title="Цитируемые домены"
    headings={['Домен', 'Ответы', 'Цитирования']}
    rows={report.sources.map((p) => [p.domain, p.answers, p.citations])}
  />
  <PromptAnalyticsTable
    title="Цитируемые страницы"
    headings={['Страница', 'Ответы', 'Цитирования']}
    rows={report.pages.map((p) => [p.url, p.answers, p.citations])}
  />
  <p class="text-xs text-muted">Поиск не зависит от выбора моделей LLM.</p>
  <PromptAnalyticsTable
    title="Поисковая выдача"
    headings={[
      'Бренд',
      'Сайт',
      'Регион',
      'Глубина',
      'Поддомены',
      'Успешные',
      'Найдено',
      'Видимость',
      'Средняя позиция',
    ]}
    rows={report.search.map((p) => [
      p.brand,
      p.site_url,
      p.region ?? '—',
      p.depth,
      p.include_subdomains ? 'Да' : 'Нет',
      p.successful,
      p.found,
      percent(p.visibility),
      n(p.average_position),
    ])}
  />
</div>
