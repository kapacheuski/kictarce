import type { AuthMe, AuthRole, AuthUser } from './types';

export const AUTH_REQUIRED_EVENT = 'kictarce:auth-required';

function notifyAuthRequired(): void {
  if (typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
  }
}

async function parseResponse<T>(res: Response, opts: { isLogin?: boolean } = {}): Promise<T> {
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
    if (res.status === 401 && !opts.isLogin) notifyAuthRequired();
    const err = data as { error?: { message?: string } } | null;
    throw new Error(err?.error?.message || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

export async function fetchAuthMe(signal?: AbortSignal): Promise<AuthMe> {
  const res = await fetch('/api/auth/me', { signal, headers: { Accept: 'application/json' } });
  return parseResponse<AuthMe>(res);
}

export async function loginRequest(
  username: string,
  password: string,
): Promise<{ ok: boolean; user: AuthUser }> {
  const res = await fetch('/api/auth/login', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  return parseResponse<{ ok: boolean; user: AuthUser }>(res, { isLogin: true });
}

export async function setupRequest(
  username: string,
  password: string,
): Promise<{ ok: boolean; user: AuthUser }> {
  const res = await fetch('/api/auth/setup', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
  return parseResponse<{ ok: boolean; user: AuthUser }>(res, { isLogin: true });
}

export async function logoutRequest(): Promise<void> {
  const res = await fetch('/api/auth/logout', {
    method: 'POST',
    headers: { Accept: 'application/json' },
  });
  await parseResponse<{ ok: boolean }>(res);
}

export async function changePasswordRequest(
  currentPassword: string,
  newPassword: string,
): Promise<{ ok: boolean; user: AuthUser }> {
  const res = await fetch('/api/auth/password', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify({ currentPassword, newPassword }),
  });
  return parseResponse<{ ok: boolean; user: AuthUser }>(res);
}

export async function fetchUsers(): Promise<AuthUser[]> {
  const res = await fetch('/api/auth/users', { headers: { Accept: 'application/json' } });
  const data = await parseResponse<{ users: AuthUser[] }>(res);
  return data.users || [];
}

export async function createUserRequest(payload: {
  username: string;
  password: string;
  role: AuthRole;
  displayName?: string;
}): Promise<AuthUser> {
  const res = await fetch('/api/auth/users', {
    method: 'POST',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await parseResponse<{ ok: boolean; user: AuthUser }>(res);
  return data.user;
}

export async function updateUserRequest(
  userId: number,
  payload: {
    displayName?: string;
    role?: AuthRole;
    disabled?: boolean;
    password?: string;
  },
): Promise<AuthUser> {
  const res = await fetch(`/api/auth/users/${userId}`, {
    method: 'PATCH',
    headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await parseResponse<{ ok: boolean; user: AuthUser }>(res);
  return data.user;
}

export async function deleteUserRequest(userId: number): Promise<void> {
  const res = await fetch(`/api/auth/users/${userId}`, {
    method: 'DELETE',
    headers: { Accept: 'application/json' },
  });
  await parseResponse<{ ok: boolean }>(res);
}
