import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState, type FormEvent, type ReactNode } from 'react';
import { ApiError, machinePath, request } from '../api/client';
import { useScenarios, useSystem } from '../api/queries';
import type { Component, Operation, Value } from '../api/types';
import { formatValue } from '../ui/format';
import { useSession } from '../ui/hooks';
import { Button, Dialog, ErrorNotice, Field, Notice, inputClass } from '../ui/parts';

/** Sends a request that needs a reason, the way the audit log wants it. */
function RequestDialog({ title, path, method = 'POST', body, submit, onClose, valid = true, children, errorFor }: {
  title: string; path: string; method?: string; body: (reason: string) => unknown; submit: string; onClose: () => void; valid?: boolean; children: ReactNode; errorFor?: (error: ApiError) => void;
}) {
  const [reason, setReason] = useState('');
  const client = useQueryClient();
  const send = useMutation({
    mutationFn: () => request<Operation | undefined>(method, path, body(reason)),
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['machine'] }); void client.invalidateQueries({ queryKey: ['operations'] }); onClose(); },
    onError: (e) => { if (e instanceof ApiError) errorFor?.(e); },
  });
  const onSubmit = (e: FormEvent) => { e.preventDefault(); send.mutate(); };
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={onSubmit} className="space-y-4">
        {children}
        <Field label="Reason" hint="Kept in the audit log.">{(p) => <input {...p} className={inputClass} value={reason} onChange={(e) => setReason(e.target.value)} required maxLength={500} />}</Field>
        {send.error && <ErrorNotice error={send.error} />}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={!valid || send.isPending}>{send.isPending ? 'Sending…' : submit}</Button>
        </div>
      </form>
    </Dialog>
  );
}

export function ConfigurationDialog({ component, onClose, proposed = {} }: { component: Component; onClose: () => void; proposed?: Record<string, Value> }) {
  const current = (key: string) => { const p = component.configuration.find((c) => c.definition.key === key)!; return p.desired ?? p.reported ?? p.definition.default; };
  const [values, setValues] = useState(proposed);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const changed = Object.fromEntries(Object.entries(values).filter(([k, v]) => v !== current(k)));
  const set = (key: string, value: Value) => { setValues({ ...values, [key]: value }); setErrors({ ...errors, [key]: '' }); };
  return (
    <RequestDialog title={`Configure ${component.name}`} method="PUT" path={`${machinePath(component.machineId, component.id)}/configuration`} onClose={onClose}
      submit="Request change" valid={Object.keys(changed).length > 0} body={(reason) => ({ values: changed, reason })}
      errorFor={(e) => setErrors(Object.fromEntries(e.issues.map((i) => [i.path.split('.').at(-1)!, i.message])))}>
      <p className="text-muted">The device checks and applies the change itself. Until it reports the new value, the change is only a request.</p>
      {component.configuration.filter((c) => !c.definition.readOnly).map(({ definition: d, reported }) => {
        const value = values[d.key] ?? current(d.key);
        const range = d.type === 'number' && (d.min !== undefined || d.max !== undefined) ? `${formatValue(d.min)} to ${formatValue(d.max, d.unit)}. ` : '';
        return (
          <Field key={d.key} label={d.type === 'number' && d.unit ? `${d.name} (${d.unit})` : d.name} hint={`${range}Device reports ${formatValue(reported, d.unit)}.`} error={errors[d.key] || undefined}>
            {(p) => d.type === 'number'
              ? <input {...p} type="number" step="any" className={inputClass} value={Number.isNaN(value) ? '' : Number(value)} onChange={(e) => set(d.key, e.target.valueAsNumber)} required />
              : <select {...p} className={inputClass} value={String(value)} onChange={(e) => set(d.key, d.type === 'boolean' ? e.target.value === 'true' : e.target.value)}>
                  {(d.type === 'boolean' ? [['true', 'On'], ['false', 'Off']] : (d.options ?? []).map((o) => [o, o])).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>}
          </Field>
        );
      })}
    </RequestDialog>
  );
}

export function FirmwareDialog({ component, onClose }: { component: Component; onClose: () => void }) {
  const release = component.firmware.assessment.release!;
  return (
    <RequestDialog title={`Update ${component.name}`} path={`${machinePath(component.machineId, component.id)}/firmware-updates`} submit={`Request update to ${release.version}`} onClose={onClose}
      body={(reason) => ({ version: release.version, reason })}>
      <Notice>{component.simulated ? 'Simulated update: no firmware is flashed. The simulated device goes through the same phases a real one would report.' : 'The component stops while it updates.'}</Notice>
      <p>From <strong>{component.firmware.reportedVersion}</strong> to <strong>{release.version}</strong>. {release.notes}</p>
      <p className="text-muted">Components that depend on it can stop during the update.</p>
    </RequestDialog>
  );
}

export function ReplacementDialog({ component, onClose }: { component: Component; onClose: () => void }) {
  return (
    <RequestDialog title={`Confirm replacement of ${component.name}`} path={`${machinePath(component.machineId, component.id)}/replacement`} submit="Register this unit" onClose={onClose}
      body={(reason) => ({ serialNumber: component.identity!.serialNumber, reason })}>
      <p>The connected unit reports serial number <strong>{component.identity!.serialNumber}</strong>. Registered is <strong>{component.registeredSerialNumber}</strong>.</p>
      <p className="text-muted">Compare the serial number with the type plate. Confirming saves a new version of the machine definition.</p>
    </RequestDialog>
  );
}

/** Every request a user may start for a component, or why it is not possible now. */
export function ComponentActions({ component }: { component: Component }) {
  const { can } = useSession();
  const [open, setOpen] = useState<'configuration' | 'firmware' | 'replacement' | null>(null);
  const busy = component.activeOperations.length > 0;
  const close = () => setOpen(null);
  const update = component.firmware.assessment;
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {can('configuration.write') && component.configuration.some((c) => !c.definition.readOnly) && <Button onClick={() => setOpen('configuration')} disabled={busy}>Configure</Button>}
        {can('firmware.update') && update.status === 'compatible' && <Button onClick={() => setOpen('firmware')} disabled={busy}>Update to {update.release!.version}</Button>}
        {can('components.replace') && component.identityMismatch && component.identity && <Button variant="primary" onClick={() => setOpen('replacement')}>Confirm replacement</Button>}
      </div>
      {busy && <p className="mt-1.5 text-sm text-muted">A request is in progress; wait for the device's result.</p>}
      {open === 'configuration' && <ConfigurationDialog component={component} onClose={close} />}
      {open === 'firmware' && <FirmwareDialog component={component} onClose={close} />}
      {open === 'replacement' && <ReplacementDialog component={component} onClose={close} />}
    </>
  );
}

export function useSimulation(machineId: string) {
  const { can } = useSession();
  const system = useSystem();
  const enabled = can('simulation.run') && system.data?.simulationEnabled === true;
  const scenarios = useScenarios(enabled);
  const run = useMutation({ mutationFn: (v: { componentId: string; scenario: string }) => request('POST', `${machinePath(machineId)}/simulation`, v) });
  return { enabled, scenarios, run };
}
