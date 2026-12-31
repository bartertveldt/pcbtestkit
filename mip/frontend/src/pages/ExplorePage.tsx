import { useQueries } from '@tanstack/react-query';
import { ArrowLeft } from 'lucide-react';
import { useMemo, useState, type ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router';
import { Color } from 'three';
import { contentUrl } from '../api/client';
import { historyOf, useCapabilities, useCriticality, useFiles, usePlan, useWhatIf } from '../api/queries';
import type { Component } from '../api/types';
import { extension } from '../cad/files';
import { ModelView } from '../cad/ModelView';
import { linkParts, pickPart, type Part, type PartLink } from '../cad/parts';
import { AheadPanel, LOOK_AHEAD_DAYS } from '../explore/AheadPanel';
import { aheadLook, aheadOf, assumedIds, criticalLook, DAY_MS, firmwareLook, lenses, loadLook, loadOf, nothing, question, rank, stateLook, valuesAt, whatIfLook, withCondition, withFirmware, type Lens, type Look } from '../explore/lenses';
import { WhatIfPanel } from '../explore/WhatIfPanel';
import { ComponentDetail, FirmwareAdvice } from '../machine/ComponentDetail';
import { formatClock } from '../ui/format';
import { useNow, useSession, useTheme } from '../ui/hooks';
import { Button, Loaded } from '../ui/parts';
import { StatusIcon } from '../ui/status';
import { useMachineContext } from './MachineLayout';

/** Reading a larger model takes a while, so it waits for a click. */
const OPEN_BELOW = 40 * 1024 * 1024;
const LOOK_BACK_S = 300;
const variables = { ok: '--ok', warning: '--warn', error: '--error', offline: '--muted', unknown: '--muted', busy: '--busy', accent: '--accent', plain: '--line-strong' } as const;

const about: Record<Lens, string> = {
  state: 'Click a part for its data and everything you can do with it.',
  load: 'How close every part is to its own warning limit. 100% is the limit.',
  firmware: 'Where newer firmware is available, and where something blocks it.',
  critical: 'What stops when one part of a healthy machine fails. The strongest colour stops the most.',
  ahead: '',
  'what-if': '',
};

function Row({ component: c, look, colour, selected, onSelect, children }: { component: Component; look: Look; colour: string; selected: boolean; onSelect: () => void; children?: ReactNode }) {
  return (
    <li className={`border-b border-line px-4 py-2 ${selected ? 'bg-accent-soft' : ''}`}>
      <button type="button" aria-pressed={selected} onClick={onSelect} className="flex w-full items-baseline gap-2 text-left"><span aria-hidden className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: colour }} /><span className="min-w-0 flex-1 font-medium">{c.name}</span><span className="text-right text-sm">{look.text}</span></button>
      {children && <div className="pl-4.5 text-sm text-muted">{children}</div>}
    </li>
  );
}

export default function ExplorePage() {
  const machine = useMachineContext();
  const { summary, components } = machine;
  const { can } = useSession();
  const [theme] = useTheme();
  const [params, setParams] = useSearchParams();
  const lens = (params.get('lens') ?? 'state') in lenses ? (params.get('lens') ?? 'state') as Lens : 'state';
  const selected = components.find((c) => c.id === params.get('component'));
  // Someone who comes from a component with "What if it fails?" (or "… is repaired?") gets the answer, not a form.
  const [assumptions, setAssumptions] = useState(() => (lens === 'what-if' && selected ? withCondition(nothing, selected.id, question(selected)) : nothing));
  const [ago, setAgo] = useState(0);
  const [days, setDays] = useState(() => Math.max(0, Math.min(LOOK_AHEAD_DAYS, Math.round(Number(params.get('day'))) || 0)));
  const [parts, setParts] = useState<Part[]>([]);
  const [chosenView, setChosenView] = useState<'model' | 'list'>();
  const go = (next: { lens?: Lens; component?: string | null }) => {
    const component = next.component === undefined ? selected?.id : next.component;
    setParams({ ...((next.lens ?? lens) === 'state' ? {} : { lens: next.lens ?? lens }), ...(component ? { component } : {}) }, { replace: true });
  };

  const files = useFiles(summary.id, can('files.read'));
  const model = files.data?.findLast((f) => f.kind === 'model' && !f.componentId);
  const version = model?.versions.at(-1);
  const view = !model ? 'list' : chosenView ?? (version!.size <= OPEN_BELOW ? 'model' : 'list');

  const capabilities = useCapabilities(summary.id);
  const criticality = useCriticality(summary.id, lens === 'critical');
  const whatIf = useWhatIf(summary.id, assumptions, lens === 'what-if');
  const plan = usePlan(summary.id);
  const jobs = plan.data?.jobs ?? [], today = plan.data ? Date.parse(plan.data.at) : 0;
  const later = useWhatIf(summary.id, aheadOf(jobs, today + days * DAY_MS), lens === 'ahead' && plan.data !== undefined);
  const now = useNow(2000, lens === 'load');
  const measuring = components.filter((c) => c.signals.length > 0);
  const histories = useQueries({ queries: measuring.map((c) => ({ ...historyOf(summary.id, c.id), enabled: lens === 'load' })) });
  const moment = now - ago * 1000;
  const loads = new Map(measuring.map((c, i) => [c.id, loadOf(c, ago > 0 ? valuesAt(histories[i]!.data ?? {}, moment) : c.freshness.stale || c.status.connectivity !== 'online' ? {} : c.telemetry?.values ?? {})]));
  const functions = capabilities.data?.machine.filter((c) => c.configured.available) ?? [];
  const functionName = (id: string) => capabilities.data?.machine.find((c) => c.id === id)?.name ?? id;
  const names = new Map(components.map((c) => [c.id, c.name]));

  const lookOf = (c: Component): Look => {
    switch (lens) {
      case 'load': return loadLook(loads.get(c.id));
      case 'firmware': return firmwareLook(c);
      case 'critical': return criticalLook(criticality.data?.find((x) => x.componentId === c.id), functions.length);
      case 'ahead': return aheadLook(c.id, jobs, days, today, later.data);
      case 'what-if': return whatIfLook(c.id, assumptions, assumedIds(assumptions).length ? whatIf.data : undefined);
      default: return stateLook(c);
    }
  };
  const looks = new Map(components.map((c) => [c.id, lookOf(c)]));
  const lookKey = JSON.stringify([...looks]);
  const colours = useMemo(() => {
    const style = getComputedStyle(document.documentElement);
    const colour = (name: string) => new Color(style.getPropertyValue(name).trim());
    return new Map((JSON.parse(lookKey) as [string, Look][]).map(([id, l]) => [id, `#${(l.share !== undefined
      ? colour('--line-strong').lerp(colour('--accent'), Math.min(1, l.share)) : colour(variables[l.tone ?? 'plain'])).getHexString()}`]));
  }, [lookKey, theme]);

  // The model needs parts, the lenses speak of components.
  const nameKey = components.map((c) => `${c.id}\n${c.name}`).join('\n');
  const links = useMemo(() => (model ? linkParts(parts, model.partLinks, components) : new Map<string, PartLink>()), [parts, model?.partLinks, nameKey]);
  const byPath = useMemo(() => new Map(parts.map((p) => [p.path, p])), [parts]);
  const pathOf = (id?: string) => [...links].find(([, l]) => l.componentId === id)?.[0];
  // In the state lens a part that is fine keeps the colour it has in the CAD system.
  const tint = useMemo(() => new Map([...links].filter(([, l]) => lens !== 'state' || (JSON.parse(lookKey) as [string, Look][]).find(([id]) => id === l.componentId)?.[1].tone !== 'ok')
    .map(([path, l]) => [path, colours.get(l.componentId)!])), [links, colours, lens, lookKey]);
  const labels = useMemo(() => {
    const seen = new Set<string>();
    const all = new Map(JSON.parse(lookKey) as [string, Look][]);
    const weight = (id: string) => ({ error: 3, warning: 2, busy: 2, accent: 1.5, ok: 1.5 } as Record<string, number>)[all.get(id)!.tone ?? ''] ?? all.get(id)!.share ?? 0;
    return new Map([...links].filter(([, l]) => all.get(l.componentId)?.label && !seen.has(l.componentId) && seen.add(l.componentId)).sort(([, a], [, b]) => weight(b.componentId) - weight(a.componentId))
      .map(([path, l]) => [path, `${names.get(l.componentId)}: ${all.get(l.componentId)!.text}`]));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [links, lookKey]);
  const linked = new Set([...links.values()].map((l) => l.componentId));
  const missing = view === 'model' && parts.length > 0 ? components.filter((c) => !linked.has(c.id)) : [];

  const select = (id: string | undefined) => go({ component: id && id !== selected?.id ? id : null });
  const row = (c: Component, children?: ReactNode) => <Row key={c.id} component={c} look={looks.get(c.id)!} colour={colours.get(c.id)!} selected={c.id === selected?.id} onSelect={() => select(c.id)}>{children}</Row>;
  const attention = components.filter((c) => looks.get(c.id)!.tone !== 'ok');
  const firmwareOrder = { compatible: 0, incompatible: 1, 'up-to-date': 2, 'no-release': 3 };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div role="group" aria-label="Look at" className="flex flex-wrap rounded border border-line-strong bg-panel">{(Object.keys(lenses) as Lens[]).map((l) => (
          <button key={l} type="button" aria-pressed={l === lens} onClick={() => go({ lens: l })} className={`px-3 py-1.5 not-first:border-l not-first:border-line ${l === lens ? 'bg-accent-soft font-semibold' : 'text-muted hover:text-ink'}`}>{lenses[l]}</button>))}</div>
        {model && <div role="group" aria-label="Show as" className="ml-auto flex rounded border border-line-strong bg-panel text-sm">{(['model', 'list'] as const).map((v) => (
          <button key={v} type="button" aria-pressed={v === view} onClick={() => setChosenView(v)} className={`px-2.5 py-1 not-first:border-l not-first:border-line ${v === view ? 'bg-accent-soft font-semibold' : 'text-muted hover:text-ink'}`}>{v === 'model' ? '3D model' : 'Cards'}</button>))}</div>}
      </div>
      <div className="grid rounded border border-line bg-panel lg:h-[calc(100vh-12.5rem)] lg:min-h-[32rem] lg:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="flex min-w-0 flex-col border-line max-lg:border-b lg:min-h-0 lg:border-r">
          {view === 'model' ? <div className="h-[55vh] min-h-0 lg:h-auto lg:flex-1">
            <ModelView url={contentUrl(summary.id, model!.id, version!.version)} format={extension(version!.fileName)} label={`3D model of ${summary.name}, coloured by: ${lenses[lens]}. The same is in the list.`}
              onParts={setParts} onPick={(p) => select(p && links.get(pickPart(p, byPath, links))?.componentId)} selected={pathOf(selected?.id)} tint={tint} xray={lens !== 'state'} labels={labels} />
          </div> : (
            <div className="space-y-3 overflow-y-auto p-4">
              {!model && files.isSuccess && <p className="text-muted">This machine has no 3D model yet. {can('files.write') ? <>Add a STEP file under <Link to={`/machines/${summary.id}/files`} className="text-accent hover:underline">CAD &amp; files</Link> to see all this on the machine itself.</> : 'An engineer can add one.'}</p>}
              <ul aria-label="Components" className="grid gap-2" style={{ gridTemplateColumns: 'repeat(auto-fill, minmax(min(15rem, 100%), 1fr))' }}>{components.map((c) => (
                <li key={c.id}><button type="button" aria-pressed={c.id === selected?.id} onClick={() => select(c.id)} style={{ borderLeftColor: colours.get(c.id) }} className={`h-full w-full rounded border border-l-8 border-line px-3 py-2 text-left hover:bg-raised ${c.id === selected?.id ? 'ring-2 ring-accent' : ''}`}><span className="block font-medium">{c.name}</span><span className="text-sm text-muted">{looks.get(c.id)!.text}</span></button></li>))}</ul>
            </div>)}
          {missing.length > 0 && <p className="border-t border-line px-4 py-2 text-sm text-muted">Not in the 3D model: {missing.map((c, i) => <span key={c.id}>{i > 0 && ', '}<button type="button" className="text-accent hover:underline" onClick={() => select(c.id)}>{c.name}</button></span>)}.{can('files.write') && <> <Link to={`/machines/${summary.id}/files/${model!.id}`} className="text-accent hover:underline">Link their parts</Link></>}</p>}
        </div>
        <div className="min-w-0 lg:min-h-0 lg:overflow-y-auto">
          {lens === 'state' && selected ? <>
            <div className="border-b border-line px-2 py-1.5"><Button variant="quiet" onClick={() => go({ component: null })}><ArrowLeft size={14} aria-hidden />Whole machine</Button></div>
            <ComponentDetail key={selected.id} component={selected} machine={machine} />
          </> : lens === 'what-if' ? <WhatIfPanel machine={machine} selected={selected} assumptions={assumptions} onChange={setAssumptions} query={whatIf} />
          : lens === 'ahead' ? <AheadPanel machine={machine} plan={plan} report={capabilities.data} days={days} onDays={setDays} query={later} onSelect={(id) => go({ component: id })} /> : <>
            <p className="border-b border-line px-4 py-3 text-sm text-muted">{about[lens]}</p>
            {lens === 'state' && (attention.length === 0 ? <p className="flex items-center gap-2 p-4"><StatusIcon tone="ok" />All components work within their limits.</p>
              : <ul aria-label="Needs attention">{attention.map((c) => row(c, c.status.errors.map((e) => <p key={e.code}>{e.message}</p>)))}</ul>)}
            {lens === 'load' && <>
              <div className="border-b border-line px-4 py-3">
                <label className="flex justify-between text-sm font-medium" htmlFor="ago"><span>Look back</span><span className="tabular-nums">{ago === 0 ? 'Now' : formatClock(moment)}</span></label>
                <input id="ago" type="range" min={-LOOK_BACK_S} max={0} step={5} value={-ago} onChange={(e) => setAgo(-e.target.valueAsNumber)} aria-valuetext={ago === 0 ? 'Now' : `${ago} seconds ago`} className="w-full accent-accent" />
                <div className="flex justify-between text-sm text-muted"><span>5 min ago</span>{ago > 0 && <button type="button" className="text-accent hover:underline" onClick={() => setAgo(0)}>Back to now</button>}<span>Now</span></div>
              </div>
              <ul aria-label="Load">{[...components].sort((a, b) => (loads.get(b.id)?.share ?? -1) - (loads.get(a.id)?.share ?? -1)).map((c) => { const l = loads.get(c.id); return row(c, l && <>{l.signal.name}; warning above {l.signal.warnAbove ?? l.signal.errorAbove} {l.signal.unit}</>); })}</ul>
            </>}
            {lens === 'firmware' && <ul aria-label="Firmware">{[...components].sort((a, b) => firmwareOrder[a.firmware.assessment.status] - firmwareOrder[b.firmware.assessment.status]).map((c) => {
              const { status, release } = c.firmware.assessment;
              return row(c, <>Runs {c.firmware.reportedVersion ?? 'an unknown version'}. <FirmwareAdvice component={c} />{status === 'compatible' && <Button variant="quiet" className="-ml-3" onClick={() => { setAssumptions(withFirmware(nothing, c.id, release!.version)); go({ lens: 'what-if', component: c.id }); }}>What would it change?</Button>}</>);
            })}</ul>}
            {lens === 'critical' && <Loaded query={criticality}>{(list) => <ul aria-label="Critical parts">{rank(list).map((k) => {
              const c = components.find((x) => x.id === k.componentId);
              return c && row(c, <>
                {k.lost.length > 0 && <p>Stops: {k.lost.map(functionName).join(', ')}</p>}
                {k.reduced.map((r) => <p key={r.id}>{functionName(r.id)} falls to {Math.round((r.to / r.from) * 100)}%</p>)}
                {k.stopped.length > 0 && <p>Takes along: {k.stopped.map((id) => names.get(id)).join(', ')}</p>}
                <Button variant="quiet" className="-ml-3" onClick={() => { setAssumptions(withCondition(nothing, c.id, 'fails')); go({ lens: 'what-if', component: c.id }); }}>Play it through</Button>
              </>);
            })}</ul>}</Loaded>}
          </>}
        </div>
      </div>
    </div>
  );
}
