import { createContext, useContext, useEffect, useState } from 'react';
import type { Session } from '../api/types';

export function useNow(intervalMs = 5000, active = true) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(timer);
  }, [intervalMs, active]);
  return now;
}

export const SessionContext = createContext<Session | null>(null);
/** What the user may do. The server decides again on every request; this only avoids offering what it will refuse. */
export function useSession() {
  const session = useContext(SessionContext)!;
  return { ...session, can: (permission: string) => session.permissions.includes(permission) };
}

export type Theme = 'light' | 'dark';
export function useTheme() {
  const [theme, setTheme] = useState<Theme>(() => document.documentElement.dataset.theme as Theme);
  return [theme, () => {
    const next: Theme = theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    localStorage.setItem('mip-theme', next);
    setTheme(next);
  }] as const;
}
export function initTheme() {
  const saved = localStorage.getItem('mip-theme');
  document.documentElement.dataset.theme = saved === 'light' || saved === 'dark' ? saved : matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
}
