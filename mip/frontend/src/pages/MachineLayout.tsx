import { NavLink, Outlet, useOutletContext, useParams } from 'react-router';
import { useMachine } from '../api/queries';
import type { Machine } from '../api/types';
import { machineState } from '../ui/format';
import { useSession } from '../ui/hooks';
import { Loaded } from '../ui/parts';
import { SimulatedTag, StaleNote, StatusLabel } from '../ui/status';

export const useMachineContext = () => useOutletContext<Machine>();

export function MachineLayout() {
  const { machineId = '' } = useParams();
  const machine = useMachine(machineId);
  const { can } = useSession();
  const tabs = [['', 'Overview'], ['explore', 'Explore'], ['topology', 'Topology'], ['components', 'Components'], ['monitoring', 'Monitoring'], ['maintenance', 'Maintenance'], ['capabilities', 'Capabilities'], ['firmware', 'Firmware'],
    ...(can('files.read') ? [['files', 'CAD & files']] : []), ...(can('definition.read') ? [['definition', 'Definition']] : [])] as [string, string][];
  return (
    <Loaded key={machineId} query={machine}>{(m) => (
      <div className="flex min-h-full flex-col">
        <header className="border-b border-line bg-panel px-4 pt-4 md:px-6">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
            <h1 className="text-xl font-semibold">{m.summary.name}</h1>
            {m.summary.simulated && <SimulatedTag />}
            <StatusLabel state={machineState(m.summary)} />
            <StaleNote freshness={m.summary.freshness} />
          </div>
          <nav aria-label="Machine" className="mt-3 -mb-px flex overflow-x-auto">
            {[...tabs, ...(m.summary.simulated && can('simulation.run') ? [['simulation', 'Simulation'] as [string, string]] : [])].map(([path, label]) => (
              <NavLink key={path} to={path} end={path === ''} className={({ isActive }) => `border-b-2 px-3 py-2 whitespace-nowrap ${isActive ? 'border-accent font-medium' : 'border-transparent text-muted hover:text-ink'}`}>{label}</NavLink>))}
          </nav>
        </header>
        <div className="flex-1 p-4 md:p-6"><Outlet context={m} /></div>
      </div>)}
    </Loaded>
  );
}
