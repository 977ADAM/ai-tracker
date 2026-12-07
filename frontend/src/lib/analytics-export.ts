import { base } from '$app/paths';
import { timelineQuery } from '$lib/analytics-timeline';
import type { AnalyticsOverview } from '$lib/analytics-types';
import {
  exportFormat,
  exportMaxBytes,
  exportMediaTypes,
  type AnalyticsExportFormat,
} from '$lib/analytics-export-types';

export function analyticsExportPath(overview: AnalyticsOverview, format: AnalyticsExportFormat) {
  const id = overview.project_id;
  if (!/^[a-zA-Z0-9_-]{1,100}$/.test(id) || !exportFormat(format) || !overview.series_key)
    throw new Error('Выберите серию замеров для экспорта');
  const params = new URLSearchParams({ format });
  for (const [key, value] of Object.entries(timelineQuery(overview))) {
    if (Array.isArray(value)) for (const item of value) params.append(key, item);
    else if (value !== undefined) params.set(key, String(value));
  }
  return `/api/v1/projects/${id}/analytics/export?${params}`;
}

export async function getAnalyticsExport(
  overview: AnalyticsOverview,
  format: AnalyticsExportFormat,
  signal?: AbortSignal,
): Promise<Blob> {
  const response = await fetch(base + analyticsExportPath(overview, format), {
    method: 'GET',
    signal,
  });
  if (!response.ok) {
    const value = await response.json().catch(() => null);
    throw new Error(
      typeof value?.detail === 'string' ? value.detail : 'Не удалось экспортировать отчёт',
    );
  }
  if (
    response.headers.get('content-type')?.split(';')[0].trim().toLowerCase() !==
    exportMediaTypes[format]
  )
    throw new Error('Некорректный формат файла');
  if (Number(response.headers.get('content-length')) > exportMaxBytes)
    throw new Error('Файл слишком большой');
  const blob = await response.blob();
  if (!blob.size || blob.size > exportMaxBytes) throw new Error('Некорректный размер файла');
  return blob;
}

export function saveAnalyticsExport(
  blob: Blob,
  overview: AnalyticsOverview,
  format: AnalyticsExportFormat,
) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = `analytics-${overview.project_id}-${overview.period.start_date}-${overview.period.end_date}.${format}`;
  try {
    document.body.append(anchor);
    anchor.click();
  } finally {
    anchor.remove();
    // Give the browser time to consume the URL before releasing the bytes.
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
