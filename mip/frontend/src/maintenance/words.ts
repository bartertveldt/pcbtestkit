import type { CapabilityReport, Criticality, Forecast, Job, Signal } from '../api/types';
import { formatDay, formatNumber, type Tone } from '../ui/format';

const DAY_MS = 86_400_000;
export const round = (v: number) => formatNumber(Math.abs(v) >= 100 ? Math.round(v) : Math.abs(v) >= 10 ? Math.round(v * 10) / 10 : Math.round(v * 100) / 100);
export const daysTo = (at: string, now: number) => (Date.parse(at) - now) / DAY_MS;

/** Counted in calendar days, so that it agrees with the date beside it. */
export function inDays(at: string, now: number) {
  if (Date.parse(at) <= now) return 'now';
  const midnight = (t: number | string) => new Date(t).setHours(0, 0, 0, 0);
  const days = Math.round((midnight(at) - midnight(now)) / DAY_MS);
  return days === 0 ? 'today' : days === 1 ? 'tomorrow' : days < 45 ? `in ${days} days` : `in ${Math.round(days / 30.4)} months`;
}
export const minutes = (m: number) => (m < 60 ? `${m} min` : `${Math.floor(m / 60)} h${m % 60 ? ` ${m % 60} min` : ''}`);
export const urgency: Record<Job['urgency'], { tone: Tone; label: string }> = { now: { tone: 'error', label: 'Due now' }, soon: { tone: 'warning', label: 'Within two weeks' }, later: { tone: 'ok', label: 'Later' } };

/** What a condition costs the machine, in its own functions and units. */
export function losses(c: Criticality, report?: CapabilityReport): string[] {
  const of = (id: string) => report?.machine.find((m) => m.id === id);
  return [
    ...(c.lost.length ? [`Stops: ${c.lost.map((id) => of(id)?.name ?? id).join(', ')}`] : []),
    ...c.reduced.map((r) => `${of(r.id)?.name ?? r.id} falls from ${round(r.from)} to ${round(r.to)}${of(r.id)?.unit ? ` ${of(r.id)!.unit}` : ''}`),
  ];
}

/** The forecast in words, never more certain than it is. */
export function forecastText(f: Forecast, signal: Pick<Signal, 'unit' | 'warnAbove' | 'errorAbove'>): string {
  const past = `${Math.round(f.days)} days`;
  if (f.trend === 'not-enough-data') return `Too little history for a forecast: ${f.days < 1 ? 'less than a day' : past} so far, at least 3 days are needed.`;
  if (f.trend !== 'rising') return `${f.trend === 'steady' ? 'Steady' : 'Falling'} over the last ${past}.`;
  const pace = `Rises ${round(f.line!.perDay)} ${signal.unit} a day.`;
  const next = f.warning && f.level! < f.warning.limit ? f.warning : f.error;
  if (!next) return `${pace} No limit is reached within ${Math.round(f.horizonDays)} days, and further than that this history does not reach.`;
  const name = next === f.warning ? 'warning' : 'error';
  if (f.level! >= next.limit) return `${pace} The ${name} limit has been reached.`;
  return `${pace} If that goes on, it reaches the ${name} limit around ${formatDay(next.expected)}, ${next.latest && formatDay(next.earliest) === formatDay(next.latest) ? 'give or take a day' : next.latest ? `likely between ${formatDay(next.earliest)} and ${formatDay(next.latest)}` : `${formatDay(next.earliest)} at the earliest`}.`;
}
