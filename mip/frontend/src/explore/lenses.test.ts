import { expect, test } from 'vitest';
import type { Component, Criticality, WhatIfResult } from '../api/types';
import { assumedIds, conditionOf, criticalLook, forget, loadLook, loadOf, nothing, question, rank, valuesAt, whatIfLook, withCondition, withFirmware, withSetting } from './lenses';

const drive = { signals: [
  { key: 'temperature', name: 'Temperature', unit: '°C', warnAbove: 75, errorAbove: 90, nominal: 48 },
  { key: 'rpm', name: 'Speed', unit: 'rpm', nominal: 1200 },
  { key: 'current', name: 'Motor current', unit: 'A', warnAbove: 11, errorAbove: 14, nominal: 6 },
] } as unknown as Component;

test('load is the signal closest to its limit; one without a limit does not count', () => {
  expect(loadOf(drive, { temperature: 60, rpm: 9000, current: 5.5 })).toMatchObject({ signal: { key: 'temperature' }, share: 0.8, level: 'ok' });
  expect(loadLook(loadOf(drive, { temperature: 60, current: 12 }))).toMatchObject({ tone: 'warning', text: '12 A, 109%' });
  expect(loadOf(drive, { temperature: 95 })!.level).toBe('error');
  expect(loadLook(loadOf(drive, { rpm: 1200 })).tone).toBe('plain');
});

test('looking back takes the last value before that moment, but not an old one', () => {
  const t = Date.parse('2026-01-01T10:00:00Z');
  const history = { temperature: [{ at: '2026-01-01T10:00:00Z', value: 50 }, { at: '2026-01-01T10:00:10Z', value: 60 }] };
  expect(valuesAt(history, t + 5000)).toEqual({ temperature: 50 });
  expect(valuesAt(history, t + 10_000)).toEqual({ temperature: 60 });
  expect(valuesAt(history, t - 1)).toEqual({});
  expect(valuesAt(history, t + 60_000)).toEqual({});
});

test('the part that stops most comes first', () => {
  const part = (componentId: string, lost: string[], reduced = 0, stopped: string[] = []): Criticality => ({ componentId, lost, stopped, reduced: Array.from({ length: reduced }, () => ({ id: 'x', from: 2, to: 1 })) });
  expect(rank([part('a', []), part('b', [], 1), part('c', ['x', 'y']), part('d', [], 0, ['a'])]).map((c) => c.componentId)).toEqual(['c', 'b', 'd', 'a']);
  expect(criticalLook(part('c', ['x', 'y']), 4)).toMatchObject({ text: 'Stops 2 of 4', share: 0.5 });
});

test('assumptions are added, replaced and forgotten', () => {
  let w = withCondition(nothing, 'plc', 'fails');
  w = withCondition(w, 'plc', 'works');
  expect([w.fails, w.works, conditionOf(w, 'plc')]).toEqual([[], ['plc'], 'works']);
  w = withSetting(withFirmware(w, 'drive', '2.2.0'), 'drive', 'maxSpeedRpm', 3000);
  expect(assumedIds(w)).toEqual(['plc', 'drive']);
  expect(withSetting(w, 'drive', 'maxSpeedRpm').configuration).toEqual({});
  expect(forget(forget(w, 'drive'), 'plc')).toEqual(nothing);
});

test('a broken part raises the question of repair', () => {
  const part = (connectivity: string, operational: string) => ({ status: { connectivity, operational, health: 'ok', errors: [] }, freshness: { stale: false } }) as unknown as Component;
  expect([part('online', 'running'), part('online', 'fault'), part('offline', 'running')].map(question)).toEqual(['fails', 'works', 'works']);
});

test('cause, consequence and repair look different', () => {
  const state = (...ids: string[]) => ({ capabilities: { machine: [], components: [] }, stopped: ids.map((componentId) => ({ componentId, reason: '' })) });
  const result: WhatIfResult = { now: state('old', 'fixed'), then: state('old', 'cause', 'effect'), obstacles: [] };
  const w = withCondition(nothing, 'cause', 'fails');
  expect(['cause', 'effect', 'fixed', 'old', 'other'].map((id) => whatIfLook(id, w, result).tone)).toEqual(['error', 'warning', 'ok', 'offline', 'plain']);
});
