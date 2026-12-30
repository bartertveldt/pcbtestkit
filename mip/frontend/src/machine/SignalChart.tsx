import { useId, useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import type { Signal } from '../api/types';
import { formatClock, formatNumber } from '../ui/format';

const HEIGHT = 120, PAD = { top: 8, right: 10, bottom: 20, left: 46 };

/** A round step that gives three to five ticks. */
export function ticks(min: number, max: number) {
  const span = max - min || 1;
  const power = 10 ** Math.floor(Math.log10(span / 3));
  const step = [1, 2, 5, 10].map((f) => f * power).find((s) => span / s <= 5) ?? span;
  const result: number[] = [];
  for (let t = Math.ceil(min / step) * step; t <= max + step * 1e-6; t += step) result.push(Number(t.toPrecision(12)));
  return result;
}

export function scale(values: number[], signal: Signal): [number, number] {
  // A threshold is drawn once the values come near it; before that it would flatten the line.
  let low = Math.min(...values), high = Math.max(...values);
  const slack = Math.max(Math.abs(signal.nominal) * 0.15, (high - low) * 0.2, 0.5);
  low -= slack; high += slack;
  for (const limit of [signal.warnAbove, signal.errorAbove]) if (limit !== undefined && high >= limit - slack * 2) high = Math.max(high, limit + slack / 2);
  return [Math.min(...values) >= 0 ? Math.max(0, low) : low, high];
}

export function SignalChart({ signal, samples, current }: { signal: Signal; samples: { at: string; value: number }[]; current?: number }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(360);
  const [picked, setPicked] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const titleId = useId();
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(200, entry!.contentRect.width)));
    observer.observe(box.current!);
    return () => observer.disconnect();
  }, []);

  const last = samples.at(-1);
  const value = current ?? last?.value;
  const level = value === undefined ? null : signal.errorAbove !== undefined && value > signal.errorAbove ? 'error' : signal.warnAbove !== undefined && value > signal.warnAbove ? 'warning' : null;
  const limits = [['Warning', signal.warnAbove], ['Error', signal.errorAbove]].filter((l): l is [string, number] => l[1] !== undefined);

  let plot = null;
  if (samples.length > 1) {
    const [min, max] = scale(samples.map((s) => s.value), signal);
    const start = Date.parse(samples[0]!.at), end = Date.parse(last!.at);
    const x = (at: string) => PAD.left + ((Date.parse(at) - start) / (end - start || 1)) * (width - PAD.left - PAD.right);
    const y = (v: number) => PAD.top + (1 - (v - min) / (max - min || 1)) * (HEIGHT - PAD.top - PAD.bottom);
    const shown = picked === null ? null : samples[Math.min(picked, samples.length - 1)]!;
    const pick = (e: PointerEvent<SVGSVGElement>) => {
      const at = e.clientX - e.currentTarget.getBoundingClientRect().left;
      let best = 0;
      samples.forEach((s, i) => { if (Math.abs(x(s.at) - at) < Math.abs(x(samples[best]!.at) - at)) best = i; });
      setPicked(best);
    };
    const move = (e: KeyboardEvent) => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (!step) return;
      e.preventDefault();
      setPicked((p) => Math.max(0, Math.min(samples.length - 1, (p ?? samples.length - 1) + step)));
    };
    plot = (
      <>
        <svg width={width} height={HEIGHT} role="img" aria-labelledby={titleId} tabIndex={0} onPointerMove={pick} onPointerLeave={() => setPicked(null)} onKeyDown={move} onBlur={() => setPicked(null)} className="block touch-pan-y">
          {ticks(min, max).map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--line)" />
              <text x={PAD.left - 6} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--muted)">{formatNumber(t)}</text>
            </g>
          ))}
          {limits.filter(([, v]) => v <= max).map(([name, v]) => (
            <g key={name}>
              <line x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} stroke="var(--muted)" strokeWidth="1.5" strokeDasharray="6 4" />
            </g>
          ))}
          <polyline points={samples.map((s) => `${x(s.at).toFixed(1)},${y(s.value).toFixed(1)}`).join(' ')} fill="none" stroke="var(--series)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
          {/* Above the line, with a halo, so that a line crossing a limit does not strike its name through. */}
          {limits.filter(([, v]) => v <= max).map(([name, v]) => (
            <text key={name} x={PAD.left + 4} y={y(v) - 4} fontSize="11" fill="var(--muted)" stroke="var(--panel)" strokeWidth="4" paintOrder="stroke">{name} {formatNumber(v)}</text>
          ))}
          <circle cx={x(last!.at)} cy={y(last!.value)} r="4" fill="var(--series)" stroke="var(--panel)" strokeWidth="2" />
          <text x={PAD.left} y={HEIGHT - 4} fontSize="11" fill="var(--muted)">{formatClock(start)}</text>
          <text x={width - PAD.right} y={HEIGHT - 4} fontSize="11" fill="var(--muted)" textAnchor="end">{formatClock(end)}</text>
          {shown && <g><line x1={x(shown.at)} x2={x(shown.at)} y1={PAD.top} y2={HEIGHT - PAD.bottom} stroke="var(--line-strong)" /><circle cx={x(shown.at)} cy={y(shown.value)} r="4" fill="var(--series)" stroke="var(--panel)" strokeWidth="2" /></g>}
        </svg>
        {shown && (
          <div role="status" className="pointer-events-none absolute top-1 rounded border border-line-strong bg-panel px-2 py-1 text-sm whitespace-nowrap shadow"
            style={x(shown.at) < width / 2 ? { left: x(shown.at) + 10 } : { right: width - x(shown.at) + 10 }}>
            <strong>{formatNumber(shown.value)} {signal.unit}</strong> <span className="text-muted">{formatClock(shown.at)}</span>
          </div>
        )}
      </>
    );
  }

  return (
    <figure className="min-w-0">
      <figcaption className="mb-1 flex items-baseline justify-between gap-2">
        <span id={titleId}>{signal.name}</span>
        <span className="flex items-baseline gap-2">
          {level && <span className={`text-sm ${level === 'error' ? 'text-error' : 'text-warn'}`}>Above {level} limit</span>}
          <span className="text-lg font-semibold tabular-nums">{value === undefined ? '–' : formatNumber(value)} <span className="text-sm font-normal text-muted">{signal.unit}</span></span>
        </span>
      </figcaption>
      <div ref={box} className="relative" style={{ minHeight: HEIGHT }}>
        {table ? (
          <div className="overflow-y-auto" style={{ height: HEIGHT }} tabIndex={0}>
            <table className="w-full text-sm">
              <thead><tr className="text-left text-muted"><th className="font-medium">Time</th><th className="text-right font-medium">{signal.unit}</th></tr></thead>
              <tbody>{[...samples].reverse().map((s) => <tr key={s.at}><td>{formatClock(s.at)}</td><td className="text-right">{formatNumber(s.value)}</td></tr>)}</tbody>
            </table>
          </div>
        ) : plot ?? <p className="pt-10 text-center text-sm text-muted">The chart starts with the next measurements</p>}
      </div>
      <div className="mt-1 flex justify-between gap-2 text-xs text-muted">
        <span>{limits.length ? limits.map(([n, v], i) => `${i ? n.toLowerCase() : n} > ${formatNumber(v)}`).join(', ') : 'No limits defined'}</span>
        <button type="button" className="underline underline-offset-2" aria-pressed={table} onClick={() => setTable(!table)}>{table ? 'Chart' : 'Table'}</button>
      </div>
    </figure>
  );
}
