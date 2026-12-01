export type AnalyticsExportFormat = 'csv' | 'xlsx';

export const exportMediaTypes: Record<AnalyticsExportFormat, string> = {
  csv: 'text/csv',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
};

export const exportMaxBytes = 16 * 1024 * 1024;

export function exportFormat(value: string | null): value is AnalyticsExportFormat {
  return value === 'csv' || value === 'xlsx';
}
