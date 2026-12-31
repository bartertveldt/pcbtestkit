import { Link } from 'react-router';
import type { CapabilityReport, Machine, MaintenancePlan, WhatIfResult } from '../api/types';
import { inDays, losses, round } from '../maintenance/words';
import { formatDay } from '../ui/format';
import { ErrorNotice, Loaded } from '../ui/parts';
import { StatusIcon } from '../ui/status';
import { DAY_MS } from './lenses';
import { Result } from './WhatIfPanel';

export const LOOK_AHEAD_DAYS = 60;

/** The machine on a later day, if nobody does anything: the forecasts, put into the capability rules. */
export function AheadPanel({ machine, plan, report, days, onDays, query, onSelect }: {
  machine: Machine; plan: { data?: MaintenancePlan; error: unknown; refetch: () => unknown }; report?: CapabilityReport; days: number; onDays: (d: number) => void; query: { data?: WhatIfResult; error: unknown }; onSelect: (id: string) => void;
}) {
  const names = new Map(machine.components.map((c) => [c.id, c.name]));
  return (
    <Loaded query={plan}>{(p) => {
      const now = Date.parse(p.at);
      const events = p.jobs.flatMap((j) => [
        ...(j.sign?.warning ? [{ key: `${j.id}w`, at: j.sign.warning.expected, tone: 'warning' as const, id: j.componentId, text: `${j.sign.name} passes ${round(j.sign.warning.limit)} ${j.sign.unit}`, effects: losses(j.atWarning, report) }] : []),
        ...(j.sign?.error ? [{ key: `${j.id}e`, at: j.sign.error.expected, tone: 'error' as const, id: j.componentId, text: 'Trips', effects: losses(j.atFailure, report) }] : []),
        ...(j.hours ? [{ key: j.id, at: j.before, tone: 'busy' as const, id: j.componentId, text: `${j.work}: the running hours are up`, effects: [] }] : []),
      ]).filter((e) => Date.parse(e.at) <= now + LOOK_AHEAD_DAYS * DAY_MS).sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
      const dayOf = (at: string) => Math.max(0, Math.ceil((Date.parse(at) - now) / DAY_MS));
      return <>
        <div className="border-b border-line px-4 py-3">
          <label htmlFor="ahead" className="flex items-baseline justify-between"><span className="text-sm font-medium">If nobody does anything</span><span className="text-lg font-semibold">{days === 0 ? 'Today' : formatDay(now + days * DAY_MS)}</span></label>
          <input id="ahead" type="range" min={0} max={LOOK_AHEAD_DAYS} value={days} onChange={(e) => onDays(e.target.valueAsNumber)} aria-valuetext={days === 0 ? 'Today' : `In ${days} days`} className="w-full accent-accent" />
          <div className="flex justify-between text-sm text-muted"><span>Today</span>{days > 0 && <button type="button" className="text-accent hover:underline" onClick={() => onDays(0)}>Back to today</button>}<span>In {LOOK_AHEAD_DAYS} days</span></div>
        </div>
        {query.error ? <div className="p-4"><ErrorNotice error={query.error} /></div> : query.data && <Result result={query.data} names={names} title={days === 0 ? 'The machine can do this today' : `On ${formatDay(now + days * DAY_MS)} the machine can do this`} />}
        <section className="p-4"><h3 className="mb-2 font-semibold">What is coming</h3>
          {events.length === 0 ? <p className="text-muted">Nothing is foreseen in the next {LOOK_AHEAD_DAYS} days.</p> : <ol className="space-y-1">{events.map((e) => (
            <li key={e.key}><button type="button" onClick={() => { onDays(dayOf(e.at)); onSelect(e.id); }} className={`-mx-2 flex w-[calc(100%+1rem)] gap-2.5 rounded px-2 py-1.5 text-left hover:bg-raised ${days >= dayOf(e.at) ? '' : 'opacity-70'}`}>
              <span className="mt-0.5">{e.tone === 'busy' ? <span className="block h-3 w-3 rounded-full border-2 border-accent" /> : <StatusIcon tone={e.tone} />}</span>
              <span><strong className="font-semibold">{formatDay(e.at)}</strong> <span className="text-muted">{inDays(e.at, now)}</span><span className="block">{names.get(e.id)}: {e.text}</span>{e.effects.map((x) => <span key={x} className="block text-sm text-muted">{x}</span>)}</span></button></li>))}</ol>}
          <p className="mt-3"><Link to={`/machines/${machine.summary.id}/maintenance`} className="text-accent hover:underline">Plan the work</Link></p>
          <p className="mt-3 text-sm text-muted">A calculation: the trends of the last weeks, continued. Dates are the most likely ones.{p.simulatedHistory && ' The past weeks are simulated.'}</p>
        </section>
      </>;
    }}</Loaded>
  );
}
