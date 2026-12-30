import { useState } from 'react';
import { Link } from 'react-router';
import { useOperations } from '../api/queries';
import type { Component, Operation } from '../api/types';
import { FirmwareDialog } from '../machine/actions';
import { FirmwareAdvice } from '../machine/ComponentDetail';
import { OperationState, OperationTrail } from '../machine/OperationTrail';
import { formatDateTime } from '../ui/format';
import { useSession } from '../ui/hooks';
import { Button, Empty, Loaded, Panel, tableClass } from '../ui/parts';
import { useMachineContext } from './MachineLayout';

const checksum: Record<Operation['checksum'], string> = { 'not-checked': 'Not checked yet', matched: 'Checksum matched', mismatched: 'Checksum did not match' };

export function FirmwarePage() {
  const { summary, components } = useMachineContext();
  const history = useOperations(summary.id, 'firmware-update');
  const { can } = useSession();
  const [updating, setUpdating] = useState<Component | null>(null);
  const names = new Map(components.map((c) => [c.id, c.name]));
  const active = history.data?.filter((o) => o.isActive) ?? [];
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-muted">{summary.simulated && 'Updates are simulated: nothing is flashed. '}The checksum shows whether the image arrived intact. Firmware signatures are not checked in this version.</p>
      {active.map((o) => <Panel key={o.id} title={`${names.get(o.componentId)}: ${o.fromVersion} to ${o.toVersion}`} actions={<OperationState operation={o} />}><OperationTrail operation={o} /></Panel>)}
      <Panel title="Installed firmware" flush>
        <table className={tableClass}>
          <thead><tr><th>Component</th><th>Installed</th><th>Hardware</th><th>Latest release</th><th>Compatibility</th><th><span className="sr-only">Action</span></th></tr></thead>
          <tbody>{components.map((c) => {
            const { status, release } = c.firmware.assessment;
            return (
              <tr key={c.id}>
                <td><Link to={`/machines/${summary.id}/components/${c.id}`} className="text-accent hover:underline">{c.name}</Link><span className="block text-sm text-muted">{c.manufacturer} {c.model}</span></td>
                <td>{c.firmware.reportedVersion ?? '–'}</td><td>Rev. {c.identity?.hardwareRevision ?? c.registeredHardwareRevision}</td>
                <td>{release ? <>{release.version}<span className="block text-sm text-muted">{release.notes}</span></> : '–'}</td>
                <td className="min-w-52"><FirmwareAdvice component={c} /></td>
                <td>{status === 'compatible' && can('firmware.update') && <Button disabled={c.activeOperations.length > 0 || c.status.connectivity !== 'online'} title={c.status.connectivity !== 'online' ? 'The component is not online.' : undefined} onClick={() => setUpdating(c)}>Update</Button>}</td>
              </tr>);
          })}</tbody>
        </table>
      </Panel>
      <Panel title="Update history" flush>
        <Loaded query={history}>{(list) => list.length === 0 ? <Empty>No updates were requested yet.</Empty> : (
          <table className={tableClass}>
            <thead><tr><th>Requested</th><th>Component</th><th>Versions</th><th>Status</th><th>Verification</th><th>Reason</th></tr></thead>
            <tbody>{list.map((o) => (
              <tr key={o.id}><td className="whitespace-nowrap">{formatDateTime(o.requestedAt)}<span className="block text-sm text-muted">{o.requestedBy}</span></td><td>{names.get(o.componentId) ?? o.componentId}</td><td className="whitespace-nowrap">{o.fromVersion} → {o.toVersion}</td>
                <td><OperationState operation={o} />{o.isFinished && o.status !== 'succeeded' && <span className="block text-sm text-muted">{o.steps.at(-1)?.message}</span>}</td><td className={o.checksum === 'mismatched' ? 'text-error' : ''}>{o.isFinished && o.checksum === 'not-checked' ? 'Not checked' : checksum[o.checksum]}</td><td>{o.reason}</td></tr>))}</tbody>
          </table>)}
        </Loaded>
      </Panel>
      {updating && <FirmwareDialog component={updating} onClose={() => setUpdating(null)} />}
    </div>
  );
}
