import type {
  FootprintPreview,
  FootprintSummary,
  LibrariesResponse,
  SymbolPreview,
  SymbolSummary,
} from './libraryTypes';
import { AUTH_REQUIRED_EVENT } from './authApi';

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
    if (res.status === 401 && typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent(AUTH_REQUIRED_EVENT));
    }
    const err = data as { error?: { message?: string } } | null;
    throw new Error(err?.error?.message || `${res.status} ${res.statusText}`);
  }
  return data as T;
}

function libQuery(params: Record<string, string | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value != null && value !== '') search.set(key, value);
  }
  return search.toString();
}

export async function fetchLibraries(project: string, signal?: AbortSignal): Promise<LibrariesResponse> {
  return getJson<LibrariesResponse>(`/api/libraries?${libQuery({ project })}`, signal);
}

export async function fetchLibrarySymbols(
  project: string,
  library: string,
  signal?: AbortSignal,
): Promise<{ library: string; symbols: SymbolSummary[] }> {
  return getJson<{ library: string; symbols: SymbolSummary[] }>(
    `/api/libraries/symbols?${libQuery({ project, library })}`,
    signal,
  );
}

export async function fetchSymbolPreview(
  project: string,
  library: string,
  symbol: string,
  signal?: AbortSignal,
): Promise<SymbolPreview> {
  return getJson<SymbolPreview>(
    `/api/libraries/symbol?${libQuery({ project, library, symbol })}`,
    signal,
  );
}

export async function fetchLibraryFootprints(
  project: string,
  library: string,
  signal?: AbortSignal,
): Promise<{ library: string; footprints: FootprintSummary[] }> {
  return getJson(`/api/libraries/footprints?${libQuery({ project, library })}`, signal);
}

export async function fetchFootprintPreview(
  project: string,
  library: string,
  footprint: string,
  signal?: AbortSignal,
): Promise<FootprintPreview> {
  return getJson<FootprintPreview>(
    `/api/libraries/footprint?${libQuery({ project, library, footprint })}`,
    signal,
  );
}
