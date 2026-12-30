import { Link } from 'react-router';
import { Signals } from '../machine/ComponentDetail';
import { deviceState } from '../ui/format';
import { Panel } from '../ui/parts';
import { StaleNote, StatusLabel } from '../ui/status';
import { useMachineContext } from './MachineLayout';

export function MonitoringPage() {
  const { components, summary } = useMachineContext();
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <p className="text-muted xl:col-span-2">Values reported by the devices over the last five minutes. They arrive as they change.</p>
      {components.filter((c) => c.signals.length > 0).map((c) => (
        <Panel key={c.id} title={<Link to={`/machines/${summary.id}/components/${c.id}`} className="hover:underline">{c.name}</Link>} actions={<span className="flex flex-wrap gap-x-4"><StaleNote freshness={c.freshness} /><StatusLabel state={deviceState(c.status)} /></span>}>
          {c.status.errors.length > 0 && <ul className="mb-3 text-sm">{c.status.errors.map((e) => <li key={e.code} className={e.severity === 'error' ? 'text-error' : 'text-warn'}>{e.message}</li>)}</ul>}
          <Signals component={c} />
        </Panel>))}
    </div>
  );
}
