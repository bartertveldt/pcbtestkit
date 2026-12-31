import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { lazy, StrictMode, Suspense } from 'react';
import { createRoot } from 'react-dom/client';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router';
import { ApiError, get, setUnauthorizedHandler } from './api/client';
import type { Session } from './api/types';
import { Login } from './app/Login';
import { Shell } from './app/Shell';
import './index.css';
import { AuditPage } from './pages/AuditPage';
import { CapabilitiesPage } from './pages/CapabilitiesPage';
import { ComponentsPage } from './pages/ComponentsPage';
import { DefinitionPage } from './pages/DefinitionPage';
import { FilesPage } from './pages/FilesPage';
import { FirmwarePage } from './pages/FirmwarePage';
import { FleetPage } from './pages/FleetPage';
import { MachineLayout } from './pages/MachineLayout';
import { MaintenancePage } from './pages/MaintenancePage';
import { MonitoringPage } from './pages/MonitoringPage';
import { OverviewPage } from './pages/OverviewPage';
import { SimulationPage } from './pages/SimulationPage';
import { UsersPage } from './pages/UsersPage';
import { initTheme, SessionContext } from './ui/hooks';
import { ErrorNotice } from './ui/parts';

const ExplorePage = lazy(() => import('./pages/ExplorePage'));
const FilePage = lazy(() => import('./pages/FilePage'));
const TopologyPage = lazy(() => import('./pages/TopologyPage'));

initTheme();
const client = new QueryClient({
  defaultOptions: { queries: { staleTime: 30_000, retry: (count, error) => count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500) } },
});
setUnauthorizedHandler(() => client.setQueryData(['session'], null));

function App() {
  const session = useQuery({
    queryKey: ['session'],
    queryFn: () => get<Session>('/auth/session').catch((e: unknown) => { if (e instanceof ApiError && e.status === 401) return null; throw e; }),
    staleTime: Infinity,
  });
  if (session.data === undefined) return session.error ? <div className="mx-auto max-w-lg p-8"><ErrorNotice error={session.error} retry={() => void session.refetch()} /></div> : null;
  if (session.data === null) return <Login />;
  return (
    <SessionContext value={session.data}>
      <Suspense fallback={<p className="p-6 text-muted">Loading…</p>}>
        <Routes>
          <Route element={<Shell />}>
            <Route index element={<FleetPage />} />
            <Route path="machines/:machineId" element={<MachineLayout />}>
              <Route index element={<OverviewPage />} />
              <Route path="explore" element={<ExplorePage />} />
              <Route path="topology" element={<TopologyPage />} />
              <Route path="components/:componentId?" element={<ComponentsPage />} />
              <Route path="monitoring" element={<MonitoringPage />} />
              <Route path="maintenance" element={<MaintenancePage />} />
              <Route path="capabilities" element={<CapabilitiesPage />} />
              <Route path="firmware" element={<FirmwarePage />} />
              <Route path="files" element={<FilesPage />} />
              <Route path="files/:fileId" element={<FilePage />} />
              <Route path="definition" element={<DefinitionPage />} />
              <Route path="simulation" element={<SimulationPage />} />
            </Route>
            <Route path="audit" element={<AuditPage />} />
            <Route path="users" element={<UsersPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Route>
        </Routes>
      </Suspense>
    </SessionContext>
  );
}

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={client}><BrowserRouter><App /></BrowserRouter></QueryClientProvider></StrictMode>,
);
