import { AUTH_REQUIRED_EVENT } from './authApi';
import type {
  GitHubAvailableRepo,
  GitHubStatus,
  GitHubSyncResult,
  GitHubTestResult,
} from './types';

async function parse<T>(res: Response): Promise<T> {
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
    if (res.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
    }
    const err = data as { error?: { message?: string } } | null;
    throw new Error(err?.error?.message || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

function repoPath(folder: string, suffix = ''): string {
  const encoded = folder
    .split('/')
    .map((part) => encodeURIComponent(part))
    .join('/');
  return `/api/github/repos/${encoded}${suffix}`;
}

export async function fetchGitHubStatus(signal?: AbortSignal): Promise<GitHubStatus> {
  const res = await fetch('/api/github/status', { signal, headers: { Accept: 'application/json' } });
  return parse<GitHubStatus>(res);
}

export async function setGitHubToken(token: string): Promise<GitHubStatus> {
  const res = await fetch('/api/github/token', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ token }),
  });
  const data = await parse<{ ok: boolean; status: GitHubStatus }>(res);
  return data.status;
}

export async function clearGitHubToken(): Promise<GitHubStatus> {
  const res = await fetch('/api/github/token', {
    method: 'DELETE',
    headers: { Accept: 'application/json' },
  });
  const data = await parse<{ ok: boolean; status: GitHubStatus }>(res);
  return data.status;
}

export async function setGitHubApp(
  appId: string,
  installationId: string,
  privateKey?: string,
): Promise<GitHubStatus> {
  const payload: { appId: string; installationId: string; privateKey?: string } = {
    appId,
    installationId,
  };
  if (privateKey) payload.privateKey = privateKey;
  const res = await fetch('/api/github/app', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await parse<{ ok: boolean; status: GitHubStatus }>(res);
  return data.status;
}

export async function clearGitHubApp(): Promise<GitHubStatus> {
  const res = await fetch('/api/github/app', {
    method: 'DELETE',
    headers: { Accept: 'application/json' },
  });
  const data = await parse<{ ok: boolean; status: GitHubStatus }>(res);
  return data.status;
}

export async function fetchAvailableGitHubRepos(signal?: AbortSignal): Promise<GitHubAvailableRepo[]> {
  const res = await fetch('/api/github/available-repos', {
    signal,
    headers: { Accept: 'application/json' },
  });
  const data = await parse<{ repos: GitHubAvailableRepo[]; total: number }>(res);
  return data.repos || [];
}

export async function testGitHubConnection(): Promise<GitHubTestResult> {
  const res = await fetch('/api/github/test', {
    method: 'POST',
    headers: { Accept: 'application/json' },
  });
  return parse<GitHubTestResult>(res);
}

export async function syncAllGitHub(): Promise<GitHubSyncResult> {
  const res = await fetch('/api/github/sync', {
    method: 'POST',
    headers: { Accept: 'application/json' },
  });
  return parse<GitHubSyncResult>(res);
}

export async function syncGitHubRepo(folder: string): Promise<GitHubSyncResult> {
  const res = await fetch(repoPath(folder, '/sync'), {
    method: 'POST',
    headers: { Accept: 'application/json' },
  });
  return parse<GitHubSyncResult>(res);
}

export async function setGitHubRepoAutoSync(folder: string, autoSync: boolean): Promise<GitHubStatus> {
  const res = await fetch(repoPath(folder), {
    method: 'PATCH',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ autoSync }),
  });
  const data = await parse<{ ok: boolean; repo: GitHubSyncResult['repo'] }>(res);
  const status = await fetchGitHubStatus();
  return status;
}
