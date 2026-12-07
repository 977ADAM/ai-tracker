import { chartBounds, timelineX, timelineY } from './analytics-timeline';
import type { AnalyticsDashboardReport } from './analytics-types';

export type VisibilityObservation = {
  value: number | null;
  mentions: number;
  successful: number;
};

export type VisibilityHistory = {
  measurements: { id: string; createdAt: string; complete: boolean; previousId: string | null }[];
  series: { key: string; label: string; observations: (VisibilityObservation | null)[] }[];
};

/** Project only the fields needed by the chart, from the already-filtered dashboard snapshot. */
export function projectVisibilityHistory(report: AnalyticsDashboardReport): VisibilityHistory {
  const labels = new Map<string, string>();
  const measurements = report.timeline.map((point) => ({
    id: point.measurement_id,
    createdAt: point.created_at,
    complete: point.complete,
    previousId: point.previous_id,
  }));
  const rows = report.timeline.map((point) => {
    const observations = new Map<string, VisibilityObservation>();
    for (const model of point.models) {
      if (!labels.has(model.model_key)) {
        labels.set(
          model.model_key,
          `${model.name} · ${model.model} · ${model.answer_mode} · ${model.model_key.slice(0, 8)}`,
        );
      }
      const value = model.visibility;
      observations.set(model.model_key, {
        value:
          model.successful_answers > 0 &&
          value !== null &&
          Number.isFinite(value) &&
          value >= 0 &&
          value <= 1
            ? value
            : null,
        mentions: model.brand_mentions,
        successful: model.successful_answers,
      });
    }
    return observations;
  });
  return {
    measurements,
    series: [...labels]
      .sort(([a], [b]) => a.localeCompare(b, 'en'))
      .map(([key, label]) => ({
        key,
        label,
        observations: rows.map((row) => row.get(key) ?? null),
      })),
  };
}

// The palette has light/dark variants; line patterns help distinguish more than eight models.
export const visibilityPalette = [
  ['#2563eb', '#8ab4ff'],
  ['#0f766e', '#5eead4'],
  ['#b45309', '#fbbf24'],
  ['#9333ea', '#d8b4fe'],
  ['#be123c', '#fda4af'],
  ['#0369a1', '#7dd3fc'],
  ['#4d7c0f', '#bef264'],
  ['#a21caf', '#f0abfc'],
] as const;
const patterns = ['', '8 4', '2 4', '10 4 2 4', '14 5', '5 3 2 3', '1 3'];

export function visibilityGeometry(history: VisibilityHistory) {
  return history.series.map((series, index) => {
    const dots = history.measurements.map((measurement, i) => {
      const observation = series.observations[i];
      const value = observation?.value ?? null;
      return {
        x: timelineX(i, history.measurements.length),
        y: value === null ? null : timelineY(value),
        complete: measurement.complete,
      };
    });
    const path = dots
      .map((dot, i) => {
        if (dot.y === null) return '';
        const previous = dots[i - 1];
        const connect =
          previous &&
          previous.y !== null &&
          previous.complete &&
          dot.complete &&
          history.measurements[i].previousId === history.measurements[i - 1].id;
        return `${connect ? 'L' : 'M'} ${dot.x} ${dot.y}`;
      })
      .filter(Boolean)
      .join(' ');
    const [light, dark] = visibilityPalette[index % visibilityPalette.length];
    return {
      ...series,
      dots,
      path,
      light,
      dark,
      dash: patterns[Math.floor(index / visibilityPalette.length) % patterns.length],
    };
  });
}

export const visibilityTicks = [0, 25, 50, 75, 100].map((value) => ({
  value,
  y: timelineY(value / 100),
}));
export { chartBounds };
