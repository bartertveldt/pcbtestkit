import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import type { Condition, SignalCondition } from '../api/types';
import { ticks } from '../machine/SignalChart';
import { formatDay, formatNumber } from '../ui/format';
import { StatusIcon } from '../ui/status';
import { round } from './words';

const PAD = { top: 12, right: 14, bottom: 22, left: 46 }, DAY_MS = 86_400_000;

/** Weeks behind, weeks ahead: what was measured, where it is going, and how sure that is. */
export function ConditionChart({ condition, data, height = 240 }: { condition: Condition; data: SignalCondition; height?: number }) {
  const { signal, points, forecast: f } = data;
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const [picked, setPicked] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const id = useId();
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry!.contentRect.width)));
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);
  if (points.length < 2) return <div ref={box} className="flex items-center text-muted" style={{ height }}>The chart starts after the first two half days of running.</div>;

  const now = Date.parse(condition.at), start = Date.parse(points[0]!.at);
  const crossings = [f.warning, f.error].filter((c) => c !== undefined);
  const last = crossings.at(-1);
  const ahead = f.trend === 'rising' ? Math.min(f.horizonDays, last ? (Date.parse(last.expected) - now) / DAY_MS * 1.15 + 3 : 21) : 0;
  const end = now + Math.max(ahead * DAY_MS, (now - start) * 0.03);
  const limits = ([['Warning', signal.warnAbove], ['Error', signal.errorAbove]] as const).filter((l): l is ['Warning' | 'Error', number] => l[1] !== undefined);
  const values = points.map((p) => p.value);
  const spread = Math.max(Math.max(...values) - Math.min(...values), Math.abs(signal.nominal) * 0.08, 0.5);
  const top = Math.max(Math.max(...values) + spread * 0.25, last ? last.limit + spread * 0.2 : 0);
  const high = Math.max(top, ...limits.filter(([, v]) => v <= top).map(([, v]) => v + spread * 0.2));   // room for the limit's name
  const low = Math.max(0, Math.min(...values) - spread * 0.25);
  const x = (t: number) => PAD.left + ((t - start) / (end - start)) * (width - PAD.left - PAD.right);
  const y = (v: number) => PAD.top + (1 - (v - low) / (high - low)) * (height - PAD.top - PAD.bottom);
  const work = condition.done.filter((d) => Date.parse(d.record.at) >= start && (d.record.serialNumber !== undefined || d.record.signals.includes(signal.key)));
  // Work done interrupts the line: the values before and after it are not one development.
  const pieces: typeof points[] = [];
  const cuts = work.map((w) => Date.parse(w.record.at));
  points.forEach((p, i) => {
    const before = points[i - 1];
    if (!before || cuts.some((c) => c > Date.parse(before.at) && c <= Date.parse(p.at)) || Date.parse(p.at) - Date.parse(before.at) > 2 * DAY_MS) pieces.push([]);
    pieces.at(-1)!.push(p);
  });
  const at = (days: number, line: { level: number; perDay: number }) => `${x(now + days * DAY_MS).toFixed(1)},${y(line.level + line.perDay * days).toFixed(1)}`;
  const step = Math.max(1, Math.ceil((end - start) / DAY_MS / Math.max(2, Math.floor(width / 90)) / 7) * 7);
  const dates: number[] = [];
  for (let t = now; t >= start; t -= step * DAY_MS) dates.unshift(t);
  for (let t = now + step * DAY_MS; t <= end; t += step * DAY_MS) dates.push(t);

  // The pointer reads measured points and, right of today, days of the forecast.
  const future = f.line ? Array.from({ length: Math.floor(ahead) }, (_, i) => i + 1) : [];
  const stops = [...points.map((p) => ({ t: Date.parse(p.at), value: p.value, text: 'measured' })),
    ...future.map((d) => ({ t: now + d * DAY_MS, value: f.line!.level + f.line!.perDay * d, text: `expected, ${round(f.flattest!.level + f.flattest!.perDay * d)} to ${round(f.steepest!.level + f.steepest!.perDay * d)}` }))].filter((s) => s.value <= high);
  const shown = picked === null ? null : stops[Math.min(picked, stops.length - 1)]!;
  const pick = (e: PointerEvent<SVGSVGElement>) => {
    const px = e.clientX - e.currentTarget.getBoundingClientRect().left;
    setPicked(stops.reduce((best, s, i) => (Math.abs(x(s.t) - px) < Math.abs(x(stops[best]!.t) - px) ? i : best), 0));
  };
  const move = (e: KeyboardEvent) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!by) return;
    e.preventDefault();
    setPicked((p) => Math.max(0, Math.min(stops.length - 1, (p ?? points.length - 1) + by)));
  };
  return (
    <figure className="min-w-0">
      <figcaption className="mb-1 flex flex-wrap items-baseline justify-between gap-x-4">
        <span id={id} className="font-medium">{signal.name} <span className="font-normal text-muted">({signal.unit})</span></span>
        {f.trend === 'rising' && <span className="flex flex-wrap gap-x-3 text-xs text-muted">
          <span className="inline-flex items-center gap-1.5"><svg width="18" height="8" aria-hidden><line x1="0" x2="18" y1="4" y2="4" stroke="var(--series)" strokeWidth="2" /></svg>Measured</span>
          <span className="inline-flex items-center gap-1.5"><svg width="18" height="8" aria-hidden><rect width="18" height="8" fill="var(--series)" opacity=".18" /><line x1="0" x2="18" y1="4" y2="4" stroke="var(--series)" strokeWidth="2" strokeDasharray="2 3" /></svg>Expected, with its range</span></span>}
      </figcaption>
      <div ref={box} className="relative" style={{ minHeight: height }}>
        {table ? <div className="overflow-y-auto" style={{ height }} tabIndex={0}><table className="w-full text-sm"><thead><tr className="text-left text-muted"><th className="font-medium">Day</th><th className="text-right font-medium">{signal.unit}</th><th className="pl-3 font-medium" /></tr></thead>
          <tbody>{[...stops].reverse().map((s) => <tr key={s.t}><td>{formatDay(s.t)}</td><td className="text-right">{round(s.value)}</td><td className="pl-3 text-muted">{s.text}</td></tr>)}</tbody></table></div> : (
          <svg width={width} height={height} role="img" aria-labelledby={id} tabIndex={0} onPointerMove={pick} onPointerLeave={() => setPicked(null)} onKeyDown={move} onBlur={() => setPicked(null)} className="block touch-pan-y">
            <clipPath id={`${id}c`}><rect x={PAD.left} y={PAD.top} width={width - PAD.left - PAD.right} height={height - PAD.top - PAD.bottom} /></clipPath>
            {ticks(low, high).map((t) => <g key={t}><line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--line)" /><text x={PAD.left - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{formatNumber(t)}</text></g>)}
            {dates.map((t) => <text key={t} x={x(t)} y={height - 5} fontSize="11" fill="var(--muted)" textAnchor={x(t) > width - 40 ? 'end' : x(t) < PAD.left + 20 ? 'start' : 'middle'}>{t === now ? 'Today' : formatDay(t)}</text>)}
            {limits.filter(([, v]) => v <= high).map(([name, v]) => <line key={name} x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="6 4" />)}
            <line x1={x(now)} x2={x(now)} y1={PAD.top} y2={height - PAD.bottom} stroke="var(--line-strong)" />
            {work.map((w) => <g key={w.record.id}><title>{`${formatDay(w.record.at)}: ${w.record.work}`}</title><line x1={x(Date.parse(w.record.at))} x2={x(Date.parse(w.record.at))} y1={PAD.top} y2={height - PAD.bottom} stroke="var(--ok)" strokeWidth="1.5" /></g>)}
            <g clipPath={`url(#${id}c)`}>
              {f.line && <>
                <polygon points={[at(0, f.steepest!), at(ahead, f.steepest!), at(ahead, f.flattest!), at(0, f.flattest!)].join(' ')} fill="var(--series)" opacity=".18" />
                <polyline points={`${at(0, f.line)} ${at(ahead, f.line)}`} stroke="var(--series)" strokeWidth="2" strokeDasharray="2 4" fill="none" />
              </>}
              {pieces.map((p) => <polyline key={p[0]!.at} points={p.map((s) => `${x(Date.parse(s.at)).toFixed(1)},${y(s.value).toFixed(1)}`).join(' ')} fill="none" stroke="var(--series)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />)}
            </g>
            {/* Just after work there is no line yet, only a level: the one everybody wants to see. */}
            {pieces.length > 1 && now - Date.parse(pieces.at(-1)![0]!.at) < 3 * DAY_MS && [pieces.at(-1)!.at(-1)!].map((p) => <g key={p.at}>
              <circle cx={x(Date.parse(p.at))} cy={y(p.value)} r="5" fill="var(--series)" stroke="var(--panel)" strokeWidth="2" />
              <text x={x(Date.parse(p.at)) - 10} y={y(p.value) + 4} fontSize="12" fontWeight="600" textAnchor="end" fill="var(--ink)" stroke="var(--panel)" strokeWidth="4" paintOrder="stroke">Now {round(p.value)} {signal.unit}</text></g>)}
            {limits.filter(([, v]) => v <= high).map(([name, v]) => <text key={name} x={PAD.left + 4} y={y(v) - 5} fontSize="11" fill="var(--muted)" stroke="var(--panel)" strokeWidth="4" paintOrder="stroke">{name} {formatNumber(v)}</text>)}
            {crossings.map((c) => { const cx = x(Date.parse(c.expected)); return cx > width - PAD.right ? null : <g key={c.severity}>
              <circle cx={cx} cy={y(c.limit)} r="5" fill={c.severity === 'warning' ? 'var(--warn)' : 'var(--error)'} stroke="var(--panel)" strokeWidth="2" />
              <text x={cx - 9} y={y(c.limit) - 6} fontSize="12" fontWeight="600" textAnchor="end" fill="var(--ink)" stroke="var(--panel)" strokeWidth="4" paintOrder="stroke">{formatDay(c.expected)}</text></g>; })}
            {shown && <g><line x1={x(shown.t)} x2={x(shown.t)} y1={PAD.top} y2={height - PAD.bottom} stroke="var(--line-strong)" /><circle cx={x(shown.t)} cy={y(shown.value)} r="4" fill="var(--series)" stroke="var(--panel)" strokeWidth="2" /></g>}
          </svg>)}
        {shown && !table && <div role="status" className="pointer-events-none absolute bottom-7 rounded border border-line-strong bg-panel px-2 py-1 text-sm whitespace-nowrap shadow" style={x(shown.t) < width / 2 ? { left: x(shown.t) + 10 } : { right: width - x(shown.t) + 10 }}>
          <strong>{round(shown.value)} {signal.unit}</strong> <span className="text-muted">{formatDay(shown.t)}, {shown.text}</span></div>}
      </div>
      <div className="mt-1 flex flex-wrap justify-between gap-x-4 text-xs text-muted">
        <span className="flex flex-wrap items-center gap-x-3">{condition.simulatedUntil && Date.parse(condition.simulatedUntil) > start && <span>History before {formatDay(condition.simulatedUntil)} is simulated</span>}{work.length > 0 && <span className="inline-flex items-center gap-1"><StatusIcon tone="ok" size={9} />Green line: work done</span>}</span>
        <button type="button" className="underline underline-offset-2" aria-pressed={table} onClick={() => setTable(!table)}>{table ? 'Chart' : 'Table'}</button>
      </div>
    </figure>
  );
}
