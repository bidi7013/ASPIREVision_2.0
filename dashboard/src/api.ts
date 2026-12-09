import type { ConfigListItem, ConfigView, EventRow, Health, Job, PersonRow, RunDetail, RunRow, VideoEntry } from './types';

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

const OFFLINE = 'Cannot reach the ASPIRE-Vision server. Start it with: python scripts/serve.py';

// The API refuses writes without this header; browsers cannot add it to
// cross-origin requests, so other websites cannot drive the local API.
const CLIENT_HEADER = { 'X-Aspire-Client': 'dashboard' };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { ...init, headers: { ...CLIENT_HEADER, ...init?.headers } });
  } catch {
    throw new ApiError(0, OFFLINE);
  }
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === 'string') message = body.detail;
      else if (Array.isArray(body.detail)) {
        message = body.detail.map((d: { loc?: string[]; msg: string }) => `${d.loc?.slice(1).join('.') ?? ''}: ${d.msg}`).join('; ');
      }
    } catch {
      // keep the status text
    }
    if (res.status === 502 || res.status === 504) message = OFFLINE;
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

const send = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

const enc = encodeURIComponent;

export interface ConfigBody {
  video: string;
  base?: string | null;
  conf: number;
  tracker: ConfigView['tracker'];
  people: ConfigView['people'];
  lines: ConfigView['lines'];
  zones: ConfigView['zones'];
}

export const api = {
  health: () => request<Health>('/api/health'),
  videos: () => request<VideoEntry[]>('/api/videos'),
  uploadVideo: (form: FormData) => request<VideoEntry>('/api/videos', { method: 'POST', body: form }),
  registerVideo: (name: string, form: Record<string, string>) =>
    request<VideoEntry>(`/api/videos/${enc(name)}/register`, send('POST', form)),
  frameUrl: (name: string) => `/api/videos/${enc(name)}/frame`,
  configs: () => request<ConfigListItem[]>('/api/configs'),
  config: (name: string) => request<ConfigView>(`/api/configs/${enc(name)}`),
  draft: (video: string, base?: string | null) =>
    request<ConfigView>(`/api/configs/draft?video=${enc(video)}${base ? `&base=${enc(base)}` : ''}`),
  saveConfig: (name: string, body: ConfigBody) => request<ConfigView>(`/api/configs/${enc(name)}`, send('PUT', body)),
  startRun: (config: string, device: string, saveVideo: boolean) =>
    request<Job>('/api/runs', send('POST', { config, device, save_video: saveVideo })),
  jobs: () => request<Job[]>('/api/jobs'),
  cancelJob: (id: string) => request<Job>(`/api/jobs/${id}/cancel`, { method: 'POST' }),
  runs: () => request<RunRow[]>('/api/runs'),
  run: (id: string) => request<RunDetail>(`/api/runs/${enc(id)}`),
  people: (id: string) => request<PersonRow[]>(`/api/runs/${enc(id)}/people`),
  events: (id: string) => request<EventRow[]>(`/api/runs/${enc(id)}/events`),
  occupancy: (id: string) => request<Record<string, number[]>>(`/api/runs/${enc(id)}/occupancy`),
  fileUrl: (id: string, name: string, download = false) => `/api/runs/${enc(id)}/files/${name}${download ? '?download=true' : ''}`,
  evaluate: (id: string, file: File, tolSec?: number) => {
    const form = new FormData();
    form.append('labels', file);
    if (tolSec) form.append('tol_sec', String(tolSec));
    return request<unknown>(`/api/runs/${enc(id)}/evaluation`, { method: 'POST', body: form });
  },
};
