import type { ReactNode } from 'react';
import { Link } from 'react-router';
import { useCapabilities, useOperations, usePlan } from '../api/queries';
import { currentCapability } from '../machine/ComponentDetail';
import { OperationState } from '../machine/OperationTrail';
import { connectivityLabel, componentState, formatDay, formatNumber, typeLabels, type Tone } from '../ui/format';
import { Ago, Empty, Facts, Panel, tableClass } from '../ui/parts';
import { StatusIcon, StatusLabel } from '../ui/status';
import { inDays, urgency } from '../maintenance/words';
import { useMachineContext } from './MachineLayout';

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return <div className="min-w-0 flex-1 basis-36 border-line px-4 py-3 not-first:border-l"><p className="text-sm text-muted">{label}</p><div className="mt-0.5 text-lg font-semibold">{children}</div></div>;
}

export function OverviewPage() {
  const { summary: m, components, warnings } = useMachineContext();
  const capabilities = useCapabilities(m.id);
  const operations = useOperations(m.id);
  const plan = usePlan(m.id).data;
  const names = new Map(components.map((c) => [c.id, c.name]));
  const tones = components.map((c) => componentState(c).tone);
  const counts = (['ok', 'warning', 'error', 'offline', 'unknown', 'busy'] as Tone[]).map((t) => [t, tones.filter((x) => x === t).length] as const).filter(([, n]) => n > 0);
  const word: Record<Tone, string> = { ok: 'healthy', warning: 'with warnings', error: 'with errors', offline: 'offline', unknown: 'without current state', busy: 'updating' };
  return (
    <div className="space-y-4">
      <Panel><div className="-m-4 flex flex-wrap">
        <Figure label="Connectivity">{connectivityLabel(m)}</Figure>
        <Figure label="Component health"><ul className="flex flex-wrap gap-x-3">{counts.map(([t, n]) => <li key={t} className="inline-flex items-center gap-1.5" title={`${n} ${word[t]}`}><StatusIcon tone={t} />{n}<span className="sr-only">{word[t]}</span></li>)}</ul></Figure>
        <Figure label="Controller software">{m.softwareVersion ?? 'Not reported'}</Figure>
        <Figure label="Firmware updates"><Link to="firmware" className="hover:underline">{m.updatesAvailable === 0 ? 'None available' : `${m.updatesAvailable} available`}</Link></Figure>
      </div></Panel>
      <div className="grid items-start gap-4 xl:grid-cols-[1.6fr_1fr]">
        <div className="min-w-0 space-y-4">
          <Panel title={warnings.length ? `Needs attention (${warnings.length})` : 'Needs attention'} flush>
            {warnings.length === 0 ? <Empty>Nothing. All components work within their limits.</Empty> : (
              <ul className="divide-y divide-line">{warnings.map((w) => (
                <li key={`${w.componentId}-${w.code}`} className="flex gap-3 px-4 py-2.5">
                  <span className="mt-0.5"><StatusIcon tone={w.code === 'OFFLINE' ? 'offline' : w.severity === 'error' ? 'error' : 'warning'} /></span>
                  <div className="min-w-0"><p>{w.componentId ? <Link to={`components/${w.componentId}`} className="font-medium text-accent hover:underline">{w.componentName}</Link> : <span className="font-medium">Machine</span>}{w.since && <span className="ml-2 text-sm text-muted"><Ago at={w.since} /></span>}</p><p>{w.message}</p></div>
                </li>))}</ul>)}
          </Panel>
          {plan && plan.jobs.length > 0 && <Panel title="Coming up" flush actions={<Link to="maintenance" className="text-sm text-accent hover:underline">Plan the work</Link>}>
            <ul className="divide-y divide-line">{plan.jobs.slice(0, 4).map((j) => (
              <li key={j.id} className="flex gap-3 px-4 py-2.5"><span className="mt-0.5" title={urgency[j.urgency].label}><StatusIcon tone={urgency[j.urgency].tone} /></span>
                <div className="min-w-0"><p><Link to={`maintenance?job=${encodeURIComponent(j.id)}`} className="font-medium text-accent hover:underline">{j.componentName}</Link> <span className="ml-1 text-sm text-muted">before {formatDay(j.before)}, {inDays(j.before, Date.parse(plan.at))}</span></p>
                  <p>{j.work}{j.sign && <span className="text-muted">. {j.sign.name} rises {formatNumber(Math.round(j.sign.perDay * 100) / 100)} {j.sign.unit} a day</span>}</p></div></li>))}</ul>
          </Panel>}
          <Panel title="Components" flush>
            <table className={tableClass}>
              <thead><tr><th>Component</th><th>Type</th><th>State</th><th>Reading</th></tr></thead>
              <tbody>{components.map((c) => {
                const signal = c.signals[0], value = signal && c.telemetry?.values[signal.key];
                return <tr key={c.id}><td><Link to={`components/${c.id}`} className="text-accent hover:underline">{c.name}</Link></td><td className="text-muted">{typeLabels[c.type]}</td><td><StatusLabel state={componentState(c)} /></td><td className={`whitespace-nowrap ${c.freshness.stale || c.status.connectivity !== 'online' ? 'text-muted' : ''}`}>{value === undefined ? '–' : `${formatNumber(value)} ${signal!.unit}`}</td></tr>;
              })}</tbody>
            </table>
          </Panel>
        </div>
        <div className="min-w-0 space-y-4">
          <Panel title="What it can do now" actions={<span className="flex gap-4 text-sm"><Link to="capabilities" className="text-accent hover:underline">Why</Link><Link to="explore?lens=what-if" className="text-accent hover:underline">What if…</Link></span>}>
            {capabilities.data?.machine.length ? <ul className="space-y-3">{capabilities.data.machine.map((c) => (
              <li key={c.id}><div className="flex justify-between gap-3"><span>{c.name}</span><strong className="text-right font-semibold">{currentCapability(c, m.freshness.stale)}</strong></div>{c.operational.reason && <p className="text-sm text-muted">{c.operational.reason}</p>}</li>))}</ul> : <p className="text-muted">No machine capabilities defined.</p>}
          </Panel>
          <Panel title="Recent requests" flush>
            {!operations.data?.length ? <Empty>No configuration changes or updates were requested yet.</Empty> : <ul className="divide-y divide-line">{operations.data.slice(0, 5).map((o) => (
              <li key={o.id} className="px-4 py-2.5"><div className="flex flex-wrap justify-between gap-x-3"><span>{o.kind === 'firmware-update' ? `Update to ${o.toVersion}` : 'Configuration change'}</span><OperationState operation={o} /></div><p className="text-sm text-muted">{names.get(o.componentId) ?? o.componentId}, {o.requestedBy}, <Ago at={o.requestedAt} /></p></li>))}</ul>}
          </Panel>
          <Panel title="Machine"><Facts items={[['Manufacturer', m.manufacturer], ['Model', m.model], ['Serial number', m.serialNumber], ['Location', m.location], ['Definition', `Version ${m.definitionVersion}`], ['Description', m.description]]} /></Panel>
        </div>
      </div>
    </div>
  );
}
