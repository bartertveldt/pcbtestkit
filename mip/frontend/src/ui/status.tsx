import type { Freshness } from '../api/types';
import { formatAgo, staleReasons, type State, type Tone } from './format';
import { useNow } from './hooks';

const colours: Record<Tone, string> = { ok: 'text-ok', warning: 'text-warn', error: 'text-error', offline: 'text-muted', unknown: 'text-muted', busy: 'text-busy' };

/** Every state has its own shape, so none depends on colour alone. */
export function StatusIcon({ tone, size = 14 }: { tone: Tone; size?: number }) {
  const shape = {
    ok: <circle cx="8" cy="8" r="5.5" fill="currentColor" />,
    warning: <path d="M8 1.8 15 14H1Z" fill="currentColor" />,
    error: <rect x="2" y="2" width="12" height="12" rx="1.5" fill="currentColor" />,
    offline: <g fill="none" stroke="currentColor" strokeWidth="1.8"><circle cx="8" cy="8" r="5.6" /><path d="M4 12 12 4" /></g>,
    unknown: <circle cx="8" cy="8" r="5.6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeDasharray="2.4 2" />,
    busy: <g fill="none" strokeWidth="2.2"><circle cx="8" cy="8" r="5.4" stroke="currentColor" opacity=".3" /><path d="M8 2.6A5.4 5.4 0 0 1 13.4 8" stroke="currentColor" strokeLinecap="round" /></g>,
  }[tone];
  return <svg viewBox="0 0 16 16" width={size} height={size} aria-hidden className={`shrink-0 ${colours[tone]} ${tone === 'busy' ? 'animate-spin' : ''}`}>{shape}</svg>;
}

export function StatusLabel({ state, className = '' }: { state: State; className?: string }) {
  return <span className={`inline-flex items-center gap-1.5 whitespace-nowrap ${className}`}><StatusIcon tone={state.tone} />{state.label}</span>;
}

/** Says when a value is the last known one instead of the current one. */
export function StaleNote({ freshness, className = '' }: { freshness: Freshness; className?: string }) {
  const now = useNow(5000, freshness.stale);
  if (!freshness.stale) return null;
  return (
    <span className={`text-sm text-warn ${className}`}>
      {freshness.lastReportAt ? `Last known, ${formatAgo(freshness.lastReportAt, now)}` : 'No data'}: {staleReasons[freshness.reason ?? 'no-recent-report']}
    </span>
  );
}

export function SimulatedTag() {
  return <span title="This is a simulation, not a physical device." className="rounded-sm border border-dashed border-line-strong px-1.5 text-xs whitespace-nowrap text-muted">Simulated</span>;
}
