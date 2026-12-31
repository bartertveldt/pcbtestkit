import { queryOptions, useQuery } from '@tanstack/react-query';
import { get, machinePath, request } from './client';
import type * as T from './types';

// Data stays fresh through the event stream (live.ts), so nothing here polls.
export const useSystem = () => useQuery({ queryKey: ['system'], queryFn: () => get<T.SystemInfo>('/system') });
export const useMachines = (search: string) =>
  useQuery({ queryKey: ['machines', search], queryFn: () => get<T.MachineSummary[]>(`/machines${search ? `?search=${encodeURIComponent(search)}` : ''}`), placeholderData: (previous) => previous });
export const useMachine = (id: string) => useQuery({ queryKey: ['machine', id], queryFn: () => get<T.Machine>(machinePath(id)) });
export const useCapabilities = (id: string) => useQuery({ queryKey: ['machine', id, 'capabilities'], queryFn: () => get<T.CapabilityReport>(`${machinePath(id)}/capabilities`) });
export const useDiagnostics = (id: string, componentId: string) =>
  useQuery({ queryKey: ['machine', id, 'diagnostics', componentId], queryFn: () => get<T.Diagnostics>(`${machinePath(id, componentId)}/diagnostics`) });
// Below 'machine', so that a changed state or definition calculates them again.
export const useCriticality = (id: string, enabled: boolean) => useQuery({ queryKey: ['machine', id, 'criticality'], queryFn: () => get<T.Criticality[]>(`${machinePath(id)}/criticality`), enabled });
export const useWhatIf = (id: string, assumptions: T.WhatIf, enabled: boolean) =>
  useQuery({ queryKey: ['machine', id, 'what-if', assumptions], queryFn: () => request<T.WhatIfResult>('POST', `${machinePath(id)}/what-if`, assumptions), enabled, placeholderData: (previous) => previous });
// Forecasts move by the hour and are calculated anew each time, so an open page asks once a minute.
export const usePlan = (id: string) => useQuery({ queryKey: ['machine', id, 'maintenance'], queryFn: () => get<T.MaintenancePlan>(`${machinePath(id)}/maintenance`), refetchInterval: 60_000 });
export const useCondition = (id: string, componentId: string) =>
  useQuery({ queryKey: ['machine', id, 'condition', componentId], queryFn: () => get<T.Condition>(`${machinePath(id, componentId)}/condition`), refetchInterval: 60_000 });
export const useJobs = () => useQuery({ queryKey: ['machines', null, 'jobs'], queryFn: () => get<T.Job[]>('/maintenance'), refetchInterval: 60_000 });
export const useReleases = (enabled: boolean) => useQuery({ queryKey: ['releases'], queryFn: () => get<T.FirmwareRelease[]>('/firmware/releases'), staleTime: Infinity, enabled });
export const historyOf = (id: string, componentId: string) =>
  queryOptions({ queryKey: ['history', id, componentId], queryFn: () => get<T.History>(`${machinePath(id, componentId)}/telemetry?minutes=5`), staleTime: Infinity });
export const useHistory = (id: string, componentId: string) => useQuery(historyOf(id, componentId));
export const useOperations = (machineId: string, kind?: T.Operation['kind'], componentId?: string) =>
  useQuery({
    queryKey: ['operations', machineId, kind, componentId],
    queryFn: () => get<T.Operation[]>(`/operations?machineId=${encodeURIComponent(machineId)}${kind ? `&kind=${kind}` : ''}${componentId ? `&componentId=${encodeURIComponent(componentId)}` : ''}`),
  });
export const useDefinition = (id: string) => useQuery({ queryKey: ['definition', id], queryFn: () => get<T.Definition>(`${machinePath(id)}/definition`) });
export const useDefinitionVersions = (id: string) => useQuery({ queryKey: ['definition', id, 'versions'], queryFn: () => get<T.DefinitionVersion[]>(`${machinePath(id)}/definition/versions`) });
export const useScenarios = (enabled: boolean) => useQuery({ queryKey: ['scenarios'], queryFn: () => get<T.Scenario[]>('/simulation/scenarios'), staleTime: Infinity, enabled });
export const useAudit = (machineId?: string) => useQuery({ queryKey: ['audit', machineId], queryFn: () => get<T.AuditEntry[]>(`/audit?limit=200${machineId ? `&machineId=${encodeURIComponent(machineId)}` : ''}`), staleTime: 0 });
export const useUsers = () => useQuery({ queryKey: ['users'], queryFn: () => get<T.User[]>('/users') });
export const useFiles = (machineId: string, enabled = true) => useQuery({ queryKey: ['files', machineId], queryFn: () => get<T.EngineeringFile[]>(`${machinePath(machineId)}/files`), enabled });
export const useKicadPreview = (machineId: string, fileId: string, version: number) =>
  useQuery({ queryKey: ['preview', fileId, version], queryFn: () => get<T.KicadPreview>(`${machinePath(machineId)}/files/${fileId}/versions/${version}/preview/result.json`), staleTime: Infinity });
