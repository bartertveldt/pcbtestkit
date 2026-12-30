import type { QueryClient } from '@tanstack/react-query';
import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useSyncExternalStore } from 'react';
import type { History, LiveUpdate, Machine, Operation, SystemInfo } from './types';

const HISTORY_MS = 5 * 60_000;
const SILENCE_MS = 25_000; // the server sends a heartbeat every 10 s

/** Applies one update to the cached data. Exported for tests. */
export function applyUpdate(client: QueryClient, update: LiveUpdate, refresh: (key: unknown[]) => void) {
  switch (update.type) {
    case 'link':
      client.setQueryData<SystemInfo>(['system'], (s) => s && { ...s, twin: update.link });
      refresh(['machine']);
      refresh(['machines']);
      break;
    case 'component': {
      const { machineId, componentId, status, telemetry, freshness } = update.component;
      client.setQueryData<Machine>(['machine', machineId], (m) =>
        m && { ...m, components: m.components.map((c) => (c.id === componentId ? { ...c, status, telemetry, freshness } : c)) });
      if (telemetry?.timestamp) {
        client.setQueryData<History>(['history', machineId, componentId], (h) => {
          if (!h) return h;
          const at = telemetry.timestamp!;
          const oldest = Date.parse(at) - HISTORY_MS;
          const next = { ...h };
          for (const [key, value] of Object.entries(telemetry.values)) {
            const samples = next[key] ?? [];
            const last = samples.at(-1);
            if (last && Date.parse(last.at) >= Date.parse(at)) continue;
            next[key] = [...samples.filter((s) => Date.parse(s.at) >= oldest), { at, value }];
          }
          return next;
        });
      }
      // Warnings, capabilities, firmware and configuration are derived by the server.
      if (update.structural) { refresh(['machine', machineId]); refresh(['machines']); }
      break;
    }
    case 'machine':
      refresh(['machine', update.machineId]);
      refresh(['machines']);
      refresh(['definition', update.machineId]);
      break;
    case 'files':
      refresh(['files', update.machineId]);
      refresh(['tests', update.machineId]);
      refresh(['diagnostics', update.machineId]);
      break;
    case 'operation': {
      const o = update.operation;
      const put = (list: Operation[] | undefined) => {
        if (!list) return list;
        return list.some((x) => x.id === o.id) ? list.map((x) => (x.id === o.id ? o : x)) : [o, ...list];
      };
      client.setQueriesData<Operation[]>({
        queryKey: ['operations', o.machineId],
        predicate: (q) => (!q.queryKey[2] || q.queryKey[2] === o.kind) && (!q.queryKey[3] || q.queryKey[3] === o.componentId),
      }, put);
      client.setQueryData<Machine>(['machine', o.machineId], (m) => m && {
        ...m,
        components: m.components.map((c) => c.id !== o.componentId ? c
          : { ...c, activeOperations: o.isActive ? put(c.activeOperations)! : c.activeOperations.filter((x) => x.id !== o.id) }),
      });
      if (!o.isActive) refresh(['machine', o.machineId]);
      break;
    }
  }
}

let connected = true;
const listeners = new Set<() => void>();
function setConnected(value: boolean) {
  if (connected === value) return;
  connected = value;
  listeners.forEach((l) => l());
}

/** Whether live updates arrive from the application server. */
export const useServerConnected = () =>
  useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => connected);

/** Keeps the cache current while the user is signed in. */
export function useLiveUpdates() {
  const client = useQueryClient();
  useEffect(() => {
    let source: EventSource | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let flush: ReturnType<typeof setTimeout> | undefined;
    let lastMessage = Date.now();
    let attempts = 0;
    const pending = new Map<string, unknown[]>();

    // Several devices often change together: ask the server once.
    const refresh = (key: unknown[]) => {
      pending.set(JSON.stringify(key), key);
      flush ??= setTimeout(() => {
        flush = undefined;
        const keys = [...pending.values()];
        pending.clear();
        keys.forEach((queryKey) => void client.invalidateQueries({ queryKey }));
      }, 400);
    };

    const open = () => {
      source = new EventSource('/api/v1/stream');
      const receive = (e: MessageEvent<string>) => {
        lastMessage = Date.now();
        attempts = 0;
        if (!connected) {
          setConnected(true);
          void client.invalidateQueries(); // what happened meanwhile is unknown
        }
        applyUpdate(client, JSON.parse(e.data) as LiveUpdate, refresh);
      };
      for (const type of ['link', 'component', 'machine', 'files', 'operation', 'heartbeat']) source.addEventListener(type, receive);
      source.onerror = () => reopen();
    };
    const reopen = () => {
      source?.close();
      setConnected(false);
      clearTimeout(retry);
      // An ended session shows up as 401 on this request and leads to the sign-in page.
      if (attempts > 0) void client.invalidateQueries({ queryKey: ['session'] });
      retry = setTimeout(open, Math.min(15_000, 1000 * 2 ** attempts++));
    };
    const watchdog = setInterval(() => { if (connected && Date.now() - lastMessage > SILENCE_MS) reopen(); }, 5000);

    open();
    return () => { source?.close(); clearTimeout(retry); clearTimeout(flush); clearInterval(watchdog); setConnected(true); };
  }, [client]);
}
