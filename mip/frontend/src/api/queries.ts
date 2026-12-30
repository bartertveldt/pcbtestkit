import { useQuery } from '@tanstack/react-query';
import { get, machinePath } from './client';
import type * as T from './types';

// Data stays fresh through the event stream (live.ts), so nothing here polls.
export const useSystem = () => useQuery({ queryKey: ['system'], queryFn: () => get<T.SystemInfo>('/system') });
export const useMachines = (search: string) =>
  useQuery({ queryKey: ['machines', search], queryFn: () => get<T.MachineSummary[]>(`/machines${search ? `?search=${encodeURIComponent(search)}` : ''}`), placeholderData: (previous) => previous });
export const useMachine = (id: string) => useQuery({ queryKey: ['machine', id], queryFn: () => get<T.Machine>(machinePath(id)) });
export const useCapabilities = (id: string) => useQuery({ queryKey: ['machine', id, 'capabilities'], queryFn: () => get<T.CapabilityReport>(`${machinePath(id)}/capabilities`) });
export const useDiagnostics = (id: string, componentId: string) =>
  useQuery({ queryKey: ['machine', id, 'diagnostics', componentId], queryFn: () => get<T.Diagnostics>(`${machinePath(id, componentId)}/diagnostics`) });
export const useHistory = (id: string, componentId: string) =>
  useQuery({ queryKey: ['history', id, componentId], queryFn: () => get<T.History>(`${machinePath(id, componentId)}/telemetry?minutes=5`), staleTime: Infinity });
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
export const useTestKit = (machineId: string, fileId: string, version: number) =>
  useQuery({ queryKey: ['test-kit', fileId, version], queryFn: () => get<T.TestKit>(`${machinePath(machineId)}/files/${fileId}/versions/${version}/preview/test-kit.json`), staleTime: Infinity });
export const useTests = (machineId: string, componentId?: string) =>
  useQuery({ queryKey: ['tests', machineId, componentId], queryFn: () => get<{ serialNumber: string; records: T.TestRecord[] }>(`${machinePath(machineId)}/components/${componentId}/test-records`), enabled: !!componentId });
