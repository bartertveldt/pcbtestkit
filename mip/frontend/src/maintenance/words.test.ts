import { expect, test } from 'vitest';
import type { Job } from '../api/types';
import { aheadLook, aheadOf } from '../explore/lenses';
import { forecastText, inDays, losses } from './words';

const now = Date.parse('2026-06-01T12:00:00Z'), day = (n: number) => new Date(now + n * 86_400_000).toISOString();
const crossing = (severity: 'warning' | 'error', limit: number, at: number) => ({ severity, limit, expected: day(at), earliest: day(at - 1), latest: day(at + 2) });
const none = { componentId: 'drive', lost: [], reduced: [], stopped: [] };
const job: Job = {
  id: 'drive.temperature', machineId: 'm', machineName: 'M', componentId: 'drive', componentName: 'Drive', work: 'Clean', before: day(5), urgency: 'soon', atWarning: none, atFailure: none,
  sign: { key: 'temperature', name: 'Temperature', unit: '°C', level: 69, perDay: 1, warning: crossing('warning', 75, 6), error: crossing('error', 90, 21) },
};
const unit = { unit: '°C', warnAbove: 75, errorAbove: 90 };

test('looking ahead turns forecasts into assumptions', () => {
  expect(aheadOf([job], now)).toMatchObject({ warns: [], fails: [] });
  expect(aheadOf([job], now + 7 * 86_400_000)).toMatchObject({ warns: ['drive'], fails: [] });
  expect(aheadOf([job], now + 22 * 86_400_000)).toMatchObject({ warns: [], fails: ['drive'] });
  expect(aheadLook('drive', [job], 3, now, undefined)).toMatchObject({ text: '72 °C', share: 72 / 75 });
  expect(aheadLook('drive', [job], 7, now, undefined)).toMatchObject({ text: '76 °C, warning', tone: 'warning' });
  expect(aheadLook('other', [job], 7, now, undefined)).toMatchObject({ text: 'Nothing foreseen', tone: 'plain' });
});

test('a forecast says how sure it is, and when it cannot say anything', () => {
  const rising = { trend: 'rising' as const, days: 20, level: 69, line: { level: 69, perDay: 1 }, horizonDays: 60, warning: job.sign!.warning, error: job.sign!.error };
  expect(forecastText(rising, unit)).toBe('Rises 1 °C a day. If that goes on, it reaches the warning limit around 7 Jun, likely between 6 Jun and 9 Jun.');
  expect(forecastText({ ...rising, level: 76 }, unit)).toContain('error limit around 22 Jun');
  expect(forecastText({ ...rising, warning: undefined, error: undefined }, unit)).toContain('No limit is reached within 60 days');
  expect(forecastText({ trend: 'not-enough-data', days: 0.3, horizonDays: 0 }, unit)).toContain('less than a day so far');
});

test('dates and losses in words', () => {
  expect([inDays(day(-1), now), inDays(day(0.01), now), inDays(day(1), now), inDays(day(6), now), inDays(day(60), now)]).toEqual(['now', 'today', 'tomorrow', 'in 6 days', 'in 2 months']);
  expect(losses({ ...none, lost: ['a'], reduced: [{ id: 'b', from: 162, to: 97.2 }] })).toEqual(['Stops: a', 'b falls from 162 to 97.2']);
});
