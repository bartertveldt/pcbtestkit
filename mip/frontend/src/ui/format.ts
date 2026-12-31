import type { Component, DeviceStatus, Freshness, MachineSummary, Value } from '../api/types';

export type Tone = 'ok' | 'warning' | 'error' | 'offline' | 'unknown' | 'busy';
export interface State { tone: Tone; label: string }

const operationalLabels: Record<string, string> = { running: 'Running', idle: 'Idle', stopped: 'Stopped', fault: 'Fault', updating: 'Updating', unknown: 'No state yet' };

/** One word and one shape for a device. Connectivity decides first: the state of an unreachable device is not known. */
export function deviceState(status: DeviceStatus): State {
  if (status.connectivity === 'offline') return { tone: 'offline', label: 'Offline' };
  if (status.connectivity === 'unknown') return { tone: 'unknown', label: 'Unknown' };
  const operational = operationalLabels[status.operational] ?? status.operational;
  if (status.operational === 'updating') return { tone: 'busy', label: operational };
  if (status.health === 'error' || status.operational === 'fault') return { tone: 'error', label: status.operational === 'fault' ? 'Fault' : `${operational}, error` };
  if (status.health === 'warning') return { tone: 'warning', label: `${operational}, warning` };
  if (status.operational === 'stopped') return { tone: 'warning', label: operational };
  if (status.operational === 'unknown') return { tone: 'unknown', label: operational };
  return { tone: 'ok', label: operational };
}

/** A state that may be out of date never looks like a current one, however good it was. */
export function componentState(c: { status: DeviceStatus; freshness: Freshness }): State {
  const state = deviceState(c.status);
  return c.freshness.stale && state.tone !== 'unknown' ? { tone: 'unknown', label: `${state.label}, last known` } : state;
}

export const machineState = (m: MachineSummary): State =>
  deviceState({ connectivity: m.connectivity === 'partial' ? 'online' : m.connectivity, operational: m.operational, health: m.health, errors: [] });

export const connectivityLabel = (m: MachineSummary) =>
  ({ online: 'Online', offline: 'Offline', unknown: 'Unknown', partial: `Partly online (${m.componentsOnline} of ${m.componentCount})` })[m.connectivity];

export const typeLabels: Record<Component['type'], string> = {
  'main-controller': 'Main controller', plc: 'PLC', 'motor-controller': 'Motor controller', sensor: 'Sensor', actuator: 'Actuator',
  'communication-interface': 'Communication interface', 'safety-device': 'Safety device', other: 'Other',
};
const protocols: Record<string, string> = { 'modbus-tcp': 'Modbus TCP', 'opc-ua': 'OPC UA', mqtt: 'MQTT', can: 'CAN', serial: 'Serial', http: 'HTTP', internal: 'Internal' };
export const protocolLabel = (p: string) => protocols[p] ?? p;

export const staleReasons: Record<NonNullable<Freshness['reason']>, string> = {
  'twin-backend-unavailable': 'the twin backend is unavailable',
  'agent-offline': "the machine's agent is offline",
  'never-reported': 'the device has never reported',
  'no-recent-report': 'no recent report',
};

const number = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 2 });
export const formatNumber = (v: number) => number.format(v);
export function formatValue(value: Value | null | undefined, unit?: string) {
  if (value === undefined || value === null) return '–';
  if (typeof value === 'boolean') return value ? 'On' : 'Off';
  if (typeof value === 'number') return `${formatNumber(value)}${unit ? ` ${unit}` : ''}`;
  return value;
}

const dateTime = new Intl.DateTimeFormat('en-GB', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' });
const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' });
export const formatDay = (at: string | number) => day.format(new Date(at));
const clock = new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
export const formatDateTime = (iso: string) => dateTime.format(new Date(iso));
export const formatClock = (at: string | number) => clock.format(new Date(at));
export function formatAgo(iso: string, now: number) {
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 5) return 'just now';
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}
