import { useState } from 'react';
import { useReleases } from '../api/queries';
import type { CapabilityReport, Component, LayerResult, Machine, WhatIf, WhatIfResult } from '../api/types';
import { capabilityValue } from '../machine/ComponentDetail';
import { ConfigurationDialog, FirmwareDialog } from '../machine/actions';
import { componentState, formatValue } from '../ui/format';
import { useSession } from '../ui/hooks';
import { Button, ErrorNotice, Field, inputClass, Notice } from '../ui/parts';
import { StatusIcon, StatusLabel } from '../ui/status';
import { assumedIds, conditionOf, forget, nothing, withCondition, withFirmware, withSetting, type Condition } from './lenses';

const conditions: [Condition, string][] = [['as-is', 'As it is'], ['fails', 'Fails'], ['works', 'Works']];

/** What to assume about one component. */
function Assume({ component: c, assumptions: w, report, onChange }: { component: Component; assumptions: WhatIf; report?: CapabilityReport; onChange: (w: WhatIf) => void }) {
  const releases = useReleases(true);
  const own = releases.data?.filter((r) => r.manufacturer === c.manufacturer && r.model === c.model && r.version !== c.firmware.reportedVersion) ?? [];
  const keys = new Set(report?.components.filter((x) => x.componentId === c.id).map((x) => x.configurationKey));
  const settings = c.configuration.filter((p) => keys.has(p.definition.key) && !p.definition.readOnly);
  return (
    <section aria-label={`Assumptions about ${c.name}`} className="space-y-3 border-b border-line p-4">
      <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">{c.name}</h3><StatusLabel state={componentState(c)} /></div>
      <fieldset className="flex rounded border border-line-strong"><legend className="sr-only">Assume that it</legend>{conditions.map(([value, label]) => (
        <label key={value} className="flex-1 cursor-pointer px-2 py-1 text-center text-sm not-first:border-l not-first:border-line-strong has-checked:bg-accent-soft has-checked:font-semibold has-focus-visible:outline-2 has-focus-visible:outline-accent">
          <input type="radio" name="condition" className="sr-only" checked={conditionOf(w, c.id) === value} onChange={() => onChange(withCondition(w, c.id, value))} />{label}</label>))}</fieldset>
      {own.length > 0 && <Field label="Firmware">{(p) => (
        <select {...p} className={inputClass} value={w.firmware[c.id] ?? ''} onChange={(e) => onChange(withFirmware(w, c.id, e.target.value || undefined))}>
          <option value="">{c.firmware.reportedVersion ?? 'Not reported'} (as it is)</option>{own.map((r) => <option key={r.version} value={r.version}>{r.version}</option>)}
        </select>)}</Field>}
      {settings.map(({ definition: d, reported }) => {
        const value = w.configuration[c.id]?.[d.key];
        return (
          <Field key={d.key} label={d.unit ? `${d.name} (${d.unit})` : d.name} hint={`Now ${formatValue(reported, d.unit)}.${d.max === undefined ? '' : ` At most ${formatValue(d.max, d.unit)}.`}`}>{(p) => d.type === 'number'
            ? <input {...p} type="number" step="any" min={d.min} max={d.max} className={inputClass} value={value === undefined ? '' : Number(value)} placeholder="As it is" onChange={(e) => onChange(withSetting(w, c.id, d.key, Number.isNaN(e.target.valueAsNumber) ? undefined : e.target.valueAsNumber))} />
            : <select {...p} className={inputClass} value={value === undefined ? '' : String(value)} onChange={(e) => onChange(withSetting(w, c.id, d.key, e.target.value === '' ? undefined : e.target.value === 'true'))}><option value="">As it is</option><option value="true">On</option><option value="false">Off</option></select>}
          </Field>);
      })}
    </section>
  );
}

export function Result({ result, names, title = 'Then the machine can do this' }: { result: WhatIfResult; names: Map<string, string>; title?: string }) {
  const changed = (a: LayerResult, b: LayerResult) => a.available !== b.available || a.max !== b.max;
  const before = new Set(result.now.stopped.map((s) => s.componentId));
  const rows = result.then.capabilities.machine.map((then, i) => ({ then, now: result.now.capabilities.machine[i]! }));
  const after = result.then.stopped.filter((s) => !before.has(s.componentId));
  return (
    <section aria-label="Result" className="space-y-3 border-b border-line p-4">
      <h3 className="font-semibold">{title}</h3>
      <ul className="space-y-2.5">{rows.map(({ now, then }) => {
        const differs = changed(now.operational, then.operational);
        const worse = !then.operational.available || (now.operational.available && (then.operational.max ?? 0) < (now.operational.max ?? 0));
        return (
          <li key={then.id}>
            <div className="flex justify-between gap-3"><span>{then.name}</span><span className="text-right">
              {differs ? <><span className="text-muted">{capabilityValue(now.operational, now.unit)}</span> <span aria-hidden>→</span><span className="sr-only"> becomes </span> <strong className={`inline-flex items-center gap-1.5 font-semibold ${worse ? 'text-error' : 'text-ok'}`}>{capabilityValue(then.operational, then.unit)}<StatusIcon tone={worse ? 'error' : 'ok'} size={11} /></strong></>
                : <span className="text-muted">{capabilityValue(now.operational, now.unit)}, no change</span>}</span></div>
            {differs && then.operational.reason && <p className="text-sm text-muted">{then.operational.reason}</p>}
          </li>);
      })}</ul>
      {after.length > 0 && <div><h4 className="mb-1 font-medium">What stops</h4><ul className="space-y-1.5">{after.map((s) => <li key={s.componentId}>{names.get(s.componentId)}<span className="block text-sm text-muted">{s.reason}</span></li>)}</ul></div>}
      {result.obstacles.length > 0 && <Notice tone="warning"><p className="font-medium">This update is not possible yet</p>{result.obstacles.map((o) => <p key={o.componentId + o.reason}>{names.get(o.componentId)}: {o.reason}</p>)}</Notice>}
    </section>
  );
}

/** Play through a change or a failure. The rules are those of the capabilities; the machine is not touched. */
export function WhatIfPanel({ machine, selected, assumptions, onChange, query }: {
  machine: Machine; selected?: Component; assumptions: WhatIf; onChange: (w: WhatIf) => void; query: { data?: WhatIfResult; error: unknown };
}) {
  const { can } = useSession();
  const [request, setRequest] = useState<{ kind: 'firmware' | 'configuration'; component: Component }>();
  const names = new Map(machine.components.map((c) => [c.id, c.name]));
  const ids = assumedIds(assumptions);
  const describe = (c: Component) => [
    { 'as-is': undefined, fails: 'fails', works: 'works' }[conditionOf(assumptions, c.id)],
    assumptions.firmware[c.id] && `firmware ${assumptions.firmware[c.id]}`,
    ...Object.entries(assumptions.configuration[c.id] ?? {}).map(([k, v]) => { const d = c.configuration.find((p) => p.definition.key === k)!.definition; return `${d.name} ${formatValue(v, d.unit)}`; }),
  ].filter(Boolean).join(', ');
  return (
    <>
      <p className="border-b border-line px-4 py-3 text-sm text-muted">Only a calculation, with the rules of the machine definition. Nothing is sent to the machine.</p>
      {selected ? <Assume component={selected} assumptions={assumptions} report={query.data?.now.capabilities} onChange={onChange} /> : <p className="border-b border-line p-4">Click a part to let it fail, repair it, or change its firmware and settings.</p>}
      {ids.length > 0 && <section aria-label="Assumptions" className="space-y-2 border-b border-line p-4">
        <div className="flex items-center justify-between"><h3 className="font-semibold">Assumed</h3><Button variant="quiet" onClick={() => onChange(nothing)}>Clear all</Button></div>
        <ul className="space-y-2">{ids.map((id) => {
          const c = machine.components.find((x) => x.id === id);
          if (!c) return null;
          const busy = c.activeOperations.length > 0, release = c.firmware.assessment;
          return (
            <li key={id}>
              <div className="flex items-start justify-between gap-2"><span>{c.name}: {describe(c)}</span><Button variant="quiet" aria-label={`Forget ${c.name}`} onClick={() => onChange(forget(assumptions, id))}>Forget</Button></div>
              <div className="flex flex-wrap gap-2">
                {assumptions.firmware[id] && can('firmware.update') && release.status === 'compatible' && release.release!.version === assumptions.firmware[id] && <Button disabled={busy} onClick={() => setRequest({ kind: 'firmware', component: c })}>Request this update…</Button>}
                {assumptions.configuration[id] && can('configuration.write') && <Button disabled={busy} onClick={() => setRequest({ kind: 'configuration', component: c })}>Request these settings…</Button>}
              </div>
            </li>);
        })}</ul>
      </section>}
      {query.error ? <div className="p-4"><ErrorNotice error={query.error} /></div> : ids.length > 0 && query.data && <Result result={query.data} names={names} />}
      {request?.kind === 'firmware' && <FirmwareDialog component={request.component} onClose={() => setRequest(undefined)} />}
      {request?.kind === 'configuration' && <ConfigurationDialog component={request.component} proposed={assumptions.configuration[request.component.id]} onClose={() => setRequest(undefined)} />}
    </>
  );
}
