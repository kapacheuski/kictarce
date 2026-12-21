import type {
  ComponentInfo,
  FootprintUsers,
  CatalogLibrary,
  CatalogResponse,
  ChecksResponse,
  LibraryFileError,
  ModelFile,
  ModelInfo,
  ModelListing,
  SearchResponse,
  SearchResult,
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

// --- Library catalog (all accessible libraries) ---------------------------

export function fetchCatalog(signal?: AbortSignal): Promise<CatalogResponse> {
  return getJson<CatalogResponse>('/api/catalog', signal);
}

export function fetchCatalogSymbols(
  lib: string,
  signal?: AbortSignal,
): Promise<{ library: CatalogLibrary; symbols: SymbolSummary[]; errors: LibraryFileError[] }> {
  return getJson(`/api/catalog/symbols?${libQuery({ lib })}`, signal);
}

export function fetchCatalogSymbol(lib: string, name: string, signal?: AbortSignal): Promise<SymbolPreview> {
  return getJson<SymbolPreview>(`/api/catalog/symbol?${libQuery({ lib, name })}`, signal);
}

export function fetchCatalogFootprints(
  lib: string,
  signal?: AbortSignal,
): Promise<{ library: CatalogLibrary; footprints: FootprintSummary[]; errors: LibraryFileError[] }> {
  return getJson(`/api/catalog/footprints?${libQuery({ lib })}`, signal);
}

export function fetchCatalogFootprint(lib: string, name: string, signal?: AbortSignal): Promise<FootprintPreview> {
  return getJson<FootprintPreview>(`/api/catalog/footprint?${libQuery({ lib, name })}`, signal);
}

export function searchCatalog(
  q: string,
  kind: 'symbol' | 'footprint',
  sources?: string[] | null,
  signal?: AbortSignal,
): Promise<SearchResponse<SearchResult>> {
  return getJson(
    `/api/catalog/search?${libQuery({ q, kind, limit: '300', source: sources?.length ? sources.join(',') : null })}`,
    signal,
  );
}

export function searchModels(q: string, signal?: AbortSignal): Promise<SearchResponse<ModelFile>> {
  return getJson(`/api/catalog/search?${libQuery({ q, kind: 'model', limit: '300' })}`, signal);
}

export function fetchModelListing(root: string, folder?: string | null, signal?: AbortSignal): Promise<ModelListing> {
  return getJson<ModelListing>(`/api/catalog/models?${new URLSearchParams(
    folder == null ? { root } : { root, folder },
  ).toString()}`, signal);
}

export function fetchModelInfo(id: string, signal?: AbortSignal): Promise<ModelInfo> {
  return getJson<ModelInfo>(`/api/catalog/model?${libQuery({ id })}`, signal);
}

export function modelFileUrl(id: string): string {
  return `/api/catalog/model-file?${libQuery({ id })}`;
}

export function fetchChecks(sources: string[], signal?: AbortSignal): Promise<ChecksResponse> {
  return getJson<ChecksResponse>(`/api/catalog/checks?${libQuery({ source: sources.join(',') })}`, signal);
}

export function fetchComponent(lib: string, name: string, project?: string | null, signal?: AbortSignal): Promise<ComponentInfo> {
  return getJson<ComponentInfo>(`/api/catalog/component?${libQuery({ lib, name, project })}`, signal);
}

export function fetchFootprintUsers(
  params: { lib: string; name: string } | { ref: string },
  signal?: AbortSignal,
): Promise<FootprintUsers> {
  return getJson<FootprintUsers>(`/api/catalog/footprint-users?${libQuery(params)}`, signal);
}
