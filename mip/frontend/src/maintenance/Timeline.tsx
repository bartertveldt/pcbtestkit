import type { Job, MaintenancePlan } from '../api/types';
import { formatDay } from '../ui/format';
import { StatusIcon } from '../ui/status';
import { daysTo, inDays, urgency } from './words';

/** Every job on one line of time: when it may become necessary at the earliest, when most likely, and when the part trips. */
export function Timeline({ plan, selected, onSelect }: { plan: MaintenancePlan; selected?: string; onSelect: (id: string) => void }) {
  const now = Date.parse(plan.at);
  const marks = (j: Job) => [j.before, j.sign?.warning?.expected, j.sign?.warning?.latest, j.sign?.error?.expected].filter((d) => d !== undefined).map((d) => daysTo(d, now));
  const span = Math.min(120, Math.max(28, ...plan.jobs.flatMap(marks).map((d) => d * 1.08)));
  const left = (at: string) => `${Math.max(0, Math.min(100, (daysTo(at, now) / span) * 100))}%`;
  const inside = (at?: string): at is string => at !== undefined && daysTo(at, now) <= span;
  const step = [7, 14, 28].find((s) => span / s <= 6) ?? 28;
  const weeks = Array.from({ length: Math.floor(span / step) + 1 }, (_, i) => i * step);
  const row = 'grid grid-cols-1 md:grid-cols-[17rem_minmax(0,1fr)] md:gap-4';
  return (
    <div className="min-w-0">
      <div className={`${row} px-4 pt-3 text-xs text-muted max-md:hidden`} aria-hidden><span /><div className="relative mr-6 h-4">{weeks.map((d) => <span key={d} className={`absolute whitespace-nowrap ${d ? '-translate-x-1/2' : ''}`} style={{ left: `${(d / span) * 100}%` }}>{d === 0 ? 'Today' : formatDay(now + d * 86_400_000)}</span>)}</div></div>
      <ul>{plan.jobs.map((j) => {
        const s = j.sign, from = s?.warning?.earliest ?? j.before, until = s?.warning ? s.warning.latest ?? s.warning.expected : j.before;
        return (
          <li key={j.id}>
            <button type="button" aria-pressed={j.id === selected} onClick={() => onSelect(j.id)} className={`${row} w-full items-center px-4 py-2 text-left hover:bg-raised ${j.id === selected ? 'bg-accent-soft hover:bg-accent-soft' : ''}`}>
              <span className="min-w-0"><span className="flex items-center gap-2 font-medium"><StatusIcon tone={urgency[j.urgency].tone} size={12} /><span className="sr-only">{urgency[j.urgency].label}: </span>{j.componentName}</span>
                <span className="block text-sm text-muted">{j.work}, before {formatDay(j.before)} ({inDays(j.before, now)})</span></span>
              <span className="relative mr-6 block h-9" aria-hidden>
                {weeks.map((d) => <span key={d} className="absolute inset-y-0 border-l border-line" style={{ left: `${(d / span) * 100}%` }} />)}
                {plan.stops.map((stop) => inside(stop.before) && <span key={stop.before} className={`absolute inset-y-0 border-l-2 ${stop.jobs.includes(j.id) ? 'border-accent' : 'border-transparent'}`} style={{ left: left(stop.before) }} />)}
                <span className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-line-strong" style={{ left: 0, width: left(inside(s?.error?.expected) ? s!.error!.expected : until) }} />
                {s?.warning && <span className="absolute top-1/2 h-3 -translate-y-1/2 rounded-full bg-warn opacity-35" style={{ left: left(from), width: `calc(${left(until)} - ${left(from)})`, minWidth: 6 }} />}
                {inside(s?.warning?.expected) && <span className="absolute top-1/2 -translate-1/2" style={{ left: left(s!.warning!.expected) }}><StatusIcon tone="warning" /></span>}
                {inside(s?.error?.expected) && <span className="absolute top-1/2 -translate-1/2" style={{ left: left(s!.error!.expected) }}><StatusIcon tone="error" size={12} /></span>}
                {j.hours && <span className="absolute top-1/2 h-3 w-3 -translate-1/2 rounded-full border-2 border-accent bg-panel" style={{ left: left(j.before) }} />}
              </span>
            </button>
          </li>);
      })}</ul>
      <p className="flex flex-wrap gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-xs text-muted" aria-hidden>
        <span className="inline-flex items-center gap-1.5"><StatusIcon tone="warning" size={11} />Warning limit expected; the band is the likely range</span>
        <span className="inline-flex items-center gap-1.5"><StatusIcon tone="error" size={10} />Trips</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2 border-accent" />Running hours are up</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-3 border-l-2 border-accent" />Suggested stop</span>
      </p>
    </div>
  );
}
