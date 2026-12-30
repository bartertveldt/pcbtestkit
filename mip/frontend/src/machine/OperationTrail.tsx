import { Check, X } from 'lucide-react';
import type { Operation, OperationStatus } from '../api/types';
import { formatClock, type State } from '../ui/format';
import { StatusLabel } from '../ui/status';

const states: Record<OperationStatus, State> = {
  requested: { tone: 'busy', label: 'Requested' },
  'accepted-by-twin': { tone: 'busy', label: 'Waiting for device' },
  acknowledged: { tone: 'busy', label: 'Received by device' },
  executing: { tone: 'busy', label: 'Device is executing' },
  succeeded: { tone: 'ok', label: 'Confirmed by device' },
  failed: { tone: 'error', label: 'Failed' },
  'timed-out': { tone: 'error', label: 'No answer in time' },
};
export function OperationState({ operation }: { operation: Operation }) {
  const state = states[operation.status];
  return <StatusLabel state={operation.status === 'executing' && operation.phase ? { ...state, label: `${operation.phase[0]!.toUpperCase()}${operation.phase.slice(1)}, ${operation.progress} %` } : state} />;
}

const stages: { status: OperationStatus; label: string }[] = [
  { status: 'requested', label: 'Requested' },
  { status: 'accepted-by-twin', label: 'Stored in twin' },
  { status: 'acknowledged', label: 'Received by device' },
];

/**
 * How far a request got. The twin storing it is one stage of four and never shown as the result: only the device's own
 * report completes the trail.
 */
export function OperationTrail({ operation }: { operation: Operation }) {
  const reached = new Map(operation.steps.map((s) => [s.status, s] as const));
  const end = operation.isFinished ? operation.steps.at(-1) : undefined;
  const failed = operation.isFinished && operation.status !== 'succeeded';
  const cell = (key: string, label: string, state: 'done' | 'failed' | 'active' | 'open', at?: string) => (
    <li key={key} className="min-w-0 flex-1">
      <div className={`mb-1 h-1 rounded-full ${{ done: 'bg-ok', failed: 'bg-error', active: 'bg-busy', open: 'bg-line' }[state]}`} />
      <div className={`flex items-start gap-1 text-sm ${state === 'open' ? 'text-muted' : ''}`}>
        {state === 'done' && <Check size={14} className="mt-0.5 shrink-0 text-ok" aria-label="Done" />}
        {state === 'failed' && <X size={14} className="mt-0.5 shrink-0 text-error" aria-label="Failed" />}
        <span>{label}{at && <span className="block text-xs text-muted">{formatClock(at)}</span>}</span>
      </div>
    </li>
  );
  const result = failed ? (operation.status === 'timed-out' ? 'No answer in time' : 'Failed') : operation.status === 'succeeded' ? 'Confirmed by device' : operation.status === 'executing' ? `Executing, ${operation.progress} %` : 'Device result';
  return (
    <div>
      <ol className="flex gap-2">
        {stages.map((s) => cell(s.status, s.label, reached.has(s.status) ? 'done' : 'open', reached.get(s.status)?.at))}
        {cell('result', result, failed ? 'failed' : operation.status === 'succeeded' ? 'done' : operation.status === 'executing' ? 'active' : 'open', end?.at)}
      </ol>
      {operation.steps.at(-1)?.message && <p className="mt-1.5 text-sm text-muted">{operation.steps.at(-1)!.message}</p>}
    </div>
  );
}
