// Mirrors the application's API (docs/openapi.json). Nothing here knows about the digital twin backend behind it.
export type Connectivity = 'unknown' | 'online' | 'offline';
export type MachineConnectivity = 'unknown' | 'online' | 'partial' | 'offline';
export type Operational = 'unknown' | 'running' | 'idle' | 'stopped' | 'fault' | 'updating';
export type Health = 'unknown' | 'ok' | 'warning' | 'error';
export type Severity = 'info' | 'warning' | 'error';
export type ComponentType = 'main-controller' | 'plc' | 'motor-controller' | 'sensor' | 'actuator' | 'communication-interface' | 'safety-device' | 'other';
export type Value = number | string | boolean;

export interface Freshness { stale: boolean; reason?: 'twin-backend-unavailable' | 'agent-offline' | 'never-reported' | 'no-recent-report'; lastReportAt?: string }
export interface DeviceError { code: string; message: string; severity: Severity; since: string }
export interface DeviceStatus { connectivity: Connectivity; operational: Operational; health: Health; errors: DeviceError[] }
export interface Telemetry { timestamp?: string; values: Record<string, number> }

export interface MachineSummary {
  id: string; name: string; manufacturer: string; model: string; serialNumber: string; location?: string; description?: string; simulated: boolean;
  definitionVersion: number; softwareVersion?: string; connectivity: MachineConnectivity; operational: Operational; health: Health;
  componentCount: number; componentsOnline: number; componentsWithWarnings: number; componentsWithErrors: number; updatesAvailable: number; freshness: Freshness;
}
export interface Warning { componentId?: string; componentName?: string; code: string; severity: Severity; message: string; since?: string }

export interface Parameter { key: string; name: string; type: 'number' | 'boolean' | 'choice'; unit?: string; default: Value; min?: number; max?: number; options?: string[]; readOnly: boolean }
export interface ParameterView { definition: Parameter; reported?: Value; desired?: Value; inSync: boolean }
export interface Signal { key: string; name: string; unit: string; warnAbove?: number; errorAbove?: number; nominal: number }

export interface FirmwareRelease { manufacturer: string; model: string; version: string; releaseDate: string; notes: string; hardwareRevisions: string[]; upgradeFrom: string }
export interface FirmwareView {
  commissionedVersion: string; reportedVersion?: string; desiredVersion?: string;
  assessment: { status: 'up-to-date' | 'compatible' | 'incompatible' | 'no-release'; release?: FirmwareRelease; reasons: string[] };
}

export type OperationStatus = 'requested' | 'accepted-by-twin' | 'acknowledged' | 'executing' | 'succeeded' | 'failed' | 'timed-out';
export interface Operation {
  id: string; kind: 'configuration-change' | 'firmware-update'; machineId: string; componentId: string; requestedBy: string; requestedAt: string; reason: string;
  fromVersion?: string; toVersion?: string; before?: Record<string, Value | null>; requested?: Record<string, Value>; status: OperationStatus; phase?: string; progress: number;
  checksum: 'not-checked' | 'matched' | 'mismatched'; updatedAt: string; steps: { status: OperationStatus; at: string; source: string; message: string }[]; isFinished: boolean; isActive: boolean;
}

export interface Component {
  deviceId: string; id: string; machineId: string; parentId?: string; name: string; type: ComponentType; simulated: boolean; manufacturer: string; model: string;
  registeredSerialNumber: string; registeredHardwareRevision: string;
  identity?: { manufacturer: string; model: string; serialNumber: string; hardwareRevision: string; simulated: boolean }; identityMismatch: boolean;
  communication: { protocol: string; address?: string }; dependencies: { componentId: string; kind: string; required: boolean }[]; documentation: { title: string; url: string }[];
  status: DeviceStatus; freshness: Freshness; signals: Signal[]; telemetry?: Telemetry; configuration: ParameterView[]; firmware: FirmwareView; activeOperations: Operation[];
}
export interface Machine { summary: MachineSummary; components: Component[]; warnings: Warning[] }

export type Layer = 'hardware' | 'firmware' | 'configured' | 'operational';
export interface LayerResult { available: boolean; max?: number; reason?: string }
export interface MachineCapability extends Record<Layer, LayerResult> { id: string; name: string; unit?: string; description?: string; rule: 'min' | 'sum' | 'all'; bottleneck?: { componentId: string; capabilityId: string } }
export interface ComponentCapability extends Record<Layer, LayerResult> { componentId: string; capabilityId: string; name: string; kind: 'range' | 'flag'; unit?: string; configurationKey?: string; limitedBy?: Layer }
export interface CapabilityReport { machine: MachineCapability[]; components: ComponentCapability[] }

export interface Criticality { componentId: string; lost: string[]; reduced: { id: string; from: number; to: number }[]; stopped: string[] }
/** Assumptions about a machine; everything not named stays as it is. */
export interface WhatIf { fails: string[]; warns: string[]; works: string[]; firmware: Record<string, string>; configuration: Record<string, Record<string, Value>> }
export interface StoppedComponent { componentId: string; reason: string }
export interface WhatIfState { capabilities: CapabilityReport; stopped: StoppedComponent[] }
export interface WhatIfResult { now: WhatIfState; then: WhatIfState; obstacles: StoppedComponent[] }

export interface Crossing { severity: Severity; limit: number; expected: string; earliest: string; latest?: string }
export interface TrendLine { level: number; perDay: number }
export interface Forecast {
  trend: 'not-enough-data' | 'steady' | 'falling' | 'rising'; days: number; level?: number; line?: TrendLine; steepest?: TrendLine; flattest?: TrendLine;
  warning?: Crossing; error?: Crossing; horizonDays: number; check?: { daysAgo: number; predicted: number; measured: number };
}
export interface Job {
  id: string; machineId: string; machineName: string; componentId: string; componentName: string; taskId?: string; work: string; durationMinutes?: number; before: string; urgency: 'now' | 'soon' | 'later';
  sign?: { key: string; name: string; unit: string; level: number; perDay: number; warning?: Crossing; error?: Crossing }; hours?: { every: number; done: number; since: string };
  atWarning: Criticality; atFailure: Criticality;
}
export interface WorkRecord { id: string; at: string; by: string; taskId?: string; work: string; note?: string; signals: string[]; serialNumber?: string }
export interface DoneWork { record: WorkRecord; componentId: string; componentName: string; effects: { signal: string; name: string; unit: string; before?: number; after?: number; verdict: 'not-measured' | 'helped' | 'not-enough' | 'not-needed' }[] }
export interface MaintenancePlan { at: string; jobs: Job[]; stops: { before: string; jobs: string[]; minutes: number }[]; done: DoneWork[]; watched: number; learning: number; simulatedHistory: boolean }
export interface MaintenanceTask { id: string; name: string; signals: string[]; everyRunningHours?: number; durationMinutes?: number }
export interface SignalCondition { signal: Signal; points: { at: string; value: number }[]; forecast: Forecast }
export interface Condition {
  componentId: string; at: string; recordedSince?: string; simulatedUntil?: string; signals: SignalCondition[];
  tasks: { task: MaintenanceTask; runningHours: number; since?: string; doneAt?: string; dueAt?: string }[]; done: DoneWork[];
}

export interface Diagnostics { at: string; freshness: Freshness; checks: { id: string; name: string; result: 'passed' | 'attention' | 'failed' | 'unknown'; detail: string }[] }
export type History = Record<string, { at: string; value: number }[]>;
export interface Definition { definition: Record<string, unknown>; version: number; savedAt: string; savedBy: string; comment: string }
export interface DefinitionVersion { version: number; savedAt: string; savedBy: string; comment: string }
export interface Issue { path: string; message: string }
export interface Scenario { id: string; name: string; description: string }
export interface AuditEntry { id: string; at: string; actor: string; action: string; outcome: 'succeeded' | 'rejected' | 'failed'; machineId?: string; componentId?: string; summary: string; details?: Record<string, unknown>; address?: string }
export type Role = 'viewer' | 'operator' | 'engineer' | 'administrator';
export interface Session { userName: string; role: Role; permissions: string[] }
export interface User { name: string; role: Role; disabled: boolean; createdAt: string }
export interface TwinLink { state: 'connecting' | 'connected' | 'disconnected'; since: string; problem?: string }
export interface SystemInfo { version: string; twin: TwinLink; simulationEnabled: boolean }

export type FileKind = 'model' | 'kicad' | 'drawing' | 'image' | 'other';
export interface FileVersion {
  version: number; fileName: string; size: number; sha256: string; hardwareRevision?: string; comment: string; uploadedAt: string; uploadedBy: string;
  preview: 'not-needed' | 'pending' | 'ready' | 'failed'; previewProblem?: string;
}
export interface EngineeringFile { id: string; machineId: string; componentId?: string; title: string; kind: FileKind; versions: FileVersion[]; partLinks: Record<string, string> }
export interface CheckReport { errors: number; warnings: number; items: { severity: string; type: string; message: string; where: string }[] }
/** What KiCad made of a project (result.json of a preview). */
export interface KicadPreview {
  project: string; tool: string; notes: string[]; sheets: { name: string; file: string }[]; board?: { name: string; file: string }[]; model?: string; withoutModel?: string[];
  parts?: { references: string; value: string; footprint: string; quantity: number; notFitted: boolean }[] | null; designRules?: CheckReport | null; electricalRules?: CheckReport | null;
}

export type LiveUpdate =
  | { type: 'link'; link: TwinLink }
  | { type: 'component'; structural: boolean; component: { machineId: string; componentId: string; status: DeviceStatus; telemetry?: Telemetry; freshness: Freshness } }
  | { type: 'machine'; machineId: string }
  | { type: 'files'; machineId: string }
  | { type: 'operation'; operation: Operation }
  | { type: 'heartbeat'; at: string };
