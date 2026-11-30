import { describe, expect, it } from 'vitest';
import { analyticsKpis, analyticsPercent, analyticsWarning } from './analytics-format';
import { overviewFixture } from './analytics-test-fixture';

const values = (report = overviewFixture()) => analyticsKpis(report).map((card) => card.value);

describe('analytics KPI presentation', () => {
  it('distinguishes a missing share from zero and formats fractional rates', () => {
    expect(analyticsPercent(null)).toBe('—');
    expect(analyticsPercent(0)).toBe('0 %');
    expect(analyticsPercent(0.325)).toBe('32,5 %');
  });

  it('presents the backend aggregates and exact decimal strings', () => {
    expect(values()).toEqual([
      '65 %',
      '32,5 %',
      '—',
      '100 %',
      '66,67 %',
      '13',
      '$0.000000000000000000012345678901',
      '$0.000000000000000000000949667607769230769',
    ]);
  });

  it('does not present a partial amount as the total or as cost per mention', () => {
    const report = overviewFixture();
    report.cost = {
      ...report.cost!,
      status: 'partial',
      cost_usd: null,
      cost_per_mention_usd: null,
    };
    const cards = analyticsKpis(report);
    expect(cards[6].value).toBe('—');
    expect(cards[6].detail).toContain('$0.000000000000000000012345678901');
    expect(cards[7].value).toBe('—');
  });

  it('preserves a recorded zero amount', () => {
    const report = overviewFixture();
    report.cost = { ...report.cost!, cost_usd: '0', cost_per_mention_usd: '0' };
    expect(values(report).slice(-2)).toEqual(['$0.00', '$0.00']);
  });

  it('handles unavailable and filtered costs', () => {
    const report = overviewFixture();
    report.cost = { ...report.cost!, status: 'unavailable' };
    expect(values(report).slice(-2)).toEqual(['—', '—']);
    report.cost = null;
    expect(values(report).slice(-2)).toEqual(['—', '—']);
  });

  it('localizes known warnings and safely handles unknown codes', () => {
    expect(analyticsWarning('unknown_sentiment')).toContain('тональность не определена');
    expect(analyticsWarning('constructor')).toBe('Дополнительное предупреждение аналитики.');
  });
});
