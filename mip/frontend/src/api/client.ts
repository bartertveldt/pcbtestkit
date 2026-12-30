import type { Issue } from './types';

export class ApiError extends Error {
  constructor(readonly status: number, message: string, readonly issues: Issue[] = []) { super(message); }
}

let onUnauthorized = () => {};
export function setUnauthorizedHandler(handler: () => void) { onUnauthorized = handler; }

/** A File or Blob is sent as it is, anything else as JSON. */
export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      // The API refuses changes without this header: it cannot be sent by a page of another origin.
      headers: { 'X-MIP-Request': '1', ...(body === undefined ? {} : { 'Content-Type': body instanceof Blob ? 'application/octet-stream' : 'application/json' }) },
      body: body === undefined || body instanceof Blob ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'The server cannot be reached.');
  }
  if (response.status === 401 && path !== '/auth/login') onUnauthorized();
  if (!response.ok) {
    const problem = (await response.json().catch(() => null)) as { title?: string; detail?: string; issues?: Issue[] | null } | null;
    const fallback = { 401: 'Your session has ended. Sign in again.', 403: 'You do not have permission for this.', 429: 'Too many attempts. Wait a minute.' }[response.status];
    throw new ApiError(response.status, problem?.detail ?? fallback ?? problem?.title ?? `The server answered with status ${response.status}.`, problem?.issues ?? []);
  }
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const get = <T,>(path: string) => request<T>('GET', path);
export const contentUrl = (machineId: string, fileId: string, version: number) => `/api/v1${machinePath(machineId)}/files/${fileId}/versions/${version}/content`;
export const previewUrl = (machineId: string, fileId: string, version: number, part: string) => `/api/v1${machinePath(machineId)}/files/${fileId}/versions/${version}/preview/${part}`;
export const machinePath = (machineId: string, componentId?: string) =>
  `/machines/${encodeURIComponent(machineId)}${componentId ? `/components/${encodeURIComponent(componentId)}` : ''}`;
