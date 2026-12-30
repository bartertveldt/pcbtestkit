import { useState } from 'react';
import { useSimulation } from '../machine/actions';
import { deviceState } from '../ui/format';
import { Button, ErrorNotice, Field, inputClass, Notice, Panel, tableClass } from '../ui/parts';
import { StatusLabel } from '../ui/status';
import { useMachineContext } from './MachineLayout';

export function SimulationPage() {
  const { summary, components, warnings } = useMachineContext();
  const { enabled, scenarios, run } = useSimulation(summary.id);
  const [componentId, setComponentId] = useState('');
  const simulated = components.filter((c) => c.simulated);
  const component = simulated.find((c) => c.id === componentId) ?? simulated.find((c) => c.type === 'motor-controller') ?? simulated[0];
  if (!enabled || !component) return <Notice>Simulation is not available for this machine or your role.</Notice>;
  const ran = scenarios.data?.find((s) => s.id === run.variables?.scenario);
  return (
    <div className="grid items-start gap-4 xl:grid-cols-[1.4fr_1fr]">
      <Panel title="Start a scenario">
        <p className="mb-4 max-w-2xl text-muted">Scenarios act on the simulated devices, not on this screen. What happens reaches you the same way as from a real machine: the device reports it and the twin passes it on.</p>
        <div className="mb-4 max-w-sm"><Field label="Component">{(p) => <select {...p} className={inputClass} value={component.id} onChange={(e) => setComponentId(e.target.value)}>{simulated.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field></div>
        {scenarios.error && <ErrorNotice error={scenarios.error} />}
        <ul className="divide-y divide-line border-y border-line">{scenarios.data?.map((s) => (
          <li key={s.id} className="flex items-center justify-between gap-4 py-2.5"><div><p className="font-medium">{s.name}</p><p className="text-sm text-muted">{s.description}</p></div>
            <Button aria-label={`Start ${s.name}`} disabled={run.isPending} onClick={() => run.mutate({ componentId: component.id, scenario: s.id })}>Start</Button></li>))}</ul>
        <div className="mt-3" aria-live="polite">{run.error ? <ErrorNotice error={run.error} /> : run.isSuccess && ran && <Notice>“{ran.name}” was sent to {components.find((c) => c.id === run.variables.componentId)?.name}.</Notice>}</div>
      </Panel>
      <Panel title="Devices now" flush>
        <table className={tableClass}><tbody>{components.map((c) => { const w = warnings.filter((x) => x.componentId === c.id); return <tr key={c.id} className="first:border-t-0!"><td>{c.name}{w.map((x) => <span key={x.code} className="block text-sm text-muted">{x.message}</span>)}</td><td><StatusLabel state={deviceState(c.status)} /></td></tr>; })}</tbody></table>
      </Panel>
    </div>
  );
}
