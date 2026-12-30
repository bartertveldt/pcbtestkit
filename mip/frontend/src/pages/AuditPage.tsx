import { RotateCw } from 'lucide-react';
import { useState } from 'react';
import { useAudit, useMachines } from '../api/queries';
import type { AuditEntry } from '../api/types';
import { formatDateTime, type State } from '../ui/format';
import { Button, Empty, inputClass, Loaded, Panel, tableClass } from '../ui/parts';
import { StatusLabel } from '../ui/status';

const outcomes: Record<AuditEntry['outcome'], State> = { succeeded: { tone: 'ok', label: 'Succeeded' }, rejected: { tone: 'warning', label: 'Rejected' }, failed: { tone: 'error', label: 'Failed' } };

export function AuditPage() {
  const [machineId, setMachineId] = useState('');
  const [filter, setFilter] = useState('');
  const machines = useMachines('');
  const audit = useAudit(machineId || undefined);
  const text = filter.trim().toLowerCase();
  return (
    <div className="space-y-4 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3"><h1 className="text-xl font-semibold">Audit log</h1>
        <div className="flex flex-wrap gap-2">
          <select aria-label="Machine" className={`${inputClass} w-48!`} value={machineId} onChange={(e) => setMachineId(e.target.value)}><option value="">All machines</option>{machines.data?.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select>
          <input type="search" aria-label="Filter entries" placeholder="User, action or text" className={`${inputClass} w-56!`} value={filter} onChange={(e) => setFilter(e.target.value)} />
          <Button onClick={() => void audit.refetch()} disabled={audit.isFetching}><RotateCw size={14} />Refresh</Button>
        </div></div>
      <Panel flush><Loaded query={audit}>{(entries) => {
        const shown = entries.filter((e) => [e.actor, e.action, e.summary, e.componentId ?? ''].some((v) => v.toLowerCase().includes(text)));
        return shown.length === 0 ? <Empty>No entries.</Empty> : (
          <table className={tableClass}><thead><tr><th>Time</th><th>Who</th><th>Action</th><th>What happened</th><th>Outcome</th></tr></thead><tbody>{shown.map((e) => (
            <tr key={e.id}><td className="whitespace-nowrap">{formatDateTime(e.at)}</td><td>{e.actor}{e.address && <span className="block text-sm text-muted">{e.address}</span>}</td><td className="font-mono text-sm">{e.action}</td>
              <td className="min-w-64">{e.summary}{e.machineId && <span className="block text-sm text-muted">{e.machineId}{e.componentId && `, ${e.componentId}`}</span>}{e.details && Object.keys(e.details).length > 0 && <details className="text-sm text-muted"><summary>Details</summary><pre className="mt-1 font-mono text-xs whitespace-pre-wrap">{JSON.stringify(e.details, null, 2)}</pre></details>}</td>
              <td><StatusLabel state={outcomes[e.outcome]} /></td></tr>))}</tbody></table>);
      }}</Loaded></Panel>
      <p className="text-sm text-muted">The latest 200 entries.</p>
    </div>
  );
}
