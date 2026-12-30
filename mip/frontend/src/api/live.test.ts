import { QueryClient } from '@tanstack/react-query';
import { beforeEach, expect, test, vi } from 'vitest';
import { applyUpdate } from './live';
import type { History, LiveUpdate, Machine, Operation } from './types';

let client: QueryClient;
const refresh = vi.fn();
const online = { connectivity: 'online', operational: 'running', health: 'ok', errors: [] } as const;
const update = (over: object, structural = false) => ({ type: 'component', structural, component: { machineId: 'm', componentId: 'c', status: online, freshness: { stale: false }, ...over } }) as unknown as LiveUpdate;
const operation = (over: Partial<Operation>) => ({ id: 'o', kind: 'firmware-update', machineId: 'm', componentId: 'c', status: 'executing', isActive: true, isFinished: false, ...over }) as Operation;

beforeEach(() => {
  refresh.mockClear();
  client = new QueryClient();
  client.setQueryData(['machine', 'm'], { components: [{ id: 'c', status: { ...online, connectivity: 'offline' }, activeOperations: [] }, { id: 'other', activeOperations: [] }] });
  client.setQueryData(['history', 'm', 'c'], { rpm: [{ at: '2026-01-01T00:00:00Z', value: 1 }] });
});
const component = () => client.getQueryData<Machine>(['machine', 'm'])!.components[0]!;

test('a measurement changes the component without asking the server', () => {
  applyUpdate(client, update({ telemetry: { timestamp: '2026-01-01T00:00:01Z', values: { rpm: 2 } } }), refresh);
  expect(component().status.connectivity).toBe('online');
  expect(client.getQueryData<History>(['history', 'm', 'c'])!.rpm!.map((s) => s.value)).toEqual([1, 2]);
  expect(refresh).not.toHaveBeenCalled();
});

test('history drops repeated and old samples', () => {
  applyUpdate(client, update({ telemetry: { timestamp: '2026-01-01T00:00:00Z', values: { rpm: 9 } } }), refresh);
  applyUpdate(client, update({ telemetry: { timestamp: '2026-01-01T00:06:00Z', values: { rpm: 3 } } }), refresh);
  expect(client.getQueryData<History>(['history', 'm', 'c'])!.rpm!.map((s) => s.value)).toEqual([3]);
});

test('a structural change reloads what the server derives', () => {
  applyUpdate(client, update({}, true), refresh);
  expect(refresh).toHaveBeenCalledWith(['machine', 'm']);
});

test('an operation reaches the matching lists only, and leaves the component when it ends', () => {
  client.setQueryData(['operations', 'm', 'firmware-update', undefined], []);
  client.setQueryData(['operations', 'm', 'configuration-change', undefined], []);
  applyUpdate(client, { type: 'operation', operation: operation({}) }, refresh);
  expect(client.getQueryData(['operations', 'm', 'firmware-update', undefined])).toHaveLength(1);
  expect(client.getQueryData(['operations', 'm', 'configuration-change', undefined])).toHaveLength(0);
  expect(component().activeOperations).toHaveLength(1);
  applyUpdate(client, { type: 'operation', operation: operation({ status: 'succeeded', isActive: false, isFinished: true }) }, refresh);
  expect(client.getQueryData(['operations', 'm', 'firmware-update', undefined])).toHaveLength(1);
  expect(component().activeOperations).toHaveLength(0);
});
