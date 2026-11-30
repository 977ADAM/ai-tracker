import { describe, expect, it } from 'vitest';
import { localDate, scheduleDate, schedulePayload } from './schedule-client';
import type { ScheduleInput } from './project-types';

const draft: ScheduleInput = {
  enabled: true,
  frequency: 'weekly',
  timezone: ' UTC ',
  time: '09:30',
  weekdays: [5, 1, 3],
  month_day: 15,
  interval_days: 14,
  anchor_date: '2026-12-01',
};

describe('schedule form contract', () => {
  it('only serializes fields of the current rule, without changing the draft', () => {
    const base = { enabled: true, timezone: 'UTC', time: '09:30' };
    expect(schedulePayload(draft)).toEqual({ ...base, frequency: 'weekly', weekdays: [1, 3, 5] });
    expect(schedulePayload({ ...draft, frequency: 'daily' })).toEqual({
      ...base,
      frequency: 'daily',
    });
    expect(schedulePayload({ ...draft, frequency: 'monthly' })).toEqual({
      ...base,
      frequency: 'monthly',
      month_day: 15,
    });
    expect(schedulePayload({ ...draft, frequency: 'interval' })).toEqual({
      ...base,
      frequency: 'interval',
      interval_days: 14,
      anchor_date: '2026-12-01',
    });
    expect(draft.weekdays).toEqual([5, 1, 3]);
  });
  it('does not send server-generated fields or invent a missing interval date', () => {
    const saved = { ...draft, next_run_at: '2026-12-01T09:30:00Z' };
    expect(schedulePayload(saved)).not.toHaveProperty('next_run_at');
    expect(
      schedulePayload({ ...draft, frequency: 'interval', anchor_date: '' }).anchor_date,
    ).toBeNull();
  });
  it('calculates the anchor date in the project zone rather than UTC', () => {
    const now = new Date('2026-12-01T23:30:00Z');
    expect(localDate(now, 'Europe/Moscow')).toBe('2026-12-02');
    expect(localDate(now, 'UTC')).toBe('2026-12-01');
  });
  it('formats both daylight saving offsets in the project zone', () => {
    expect(scheduleDate('2026-01-01T08:00:00Z', 'Europe/Paris')).toContain('09:00');
    expect(scheduleDate('2026-07-01T07:00:00Z', 'Europe/Paris')).toContain('09:00');
    expect(scheduleDate('invalid', 'UTC')).toBe('—');
  });
});
