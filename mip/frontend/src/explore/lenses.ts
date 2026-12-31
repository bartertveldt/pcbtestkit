import type { Component, Criticality, History, Job, Signal, WhatIf, WhatIfResult } from '../api/types';
import { componentState, formatDay, formatNumber, type Tone } from '../ui/format';

/** One way to look at the machine. Every lens gives every component a colour and a few words. */
export const lenses = { state: 'State', load: 'Load', firmware: 'Firmware', critical: 'Critical parts', ahead: 'Look ahead', 'what-if': 'What if' } as const;
export type Lens = keyof typeof lenses;

/** `share` is the strength of the accent colour (0 to 1); without it the tone decides. */
export interface Look { text: string; tone?: Tone | 'plain' | 'accent'; share?: number; label?: boolean }

export interface Load { signal: Signal; value: number; share: number; level: 'ok' | 'warning' | 'error' }
/** The signal that is closest to its limit. Without a limit nothing can be said about load. */
export function loadOf(c: Component, values: Record<string, number>): Load | undefined {
  return c.signals.flatMap((signal): Load[] => {
    const value = values[signal.key], limit = signal.warnAbove ?? signal.errorAbove;
    if (value === undefined || !limit) return [];
    const over = (l?: number) => l !== undefined && value > l;
    return [{ signal, value, share: value / limit, level: over(signal.errorAbove) ? 'error' : over(signal.warnAbove) ? 'warning' : 'ok' }];
  }).sort((a, b) => b.share - a.share)[0];
}

export const DAY_MS = 86_400_000;
const GAP_MS = 30_000;
/** What was measured at a moment: the last sample before it, unless that is too old to say anything. */
export function valuesAt(history: History, at: number): Record<string, number> {
  return Object.fromEntries(Object.entries(history).flatMap(([key, samples]) => {
    const last = samples.findLast((s) => Date.parse(s.at) <= at);
    return last && at - Date.parse(last.at) <= GAP_MS ? [[key, last.value]] : [];
  }));
}

export function stateLook(c: Component): Look { const s = componentState(c); return { text: s.label, tone: s.tone, label: s.tone !== 'ok' }; }
export function loadLook(load: Load | undefined): Look {
  if (!load) return { text: 'No limit or value', tone: 'plain' };
  const text = `${formatNumber(load.value)} ${load.signal.unit}, ${Math.round(load.share * 100)}%`;
  return load.level === 'ok' ? { text, share: Math.max(0, load.share), label: true } : { text, tone: load.level, label: true };
}
export function firmwareLook(c: Component): Look {
  const { status, release } = c.firmware.assessment;
  if (status === 'compatible') return { text: `${release!.version} available`, tone: 'accent', label: true };
  if (status === 'incompatible') return { text: release ? `${release.version} blocked` : 'Version not known', tone: 'warning', label: true };
  return { text: c.firmware.reportedVersion ?? 'Not reported', tone: 'plain' };
}

/** The most critical part first: by functions lost, then functions reduced, then other parts that stop with it. */
export const rank = (list: Criticality[]) => [...list].sort((a, b) => b.lost.length - a.lost.length || b.reduced.length - a.reduced.length || b.stopped.length - a.stopped.length);
export function criticalLook(c: Criticality | undefined, functions: number): Look {
  if (!c) return { text: '', tone: 'plain' };
  const text = c.lost.length ? `Stops ${c.lost.length} of ${functions}` : c.reduced.length ? `Reduces ${c.reduced.length} of ${functions}` : 'Stops nothing';
  return { text, share: functions ? (c.lost.length + c.reduced.length / 2) / functions : 0, label: c.lost.length + c.reduced.length > 0 };
}

/** Value a signal has some days from now if its trend goes on. */
export const valueIn = (sign: NonNullable<Job['sign']>, days: number) => sign.level + sign.perDay * days;
/** What the forecasts say about a later moment, as assumptions for the capability rules. */
export function aheadOf(jobs: Job[], at: number): WhatIf {
  const reached = (at_?: string) => at_ !== undefined && Date.parse(at_) <= at;
  const fails = [...new Set(jobs.filter((j) => reached(j.sign?.error?.expected)).map((j) => j.componentId))];
  return { ...nothing, fails, warns: [...new Set(jobs.filter((j) => reached(j.sign?.warning?.expected) && !fails.includes(j.componentId)).map((j) => j.componentId))] };
}
export function aheadLook(id: string, jobs: Job[], days: number, now: number, result: WhatIfResult | undefined): Look {
  const at = now + days * DAY_MS, own = jobs.filter((j) => j.componentId === id), then = aheadOf(own, at);
  const sign = own.find((j) => j.sign)?.sign;
  const value = sign && `${formatNumber(Math.round(valueIn(sign, days) * 10) / 10)} ${sign.unit}`;
  if (then.fails.length) return { text: 'Trips', tone: 'error', label: true };
  if (then.warns.length) return { text: `${value}, warning`, tone: 'warning', label: true };
  if (result?.then.stopped.some((s) => s.componentId === id) && !result.now.stopped.some((s) => s.componentId === id)) return { text: 'Stops too', tone: 'warning', label: true };
  if (own.some((j) => j.hours && Date.parse(j.before) <= at)) return { text: 'Work is due', tone: 'accent', label: true };
  const limit = sign && (sign.warning ?? sign.error)?.limit;
  return limit ? { text: value!, share: valueIn(sign, days) / limit, label: true } : { text: own.length ? `Due ${formatDay(own[0]!.before)}` : 'Nothing foreseen', tone: 'plain' };
}

export const nothing: WhatIf = { fails: [], warns: [], works: [], firmware: {}, configuration: {} };
export const assumedIds = (w: WhatIf) => [...new Set([...w.fails, ...w.warns, ...w.works, ...Object.keys(w.firmware), ...Object.keys(w.configuration)])];

export type Condition = 'as-is' | 'fails' | 'works';
export const conditionOf = (w: WhatIf, id: string): Condition => (w.fails.includes(id) ? 'fails' : w.works.includes(id) ? 'works' : 'as-is');
/** The question worth asking about a part: what its failure stops, or for a broken one what a repair brings back. */
export const isBroken = (c: Component) => ['error', 'offline'].includes(componentState(c).tone) || c.status.operational === 'fault';
export const question = (c: Component): Condition => (isBroken(c) ? 'works' : 'fails');
export function withCondition(w: WhatIf, id: string, condition: Condition): WhatIf {
  const others = (list: string[]) => list.filter((x) => x !== id);
  return { ...w, fails: condition === 'fails' ? [...others(w.fails), id] : others(w.fails), works: condition === 'works' ? [...others(w.works), id] : others(w.works) };
}
const without = <T,>(record: Record<string, T>, id: string) => Object.fromEntries(Object.entries(record).filter(([k]) => k !== id));
export const withFirmware = (w: WhatIf, id: string, version?: string): WhatIf => ({ ...w, firmware: version ? { ...w.firmware, [id]: version } : without(w.firmware, id) });
export function withSetting(w: WhatIf, id: string, key: string, value?: number | boolean): WhatIf {
  const { [key]: _, ...rest } = w.configuration[id] ?? {};
  const values = value === undefined ? rest : { ...rest, [key]: value };
  return { ...w, configuration: Object.keys(values).length ? { ...w.configuration, [id]: values } : without(w.configuration, id) };
}
export const forget = (w: WhatIf, id: string): WhatIf => ({ ...withCondition(w, id, 'as-is'), firmware: without(w.firmware, id), configuration: without(w.configuration, id) });

export function whatIfLook(id: string, w: WhatIf, result: WhatIfResult | undefined): Look {
  if (w.fails.includes(id)) return { text: 'Assumed to fail', tone: 'error', label: true };
  const now = result?.now.stopped.some((s) => s.componentId === id), then = result?.then.stopped.some((s) => s.componentId === id);
  if (then && !now) return { text: 'Stops too', tone: 'warning', label: true };
  if (now && result && !then) return { text: 'Works again', tone: 'ok', label: true };
  if (assumedIds(w).includes(id)) return { text: w.works.includes(id) ? 'Assumed to work' : 'Changed', tone: 'accent', label: true };
  return then ? { text: 'Stopped now already', tone: 'offline' } : { text: 'Not affected', tone: 'plain' };
}
