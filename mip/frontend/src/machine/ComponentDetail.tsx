import { ExternalLink } from 'lucide-react';
import type { ReactNode } from 'react';
import { Link, useLocation } from 'react-router';
import { useCapabilities, useDiagnostics, useFiles, useHistory } from '../api/queries';
import type { Component, ComponentCapability, Layer, LayerResult, Machine } from '../api/types';
import { componentState, formatDateTime, formatNumber, formatValue, protocolLabel, typeLabels, type State } from '../ui/format';
import { ErrorNotice, Facts, Loaded, Notice } from '../ui/parts';
import { SimulatedTag, StaleNote, StatusIcon, StatusLabel } from '../ui/status';
import { useSession } from '../ui/hooks';
import { fileKinds, revisionProblem } from '../cad/files';
import { isBroken } from '../explore/lenses';
import { ConditionSection } from '../maintenance/ConditionSection';
import { ComponentActions } from './actions';
import { OperationTrail } from './OperationTrail';
import { SignalChart } from './SignalChart';

function Section({ title, children }: { title: string; children: ReactNode }) {
  return <section className="border-t border-line px-4 py-4"><h3 className="mb-2.5 font-semibold">{title}</h3>{children}</section>;
}

const checkStates: Record<string, State> = { passed: { tone: 'ok', label: 'Passed' }, attention: { tone: 'warning', label: 'Attention' }, failed: { tone: 'error', label: 'Failed' }, unknown: { tone: 'unknown', label: 'Unknown' } };
const layerNames: Record<Layer, string> = { hardware: 'hardware', firmware: 'firmware', configured: 'configuration', operational: 'current state' };

export function capabilityValue(layer: { available: boolean; max?: number }, unit?: string) {
  return !layer.available ? 'Not available' : layer.max === undefined ? 'Available' : `${formatNumber(layer.max)}${unit ? ` ${unit}` : ''}`;
}

/** What is possible now. When the state is out of date, 'not available' would claim too much. */
export function currentCapability(c: { configured: LayerResult; operational: LayerResult; unit?: string }, stale: boolean) {
  return stale && c.configured.available && !c.operational.available ? 'Unknown' : capabilityValue(c.operational, c.unit);
}

export function Signals({ component }: { component: Component }) {
  const history = useHistory(component.machineId, component.id);
  if (component.signals.length === 0) return <p className="text-muted">This component measures nothing.</p>;
  return (
    <Loaded query={history}>
      {(samples) => <div className={`grid gap-x-6 gap-y-5 ${component.freshness.stale ? 'opacity-60' : ''}`} style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(14rem, 100%), 1fr))' }}>
        {component.signals.map((s) => <SignalChart key={s.key} signal={s} samples={samples[s.key] ?? []} current={component.telemetry?.values[s.key]} />)}
      </div>}
    </Loaded>
  );
}

export function FirmwareAdvice({ component }: { component: Component }) {
  const { status, release, reasons } = component.firmware.assessment;
  if (status === 'compatible') return <span>{release!.version} can be installed</span>;
  if (status === 'incompatible') return <span>{release ? `${release.version} cannot be installed` : 'Not known'}: <span className="text-muted">{reasons.join(' ')}</span></span>;
  return <span className="text-muted">{status === 'up-to-date' ? 'Up to date' : 'No release in the catalogue'}</span>;
}

function Capability({ capability, stale }: { capability: ComponentCapability; stale: boolean }) {
  const { limitedBy } = capability;
  return (
    <li>
      <div className="flex justify-between gap-4"><span>{capability.name}</span><span className="text-right">{currentCapability(capability, stale)}</span></div>
      {limitedBy && <p className="text-sm text-muted">Hardware allows {capabilityValue(capability.hardware, capability.unit).toLowerCase()}; limited by {layerNames[limitedBy]}. {capability[limitedBy].reason}</p>}
    </li>
  );
}

function ComponentFiles({ component: c }: { component: Component }) {
  const files = useFiles(c.machineId);
  return (
    <Loaded query={files}>{(all) => {
      const own = all.filter((f) => f.componentId === c.id);
      return own.length === 0 ? <p className="text-muted">No files. <Link to={`/machines/${c.machineId}/files?component=${c.id}`} className="text-accent hover:underline">Files of this machine</Link></p> : (
        <ul className="space-y-1.5">{own.map((f) => {
          const problem = revisionProblem(f.versions.at(-1)!, c);
          return <li key={f.id}><Link to={`/machines/${c.machineId}/files/${f.id}`} className="text-accent hover:underline">{f.title}</Link> <span className="text-sm text-muted">{fileKinds[f.kind]}, version {f.versions.length}</span>
            {problem && <span className="flex items-center gap-1.5 text-sm"><StatusIcon tone="warning" size={12} />{problem}</span>}</li>;
        })}</ul>);
    }}</Loaded>
  );
}

export function ComponentDetail({ component: c, machine }: { component: Component; machine: Machine }) {
  const { can } = useSession();
  const exploring = useLocation().pathname.endsWith('/explore');
  const capabilities = useCapabilities(c.machineId);
  const diagnostics = useDiagnostics(c.machineId, c.id);
  const byId = new Map(machine.components.map((x) => [x.id, x]));
  const dependants = machine.components.filter((x) => x.dependencies.some((d) => d.componentId === c.id));
  const own = capabilities.data?.components.filter((x) => x.componentId === c.id) ?? [];
  const link = (id: string) => <Link to={`/machines/${c.machineId}/components/${id}`} className="text-accent hover:underline">{byId.get(id)?.name ?? id}</Link>;

  return (
    <article aria-label={c.name}>
      <header className="space-y-2.5 px-4 py-4">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1"><h2 className="text-lg font-semibold">{c.name}</h2>{c.simulated && <SimulatedTag />}</div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1"><StatusLabel state={componentState(c)} /><StaleNote freshness={c.freshness} /></div>
        {c.status.errors.map((e) => <Notice key={e.code} tone={e.severity === 'error' ? 'error' : 'warning'}>{e.message} <span className="font-mono text-xs text-muted">{e.code}</span> <span className="text-sm text-muted">since {formatDateTime(e.since)}</span></Notice>)}
        <ComponentActions component={c} />
        <p className="flex flex-wrap gap-x-4 text-sm">{!exploring && <Link to={`/machines/${c.machineId}/explore?component=${c.id}`} className="text-accent hover:underline">Show on the machine</Link>}<Link to={`/machines/${c.machineId}/explore?lens=what-if&component=${c.id}`} className="text-accent hover:underline">{isBroken(c) ? 'What does a repair bring back?' : 'What if it fails?'}</Link></p>
      </header>
      {c.activeOperations.map((o) => (
        <Section key={o.id} title={o.kind === 'firmware-update' ? `Firmware update to ${o.toVersion}` : 'Configuration change'}><OperationTrail operation={o} /></Section>
      ))}
      <Section title="Live values"><Signals component={c} /></Section>
      <Section title="Condition and forecast"><ConditionSection component={c} /></Section>
      <Section title="Configuration">
        {c.configuration.length === 0 ? <p className="text-muted">Nothing to configure.</p> : (
          <table className="w-full text-left">
            <thead><tr className="text-sm text-muted"><th className="pb-1 font-medium">Parameter</th><th className="pb-1 text-right font-medium">Reported</th><th className="pb-1 text-right font-medium">Desired</th></tr></thead>
            <tbody>{c.configuration.map((p) => (
              <tr key={p.definition.key} className="border-t border-line">
                <td className="py-1.5 pr-2">{p.definition.name}{p.definition.readOnly && <span className="text-sm text-muted"> (read-only)</span>}</td>
                <td className="py-1.5 text-right">{formatValue(p.reported, p.definition.unit)}</td>
                <td className="py-1.5 pl-3 text-right">{p.desired === undefined ? <span className="text-muted" title="No change was requested through this platform">–</span> : <span className="inline-flex items-center gap-1.5">{!p.inSync && <StatusIcon tone="warning" size={12} />}{formatValue(p.desired, p.definition.unit)}{!p.inSync && <span className="sr-only">differs from the reported value</span>}</span>}</td>
              </tr>))}</tbody>
          </table>
        )}
      </Section>
      <Section title="Hardware and firmware">
        <Facts items={[
          ['Type', typeLabels[c.type]], ['Manufacturer', c.manufacturer], ['Model', c.model],
          ['Serial number', c.identityMismatch && c.identity ? <>{c.identity.serialNumber} <span className="text-warn">(registered: {c.registeredSerialNumber})</span></> : c.registeredSerialNumber],
          ['Hardware revision', c.identity?.hardwareRevision ?? c.registeredHardwareRevision],
          ['Firmware', c.firmware.reportedVersion ?? 'Not reported yet'], ['Update', <FirmwareAdvice key="f" component={c} />],
          ['Protocol', protocolLabel(c.communication.protocol)], ['Address', c.communication.address && <span className="font-mono text-sm">{c.communication.address}</span>],
          ['Component ID', <span key="i" className="font-mono text-sm">{c.deviceId}</span>],
        ]} />
      </Section>
      <Section title="Capabilities">
        {capabilities.error ? <ErrorNotice error={capabilities.error} /> : own.length === 0 ? <p className="text-muted">No capabilities defined.</p> : <ul className="space-y-2">{own.map((x) => <Capability key={x.capabilityId} capability={x} stale={c.freshness.stale} />)}</ul>}
      </Section>
      <Section title="Dependencies">
        <Facts items={[
          ['Installed under', c.parentId ? link(c.parentId) : 'The machine'],
          ['Depends on', c.dependencies.length ? <ul key="d">{c.dependencies.map((d) => <li key={d.componentId + d.kind}>{link(d.componentId)} <span className="text-muted">({d.kind}{d.required ? '' : ', optional'})</span></li>)}</ul> : 'Nothing'],
          ['Needed by', dependants.length ? <ul key="n">{dependants.map((d) => <li key={d.id}>{link(d.id)}</li>)}</ul> : 'Nothing'],
        ]} />
      </Section>
      <Section title="Diagnostics">
        <Loaded query={diagnostics}>{(d) => (
          <ul className="space-y-1.5">{d.checks.map((k) => (
            <li key={k.id} className="flex gap-2"><span className="mt-0.5" title={checkStates[k.result]!.label}><StatusIcon tone={checkStates[k.result]!.tone} /><span className="sr-only">{checkStates[k.result]!.label}: </span></span><span>{k.name}<span className="block text-sm text-muted">{k.detail}</span></span></li>
          ))}</ul>)}
        </Loaded>
      </Section>
      {can('files.read') && <Section title="CAD and files"><ComponentFiles component={c} /></Section>}
      <Section title="Documentation">
        {c.documentation.length === 0 ? <p className="text-muted">No documents linked.</p> : <ul className="space-y-1">{c.documentation.map((d) => (
          <li key={d.url}>{/^https?:\/\//.test(d.url) ? <a href={d.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 text-accent hover:underline">{d.title}<ExternalLink size={13} aria-hidden /></a> : d.title}</li>
        ))}</ul>}
      </Section>
    </article>
  );
}
