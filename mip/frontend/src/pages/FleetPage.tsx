import { useState } from 'react';
import { Link } from 'react-router';
import { useJobs, useMachines } from '../api/queries';
import { connectivityLabel, machineState } from '../ui/format';
import { useSession } from '../ui/hooks';
import { Empty, inputClass, Loaded, Panel, tableClass } from '../ui/parts';
import { SimulatedTag, StaleNote, StatusIcon, StatusLabel } from '../ui/status';
import { inDays, urgency } from '../maintenance/words';
import { NewMachineButton } from './DefinitionPage';

export function FleetPage() {
  const [search, setSearch] = useState('');
  const machines = useMachines(search);
  const jobs = useJobs();
  const { can } = useSession();
  return (
    <div className="space-y-4 p-4 md:p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Machines</h1>
        <div className="flex flex-wrap gap-2">
          <input type="search" aria-label="Search machines" placeholder="Name, model, serial number or place" className={`${inputClass} w-72!`} value={search} onChange={(e) => setSearch(e.target.value)} />
          {can('definition.write') && <NewMachineButton />}
        </div>
      </div>
      <Panel flush>
        <Loaded query={machines}>{(list) => list.length === 0 ? <Empty>{search ? `No machine matches “${search}”.` : 'No machines yet. Import a machine definition to add one.'}</Empty> : (
          <table className={tableClass}>
            <thead><tr><th>Machine</th><th>Status</th><th>Connectivity</th><th>Components</th><th>Next maintenance</th><th>Software</th><th>Firmware updates</th></tr></thead>
            <tbody>{list.map((m) => (
              <tr key={m.id}>
                <td className="min-w-56"><Link to={`/machines/${m.id}`} className="font-semibold text-accent hover:underline">{m.name}</Link> {m.simulated && <SimulatedTag />}<span className="block text-sm text-muted">{m.model}, {m.serialNumber}{m.location && `, ${m.location}`}</span></td>
                <td><StatusLabel state={machineState(m)} /><StaleNote freshness={m.freshness} className="block" /></td>
                <td>{connectivityLabel(m)}</td>
                <td>{m.componentCount}{(m.componentsWithErrors > 0 || m.componentsWithWarnings > 0) && <span className="block text-sm text-muted">{[m.componentsWithErrors && `${m.componentsWithErrors} with errors`, m.componentsWithWarnings && `${m.componentsWithWarnings} with warnings`].filter(Boolean).join(', ')}</span>}</td>
                <td>{(() => { const j = jobs.data?.find((x) => x.machineId === m.id); return j ? <Link to={`/machines/${m.id}/maintenance`} className="group"><span className="inline-flex items-center gap-1.5 text-accent group-hover:underline"><StatusIcon tone={urgency[j.urgency].tone} size={12} />{inDays(j.before, Date.now()).replace(/^./, (x) => x.toUpperCase())}</span><span className="block text-sm text-muted">{j.componentName}</span></Link> : <span className="text-muted">{jobs.data ? 'Nothing foreseen' : ''}</span>; })()}</td>
                <td>{m.softwareVersion ?? '–'}</td>
                <td>{m.updatesAvailable || <span className="text-muted">None</span>}</td>
              </tr>))}</tbody>
          </table>)}
        </Loaded>
      </Panel>
    </div>
  );
}
