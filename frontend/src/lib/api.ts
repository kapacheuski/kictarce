import type {
  BoardModelsResponse,
  BomResponse,
  ImportInfo,
  ImportResult,
  LinkMap,
  PcbScene,
  ProjectDetail,
  ProjectListResponse,
  SchematicScene,
  StackupResponse,
} from './types';
import { AUTH_REQUIRED_EVENT } from './authApi';

function notifyAuthRequired(res: Response): void {
  if (res.status === 401 && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
  }
}

export function projectApiPath(projectId: string, suffix = ''): string {
  const encoded = projectId
    .split('/')
    .map((part) => encodeURIComponent(part))
    .join('/');
  return `/api/projects/${encoded}${suffix}`;
}

async function getJson<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { signal, headers: { Accept: 'application/json' } });
  let data: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    notifyAuthRequired(res);
    const err = data as { error?: { message?: string } } | null;
    throw new Error(err?.error?.message || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

export async function fetchProjects(signal?: AbortSignal): Promise<ProjectDetail[]> {
  const data = await getJson<ProjectListResponse>('/api/projects', signal);
  return data.projects || [];
}

export async function fetchProject(projectId: string, signal?: AbortSignal): Promise<ProjectDetail> {
  return getJson<ProjectDetail>(projectApiPath(projectId), signal);
}

export async function fetchSchematicScene(
  projectId: string,
  sheetId?: string | null,
  file?: string | null,
  signal?: AbortSignal,
): Promise<SchematicScene> {
  const params = new URLSearchParams();
  if (sheetId) params.set('sheet', sheetId);
  const target = file || 'schematic';
  const qs = params.toString();
  return getJson<SchematicScene>(
    projectApiPath(projectId, `/scenes/${encodeURIComponent(target)}${qs ? `?${qs}` : ''}`),
    signal,
  );
}

export async function fetchPcbScene(projectId: string, signal?: AbortSignal): Promise<PcbScene> {
  return getJson<PcbScene>(projectApiPath(projectId, '/scenes/pcb'), signal);
}

export async function fetchBoardModels(projectId: string, signal?: AbortSignal): Promise<BoardModelsResponse> {
  return getJson<BoardModelsResponse>(projectApiPath(projectId, '/-/models3d'), signal);
}

export async function fetchLinkMap(projectId: string, signal?: AbortSignal): Promise<LinkMap> {
  return getJson<LinkMap>(projectApiPath(projectId, '/link-map'), signal);
}

export async function fetchBom(projectId: string, signal?: AbortSignal): Promise<BomResponse> {
  return getJson<BomResponse>(projectApiPath(projectId, '/bom'), signal);
}

export async function fetchStackup(projectId: string, signal?: AbortSignal): Promise<StackupResponse> {
  return getJson<StackupResponse>(projectApiPath(projectId, '/stackup'), signal);
}

async function readJsonResponse<T>(res: Response): Promise<T> {
  let data: unknown = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    notifyAuthRequired(res);
    const err = data as { error?: { message?: string } } | null;
    throw new Error(err?.error?.message || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

export async function fetchImportInfo(signal?: AbortSignal): Promise<ImportInfo> {
  return getJson<ImportInfo>('/api/projects/import/info', signal);
}

export async function importGitProject(payload: {
  url: string;
  branch?: string;
  folder?: string;
}): Promise<ImportResult> {
  const res = await fetch('/api/projects/import/git', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return readJsonResponse<ImportResult>(res);
}

export async function uploadProjectZip(file: File, folder?: string): Promise<ImportResult> {
  const params = new URLSearchParams({ filename: file.name });
  if (folder && folder.trim()) params.set('folder', folder.trim());
  const res = await fetch(`/api/projects/import/upload?${params.toString()}`, {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/octet-stream' },
    body: file,
  });
  return readJsonResponse<ImportResult>(res);
}
