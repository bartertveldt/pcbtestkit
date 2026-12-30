import { render, screen } from '@testing-library/react';
import { expect, test } from 'vitest';
import type { DeviceStatus, Operation } from '../api/types';
import { componentState, deviceState } from '../ui/format';
import { OperationState, OperationTrail } from './OperationTrail';
import { scale, ticks } from './SignalChart';
import { layoutTopology } from './topology';

const status = (over: Partial<DeviceStatus>) => ({ connectivity: 'online', operational: 'running', health: 'ok', errors: [], ...over }) as DeviceStatus;

test.each([
  [{}, 'ok', 'Running'],
  [{ connectivity: 'offline', operational: 'running', health: 'ok' }, 'offline', 'Offline'],
  [{ operational: 'fault', health: 'error' }, 'error', 'Fault'],
  [{ health: 'warning' }, 'warning', 'Running, warning'],
  [{ operational: 'updating', health: 'error' }, 'busy', 'Updating'],
  [{ operational: 'stopped' }, 'warning', 'Stopped'],
] as [Partial<DeviceStatus>, string, string][])('state of %j', (over, tone, label) => expect(deviceState(status(over))).toEqual({ tone, label }));

test('a healthy state that is out of date does not look healthy', () =>
  expect(componentState({ status: status({}), freshness: { stale: true, reason: 'agent-offline' } })).toEqual({ tone: 'unknown', label: 'Running, last known' }));

const operation = (statuses: Operation['status'][]) => {
  const last = statuses.at(-1)!;
  return { id: 'o', kind: 'configuration-change', status: last, progress: 0, isFinished: last === 'succeeded' || last === 'failed', isActive: true, steps: statuses.map((s) => ({ status: s, at: '2026-01-01T00:00:00Z', source: 'x', message: '' })) } as unknown as Operation;
};

test('a request stored in the twin is not shown as done by the device', () => {
  const stored = operation(['requested', 'accepted-by-twin']);
  render(<><OperationTrail operation={stored} /><OperationState operation={stored} /></>);
  expect(screen.getByText('Waiting for device')).toBeTruthy();
  expect(screen.getByText('Device result')).toBeTruthy();
  expect(screen.queryByText('Confirmed by device')).toBeNull();
});

test('only the device completes the trail', () => {
  render(<OperationTrail operation={operation(['requested', 'accepted-by-twin', 'acknowledged', 'succeeded'])} />);
  expect(screen.getByText('Confirmed by device')).toBeTruthy();
});

test('the topology follows from the definition', () => {
  const c = (id: string, parentId?: string, dependencies: { componentId: string; kind: string; required: boolean }[] = []) => ({ id, parentId, dependencies });
  const { nodes, relations } = layoutTopology({ id: 'm' }, [c('plc'), c('safety', 'plc'), c('drive', 'plc', [{ componentId: 'plc', kind: 'control', required: true }, { componentId: 'safety', kind: 'safety', required: true }])]);
  expect(nodes).toHaveLength(4);
  expect(new Set(nodes.map((n) => `${n.x},${n.y}`)).size).toBe(4);
  expect(relations.filter((r) => r.kind === 'contains').map((r) => [r.source, r.target])).toEqual([['machine:m', 'plc'], ['plc', 'safety'], ['plc', 'drive']]);
  expect(relations.filter((r) => r.kind === 'depends').map((r) => r.label)).toEqual(['safety']);
});

test('chart scales are round, and show a limit once values come near it', () => {
  expect(ticks(43, 57)).toEqual([45, 50, 55]);
  const signal = { key: 't', name: 'T', unit: '°C', nominal: 48, warnAbove: 75 };
  expect(scale([48, 49], signal)[1]).toBeLessThan(75);
  expect(scale([48, 73], signal)[1]).toBeGreaterThan(75);
});
