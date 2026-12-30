import { useQueryClient } from '@tanstack/react-query';
import { Factory, LogOut, Menu, Moon, ScrollText, Sun, Users } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router';
import { request } from '../api/client';
import { useLiveUpdates, useServerConnected } from '../api/live';
import { useMachines, useSystem } from '../api/queries';
import type { State } from '../ui/format';
import { machineState } from '../ui/format';
import { useSession, useTheme } from '../ui/hooks';
import { Ago } from '../ui/parts';
import { StatusIcon, StatusLabel } from '../ui/status';

const item = ({ isActive }: { isActive: boolean }) => `flex min-h-9 items-center gap-2.5 rounded px-2.5 py-1.5 ${isActive ? 'bg-accent-soft font-medium' : 'hover:bg-raised'}`;

function Connection() {
  const server = useServerConnected();
  const system = useSystem();
  const twin = system.data?.twin;
  const state: State = !server ? { tone: 'offline', label: 'No server connection' }
    : twin?.state === 'connected' ? { tone: 'ok', label: 'Live' }
    : twin?.state === 'connecting' ? { tone: 'busy', label: 'Connecting to twin backend' }
    : twin ? { tone: 'offline', label: 'Twin backend unavailable' } : { tone: 'unknown', label: 'Connecting' };
  return <StatusLabel state={state} className="text-sm" />;
}

function ConnectionBanner() {
  const server = useServerConnected();
  const twin = useSystem().data?.twin;
  if (server && twin?.state !== 'disconnected') return null;
  return (
    <div role="alert" className="border-b border-line bg-warn-soft px-4 py-2 md:px-6">
      {!server ? 'The connection to the server is lost. What you see may be out of date; it reconnects by itself.'
        : <>The twin backend has been unavailable since <Ago at={twin!.since} />. Last known values are shown and changes cannot be sent. It reconnects by itself.</>}
    </div>
  );
}

export function Shell() {
  useLiveUpdates();
  const { userName, role, can } = useSession();
  const machines = useMachines('');
  const client = useQueryClient();
  const [theme, toggleTheme] = useTheme();
  const [menu, setMenu] = useState(false);
  const { pathname } = useLocation();
  const [shownAt, setShownAt] = useState(pathname);
  if (shownAt !== pathname) { setShownAt(pathname); setMenu(false); }
  const signOut = async () => { await request('POST', '/auth/logout').catch(() => {}); client.clear(); client.setQueryData(['session'], null); };
  const link = (to: string, icon: ReactNode, label: string, end = false) => <NavLink to={to} end={end} className={item}>{icon}{label}</NavLink>;
  return (
    <div className="flex min-h-screen flex-col md:h-screen md:flex-row md:overflow-hidden">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-panel focus:p-2">Skip to content</a>
      <div className="flex shrink-0 flex-col border-b border-line bg-panel md:w-60 md:border-r md:border-b-0">
        <div className="flex min-h-14 items-center justify-between gap-2 px-4">
          <NavLink to="/" className="flex items-center gap-2.5 leading-tight font-semibold"><img src="/favicon.svg" alt="" width={26} height={26} />Machine Intelligence Platform</NavLink>
          <button type="button" className="rounded p-2 hover:bg-raised md:hidden" aria-expanded={menu} aria-controls="menu" aria-label="Menu" onClick={() => setMenu(!menu)}><Menu size={20} /></button>
        </div>
        <div id="menu" className={`${menu ? 'flex' : 'hidden'} min-h-0 flex-1 flex-col md:flex`}>
          <nav aria-label="Main" className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2 py-2">
            {link('/', <Factory size={16} className="text-muted" />, 'All machines', true)}
            <ul className="mb-2 ml-3 border-l border-line pl-2">
              {machines.data?.map((m) => <li key={m.id}><NavLink to={`/machines/${m.id}`} className={item}><StatusIcon tone={m.freshness.stale ? 'unknown' : machineState(m).tone} size={12} /><span className="truncate">{m.name}</span></NavLink></li>)}
            </ul>
            {can('audit.read') && link('/audit', <ScrollText size={16} className="text-muted" />, 'Audit log')}
            {can('users.manage') && link('/users', <Users size={16} className="text-muted" />, 'Users')}
          </nav>
          <div className="border-t border-line px-4 py-3">
            <Connection />
            <div className="mt-2 flex items-center justify-between">
              <div className="min-w-0"><p className="truncate font-medium">{userName}</p><p className="text-sm text-muted">{role[0]!.toUpperCase() + role.slice(1)}</p></div>
              <div className="flex">
                <button type="button" onClick={toggleTheme} aria-label={theme === 'dark' ? 'Use the light theme' : 'Use the dark theme'} className="rounded p-2 text-muted hover:bg-raised">{theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}</button>
                <button type="button" onClick={() => void signOut()} aria-label="Sign out" className="rounded p-2 text-muted hover:bg-raised"><LogOut size={17} /></button>
              </div>
            </div>
          </div>
        </div>
      </div>
      <main id="main" className="min-w-0 flex-1 md:overflow-y-auto"><ConnectionBanner /><Outlet /></main>
    </div>
  );
}
