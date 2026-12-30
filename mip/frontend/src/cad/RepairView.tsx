import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';
import { machinePath, request } from '../api/client';
import { useTestKit, useTests } from '../api/queries';
import type { EngineeringFile, FileVersion, TestKit, TestRecord } from '../api/types';
import { useMachineContext } from '../pages/MachineLayout';
import { componentState, formatDateTime, formatNumber } from '../ui/format';
import { useSession, useTheme } from '../ui/hooks';
import { Button, ErrorNotice, inputClass, Loaded, Notice } from '../ui/parts';
import { SimulatedTag, StatusIcon, StatusLabel } from '../ui/status';
import { ModelView, type Pin } from './ModelView';
import type { Part } from './parts';
import { bornWith, diagnose, exampleReadings, judge, measuringOrder } from './repair';

// Not rounded: 3.468 V is out of range at a limit of 3.465 V.
const limit = (v: number) => String(Number(v.toFixed(4)));
const limits = (n: TestKit['nets'][number]) => (n.min == null || n.max == null ? 'no expected value' : `${limit(n.min)} to ${limit(n.max)} V`);
const parse = (text: string) => { const v = Number(text.trim().replace(',', '.')); return text.trim() && Number.isFinite(v) ? v : undefined; };

function History({ records }: { records: TestRecord[] }) {
  return (
    <ul className="space-y-2">{records.map((r) => {
      const failed = r.checks.filter((c) => c.status === 'fail');
      return (
        <li key={r.id} className="flex gap-2"><span className="mt-1"><StatusIcon tone={r.passed ? 'ok' : 'error'} size={12} /></span><div>
          {r.source === 'production' ? 'Production test' : 'Measured in the field'} {r.passed ? 'passed' : 'failed'} {r.simulated && <SimulatedTag />}
          <span className="block text-sm text-muted">{formatDateTime(r.at)}, {r.recordedBy}{failed.length > 0 && `: ${failed.map((c) => `${c.id.replace(/^V_/, '')} ${c.value === undefined ? '' : `${formatNumber(c.value)} ${c.unit ?? ''}`}`).join(', ')}`}</span>
          {r.note && <span className="block text-sm">{r.note}</span>}
        </div></li>);
    })}</ul>
  );
}

/** Result files of the tester. A record finds its unit by the serial number, whichever machine that is in. */
function AddResult({ machineId }: { machineId: string }) {
  const client = useQueryClient();
  const add = useMutation({
    mutationFn: async (files: File[]) => {
      const records: TestRecord[] = [];
      for (const f of files) {
        let result: { time?: unknown };
        try { result = JSON.parse(await f.text()) as typeof result; } catch { throw new Error(`${f.name} is not a result file.`); }
        // The tester writes its local time without a zone; it is taken to be in the same one as this computer.
        const [, y, mo, d, h, mi] = /^(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)/.exec(String(result.time)) ?? [];
        const offset = y ? -new Date(+y, +mo! - 1, +d!, +h!, +mi!).getTimezoneOffset() : 0;
        records.push(await request<TestRecord>('POST', `/test-records?utcOffsetMinutes=${offset}`, result));
      }
      return records;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ['tests', machineId] }),
  });
  return (
    <div className="mt-3 space-y-2">
      <label className="block text-sm">Add results of PCB TestKit’s test runner
        <input type="file" accept=".json" multiple className={`${inputClass} mt-1`} onChange={(e) => { if (e.target.files?.length) add.mutate([...e.target.files]); e.target.value = ''; }} /></label>
      {add.data && <p role="status" className="text-sm">Added for {add.data.map((r) => r.serialNumber).join(', ')}.</p>}
      {add.error && <ErrorNotice error={add.error} />}
    </div>
  );
}

function Guide({ kit, file, version, model, records, serialNumber }: { kit: TestKit; file: EngineeringFile; version: FileVersion; model?: string; records: TestRecord[]; serialNumber?: string }) {
  const machine = useMachineContext();
  const client = useQueryClient();
  const { can } = useSession();
  const [theme] = useTheme();
  const [readings, setReadings] = useState<Record<string, string>>({});
  const [chosen, setChosen] = useState<string>();
  const [note, setNote] = useState('');
  const [parts, setParts] = useState<Part[]>([]);
  const component = machine.components.find((c) => c.id === file.componentId);
  const steps = useMemo(() => measuringOrder(kit), [kit]);
  const volts = useMemo(() => Object.fromEntries(Object.entries(readings).flatMap(([net, text]) => { const v = parse(text); return v === undefined ? [] : [[net, v]]; })) as Record<string, number>, [readings]);
  const result = useMemo(() => diagnose(kit, steps, volts), [kit, steps, volts]);
  const current = steps.find((s) => s.net.name === (chosen ?? result.next?.net.name ?? steps[0]?.net.name));
  const ground = kit.points.find((p) => p.role === 'ground' && /^TP/i.test(p.label)) ?? kit.points.find((p) => p.role === 'ground');
  const partOf = new Map(kit.parts.map((p) => [p.ref, p]));

  const { pins, tint } = useMemo(() => {
    void theme;
    const style = getComputedStyle(document.documentElement);
    const colour = (name: string) => style.getPropertyValue(name).trim();
    const place = (p: TestKit['points'][number]): Pick<Pin, 'at' | 'from'> => ({ at: [p.x / 1000, p.side === 'top' ? kit.thickness / 1000 : 0, p.y / 1000], from: p.side === 'top' ? 1 : -1 });
    const all: Pin[] = steps.map((s) => {
      const v = volts[s.net.name];
      const judgement = v === undefined ? undefined : judge(s.net, v);
      return { id: s.net.name, text: String(s.number), ...place(s.point), colour: colour(judgement === undefined || judgement === 'measured' ? '--accent' : judgement === 'good' ? '--ok' : '--error') };
    });
    if (ground) all.push({ id: 'ground', text: '⏚', ...place(ground), colour: '#4b5563' });
    const names = new Set(result.suspects);
    return { pins: all, tint: new Map(parts.filter((p) => names.has(p.name)).map((p) => [p.path, colour('--error')])) };
  }, [steps, volts, ground, kit, parts, result.suspects, theme]);

  // The view turns to what matters now: the suspect once there is one, else the point to measure.
  const suspectSide = chosen ? undefined : partOf.get(result.suspects[0] ?? '')?.side;
  const side = suspectSide === 'top' || suspectSide === 'bottom' ? suspectSide : current?.point.side;

  const save = useMutation({
    mutationFn: () => request('POST', `${machinePath(file.machineId)}/files/${file.id}/versions/${version.version}/measurements`, { voltages: volts, note }),
    onSuccess: () => { setNote(''); setReadings({}); setChosen(undefined); return client.invalidateQueries({ queryKey: ['tests', file.machineId] }); },
  });

  if (steps.length === 0) return <p className="p-4 text-muted">PCB TestKit found no place on this board that a probe can reach.</p>;
  return (
    <div className="grid lg:grid-cols-[minmax(0,1fr)_26rem]">
      <div className="h-[60vh] min-w-0 border-line max-lg:border-b lg:sticky lg:top-0 lg:h-[78vh] lg:border-r">
        {model ? <ModelView url={model} format="glb" label="The board with its test points. The points are also in the list." onParts={setParts} tint={tint} pins={pins} selectedPin={current?.net.name} side={side} onPickPin={(id) => { if (id !== 'ground') setChosen(id); }} />
          : <p className="p-4 text-muted">There is no 3D model of this board. The list names every point.</p>}
      </div>
      <div className="min-w-0 divide-y divide-line">
        {component && <section className="space-y-1 p-4">
          <p className="flex flex-wrap items-center gap-x-2"><Link to={`/machines/${file.machineId}/components/${component.id}`} className="font-medium text-accent hover:underline">{component.name}</Link><StatusLabel state={componentState(component)} />{component.simulated && <SimulatedTag />}</p>
          <p className="text-sm text-muted">Installed unit: {serialNumber}</p>
        </section>}
        <section aria-live="polite" aria-label="Result" className="space-y-2 p-4">
          <p className="flex gap-2 font-semibold">{(result.state === 'found' || result.state === 'fine') && <span className="mt-1"><StatusIcon tone={result.state === 'found' ? 'error' : 'ok'} /></span>}{result.headline}</p>
          {result.suspects.length > 0 && <p>{result.suspects.map((r) => `${r} is ${partOf.get(r)?.value ?? 'unknown'}, on the ${partOf.get(r)?.side ?? 'unknown'} side`).join('. ')}. {model && `${result.suspects.length > 1 ? 'They are' : 'It is'} red in the model.`}</p>}
          {result.advice.map((a) => <p key={a}>{a}</p>)}
        </section>
        <section className="p-4">
          <h3 className="font-semibold">Measure these points</h3>
          <p className="mt-1 text-sm text-muted">Power on, black lead on ground{ground && ` (${ground.label}, ${ground.side} side)`}. Only for people qualified to work on live equipment.</p>
          <ol className="mt-3 space-y-2">{steps.map((s) => {
            const v = volts[s.net.name];
            const judgement = v === undefined ? undefined : judge(s.net, v);
            const born = bornWith(s.net, records);
            const active = s === current;
            return (
              <li key={s.net.name} className={`rounded border p-2.5 ${active ? 'border-accent bg-accent-soft' : 'border-line'}`}>
                <div className="flex items-center gap-3">
                  <button type="button" onClick={() => setChosen(s.net.name)} aria-current={active ? 'step' : undefined} className="min-w-0 flex-1 text-left">
                    <span className="font-medium">{s.number}. {s.net.name}</span> <span className="text-sm text-muted">at {s.point.label}, {s.point.side} side</span>
                    <span className="block text-sm">Expected: {limits(s.net)}</span>
                    {born.volts !== undefined && <span className="block text-sm text-muted">This unit had {formatNumber(born.volts)} V when it was made.</span>}
                  </button>
                  <span className="flex items-center gap-1.5">
                    {judgement && judgement !== 'measured' && <span title={judgement}><StatusIcon tone={judgement === 'good' ? 'ok' : 'error'} /><span className="sr-only">{judgement}</span></span>}
                    <input aria-label={`Measured at ${s.net.name}, in volts`} inputMode="decimal" className={`${inputClass} w-20! text-right`} value={readings[s.net.name] ?? ''} aria-invalid={!!readings[s.net.name]?.trim() && v === undefined}
                      onFocus={() => setChosen(s.net.name)} onChange={(e) => setReadings({ ...readings, [s.net.name]: e.target.value })} onKeyDown={(e) => { if (e.key === 'Enter') setChosen(undefined); }} /> V
                  </span>
                </div>
              </li>);
          })}</ol>
          <p className="mt-2 text-sm text-muted">Expected values come from PCB TestKit. Where the project does not state them, it derives them from the net’s name.</p>
          {component?.simulated && Object.keys(volts).length === 0 && <Button className="mt-3" onClick={() => { setReadings(Object.fromEntries(Object.entries(exampleReadings(steps, records)).map(([k, x]) => [k, String(x)]))); setChosen(undefined); }}>Fill in example readings of a broken board</Button>}
          {component && can('boards.measure') && Object.keys(volts).length > 0 && <form className="mt-3 space-y-2" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
            <input aria-label="Note" placeholder="Note, for example what was replaced" className={inputClass} value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
            {save.error && <ErrorNotice error={save.error} />}
            <div className="flex gap-2"><Button type="submit" variant="primary" disabled={save.isPending}>Save with this unit</Button><Button onClick={() => { setReadings({}); setChosen(undefined); }}>Clear</Button></div>
          </form>}
        </section>
        {result.weakPoints.length > 0 && <section className="p-4">
          <h3 className="font-semibold">Known weak points there</h3>
          <p className="mt-1 text-sm text-muted">Found in the design by PCB TestKit, before anything broke.</p>
          <ul className="mt-3 space-y-3">{result.weakPoints.slice(0, 5).map((w) => (
            <li key={`${w.id}${w.title}`} className="flex gap-2"><span className="mt-1"><StatusIcon tone={w.severity === 'critical' ? 'error' : 'warning'} size={12} /></span><div><p>{w.title}{w.refs.length > 0 && <span className="text-muted"> ({w.refs.slice(0, 8).join(', ')})</span>}</p><p className="text-sm text-muted">{w.detail}</p></div></li>))}</ul>
        </section>}
        {component && <section className="p-4"><h3 className="mb-2 font-semibold">Life of this unit</h3>
          {records.length ? <History records={records} /> : <Notice tone="warning">There is no production test on file for serial number {serialNumber}.</Notice>}
          {can('files.write') && <AddResult machineId={file.machineId} />}</section>}
      </div>
    </div>
  );
}

/** From a fault to the part that causes it: where to measure on this board, and what the values mean. */
export function RepairView({ file, version, model }: { file: EngineeringFile; version: FileVersion; model?: string }) {
  const kit = useTestKit(file.machineId, file.id, version.version);
  const tests = useTests(file.machineId, file.componentId);
  return <Loaded query={kit}>{(k) => <Guide kit={k} file={file} version={version} model={model} records={tests.data?.records ?? []} serialNumber={tests.data?.serialNumber} />}</Loaded>;
}
