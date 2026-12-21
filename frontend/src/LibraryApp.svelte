<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import { fetchProjects } from './lib/api';
  import { copyText } from './lib/clipboard';
  import {
    fetchCatalog,
    fetchCatalogFootprint,
    fetchCatalogFootprints,
    fetchCatalogSymbol,
    fetchCatalogSymbols,
    fetchComponent,
    fetchFootprintPreview,
    fetchFootprintUsers,
    fetchLibraries,
    fetchLibraryFootprints,
    fetchLibrarySymbols,
    fetchModelInfo,
    fetchModelListing,
    fetchSymbolPreview,
    modelFileUrl,
    searchCatalog,
    searchModels,
  } from './lib/libraryApi';
  import type {
    ComponentInfo,
    FootprintTarget,
    FootprintUsers,
    CatalogResponse,
    CheckIssue,
    FootprintModel,
    FootprintPreview,
    FootprintSummary,
    LibrariesResponse,
    LibraryFileError,
    ModelFile,
    ModelFolder,
    ModelInfo,
    SearchResult,
    SymbolPreview,
    SymbolSummary,
  } from './lib/libraryTypes';
  import type { ProjectDetail } from './lib/types';
  import type { PlacedModel } from './lib/three/modelScene';
  import { applyTheme, type ResolvedTheme, type ThemeMode } from './lib/theme';
  import { parseKicadText } from './lib/kicadText';
  import LibraryPreview from './components/LibraryPreview.svelte';
  import ModelViewer from './components/ModelViewer.svelte';
  import ChecksPanel from './components/ChecksPanel.svelte';
  import LibraryTree, { type TreeNode, type TreeReveal } from './components/LibraryTree.svelte';
  import Icon from './components/Icon.svelte';
  import ProjectBrowser from './components/ProjectBrowser.svelte';

  type Mode = 'symbols' | 'footprints' | 'models' | 'checks';

  interface LibRow {
    key: string;
    name: string;
    description: string;
    count: number;
    source: string;
    path?: string;
    projects?: string[];
  }


  const ALL = '__all__';

  let projects = $state<ProjectDetail[]>([]);
  let loadingProjects = $state(true);

  // Starred projects are shared with the main viewer (same localStorage key).
  const STARRED_KEY = 'kv-starred-projects';
  function readStarred(): string[] {
    try {
      const parsed = JSON.parse(localStorage.getItem(STARRED_KEY) || '[]');
      return Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === 'string') : [];
    } catch {
      return [];
    }
  }
  let starredProjects = $state<string[]>(readStarred());
  let projectBrowserOpen = $state(false);
  const isStarred = (id: string) => !!id && starredProjects.includes(id);
  function toggleStar(id: string) {
    if (!id) return;
    starredProjects = starredProjects.includes(id) ? starredProjects.filter((v) => v !== id) : [...starredProjects, id];
    try {
      localStorage.setItem(STARRED_KEY, JSON.stringify(starredProjects));
    } catch {}
  }
  // Fast menu: starred projects, plus the current project scope if not starred.
  const scopeOptions = $derived.by(() => {
    const out: { id: string; title: string; starred: boolean }[] = [];
    const byId = new Map(projects.map((p) => [p.id, p]));
    if (scope !== ALL && !isStarred(scope)) {
      out.push({ id: scope, title: byId.get(scope)?.title || scope, starred: false });
    }
    for (const id of starredProjects) {
      const p = byId.get(id);
      if (!p && !loadingProjects) continue;
      out.push({ id, title: p?.title || id, starred: true });
    }
    return out;
  });
  async function refreshProjects() {
    loadingProjects = true;
    try {
      projects = await fetchProjects();
    } catch (err) {
      error = `Could not list projects: ${(err as Error).message}`;
    } finally {
      loadingProjects = false;
    }
  }
  let scope = $state<string>(ALL);
  let catalog = $state<CatalogResponse | null>(null);
  let libraries = $state<LibrariesResponse | null>(null);
  let loadingLibraries = $state(false);
  let error = $state('');

  let mode = $state<Mode>('symbols');
  let checksVisited = $state(false);
  let libraryFilter = $state('');
  let selectedLibrary = $state('');
  let itemFilter = $state('');
  let symbolItems = $state<SymbolSummary[]>([]);
  let footprintItems = $state<FootprintSummary[]>([]);
  let libraryErrors = $state<LibraryFileError[]>([]);
  let loadingItems = $state(false);
  let selectedItem = $state('');
  let preview = $state<SymbolPreview | FootprintPreview | null>(null);
  let loadingPreview = $state(false);
  let previewError = $state('');
  let copied = $state(false);
  let show3d = $state(false);

  // Combined component view: symbol + footprint 2D + 3D in one screen.
  let layout = $state<'combined' | 'single'>('combined');
  let combo = $state<ComponentInfo | null>(null);
  let comboFootprint = $state<FootprintPreview | null>(null);
  let comboFootprintKey = $state('');
  let comboLoading = $state(false);
  let comboError = $state('');
  let fpUsers = $state<FootprintUsers | null>(null);
  let comboSymbol = $state<SymbolPreview | null>(null);
  let comboSymbolKey = $state('');
  let threeVisible = $state(false);
  let comboSeq = 0;

  // Global search (All libraries scope).
  let searchQuery = $state('');
  let searching = $state(false);
  let searchResults = $state<SearchResult[]>([]);
  let modelResults = $state<ModelFile[]>([]);
  let searchInfo = $state('');
  let searchTimer: number | null = null;
  let searchSeq = 0;

  // 3D models.
  let modelFolders = $state<Record<string, ModelFolder[]>>({});
  let loadingModels = $state(false);
  let selectedModelFolder = $state('');
  let modelFiles = $state<ModelFile[]>([]);
  let selectedModel = $state<ModelFile | null>(null);
  let modelInfo = $state<ModelInfo | null>(null);
  let modelInfoLoading = $state(false);
  let modelSeq = 0;
  let modelInfoSeq = 0;

  let themeMode = $state<ThemeMode>('system');
  let resolvedTheme = $state<ResolvedTheme>('dark');

  let libSeq = 0;
  let itemSeq = 0;
  let previewSeq = 0;
  let copyTimer: number | null = null;

  const isAll = $derived(scope === ALL);
  const sources = $derived(catalog?.sources ?? []);
  const sourceLabel = (key: string) => sources.find((s) => s.key === key)?.label ?? key;

  const allSymbolLibs = $derived.by<LibRow[]>(() => {
    if (isAll) {
      return (catalog?.symbolLibraries ?? []).map((l) => ({
        key: l.id,
        name: l.name,
        description: l.description,
        count: l.count,
        source: l.source,
        path: l.path,
        projects: l.projects,
      }));
    }
    return (libraries?.symbolLibraries ?? []).map((l) => ({
      key: l.name,
      name: l.name,
      description: l.description,
      count: l.symbolCount ?? 0,
      source: 'project',
    }));
  });

  const allFootprintLibs = $derived.by<LibRow[]>(() => {
    if (isAll) {
      return (catalog?.footprintLibraries ?? []).map((l) => ({
        key: l.id,
        name: l.name,
        description: l.description,
        count: l.count,
        source: l.source,
        path: l.path,
        projects: l.projects,
      }));
    }
    return (libraries?.footprintLibraries ?? []).map((l) => ({
      key: l.name,
      name: l.name,
      description: l.description,
      count: l.footprintCount ?? 0,
      source: 'project',
    }));
  });

  const modeLibs = $derived(mode === 'symbols' ? allSymbolLibs : mode === 'footprints' ? allFootprintLibs : []);

  const filteredSymbols = $derived.by<SymbolSummary[]>(() => {
    if (mode !== 'symbols') return [];
    const q = itemFilter.trim().toLowerCase();
    if (!q) return symbolItems;
    return symbolItems.filter((s) =>
      `${s.name} ${s.value} ${s.description} ${s.keywords} ${s.footprint}`.toLowerCase().includes(q),
    );
  });

  const filteredFootprints = $derived.by<FootprintSummary[]>(() => {
    if (mode !== 'footprints') return [];
    const q = itemFilter.trim().toLowerCase();
    if (!q) return footprintItems;
    return footprintItems.filter((f) =>
      `${f.name} ${f.description} ${f.tags} ${f.layer}`.toLowerCase().includes(q),
    );
  });

  const filteredModelFiles = $derived.by<ModelFile[]>(() => {
    const q = itemFilter.trim().toLowerCase();
    if (!q) return modelFiles;
    return modelFiles.filter((f) => f.name.toLowerCase().includes(q));
  });

  const symbolPreview = $derived(mode === 'symbols' && preview ? (preview as SymbolPreview) : null);
  const footprintPreview = $derived(mode === 'footprints' && preview ? (preview as FootprintPreview) : null);
  const footprintModels = $derived<FootprintModel[]>(footprintPreview?.models ?? []);
  const placedModels = $derived<PlacedModel[]>(
    footprintModels
      .filter((m) => m.modelId && m.format)
      .map((m) => ({
        url: modelFileUrl(m.modelId!),
        name: m.path.split('/').pop() || m.path,
        format: m.format!,
        offset: m.offset,
        rotate: m.rotate,
        scale: m.scale,
        opacity: m.opacity,
      })),
  );
  const combinedActive = $derived(layout === 'combined' && (mode === 'symbols' || mode === 'footprints' || mode === 'models'));
  /** Footprint shown in the combined view's footprint / 3D panes. */
  const paneFootprint = $derived(mode === 'footprints' ? footprintPreview : comboFootprint);
  /** Symbol shown in the combined view's symbol pane. */
  const paneSymbolRaw = $derived(mode === 'symbols' ? symbolPreview : comboSymbol);
  // Multi-unit symbols: which unit (1 = A) and body style the symbol window shows.
  let symbolUnit = $state(1);
  let symbolDemorgan = $state(false);
  const paneSymbolKey = $derived(paneSymbolRaw ? `${paneSymbolRaw.libraryId ?? paneSymbolRaw.library}:${paneSymbolRaw.name}` : '');
  $effect(() => {
    void paneSymbolKey;
    untrack(() => {
      symbolUnit = 1;
      symbolDemorgan = false;
    });
  });
  const paneUnits = $derived(paneSymbolRaw?.units ?? []);
  const paneSymbol = $derived.by(() => {
    const sym = paneSymbolRaw;
    if (!sym || !sym.units?.length) return sym;
    const unit = sym.units.find((u) => u.unit === symbolUnit) ?? sym.units[0];
    const geo = symbolDemorgan && unit.demorgan ? unit.demorgan : unit;
    return { ...sym, shapes: geo.shapes, pins: geo.pins, extent: geo.extent };
  });
  function unitLetter(n: number): string {
    // KiCad unit naming: 1 -> A, 26 -> Z, 27 -> AA.
    let s = '';
    let v = n;
    while (v > 0) {
      const r = (v - 1) % 26;
      s = String.fromCharCode(65 + r) + s;
      v = Math.floor((v - 1) / 26);
    }
    return s || '?';
  }
  function unitLabel(u: { unit: number; name: string }): string {
    return u.name ? `${unitLetter(u.unit)} · ${u.name}` : `Unit ${unitLetter(u.unit)}`;
  }
  const panePlaced = $derived(placedFor(paneFootprint));
  const paneModels = $derived(paneFootprint?.models ?? []);

  function placedFor(fp: FootprintPreview | null): PlacedModel[] {
    return (fp?.models ?? [])
      .filter((m) => m.modelId && m.format)
      .map((m) => ({
        url: modelFileUrl(m.modelId!),
        name: m.path.split('/').pop() || m.path,
        format: m.format!,
        offset: m.offset,
        rotate: m.rotate,
        scale: m.scale,
        opacity: m.opacity,
      }));
  }

  const selectedModelPlaced = $derived<PlacedModel[]>(
    selectedModel?.format
      ? [{ url: modelFileUrl(selectedModel.id), name: selectedModel.name, format: selectedModel.format }]
      : [],
  );

  const symbolProperties = $derived(
    symbolPreview
      ? Object.entries(symbolPreview.properties).filter(([key]) => !key.startsWith('ki_'))
      : [],
  );
  const footprintProperties = $derived(
    footprintPreview
      ? Object.entries(footprintPreview.properties).filter(([key]) => !key.startsWith('ki_'))
      : [],
  );
  const footprintTags = $derived(
    footprintPreview?.tags ? footprintPreview.tags.split(/\s+/).filter(Boolean) : [],
  );

  const symbolLibCount = $derived(allSymbolLibs.length);
  const footprintLibCount = $derived(allFootprintLibs.length);
  const totalSymbolCount = $derived(allSymbolLibs.reduce((sum, lib) => sum + lib.count, 0));
  const totalFootprintCount = $derived(allFootprintLibs.reduce((sum, lib) => sum + lib.count, 0));
  const selectedLibRow = $derived(modeLibs.find((l) => l.key === selectedLibrary) ?? null);
  const selectedLibraryName = $derived(selectedLibRow?.name ?? selectedLibrary);
  const searchActive = $derived(isAll && mode !== 'checks' && searchQuery.trim().length > 0);

  function isTypingTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName.toLowerCase();
    return tag === 'input' || tag === 'textarea' || tag === 'select' || target.isContentEditable;
  }

  function onKeydown(e: KeyboardEvent) {
    if (isTypingTarget(e.target)) return;
    if (e.key === 'f' || e.key === 'F' || e.key === '0') {
      window.dispatchEvent(new CustomEvent('lib-fit'));
    }
  }

  function cycleTheme() {
    const order: ThemeMode[] = ['dark', 'light', 'system'];
    const next = order[(order.indexOf(themeMode) + 1) % order.length];
    setTheme(next);
  }

  function setTheme(next: ThemeMode) {
    themeMode = next;
    resolvedTheme = applyTheme(next);
    try {
      localStorage.setItem('kv-theme', next);
    } catch {}
  }

  function syncUrl() {
    const params = new URLSearchParams(window.location.search);
    if (isAll) {
      params.delete('project');
      params.delete('scope');
    } else {
      params.set('project', scope);
      params.set('scope', 'project');
    }
    const qs = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${qs ? `?${qs}` : ''}`);
  }

  function resetPreview() {
    previewSeq++;
    preview = null;
    previewError = '';
    loadingPreview = false;
    selectedItem = '';
    copied = false;
  }

  function libsFor(m: Mode): LibRow[] {
    return m === 'symbols' ? allSymbolLibs : m === 'footprints' ? allFootprintLibs : [];
  }

  async function ensureCatalog(): Promise<CatalogResponse | null> {
    if (catalog) return catalog;
    try {
      catalog = await fetchCatalog();
    } catch (err) {
      error = `Could not load the library catalog: ${(err as Error).message}`;
    }
    return catalog;
  }

  async function loadLibraries() {
    const seq = ++libSeq;
    itemSeq++;
    loadingLibraries = true;
    error = '';
    selectedLibrary = '';
    symbolItems = [];
    footprintItems = [];
    libraryErrors = [];
    loadingItems = false;
    resetPreview();
    try {
      if (isAll) {
        const data = await fetchCatalog();
        if (seq !== libSeq) return;
        catalog = data;
        libraries = null;
      } else {
        const data = await fetchLibraries(scope);
        if (seq !== libSeq) return;
        libraries = data;
        if (!catalog) void ensureCatalog();
      }
      if (mode === 'symbols' || mode === 'footprints') {
        const list = libsFor(mode);
        if (list.length) await selectLibrary(list[0].key);
      } else if (mode === 'models') {
        await loadModelRoots();
      }
    } catch (err) {
      if (seq === libSeq) error = `Could not load libraries: ${(err as Error).message}`;
    } finally {
      if (seq === libSeq) loadingLibraries = false;
    }
  }

  function setMode(next: Mode, autoSelect = true) {
    if (mode === next) return;
    mode = next;
    libraryFilter = '';
    itemFilter = '';
    symbolItems = [];
    footprintItems = [];
    libraryErrors = [];
    resetPreview();
    selectedLibrary = '';
    show3d = false;
    if (next === 'checks') {
      checksVisited = true;
      void ensureCatalog();
      return;
    }
    if (next === 'models') {
      void loadModelRoots(autoSelect);
      if (searchActive) scheduleSearch();
      return;
    }
    if (searchActive) scheduleSearch();
    if (!autoSelect) return;
    const list = libsFor(next);
    if (list.length) void selectLibrary(list[0].key);
  }

  async function selectLibrary(key: string, initialItem?: string) {
    selectedLibrary = key;
    itemFilter = '';
    symbolItems = [];
    footprintItems = [];
    libraryErrors = [];
    resetPreview();
    const seq = ++itemSeq;
    loadingItems = true;
    try {
      if (mode === 'symbols') {
        const res = isAll ? await fetchCatalogSymbols(key) : await fetchLibrarySymbols(scope, key);
        if (seq !== itemSeq) return;
        symbolItems = res.symbols;
        libraryErrors = 'errors' in res ? (res.errors as LibraryFileError[]) : [];
        loadingItems = false;
        const pick = initialItem ?? res.symbols[0]?.name;
        if (pick) {
          selectedItem = pick;
          await loadPreview(pick);
        }
      } else if (mode === 'footprints') {
        const res = isAll ? await fetchCatalogFootprints(key) : await fetchLibraryFootprints(scope, key);
        if (seq !== itemSeq) return;
        footprintItems = res.footprints;
        libraryErrors = 'errors' in res ? (res.errors as LibraryFileError[]) : [];
        loadingItems = false;
        const pick = initialItem ?? (res.footprints[0] ? fpKey(res.footprints[0]) : '');
        if (pick) {
          selectedItem = pick;
          await loadPreview(pick);
        }
      }
    } catch (err) {
      if (seq === itemSeq) {
        loadingItems = false;
        previewError = `Could not load library: ${(err as Error).message}`;
      }
    } finally {
      if (seq === itemSeq) loadingItems = false;
    }
  }

  function fpKey(item: FootprintSummary): string {
    return item.file || item.name;
  }

  function selectItem(name: string) {
    if (selectedItem === name) return;
    selectedItem = name;
    copied = false;
    void loadPreview(name);
  }

  async function loadPreview(name: string) {
    const seq = ++previewSeq;
    loadingPreview = true;
    previewError = '';
    const library = selectedLibrary;
    const currentMode = mode;
    try {
      let data: SymbolPreview | FootprintPreview;
      if (currentMode === 'symbols') {
        data = isAll ? await fetchCatalogSymbol(library, name) : await fetchSymbolPreview(scope, library, name);
      } else {
        data = isAll ? await fetchCatalogFootprint(library, name) : await fetchFootprintPreview(scope, library, name);
      }
      if (seq !== previewSeq) return;
      preview = data;
    } catch (err) {
      if (seq === previewSeq) {
        preview = null;
        previewError = `Could not load preview: ${(err as Error).message}`;
      }
    } finally {
      if (seq === previewSeq) loadingPreview = false;
    }
  }

  /** Navigate to a library item (from search results, checks or "used by"). */
  async function openItem(target: 'symbols' | 'footprints', libraryId: string, name: string) {
    if (!isAll) {
      scope = ALL;
      syncUrl();
      catalog = catalog ?? (await fetchCatalog().catch(() => null));
      libraries = null;
    }
    if (mode !== target) setMode(target, false);
    if (selectedLibrary === libraryId && (target === 'symbols' ? symbolItems.length : footprintItems.length)) {
      selectItem(name);
    } else {
      await selectLibrary(libraryId, name);
    }
    revealInTree(libraryId, name);
    requestAnimationFrame(() => {
      document.querySelector('.libitems .lib-item-row.active')?.scrollIntoView({ block: 'nearest' });
    });
  }

  // --- 3D models -----------------------------------------------------------
  async function loadModelRoots(autoSelect = true) {
    const cat = await ensureCatalog();
    if (!cat) return;
    loadingModels = true;
    try {
      const listings = await Promise.all(
        cat.modelRoots.map((r) => fetchModelListing(r.key).catch(() => null)),
      );
      const next: Record<string, ModelFolder[]> = {};
      listings.forEach((l, idx) => {
        if (l) next[cat.modelRoots[idx].key] = l.folders;
      });
      modelFolders = next;
      if (autoSelect && !selectedModelFolder) {
        const first = cat.modelRoots.find((r) => next[r.key]?.length);
        if (first) await selectModelFolder(first.key, next[first.key][0].path);
      }
    } finally {
      loadingModels = false;
    }
  }

  async function selectModelFolder(root: string, folder: string, initialId?: string) {
    const key = `${root}|${folder}`;
    selectedModelFolder = key;
    itemFilter = '';
    modelFiles = [];
    const seq = ++modelSeq;
    loadingItems = true;
    try {
      const res = await fetchModelListing(root, folder);
      if (seq !== modelSeq) return;
      modelFiles = res.files ?? [];
      const pick = (initialId && modelFiles.find((f) => f.id === initialId)) || (initialId ? null : modelFiles[0]);
      if (pick) selectModel(pick);
    } catch (err) {
      if (seq === modelSeq) previewError = `Could not list models: ${(err as Error).message}`;
    } finally {
      if (seq === modelSeq) loadingItems = false;
    }
  }

  function selectModel(file: ModelFile) {
    selectedModel = file;
    modelInfo = null;
    const seq = ++modelInfoSeq;
    modelInfoLoading = true;
    fetchModelInfo(file.id)
      .then((info) => {
        if (seq === modelInfoSeq) modelInfo = info;
      })
      .catch(() => {})
      .finally(() => {
        if (seq === modelInfoSeq) modelInfoLoading = false;
      });
  }

  async function openModel(modelId: string, name?: string) {
    if (mode !== 'models') setMode('models', false);
    const cat = await ensureCatalog();
    const sep = modelId.indexOf(':');
    const root = modelId.slice(0, sep);
    const rel = modelId.slice(sep + 1);
    const slash = rel.lastIndexOf('/');
    const folder = slash >= 0 ? rel.slice(0, slash) : '';
    const fileName = name ?? rel.slice(slash + 1);
    if (cat?.modelRoots.some((r) => r.key === root)) {
      if (!Object.keys(modelFolders).length) await loadModelRoots(false);
      await selectModelFolder(root, folder, modelId);
      revealInTree(`${root}|${folder}`, modelId);
      requestAnimationFrame(() =>
        document.querySelector('.libitems .lib-item-row.active')?.scrollIntoView({ block: 'nearest' }),
      );
    } else {
      // Model outside the browsable 3D roots (e.g. project-local): show it directly.
      selectedModelFolder = '';
      modelFiles = [];
      const lower = fileName.toLowerCase();
      const format = lower.endsWith('.wrl') ? 'wrl' : lower.endsWith('.wrz') ? 'wrz' : 'step';
      selectModel({ id: modelId, name: fileName, path: rel, folder, size: 0, format });
    }
  }

  /** Jump to the footprint a symbol's Footprint field references. */
  async function searchFootprintRef(ref: string) {
    const [lib, name] = [ref.slice(0, ref.indexOf(':')), ref.slice(ref.indexOf(':') + 1)];
    const cat = await ensureCatalog();
    const target = cat?.footprintLibraries.find((l) => l.name === lib);
    if (target) {
      await openItem('footprints', target.id, name);
    } else {
      setMode('footprints', false);
      searchQuery = name;
      onSearchInput();
    }
  }

  // --- library tree ------------------------------------------------------------
  type TreeData =
    | { type: 'group' }
    | { type: 'library'; libKey: string }
    | { type: 'item'; libKey: string; name: string }
    | { type: 'folder'; root: string; folder: string }
    | { type: 'file'; root: string; folder: string; file: ModelFile };

  let treeReveal = $state<TreeReveal | null>(null);
  let revealSeq = 0;

  const modelFolderCount = $derived(Object.values(modelFolders).reduce((n, f) => n + f.length, 0));

  /** Tree roots plus, per library / folder key, the path of its first node. */
  const treeModel = $derived.by(() => {
    const paths = new Map<string, string[]>();
    const libNode = (lib: LibRow, parent: string[], parentKey: string): TreeNode => {
      const key = `${parentKey}/lib:${lib.key}`;
      if (!paths.has(lib.key)) paths.set(lib.key, [...parent, key]);
      return {
        key,
        label: lib.name,
        count: lib.count,
        lazy: true,
        selectable: true,
        title: [lib.description, lib.path, lib.projects?.length ? `Used by: ${lib.projects.join(', ')}` : '']
          .filter(Boolean)
          .join('\n') || lib.name,
        data: { type: 'library', libKey: lib.key } satisfies TreeData,
      };
    };
    let roots: TreeNode[] = [];
    if (mode === 'models') {
      roots = (catalog?.modelRoots ?? []).map((root) => {
        const rkey = `root:${root.key}`;
        const folders = modelFolders[root.key] ?? [];
        return {
          key: rkey,
          label: root.label,
          count: folders.reduce((n, f) => n + f.count, 0),
          title: root.path,
          children: folders.map((f) => {
            const key = `${rkey}/f:${f.path}`;
            paths.set(`${root.key}|${f.path}`, [rkey, key]);
            return {
              key,
              label: f.path || '(top level)',
              count: f.count,
              lazy: true,
              selectable: true,
              icon: 'folder',
              title: `${f.path || '(top level)'} · ${formatBytes(f.size)}`,
              data: { type: 'folder', root: root.key, folder: f.path } satisfies TreeData,
            };
          }),
          data: { type: 'group' } satisfies TreeData,
        };
      });
    } else if (mode === 'symbols' || mode === 'footprints') {
      if (!isAll) {
        roots = modeLibs.map((lib) => libNode(lib, [], 'p'));
      } else {
        for (const src of sources) {
          const libs = modeLibs.filter((l) => l.source === src.key);
          if (!libs.length) continue;
          const skey = `src:${src.key}`;
          const total = libs.reduce((n, l) => n + l.count, 0);
          let children: TreeNode[];
          if (src.key === 'project') {
            const byProject = new Map<string, LibRow[]>();
            for (const lib of libs) for (const pid of lib.projects?.length ? lib.projects : ['(unknown)']) {
              if (!byProject.has(pid)) byProject.set(pid, []);
              byProject.get(pid)!.push(lib);
            }
            children = [...byProject.entries()]
              .sort((a, b) => a[0].localeCompare(b[0]))
              .map(([pid, plibs]) => {
                const pkey = `${skey}/prj:${pid}`;
                return {
                  key: pkey,
                  label: pid.split('/').pop() || pid,
                  meta: pid.includes('/') ? pid.slice(0, pid.lastIndexOf('/')) : '',
                  title: pid,
                  count: plibs.length,
                  icon: 'folder',
                  children: plibs.map((lib) => libNode(lib, [skey, pkey], pkey)),
                  data: { type: 'group' } satisfies TreeData,
                };
              });
          } else {
            children = libs.map((lib) => libNode(lib, [skey], skey));
          }
          roots.push({
            key: skey,
            label: src.label,
            count: `${libs.length} · ${total}`,
            title: src.paths.join('\n'),
            children,
            data: { type: 'group' } satisfies TreeData,
          });
        }
      }
    }
    return { roots, paths };
  });
  const treeRoots = $derived(treeModel.roots);
  const treeDefaultExpanded = $derived(
    mode === 'models' ? (catalog?.modelRoots ?? []).map((r) => `root:${r.key}`) : ['src:uls'],
  );
  const treeSelectedKey = $derived.by(() => {
    const path = mode === 'models' ? treeModel.paths.get(selectedModelFolder) : treeModel.paths.get(selectedLibrary);
    return path ? path[path.length - 1] : '';
  });
  const treeSelectedItemKey = $derived.by(() => {
    if (!treeSelectedKey) return '';
    if (mode === 'models') return selectedModel ? `${treeSelectedKey}/file:${selectedModel.id}` : '';
    return selectedItem ? `${treeSelectedKey}/i:${selectedItem}` : '';
  });

  /** Expand the tree down to a library / folder (and item) and scroll to it. */
  function revealInTree(key: string, itemName?: string) {
    const path = treeModel.paths.get(key);
    if (!path) return;
    const full = itemName ? [...path, `${path[path.length - 1]}/${mode === 'models' ? 'file' : 'i'}:${itemName}`] : path;
    treeReveal = { path: full, seq: ++revealSeq };
  }

  async function loadTreeChildren(node: TreeNode): Promise<TreeNode[]> {
    const d = node.data as TreeData;
    if (d.type === 'library') {
      if (mode === 'symbols') {
        const res = isAll ? await fetchCatalogSymbols(d.libKey) : await fetchLibrarySymbols(scope, d.libKey);
        return res.symbols.map((s) => ({
          key: `${node.key}/i:${s.name}`,
          label: s.name,
          meta: s.value && s.value !== s.name ? s.value : '',
          title: s.description || s.name,
          selectable: true,
          data: { type: 'item', libKey: d.libKey, name: s.name } satisfies TreeData,
        }));
      }
      const res = isAll ? await fetchCatalogFootprints(d.libKey) : await fetchLibraryFootprints(scope, d.libKey);
      return res.footprints.map((f) => ({
        key: `${node.key}/i:${fpKey(f)}`,
        label: fpKey(f),
        meta: `${f.padCount} pad${f.padCount === 1 ? '' : 's'}`,
        title: f.description || fpKey(f),
        selectable: true,
        data: { type: 'item', libKey: d.libKey, name: fpKey(f) } satisfies TreeData,
      }));
    }
    if (d.type === 'folder') {
      const res = await fetchModelListing(d.root, d.folder);
      return (res.files ?? []).map((f) => ({
        key: `${node.key}/file:${f.id}`,
        label: f.name,
        meta: formatBytes(f.size),
        title: f.path,
        selectable: true,
        data: { type: 'file', root: d.root, folder: d.folder, file: f } satisfies TreeData,
      }));
    }
    return [];
  }

  function onTreeSelect(node: TreeNode) {
    const d = node.data as TreeData;
    if (drawerMode && d.type !== 'library' && d.type !== 'folder') drawerOpen = false;
    if (d.type === 'library') {
      if (selectedLibrary !== d.libKey) void selectLibrary(d.libKey);
    } else if (d.type === 'item') {
      if (selectedLibrary === d.libKey && (symbolItems.length || footprintItems.length)) selectItem(d.name);
      else void selectLibrary(d.libKey, d.name);
    } else if (d.type === 'folder') {
      if (selectedModelFolder !== `${d.root}|${d.folder}`) void selectModelFolder(d.root, d.folder);
    } else if (d.type === 'file') {
      if (selectedModelFolder === `${d.root}|${d.folder}`) selectModel(d.file);
      else void selectModelFolder(d.root, d.folder, d.file.id);
    }
  }

  // Keep the URL in sync with the selection (mode, library, item / model),
  // once the initial URL has been applied.
  let urlReady = $state(false);
  $effect(() => {
    if (!urlReady) return;
    const params = new URLSearchParams(window.location.search);
    const set = (k: string, v: string | null | undefined) => (v ? params.set(k, v) : params.delete(k));
    set('mode', mode === 'symbols' ? null : mode);
    set('lib', mode === 'symbols' || mode === 'footprints' ? selectedLibrary : null);
    set('item', mode === 'symbols' || mode === 'footprints' ? selectedItem : mode === 'models' ? selectedModel?.id : null);
    const qs = params.toString();
    const url = `${window.location.pathname}${qs ? `?${qs}` : ''}`;
    if (url !== `${window.location.pathname}${window.location.search}`) window.history.replaceState(null, '', url);
  });

  // --- combined component view ---------------------------------------------
  function setLayout(next: 'combined' | 'single') {
    layout = next;
    try {
      localStorage.setItem('kv-lib-layout', next);
    } catch {}
  }

  function resetCombo() {
    comboSeq++;
    combo = null;
    comboFootprint = null;
    comboFootprintKey = '';
    comboLoading = false;
    comboError = '';
    fpUsers = null;
    comboSymbol = null;
    comboSymbolKey = '';
  }

  // Related items (linked footprint / using symbols) feed the secondary
  // windows and the details tabs, so they load in both layouts.
  $effect(() => {
    const p = preview;
    const m = mode;
    untrack(() => {
      if (m === 'models') return;
      resetCombo();
      if (p && (m === 'symbols' || m === 'footprints')) void loadCombo(p);
    });
  });

  // 3D model selected: first footprint using it, and the symbols using that.
  $effect(() => {
    const info = modelInfo;
    const m = mode;
    untrack(() => {
      if (m !== 'models') return;
      resetCombo();
      const first = info?.usedBy[0];
      if (!first) return;
      const seq = comboSeq;
      comboLoading = true;
      void (async () => {
        try {
          await loadComboFootprint(
            { library: first.libraryId, libraryId: first.libraryId, libraryName: first.library, name: first.footprint, source: first.source },
            seq,
          );
          const users = await fetchFootprintUsers({ lib: first.libraryId, name: first.footprint });
          if (seq !== comboSeq) return;
          fpUsers = users;
          if (users.users.length) await loadComboSymbol(users.users[0].libraryId, users.users[0].name, seq);
        } catch (err) {
          if (seq === comboSeq) comboError = (err as Error).message;
        } finally {
          if (seq === comboSeq) comboLoading = false;
        }
      })();
    });
  });

  // --- window layout ----------------------------------------------------------
  type WinKind = 'symbol' | 'footprint' | '3d';
  const WIN_ORDER: WinKind[] = ['symbol', 'footprint', '3d'];

  function readJson<T>(key: string, fallback: T): T {
    try {
      const raw = localStorage.getItem(key);
      return raw == null ? fallback : (JSON.parse(raw) as T);
    } catch {
      return fallback;
    }
  }
  function writeJson(key: string, value: unknown) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {}
  }
  const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

  let sidebarWidth = $state(clamp(readJson('kv-lib-sidebar-w', 300), 200, 560));
  let sidebarCollapsed = $state(!!readJson('kv-lib-sidebar-collapsed', false));
  let drawerOpen = $state(false);
  let pageWidth = $state(typeof window !== 'undefined' ? window.innerWidth : 1600);
  let wsWidth = $state(1200);
  let mainFrac = $state(clamp(readJson('kv-lib-main-frac', 0.65), 0.3, 0.85));
  let secFrac = $state(clamp(readJson('kv-lib-sec-frac', 0.5), 0.15, 0.85));
  let detailsFrac = $state(clamp(readJson('kv-lib-details-frac', 0.68), 0.2, 0.9));
  let detailsCollapsed = $state(!!readJson('kv-lib-details-collapsed', false));
  let mainOverride = $state<Record<string, WinKind>>(readJson('kv-lib-main-kind', {}));
  let detailTabs = $state<Record<string, string>>(readJson('kv-lib-detail-tab', {}));

  /** Sidebar becomes an overlay drawer on narrow pages. */
  const drawerMode = $derived(pageWidth < 900);
  const sidebarVisible = $derived(drawerMode ? drawerOpen : !sidebarCollapsed);
  const wsLayout = $derived<'wide' | 'medium' | 'narrow'>(wsWidth >= 960 ? 'wide' : wsWidth >= 700 ? 'medium' : 'narrow');
  const itemKind = $derived<WinKind>(mode === 'symbols' ? 'symbol' : mode === 'footprints' ? 'footprint' : '3d');
  const mainKind = $derived<WinKind>(
    layout === 'combined' && mainOverride[itemKind] && WIN_ORDER.includes(mainOverride[itemKind])
      ? mainOverride[itemKind]
      : itemKind,
  );
  const secondaryKinds = $derived(WIN_ORDER.filter((k) => k !== mainKind));
  const hasSelection = $derived(mode === 'models' ? !!selectedModel : !!preview || loadingPreview);

  function promote(kind: WinKind) {
    mainOverride = { ...mainOverride, [itemKind]: kind };
    writeJson('kv-lib-main-kind', mainOverride);
  }

  function toggleSidebar() {
    if (drawerMode) drawerOpen = !drawerOpen;
    else {
      sidebarCollapsed = !sidebarCollapsed;
      writeJson('kv-lib-sidebar-collapsed', sidebarCollapsed);
    }
  }

  function toggleDetails() {
    detailsCollapsed = !detailsCollapsed;
    writeJson('kv-lib-details-collapsed', detailsCollapsed);
  }

  function winTitle(kind: WinKind): string {
    if (kind === 'symbol') return paneSymbol?.name ?? '';
    if (kind === 'footprint') return paneFootprint?.name ?? combo?.footprint.ref ?? '';
    return mode === 'models' ? selectedModel?.path ?? '' : paneFootprint ? `${paneFootprint.name}` : '';
  }

  function winHasContent(kind: WinKind): boolean {
    if (kind === 'symbol') return !!paneSymbol;
    if (kind === 'footprint') return !!paneFootprint;
    return mode === 'models' ? !!selectedModel : !!paneFootprint;
  }

  async function copyRef(text: string) {
    try {
      if (await copyText(text)) {
        copied = true;
        if (copyTimer) window.clearTimeout(copyTimer);
        copyTimer = window.setTimeout(() => (copied = false), 1600);
      }
    } catch {}
  }

  /** 3D placement for the 3D window: the model alone, or on the footprint. */
  const win3dModels = $derived(mode === 'models' ? selectedModelPlaced : panePlaced);
  const win3dFootprint = $derived(mode === 'models' ? null : paneFootprint);

  /**
   * Pointer-drag splitter. `onMove` gets the pointer position as a fraction
   * of the parent element's box along the axis.
   */
  function splitter(node: HTMLElement, opts: { axis: 'x' | 'y'; onMove: (frac: number) => void; onEnd?: () => void }) {
    let current = opts;
    const down = (e: PointerEvent) => {
      if (e.button !== 0) return;
      e.preventDefault();
      const parent = node.parentElement;
      if (!parent) return;
      node.setPointerCapture(e.pointerId);
      node.classList.add('dragging');
      const move = (ev: PointerEvent) => {
        const r = parent.getBoundingClientRect();
        const frac =
          current.axis === 'x' ? (ev.clientX - r.left) / Math.max(1, r.width) : (ev.clientY - r.top) / Math.max(1, r.height);
        current.onMove(frac);
      };
      const up = () => {
        node.classList.remove('dragging');
        node.removeEventListener('pointermove', move);
        node.removeEventListener('pointerup', up);
        node.removeEventListener('pointercancel', up);
        current.onEnd?.();
      };
      node.addEventListener('pointermove', move);
      node.addEventListener('pointerup', up);
      node.addEventListener('pointercancel', up);
    };
    node.addEventListener('pointerdown', down);
    return {
      update(next: typeof opts) {
        current = next;
      },
      destroy() {
        node.removeEventListener('pointerdown', down);
      },
    };
  }

  function sidebarResizer(node: HTMLElement) {
    const down = (e: PointerEvent) => {
      if (e.button !== 0) return;
      e.preventDefault();
      node.setPointerCapture(e.pointerId);
      node.classList.add('dragging');
      const left = node.parentElement?.getBoundingClientRect().left ?? 0;
      const move = (ev: PointerEvent) => (sidebarWidth = clamp(ev.clientX - left, 200, 560));
      const up = () => {
        node.classList.remove('dragging');
        node.removeEventListener('pointermove', move);
        node.removeEventListener('pointerup', up);
        writeJson('kv-lib-sidebar-w', sidebarWidth);
      };
      node.addEventListener('pointermove', move);
      node.addEventListener('pointerup', up);
    };
    node.addEventListener('pointerdown', down);
    return { destroy: () => node.removeEventListener('pointerdown', down) };
  }

  function observeWidth(node: HTMLElement) {
    const ro = new ResizeObserver(() => (wsWidth = node.clientWidth));
    ro.observe(node);
    wsWidth = node.clientWidth;
    return { destroy: () => ro.disconnect() };
  }

  // --- details tabs -------------------------------------------------------------
  const detailKind = $derived<WinKind>(layout === 'combined' ? mainKind : itemKind);
  const detailTabList = $derived.by<{ id: string; label: string; count?: number }[]>(() => {
    if (detailKind === 'symbol') {
      const tabs: { id: string; label: string; count?: number }[] = [
        { id: 'props', label: 'Properties' },
        { id: 'pins', label: 'Pins', count: paneSymbolRaw?.allPins?.length ?? paneSymbol?.pins.length },
      ];
      if (combo) tabs.push({ id: 'footprint', label: 'Footprint' });
      return tabs;
    }
    if (detailKind === 'footprint') {
      const tabs: { id: string; label: string; count?: number }[] = [
        { id: 'props', label: 'Properties' },
        { id: 'pads', label: 'Pads', count: paneFootprint?.pads.length },
        { id: 'models', label: '3D models', count: paneFootprint?.models?.length ?? 0 },
      ];
      if (fpUsers) tabs.push({ id: 'usedby', label: 'Used by', count: fpUsers.users.length });
      return tabs;
    }
    const tabs: { id: string; label: string; count?: number }[] = [];
    if (mode === 'models') {
      tabs.push({ id: 'info', label: 'Model' });
      tabs.push({ id: 'usedby', label: 'Used by', count: modelInfo?.usedBy.length });
    } else {
      tabs.push({ id: 'models', label: '3D models', count: paneFootprint?.models?.length ?? 0 });
    }
    return tabs;
  });
  const detailTab = $derived.by(() => {
    const want = detailTabs[detailKind];
    return detailTabList.some((t) => t.id === want) ? want : detailTabList[0]?.id ?? '';
  });
  function setDetailTab(id: string) {
    detailTabs = { ...detailTabs, [detailKind]: id };
    writeJson('kv-lib-detail-tab', detailTabs);
  }

  async function loadCombo(p: SymbolPreview | FootprintPreview) {
    const seq = comboSeq;
    const lib = selectedLibrary;
    const item = selectedItem;
    comboLoading = true;
    try {
      if (mode === 'symbols') {
        const info = await fetchComponent(lib, item || p.name, isAll ? null : scope);
        if (seq !== comboSeq) return;
        combo = info;
        if (info.footprint.target) await loadComboFootprint(info.footprint.target, seq);
      } else {
        const users = await fetchFootprintUsers(isAll ? { lib, name: item || p.name } : { ref: `${lib}:${item || p.name}` });
        if (seq !== comboSeq) return;
        fpUsers = users;
        if (users.users.length) await loadComboSymbol(users.users[0].libraryId, users.users[0].name, seq);
      }
    } catch (err) {
      if (seq === comboSeq) comboError = (err as Error).message;
    } finally {
      if (seq === comboSeq) comboLoading = false;
    }
  }

  async function loadComboFootprint(t: FootprintTarget, seq = comboSeq) {
    const key = `${t.library}:${t.name}`;
    comboFootprintKey = key;
    try {
      const fp = t.libraryId
        ? await fetchCatalogFootprint(t.libraryId, t.name)
        : await fetchFootprintPreview(scope, t.library, t.name);
      if (seq === comboSeq && comboFootprintKey === key) comboFootprint = fp;
    } catch (err) {
      if (seq === comboSeq) comboError = `Could not load footprint ${t.libraryName}:${t.name}: ${(err as Error).message}`;
    }
  }

  async function loadComboSymbol(libraryId: string, name: string, seq = comboSeq) {
    const key = `${libraryId}:${name}`;
    comboSymbolKey = key;
    try {
      const sym = await fetchCatalogSymbol(libraryId, name);
      if (seq === comboSeq && comboSymbolKey === key) comboSymbol = sym;
    } catch (err) {
      if (seq === comboSeq) comboError = `Could not load symbol ${name}: ${(err as Error).message}`;
    }
  }

  function onUserSelect(e: Event) {
    const key = (e.currentTarget as HTMLSelectElement).value;
    const user = fpUsers?.users.find((u) => `${u.libraryId}:${u.name}` === key);
    if (user) void loadComboSymbol(user.libraryId, user.name);
  }

  function openFootprintTarget(t: FootprintTarget) {
    if (t.libraryId) void openItem('footprints', t.libraryId, t.name);
    else {
      setMode('footprints', false);
      void selectLibrary(t.library, t.name);
    }
  }

  /** Mount the 3D pane only once it is on screen (keeps three/occt unloaded). */
  function inView(node: HTMLElement) {
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        threeVisible = true;
        io.disconnect();
      }
    });
    io.observe(node);
    return { destroy: () => io.disconnect() };
  }

  function onIssueNavigate(issue: CheckIssue) {
    const t = issue.target;
    if (!t) return;
    if (t.mode === 'models' && t.modelId) void openModel(t.modelId);
    else if ((t.mode === 'symbols' || t.mode === 'footprints') && t.library && t.name) void openItem(t.mode, t.library, t.name);
  }

  // --- global search -------------------------------------------------------
  function scheduleSearch() {
    if (searchTimer) window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => void runSearch(), 300);
  }

  async function runSearch() {
    const q = searchQuery.trim();
    const seq = ++searchSeq;
    if (!q || mode === 'checks') {
      searching = false;
      searchResults = [];
      modelResults = [];
      searchInfo = '';
      return;
    }
    searching = true;
    searchInfo = '';
    const currentMode = mode;
    try {
      if (currentMode === 'models') {
        const res = await searchModels(q);
        if (seq !== searchSeq) return;
        modelResults = res.results;
        searchInfo = `${res.total}${res.truncated ? ` (showing ${res.results.length})` : ''} · ${(res.elapsedMs / 1000).toFixed(2)} s`;
      } else {
        // Search the small sources first so ULS / project results show at
        // once; the KiCad stock libraries (indexed on first use) follow.
        const kind = currentMode === 'symbols' ? 'symbol' : 'footprint';
        const keys = sources.map((s) => s.key);
        const stock = keys.includes('kicad');
        const quick = keys.filter((k) => k !== 'kicad');
        let total = 0;
        let libs = 0;
        let elapsed = 0;
        let results: SearchResult[] = [];
        let truncated = false;
        for (const group of stock && quick.length ? [quick, ['kicad']] : [null]) {
          const res = await searchCatalog(q, kind, group);
          if (seq !== searchSeq) return;
          results = [...results, ...res.results];
          total += res.total;
          libs += res.librariesSearched;
          elapsed += res.elapsedMs;
          truncated ||= res.truncated;
          searchResults = results;
          const more = group !== null && group[0] !== 'kicad';
          searchInfo = `${total}${truncated ? ` (showing ${results.length})` : ''} in ${libs} libraries · ${(elapsed / 1000).toFixed(2)} s${more ? ' · searching KiCad stock…' : ''}`;
        }
      }
    } catch (err) {
      if (seq === searchSeq) {
        searchResults = [];
        modelResults = [];
        searchInfo = `Search failed: ${(err as Error).message}`;
      }
    } finally {
      if (seq === searchSeq) searching = false;
    }
  }

  function onSearchInput() {
    if (!searchQuery.trim()) {
      searchSeq++;
      searching = false;
      searchResults = [];
      modelResults = [];
      searchInfo = '';
      return;
    }
    searching = true;
    scheduleSearch();
  }

  function clearSearch() {
    searchQuery = '';
    onSearchInput();
  }

  // --- scope -----------------------------------------------------------------
  function onScopeChange(e: Event) {
    const el = e.currentTarget as HTMLSelectElement;
    const value = el.value;
    if (value === '__browse__') {
      el.value = scope;
      projectBrowserOpen = true;
      return;
    }
    setScope(value);
  }

  function setScope(value: string) {
    if (!value || value === scope) return;
    scope = value;
    if (value !== ALL) {
      try {
        localStorage.setItem('kv-last-project', value);
      } catch {}
      if (mode === 'models' || mode === 'checks') mode = 'symbols';
    }
    clearSearch();
    syncUrl();
    void loadLibraries();
  }

  async function copyFullName() {
    if (!selectedLibraryName || !selectedItem) return;
    try {
      if (await copyText(`${selectedLibraryName}:${selectedItem}`)) {
        copied = true;
        if (copyTimer) window.clearTimeout(copyTimer);
        copyTimer = window.setTimeout(() => (copied = false), 1600);
      }
    } catch {}
  }

  function formatSize(w: number, h: number): string {
    return `${w.toFixed(2)} × ${h.toFixed(2)} mm`;
  }

  function formatBytes(n: number): string {
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / 1024 / 1024).toFixed(1)} MB`;
  }

  function fmtVec(v: number[]): string {
    return v.map((x) => (Math.round(x * 1000) / 1000).toString()).join(', ');
  }

  const MODEL_STATUS: Record<FootprintModel['status'], string> = {
    ok: 'ok',
    embedded: 'embedded',
    missing: 'missing',
    unresolved: 'unresolved',
    outside_roots: 'outside roots',
  };

  onMount(() => {
    document.title = 'KicTarce Library';
    let saved: ThemeMode = 'system';
    try {
      saved = (localStorage.getItem('kv-theme') as ThemeMode) || 'system';
    } catch {}
    if (!['dark', 'light', 'system'].includes(saved)) saved = 'system';
    try {
      const savedLayout = localStorage.getItem('kv-lib-layout');
      if (savedLayout === 'single' || savedLayout === 'combined') layout = savedLayout;
    } catch {}
    themeMode = saved;
    resolvedTheme = applyTheme(saved);
    const media = window.matchMedia('(prefers-color-scheme: light)');
    const onMedia = () => {
      if (themeMode === 'system') resolvedTheme = applyTheme('system');
    };
    media.addEventListener('change', onMedia);
    window.addEventListener('keydown', onKeydown);
    const onResize = () => (pageWidth = window.innerWidth);
    window.addEventListener('resize', onResize);
    void init();
    return () => {
      media.removeEventListener('change', onMedia);
      window.removeEventListener('keydown', onKeydown);
      window.removeEventListener('resize', onResize);
      if (copyTimer) window.clearTimeout(copyTimer);
      if (searchTimer) window.clearTimeout(searchTimer);
    };
  });

  async function init() {
    const params = new URLSearchParams(window.location.search);
    const urlProject = params.get('project');
    const wantProject = params.get('scope') === 'project' && !!urlProject;
    loadingProjects = true;
    const projectsPromise = fetchProjects()
      .then((list) => {
        projects = list;
      })
      .catch((err) => {
        error = `Could not list projects: ${(err as Error).message}`;
      })
      .finally(() => {
        loadingProjects = false;
      });
    if (wantProject) {
      await projectsPromise;
      const found =
        projects.find((p) => p.id === urlProject) ||
        projects.find((p) => p.id.endsWith('/' + urlProject) || p.id.split('/').pop() === urlProject);
      if (found) scope = found.id;
    }
    syncUrl();
    await loadLibraries();
    // Restore mode / library / item from the URL.
    const wantMode = params.get('mode');
    const wantLib = params.get('lib');
    const wantItem = params.get('item');
    if (wantMode === 'models') {
      if (wantItem) await openModel(wantItem);
      else setMode('models');
    } else if (wantMode === 'checks' && isAll) {
      setMode('checks');
    } else if (wantLib && (wantMode === 'footprints' || wantMode === 'symbols' || !wantMode)) {
      const target = wantMode === 'footprints' ? 'footprints' : 'symbols';
      if (mode !== target) setMode(target, false);
      if (libsFor(target).some((l) => l.key === wantLib)) {
        await selectLibrary(wantLib, wantItem || undefined);
        revealInTree(wantLib, wantItem || undefined);
      }
    } else if (wantMode === 'footprints') {
      setMode('footprints');
    }
    urlReady = true;
  }
</script>

{#snippet kicadHtmlText(raw: string)}
  {#each parseKicadText(raw) as seg, idx (idx)}
    <span class:lib-overline={seg.overbar}>{seg.text}</span>
  {/each}
{/snippet}

{#snippet statusBadge(ok: boolean, text: string, title = '', warn = false)}
  <span class="lib-status {warn ? 'warn' : ok ? 'ok' : 'bad'}" title={title || text}>{text}</span>
{/snippet}

{#snippet winHead(kind: WinKind, role: 'main' | 'sec')}
  <span class="win-kind">{kind === 'symbol' ? 'Symbol' : kind === 'footprint' ? 'Footprint' : '3D'}</span>
  <span class="win-title" title={winTitle(kind)}>{winTitle(kind)}</span>
  {#if kind === 'footprint' && mode === 'symbols' && combo}
    {@render statusBadge(
      combo.footprint.status === 'ok',
      combo.footprint.caseMismatch ? 'case mismatch' : combo.footprint.status === 'ok' ? 'ok' : combo.footprint.status.replace(/_/g, ' '),
      combo.footprint.message,
      !!combo.footprint.caseMismatch,
    )}
  {:else if kind === 'symbol' && mode !== 'symbols' && fpUsers}
    {@render statusBadge(fpUsers.users.length > 0, fpUsers.users.length ? `${fpUsers.users.length} using` : 'none')}
  {/if}
  {#if kind === 'symbol' && (paneUnits.length > 1 || paneSymbolRaw?.hasDemorgan)}
    {@render unitPicker()}
  {:else if kind === '3d' && mode !== 'models' && paneFootprint}
    {@const okCount = paneModels.filter((m) => m.exists).length}
    {@render statusBadge(paneModels.length > 0 && okCount === paneModels.length, paneModels.length ? `${okCount}/${paneModels.length} ok` : 'no model')}
  {/if}
  <span class="win-spacer"></span>
  {#if role === 'sec'}
    <button class="win-btn" onclick={() => promote(kind)} title="Make this the main window (or double-click the header)" aria-label="Swap to main"><Icon name="swap" size={13} /></button>
  {/if}
{/snippet}

{#snippet unitPicker()}
  <span class="unit-picker" role="group" aria-label="Symbol unit">
    {#if paneUnits.length > 1 && paneUnits.length <= 8}
      {#each paneUnits as u (u.unit)}
        <button
          class="unit-btn"
          class:active={symbolUnit === u.unit}
          onclick={() => (symbolUnit = u.unit)}
          title={unitLabel(u)}
          aria-pressed={symbolUnit === u.unit}
        >{unitLetter(u.unit)}</button>
      {/each}
    {:else if paneUnits.length > 8}
      <button class="unit-btn" disabled={symbolUnit <= paneUnits[0].unit} onclick={() => (symbolUnit = Math.max(paneUnits[0].unit, symbolUnit - 1))} title="Previous unit" aria-label="Previous unit">‹</button>
      <select class="unit-select" value={symbolUnit} onchange={(e) => (symbolUnit = Number((e.currentTarget as HTMLSelectElement).value))} aria-label="Unit">
        {#each paneUnits as u (u.unit)}
          <option value={u.unit}>{unitLabel(u)}</option>
        {/each}
      </select>
      <button class="unit-btn" disabled={symbolUnit >= paneUnits[paneUnits.length - 1].unit} onclick={() => (symbolUnit = Math.min(paneUnits[paneUnits.length - 1].unit, symbolUnit + 1))} title="Next unit" aria-label="Next unit">›</button>
    {/if}
    {#if paneSymbolRaw?.hasDemorgan}
      <button
        class="unit-btn demorgan"
        class:active={symbolDemorgan}
        onclick={() => (symbolDemorgan = !symbolDemorgan)}
        title="Alternate (De Morgan) body style"
        aria-pressed={symbolDemorgan}
      >DM</button>
    {/if}
  </span>
{/snippet}

{#snippet winBox(kind: WinKind, role: 'main' | 'sec')}
  <section
    class="win {role}"
    class:empty={!winHasContent(kind)}
    aria-label={`${kind} window`}
    ondblclick={(e) => {
      if (role === 'sec' && (e.target as HTMLElement).closest('.lib-preview-toolbar, .mv-toolbar, .win-head')) promote(kind);
    }}
  >
    {#snippet head()}{@render winHead(kind, role)}{/snippet}
    {#if kind === 'symbol' && paneSymbol}
      <LibraryPreview kind="symbol" symbol={paneSymbol} {resolvedTheme} header={head} hint={role === 'main'} />
    {:else if kind === 'footprint' && paneFootprint}
      <LibraryPreview kind="footprint" footprint={paneFootprint} {resolvedTheme} header={head} hint={role === 'main'} />
    {:else if kind === '3d' && (mode === 'models' ? selectedModel : paneFootprint)}
      <div class="win-3d" use:inView>
        {#if threeVisible}
          <ModelViewer models={win3dModels} footprint={win3dFootprint} {resolvedTheme} header={head} hint={role === 'main'} />
        {:else}
          <div class="win-head">{@render head()}</div>
        {/if}
      </div>
    {:else}
      <div class="win-head">{@render head()}</div>
      <div class="win-empty">
        {#if role === 'main' && (loadingPreview || loadingItems)}
          <span class="lib-spinner small"></span> Loading…
        {:else if role === 'main' && previewError}
          <Icon name="warning" size={14} /> {previewError}
        {:else if comboLoading}
          <span class="lib-spinner small"></span> {kind === 'symbol' ? 'Finding symbols…' : 'Resolving footprint…'}
        {:else if kind === 'footprint' && combo && combo.footprint.status !== 'ok'}
          <span class="win-msg warn">{combo.footprint.message}</span>
          {#if combo.candidates.length}
            <span class="win-note">{combo.candidates.length} match the footprint filters — see the Footprint tab</span>
          {/if}
        {:else if kind === 'symbol' && fpUsers && !fpUsers.users.length}
          <span class="win-msg">No symbol references {fpUsers.ref}</span>
        {:else if mode === 'models' && modelInfo && !modelInfo.usedBy.length && kind !== '3d'}
          <span class="win-msg">No footprint uses this model</span>
        {:else if kind === '3d' && mode !== 'models'}
          <span class="win-msg">No footprint to show in 3D</span>
        {:else if comboError && role === 'sec'}
          <span class="win-msg warn">{comboError}</span>
        {:else}
          <span class="win-msg">Nothing selected</span>
        {/if}
      </div>
    {/if}
  </section>
{/snippet}

{#snippet modelRefs(models: FootprintModel[])}
  {#if !models.length}
    <div class="lib-muted">No 3D model assigned.</div>
  {/if}
  {#each models as m, idx (`${idx}:${m.path}`)}
    <div class="lib-model-ref">
      <div class="lib-model-line">
        {@render statusBadge(m.exists, MODEL_STATUS[m.status] ?? m.status)}
        {#if m.hide}<span class="lib-badge">hidden</span>{/if}
        {#if m.modelId}
          <button class="lib-inline-link" onclick={() => openModel(m.modelId!)} title="Open in the 3D models tab">open</button>
        {/if}
      </div>
      <div class="lib-model-path mono" title={m.resolved ?? ''}>{m.path}</div>
      {#if m.unresolved.length}
        <div class="lib-muted small">Undefined: {m.unresolved.map((v) => '${' + v + '}').join(', ')}</div>
      {:else if !m.exists && m.resolved}
        <div class="lib-muted small">Expected at {m.resolved}</div>
      {/if}
      <div class="lib-muted small mono">offset {fmtVec(m.offset)} · rot {fmtVec(m.rotate)} · scale {fmtVec(m.scale)}</div>
    </div>
  {/each}
{/snippet}

{#snippet detailBody()}
  {#if detailKind === 'symbol' && paneSymbol}
    {@const sym = paneSymbol}
    {#if detailTab === 'props'}
      <div class="lib-detail-head-inline">
        <div class="lib-detail-badges">
          <span class="lib-badge accent">{sym.library}</span>
          {#if sym.source}<span class="lib-badge">{sourceLabel(sym.source)}</span>{/if}
          {#if sym.power}<span class="lib-badge">power</span>{/if}
          <span class="lib-badge">{sym.unitCount} unit{sym.unitCount === 1 ? '' : 's'}</span>
          <span class="lib-badge">{sym.pinCount} pin{sym.pinCount === 1 ? '' : 's'}</span>
        </div>
        <span class="lib-detail-title">{sym.name}</span>
        <button class="lib-copy-btn" onclick={() => copyRef(`${sym.library}:${sym.name}`)}>{copied ? 'Copied!' : 'Copy library:name'}</button>
      </div>
      {#if sym.properties.Description || sym.properties.ki_description}
        <p class="lib-desc">{sym.properties.Description || sym.properties.ki_description}</p>
      {/if}
      <dl class="lib-props">
        {#each Object.entries(sym.properties).filter(([key]) => !key.startsWith('ki_')) as [key, value] (key)}
          <dt>{key}</dt>
          <dd>
            {#if /^https?:\/\//i.test(value)}
              <a href={value} target="_blank" rel="noopener">{value}</a>
            {:else if value}
              {@render kicadHtmlText(value)}
            {:else}
              —
            {/if}
          </dd>
        {/each}
      </dl>
    {:else if detailTab === 'pins'}
      {@const multi = paneUnits.length > 1}
      {@const pinList = multi ? (paneSymbolRaw?.allPins ?? sym.pins) : sym.pins}
      <table class="lib-data-table">
        <thead><tr><th>Pin</th><th>Name</th><th>Type</th>{#if multi}<th>Unit</th>{/if}</tr></thead>
        <tbody>
          {#each pinList as pin, i (`${i}:${pin.unit ?? ''}:${pin.number}:${pin.name}`)}
            <tr class:unit-current={multi && pin.unit === symbolUnit}>
              <td class="mono">{pin.number || '—'}</td>
              <td>{#if pin.name}{@render kicadHtmlText(pin.name)}{:else}—{/if}</td>
              <td class="muted">{pin.kind}</td>
              {#if multi}
                <td>
                  {#if pin.unit}
                    <button class="lib-inline-link" onclick={() => (symbolUnit = pin.unit!)} title="Show this unit">{unitLetter(pin.unit)}</button>
                  {:else}<span class="muted">all</span>{/if}
                </td>
              {/if}
            </tr>
          {/each}
        </tbody>
      </table>
    {:else if detailTab === 'footprint' && combo}
      <div class="lib-model-line">
        <span class="mono">{combo.footprint.ref || '(empty)'}</span>
        {@render statusBadge(
          combo.footprint.status === 'ok',
          combo.footprint.caseMismatch ? 'case mismatch' : combo.footprint.status.replace(/_/g, ' '),
          combo.footprint.message,
          !!combo.footprint.caseMismatch,
        )}
        {#if combo.footprint.target}
          <button class="lib-inline-link" onclick={() => openFootprintTarget(combo!.footprint.target!)}>open footprint</button>
        {/if}
      </div>
      {#if combo.footprint.message}<p class="lib-desc">{combo.footprint.message}</p>{/if}
      {#if combo.footprint.alternatives.length}
        <h4 class="lib-subhead">Same name in other libraries</h4>
        {#each combo.footprint.alternatives as alt (`${alt.library}:${alt.name}`)}
          <button class="lib-link-row" onclick={() => loadComboFootprint(alt)}>
            <span class="mono">{alt.libraryName}:{alt.name}</span><span class="lib-src-tag">{alt.source}</span>
          </button>
        {/each}
      {/if}
      {#if combo.symbol.fpFilters.length}
        <h4 class="lib-subhead">Footprint filters <span class="mono">{combo.symbol.fpFilters.join(' ')}</span></h4>
        {#each combo.candidates as c (`${c.library}:${c.name}`)}
          <button class="lib-link-row" onclick={() => loadComboFootprint(c)} title="Show in the footprint window">
            <span class="mono">{c.libraryName}:{c.name}</span><span class="lib-src-tag">{c.source}</span>
          </button>
        {:else}
          {#if combo.footprint.status === 'empty'}<div class="lib-muted">No footprint matches the filters.</div>{/if}
        {/each}
      {/if}
    {/if}
  {:else if detailKind === 'footprint' && paneFootprint}
    {@const fp = paneFootprint}
    {#if detailTab === 'props'}
      <div class="lib-detail-head-inline">
        <div class="lib-detail-badges">
          <span class="lib-badge accent">{fp.library}</span>
          {#if fp.source}<span class="lib-badge">{sourceLabel(fp.source)}</span>{/if}
          <span class="lib-badge">{fp.layer}</span>
          <span class="lib-badge">{fp.padCount} pad{fp.padCount === 1 ? '' : 's'}</span>
          {#each fp.attributes as attr (attr)}<span class="lib-badge">{attr}</span>{/each}
        </div>
        <span class="lib-detail-title">{fp.name}</span>
        <button class="lib-copy-btn" onclick={() => copyRef(`${fp.library}:${fp.name}`)}>{copied ? 'Copied!' : 'Copy library:name'}</button>
      </div>
      {#if fp.description}<p class="lib-desc">{fp.description}</p>{/if}
      {#if fp.tags}
        <div class="lib-tags">{#each fp.tags.split(/\s+/).filter(Boolean) as tag (tag)}<span class="lib-tag">{tag}</span>{/each}</div>
      {/if}
      <div class="lib-tags">{#each fp.layers as layer (layer)}<span class="lib-tag mono">{layer}</span>{/each}</div>
      <dl class="lib-props">
        {#each Object.entries(fp.properties).filter(([key]) => !key.startsWith('ki_')) as [key, value] (key)}
          <dt>{key}</dt>
          <dd>{value || '—'}</dd>
        {/each}
      </dl>
    {:else if detailTab === 'pads'}
      <table class="lib-data-table">
        <thead><tr><th>Pad</th><th>Type</th><th>Shape</th><th>Size</th></tr></thead>
        <tbody>
          {#each fp.pads as pad, idx (`${idx}:${pad.number}:${pad.x}:${pad.y}`)}
            <tr>
              <td class="mono">{pad.number || '—'}</td>
              <td class="muted">{pad.type}</td>
              <td class="muted">{pad.shape}</td>
              <td class="mono">{formatSize(pad.w, pad.h)}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    {:else if detailTab === 'models'}
      {@render modelRefs(fp.models ?? [])}
    {:else if detailTab === 'usedby' && fpUsers}
      {@render symbolUsers()}
    {/if}
  {:else if detailKind === '3d'}
    {#if detailTab === 'models'}
      {@render modelRefs(paneFootprint?.models ?? [])}
    {:else if detailTab === 'info' && selectedModel}
      <div class="lib-detail-head-inline">
        <div class="lib-detail-badges">
          {#if modelInfo}<span class="lib-badge accent">{modelInfo.root.label}</span>{/if}
          {#if selectedModel.format}<span class="lib-badge">{selectedModel.format.toUpperCase()}</span>{/if}
          {#if modelInfo}<span class="lib-badge">{formatBytes(modelInfo.size)}</span>{/if}
        </div>
        <span class="lib-detail-title">{selectedModel.name}</span>
        <a class="lib-copy-btn as-link" href={modelFileUrl(selectedModel.id)} download={selectedModel.name}>Download</a>
      </div>
      <p class="lib-desc mono">{selectedModel.path}</p>
    {:else if detailTab === 'usedby'}
      {#if modelInfoLoading}
        <div class="lib-muted"><span class="lib-spinner small"></span> Looking up footprints…</div>
      {:else if modelInfo && !modelInfo.usedBy.length}
        <div class="lib-muted">No footprint references this model.</div>
      {:else if modelInfo}
        {#each modelInfo.usedBy as u (`${u.libraryId}:${u.footprint}`)}
          <button class="lib-link-row" onclick={() => openItem('footprints', u.libraryId, u.footprint)}>
            <span class="mono">{u.library}:{u.footprint}</span><span class="lib-src-tag">{u.source}</span>
          </button>
        {/each}
        <div class="lib-muted small">Searched: {modelInfo.usedByScope.map(sourceLabel).join(', ') || '—'}</div>
      {/if}
    {/if}
  {:else}
    <div class="lib-muted">Nothing to show.</div>
  {/if}
{/snippet}

{#snippet symbolUsers()}
  {#if fpUsers}
    {#if !fpUsers.users.length}<div class="lib-muted">No symbol references {fpUsers.ref}.</div>{/if}
    {#each fpUsers.users as u (`${u.libraryId}:${u.name}`)}
      <div class="lib-user-row" class:current={comboSymbolKey === `${u.libraryId}:${u.name}`}>
        <button class="lib-link-row" onclick={() => loadComboSymbol(u.libraryId, u.name)} title="Show in the symbol window">
          <span class="mono">{u.library}:{u.name}</span><span class="lib-src-tag">{u.source}</span>
          {#if u.caseMismatch}
            {@render statusBadge(false, 'case', `Footprint field '${u.footprintRef}' matches only ignoring case`, true)}
          {/if}
        </button>
        <button class="lib-inline-link" onclick={() => openItem('symbols', u.libraryId, u.name)}>open</button>
      </div>
    {/each}
    <div class="lib-muted small">Searched: {fpUsers.scope.map(sourceLabel).join(', ')}</div>
  {/if}
{/snippet}

{#snippet detailsPanel()}
  <section class="details" class:collapsed={detailsCollapsed} aria-label="Details">
    <div class="tabs" role="tablist">
      {#each detailTabList as t (t.id)}
        <button role="tab" aria-selected={detailTab === t.id} class:active={detailTab === t.id} onclick={() => { setDetailTab(t.id); if (detailsCollapsed) toggleDetails(); }}>
          {t.label}{#if t.count != null}<span class="tab-count">{t.count}</span>{/if}
        </button>
      {/each}
      <span class="win-spacer"></span>
      <button class="win-btn" onclick={toggleDetails} title={detailsCollapsed ? 'Show details' : 'Hide details'} aria-label="Toggle details">
        <span class="chev" class:up={detailsCollapsed}><Icon name="chevron-down" size={12} /></span>
      </button>
    </div>
    {#if !detailsCollapsed}
      <div class="tab-body">{@render detailBody()}</div>
    {/if}
  </section>
{/snippet}

{#snippet mainColumn()}
  <div class="col-main">
    <div class="slot slot-main" style:flex={detailsCollapsed || wsLayout === 'narrow' ? undefined : `${detailsFrac} 1 0`}>
      {@render winBox(mainKind, 'main')}
    </div>
    {#if !detailsCollapsed && wsLayout !== 'narrow'}
      <div
        class="split split-y"
        role="separator"
        aria-orientation="horizontal"
        use:splitter={{ axis: 'y', onMove: (f) => (detailsFrac = clamp(f, 0.2, 0.9)), onEnd: () => writeJson('kv-lib-details-frac', detailsFrac) }}
      ></div>
    {/if}
    <div class="slot slot-details" style:flex={detailsCollapsed || wsLayout === 'narrow' ? undefined : `${1 - detailsFrac} 1 0`}>
      {@render detailsPanel()}
    </div>
  </div>
{/snippet}

<div class="libpage" class:compact={pageWidth < 900} class:tiny={pageWidth < 640}>
  <header class="libtopbar">
    <button class="lib-icon-btn" onclick={toggleSidebar} title="Show / hide the library browser" aria-label="Toggle library browser" aria-expanded={sidebarVisible}>
      <Icon name="panel" size={15} />
    </button>
    <div class="libbrand">
      <div class="libbrand-mark">KT</div>
      <div class="libbrand-text">
        <div class="libbrand-name">KicTarce Library</div>
        <div class="libbrand-sub">Symbols · Footprints · 3D models</div>
      </div>
    </div>

    {#if pageWidth >= 640}
      <div class="lib-project-picker">
        <label for="lib-scope-select">Scope</label>
        {@render scopeSelect()}
      </div>
    {/if}

    {#if isAll && mode !== 'checks'}
      <div class="lib-global-search">
        <span class="lib-search-icon"><Icon name="search" size={13} /></span>
        <input
          placeholder={mode === 'symbols' ? 'Search all symbols…' : mode === 'footprints' ? 'Search all footprints…' : 'Search all 3D models…'}
          bind:value={searchQuery}
          oninput={() => {
            onSearchInput();
            if (drawerMode && searchQuery) drawerOpen = true;
          }}
          onkeydown={(e) => e.key === 'Escape' && clearSearch()}
          aria-label="Search all libraries"
        />
        {#if searching}<span class="lib-spinner small"></span>{/if}
        {#if searchQuery}<button class="lib-clear" onclick={clearSearch} title="Clear search">×</button>{/if}
      </div>
    {:else}
      <span class="win-spacer"></span>
    {/if}

    <div class="lib-stats">
      <span><strong>{symbolLibCount}</strong> symbol libs · {totalSymbolCount} symbols</span>
      <span><strong>{footprintLibCount}</strong> footprint libs · {totalFootprintCount} footprints</span>
    </div>

    <div class="lib-top-actions">
      {#if mode !== 'checks'}
        <div class="lib-layout-toggle" role="group" aria-label="Window layout">
          <button class:active={layout === 'combined'} onclick={() => setLayout('combined')} title="Combined: main window plus two secondary windows" aria-label="Combined layout">
            {#if pageWidth < 900}<Icon name="panels" size={13} />{:else}Combined{/if}
          </button>
          <button class:active={layout === 'single'} onclick={() => setLayout('single')} title="Single: one window" aria-label="Single layout">
            {#if pageWidth < 900}<Icon name="panel" size={13} />{:else}Single{/if}
          </button>
        </div>
      {/if}
      <a class="lib-link-btn" href={!isAll ? `/?project=${encodeURIComponent(scope)}` : '/'} target="_blank" rel="noopener" title="Open the main viewer">Open Viewer</a>
      <button class="lib-icon-btn" onclick={cycleTheme} title={`Theme: ${themeMode} (click to cycle)`} aria-label="Cycle theme">
        <Icon name={resolvedTheme === 'dark' ? 'moon' : 'sun'} size={15} />
      </button>
    </div>
  </header>

  {#if error}
    <div class="liberror">
      <Icon name="warning" size={14} />
      <span>{error}</span>
      <button onclick={() => (error = '')} title="Dismiss">×</button>
    </div>
  {/if}

  <div class="libbody">
    {#if drawerMode && drawerOpen}
      <button class="drawer-backdrop" onclick={() => (drawerOpen = false)} aria-label="Close library browser"></button>
    {/if}
    <aside
      class="sidebar"
      class:drawer={drawerMode}
      class:hidden={!sidebarVisible}
      style:width={drawerMode ? `${Math.min(340, pageWidth - 40)}px` : `${sidebarWidth}px`}
      aria-label="Library browser"
    >
      {#if pageWidth < 640}
        <div class="lib-project-picker in-sidebar">{@render scopeSelect()}</div>
      {/if}
      <div class="lib-segmented" role="group" aria-label="Library type">
        <button class:active={mode === 'symbols'} onclick={() => setMode('symbols')}><Icon name="schematic" size={12} /> Symbols</button>
        <button class:active={mode === 'footprints'} onclick={() => setMode('footprints')}><Icon name="pcb" size={12} /> Footprints</button>
        <button class:active={mode === 'models'} onclick={() => setMode('models')} title="3D models of all libraries"><Icon name="cube" size={12} /> 3D models</button>
        <button class:active={mode === 'checks'} onclick={() => setMode('checks')} title="Library consistency checks"><Icon name="check" size={12} /> Checks</button>
      </div>
      {#if mode === 'checks'}
        <div class="lib-col-title"><span>Library sources</span></div>
        <div class="lib-scroll">
          {#each sources as src (src.key)}
            <div class="lib-source-card" title={src.paths.join('\n')}>
              <div class="lib-source-name">{src.label}</div>
              <div class="lib-source-meta">
                {src.symbolLibraries} symbol libs · {src.symbols} symbols<br />
                {src.footprintLibraries} footprint libs · {src.footprints} footprints
                {#if src.modelRoots.length}<br />{src.modelRoots.length} 3D folder root{src.modelRoots.length === 1 ? '' : 's'}{/if}
              </div>
            </div>
          {/each}
          {#if catalog && !catalog.stock.symbols && !catalog.stock.footprints}
            <div class="lib-note">KiCad stock libraries are not configured (set KICAD10_SYMBOL_DIR / KICAD10_FOOTPRINT_DIR).</div>
          {/if}
        </div>
      {:else}
        {#if searchActive}
          <div class="lib-col-title">
            <span>Search results</span>
            <span class="lib-col-count">{mode === 'models' ? modelResults.length : searchResults.length}</span>
          </div>
          <div class="lib-search-info">{searchInfo || (searching ? 'Searching… (the first search indexes every library)' : '')}</div>
          <div class="lib-scroll">
            {#if mode === 'models'}
              {#each modelResults as item (item.id)}
                <button class="lib-item-row" class:active={selectedModel?.id === item.id} onclick={() => { void openModel(item.id, item.name); if (drawerMode) drawerOpen = false; }} title={item.path}>
                  <span class="lib-item-name">{item.name}</span>
                  <span class="lib-item-sub">{item.folder || '(top level)'} · {formatBytes(item.size)}</span>
                </button>
              {/each}
            {:else}
              {#each searchResults as item (`${item.libraryId}:${item.name}`)}
                <button
                  class="lib-item-row"
                  class:active={selectedLibrary === item.libraryId && selectedItem === item.name}
                  onclick={() => { void openItem(mode as 'symbols' | 'footprints', item.libraryId, item.name); if (drawerMode) drawerOpen = false; }}
                  title={item.description}
                >
                  <span class="lib-item-name">{item.name}</span>
                  <span class="lib-item-sub"><span class="lib-src-tag">{item.source}</span> {item.library}{#if item.value && item.value !== item.name} · {item.value}{/if}</span>
                </button>
              {/each}
            {/if}
            {#if !searching && searchInfo && !(mode === 'models' ? modelResults.length : searchResults.length)}
              <div class="lib-empty"><strong>No matches</strong></div>
            {/if}
          </div>
        {/if}
        <div class="tree-wrap" class:hidden={searchActive}>
          <div class="lib-search">
            <span class="lib-search-icon"><Icon name="search" size={13} /></span>
            <input
              placeholder={mode === 'models' ? 'Filter folders and files…' : 'Filter libraries and items…'}
              bind:value={libraryFilter}
              aria-label="Filter the library tree"
              title="Filters library names and the items of libraries already opened in the tree"
            />
            <span class="lib-col-count">{mode === 'models' ? modelFolderCount : modeLibs.length}</span>
          </div>
          {#if (loadingLibraries && mode !== 'models') || (mode === 'models' && loadingModels && !Object.keys(modelFolders).length)}
            <div class="lib-empty"><span class="lib-spinner"></span>Loading…</div>
          {:else}
            <LibraryTree
              roots={treeRoots}
              loadChildren={loadTreeChildren}
              onSelect={onTreeSelect}
              selectedKey={treeSelectedKey}
              selectedItemKey={treeSelectedItemKey}
              filter={libraryFilter}
              storageKey={`kv-lib-tree:${isAll ? 'all' : 'project'}:${mode}`}
              resetToken={`${scope}|${mode}`}
              reveal={treeReveal}
              defaultExpanded={treeDefaultExpanded}
              emptyText={mode === 'models'
                ? 'No 3D model folders. Configure KICAD10_3DMODEL_DIR or a library root with packages3d/.'
                : isAll
                  ? 'No accessible libraries found.'
                  : 'This project has no library tables or entries.'}
            />
          {/if}
        </div>
      {/if}
    </aside>
    {#if !drawerMode && sidebarVisible}
      <div class="side-resizer" role="separator" aria-orientation="vertical" aria-label="Resize library browser" use:sidebarResizer></div>
    {/if}

    <section class="ws {wsLayout}" use:observeWidth>
      {#if mode === 'checks' || checksVisited}
        <div class="ws-checks" class:hidden={mode !== 'checks'}>
          <ChecksPanel {sources} onNavigate={onIssueNavigate} />
        </div>
      {/if}
      {#if mode !== 'checks'}
        {#if !hasSelection}
          <div class="lib-main-state">
            {#if loadingLibraries || loadingItems || loadingModels}
              <span class="lib-spinner"></span>Loading…
            {:else if previewError}
              <Icon name="warning" size={18} />{previewError}
            {:else}
              <Icon name={mode === 'models' ? 'cube' : mode === 'symbols' ? 'schematic' : 'pcb'} size={22} />
              Choose {mode === 'models' ? 'a 3D model' : mode === 'symbols' ? 'a symbol' : 'a footprint'} in the library browser.
              {#if !sidebarVisible}<button class="lib-copy-btn" onclick={toggleSidebar}>Open the library browser</button>{/if}
            {/if}
          </div>
        {:else if layout === 'single'}
          <div class="ws-single">{@render mainColumn()}</div>
        {:else if wsLayout === 'wide'}
          <div class="ws-wide">
            <div class="ws-wide-main" style:flex={`${mainFrac} 1 0`}>{@render mainColumn()}</div>
            <div
              class="split split-x"
              role="separator"
              aria-orientation="vertical"
              use:splitter={{ axis: 'x', onMove: (f) => (mainFrac = clamp(f, 0.3, 0.85)), onEnd: () => writeJson('kv-lib-main-frac', mainFrac) }}
            ></div>
            <div class="col-sec" style:flex={`${1 - mainFrac} 1 0`}>
              <div class="slot" style:flex={`${secFrac} 1 0`}>{@render winBox(secondaryKinds[0], 'sec')}</div>
              <div
                class="split split-y"
                role="separator"
                aria-orientation="horizontal"
                use:splitter={{ axis: 'y', onMove: (f) => (secFrac = clamp(f, 0.15, 0.85)), onEnd: () => writeJson('kv-lib-sec-frac', secFrac) }}
              ></div>
              <div class="slot" style:flex={`${1 - secFrac} 1 0`}>{@render winBox(secondaryKinds[1], 'sec')}</div>
            </div>
          </div>
        {:else}
          <div class="ws-stack">
            {@render mainColumn()}
            <div class="sec-row">
              <div class="slot">{@render winBox(secondaryKinds[0], 'sec')}</div>
              <div class="slot">{@render winBox(secondaryKinds[1], 'sec')}</div>
            </div>
          </div>
        {/if}
      {/if}
    </section>
  </div>
</div>

{#snippet scopeSelect()}
  <select
    id="lib-scope-select"
    value={scope}
    onchange={onScopeChange}
    title="All libraries, or the libraries of a starred project — choose Browse to pick another project"
  >
    <option value={ALL}>All libraries</option>
    {#if scopeOptions.length}
      <optgroup label="Project libraries">
        {#each scopeOptions as p (p.id)}
          <option value={p.id}>{p.starred ? '★ ' : ''}{p.title} — {p.id}</option>
        {/each}
      </optgroup>
    {/if}
    <option value="__browse__">Browse projects…</option>
  </select>
  <button
    class="lib-icon-btn scope-tool"
    onclick={() => (projectBrowserOpen = true)}
    title="Browse projects"
    aria-label="Browse projects"
  >
    <Icon name="folder" size={14} />
  </button>
  {#if scope !== ALL}
    <button
      class="lib-icon-btn scope-tool star"
      class:active={isStarred(scope)}
      onclick={() => toggleStar(scope)}
      title={isStarred(scope) ? 'Remove this project from the starred fast menu' : 'Star this project for the fast menu'}
      aria-label={isStarred(scope) ? 'Unstar project' : 'Star project'}
      aria-pressed={isStarred(scope)}
    >
      <Icon name="star" size={14} filled={isStarred(scope)} />
    </button>
  {/if}
{/snippet}

{#if projectBrowserOpen}
  <ProjectBrowser
    {projects}
    currentId={scope === ALL ? '' : scope}
    onOpen={(id) => setScope(id)}
    onClose={() => (projectBrowserOpen = false)}
    onRefresh={() => void refreshProjects()}
    {isStarred}
    toggleStar={toggleStar}
    showImport={false}
    loading={loadingProjects}
    description="Select a project to show its libraries, or star it to add it to the fast scope menu."
    openLabel="Show project libraries"
  />
{/if}

<style>
  .libpage {
    height: 100%;
    display: flex;
    flex-direction: column;
    background: radial-gradient(circle at 15% -10%, rgba(78, 163, 255, 0.1), transparent 36%), var(--bg);
    color: var(--text);
    overflow: hidden;
  }
  .libtopbar {
    flex: 0 0 52px;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 0 14px;
    background: color-mix(in srgb, var(--panel) 88%, transparent);
    border-bottom: 1px solid var(--border);
    backdrop-filter: blur(14px);
    z-index: 5;
  }
  .libbrand {
    display: flex;
    align-items: center;
    gap: 9px;
    flex: 0 0 auto;
  }
  .libbrand-mark {
    width: 28px;
    height: 28px;
    border-radius: 8px;
    background: linear-gradient(145deg, #35c7ff, #3f7bff 55%, #9b6bff);
    box-shadow: 0 4px 14px rgba(63, 123, 255, 0.35);
    display: grid;
    place-items: center;
    color: white;
    font-weight: 800;
    font-size: 13px;
    letter-spacing: -0.04em;
  }
  .libbrand-name {
    font-size: 13.5px;
    font-weight: 700;
    line-height: 1.1;
  }
  .libbrand-sub {
    font-size: 9px;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--text-muted);
    margin-top: 2px;
  }
  .lib-project-picker {
    display: flex;
    align-items: center;
    gap: 7px;
    min-width: 0;
    flex: 1 1 320px;
    max-width: 520px;
  }
  .lib-project-picker label {
    font-size: 10px;
    font-weight: 600;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
    flex: 0 0 auto;
  }
  .lib-project-picker select {
    min-width: 0;
    width: 100%;
    height: 30px;
    padding: 0 24px 0 9px;
    background-color: var(--panel-2);
    border-color: var(--border);
    font-weight: 600;
    font-size: 11.5px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .lib-stats {
    display: flex;
    flex-direction: column;
    gap: 1px;
    font-size: 9.5px;
    color: var(--text-muted);
    font-family: var(--mono);
    flex: 0 0 auto;
    white-space: nowrap;
  }
  .lib-stats strong {
    color: var(--text-dim);
  }
  .lib-top-actions {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 0 0 auto;
  }
  .lib-link-btn {
    display: inline-flex;
    align-items: center;
    height: 28px;
    padding: 0 10px;
    border-radius: 7px;
    border: 1px solid var(--border);
    background: var(--panel-2);
    color: var(--text-dim);
    font-size: 11px;
    font-weight: 600;
    text-decoration: none;
    white-space: nowrap;
  }
  .lib-link-btn:hover {
    color: var(--text);
    border-color: var(--border-strong);
    background: var(--panel-3);
  }
  .lib-icon-btn {
    width: 30px;
    height: 30px;
    border-radius: 8px;
    display: grid;
    place-items: center;
    color: var(--text-dim);
    border: 1px solid transparent;
  }
  .lib-icon-btn:hover {
    color: var(--text);
    background: var(--hover);
    border-color: var(--border);
  }
  .liberror {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 12px;
    background: rgba(255, 107, 116, 0.1);
    border-bottom: 1px solid rgba(255, 107, 116, 0.3);
    color: var(--red);
    font-size: 11px;
  }
  .liberror button {
    margin-left: auto;
    color: var(--red);
    opacity: 0.75;
    font-weight: 700;
  }
  .lib-segmented {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 2px;
    padding: 2px;
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 9px;
    flex: 0 0 auto;
  }
  .lib-segmented button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    height: 26px;
    border-radius: 6px;
    color: var(--text-dim);
    font-size: 10.5px;
    font-weight: 600;
  }
  .lib-segmented button:hover {
    color: var(--text);
    background: var(--hover);
  }
  .lib-segmented button.active {
    color: var(--accent-strong);
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent-border);
  }
  .lib-col-title {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 0 2px 7px;
    font-size: 9.5px;
    font-weight: 800;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--text-muted);
    flex: 0 0 auto;
  }
  .lib-col-count {
    font-family: var(--mono);
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 0;
    color: var(--text-dim);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 99px;
    padding: 0 5px;
  }
  .lib-search {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 8px;
    margin-bottom: 7px;
    border: 1px solid var(--border);
    border-radius: 7px;
    background: var(--input-bg);
    color: var(--text-muted);
  }
  .lib-search-icon {
    display: grid;
    place-items: center;
    flex: 0 0 auto;
  }
  .lib-search input {
    flex: 1 1 auto;
    min-width: 0;
    border: none;
    background: transparent;
    box-shadow: none;
    padding: 0;
    font-size: 11px;
    color: var(--text);
  }
  .lib-search input:focus {
    box-shadow: none;
    border: none;
  }
  .lib-scroll {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding-bottom: 8px;
  }
  .lib-item-row {
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: 5px 7px;
    border-radius: 6px;
    border: 1px solid transparent;
    text-align: left;
    color: var(--text-dim);
    flex: 0 0 auto;
  }
  .lib-item-row:hover {
    background: var(--hover);
    color: var(--text);
  }
  .lib-item-row.active {
    background: var(--accent-soft);
    border-color: var(--accent-border);
    color: var(--text);
  }
  .lib-item-name {
    font-family: var(--mono);
    font-size: 10.5px;
    font-weight: 600;
    color: inherit;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lib-item-sub {
    font-size: 9.5px;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lib-main-state {
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 24px;
    text-align: center;
    color: var(--text-muted);
    font-size: 12px;
  }
  .lib-main-state.error {
    color: var(--amber);
  }
  .lib-empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    padding: 18px 8px;
    text-align: center;
    color: var(--text-muted);
    font-size: 10.5px;
    line-height: 1.4;
  }
  .lib-empty strong {
    color: var(--text-dim);
    font-size: 11px;
  }
  .lib-spinner {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    border: 2px solid var(--border);
    border-top-color: var(--accent);
    animation: lib-spin 0.8s linear infinite;
    display: inline-block;
  }
  .lib-spinner.small {
    width: 11px;
    height: 11px;
    border-width: 1.5px;
  }
  @keyframes lib-spin {
    to {
      transform: rotate(360deg);
    }
  }
  .lib-detail-badges {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
    margin-bottom: 6px;
  }
  .lib-badge {
    display: inline-flex;
    align-items: center;
    padding: 1px 5px;
    border-radius: 5px;
    border: 1px solid var(--border);
    background: var(--panel);
    color: var(--text-dim);
    font-family: var(--mono);
    font-size: 9px;
    line-height: 1.35;
  }
  .lib-badge.accent {
    color: var(--accent-strong);
    border-color: var(--accent-border);
    background: var(--accent-soft);
  }
  .lib-detail-title {
    font-family: var(--mono);
    font-size: 12.5px;
    font-weight: 700;
    color: var(--text);
    overflow-wrap: anywhere;
    line-height: 1.3;
  }
  .lib-copy-btn {
    margin-top: 7px;
    height: 24px;
    padding: 0 8px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--panel);
    color: var(--text-dim);
    font-size: 10px;
    font-weight: 600;
  }
  .lib-copy-btn:hover {
    color: var(--text);
    border-color: var(--border-strong);
    background: var(--panel-3);
  }
  .lib-desc {
    margin: 0;
    font-size: 11px;
    line-height: 1.45;
    color: var(--text-dim);
    overflow-wrap: anywhere;
  }
  .lib-props {
    display: grid;
    grid-template-columns: minmax(70px, 34%) minmax(0, 1fr);
    gap: 3px 8px;
    margin: 0;
    font-size: 10px;
    line-height: 1.35;
  }
  .lib-props dt {
    color: var(--text-muted);
    overflow-wrap: anywhere;
  }
  .lib-props dd {
    margin: 0;
    color: var(--text-dim);
    font-family: var(--mono);
    font-size: 9.5px;
    overflow-wrap: anywhere;
  }
  .lib-props a {
    color: var(--accent-strong);
    text-decoration: none;
  }
  .lib-props a:hover {
    text-decoration: underline;
  }
  .lib-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }
  .lib-tag {
    font-size: 9px;
    color: var(--text-dim);
    background: var(--panel-2);
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 1px 5px;
  }
  .lib-tag.mono {
    font-family: var(--mono);
  }
  .lib-overline {
    text-decoration: overline;
  }
  .lib-data-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 10px;
  }
  .lib-data-table th {
    position: sticky;
    top: 0;
    background: var(--panel-2);
    color: var(--text-muted);
    font-size: 8.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    text-align: left;
    padding: 4px 5px;
    border-bottom: 1px solid var(--border);
    z-index: 1;
  }
  .lib-data-table td {
    padding: 3px 5px;
    border-bottom: 1px solid color-mix(in srgb, var(--border) 65%, transparent);
    color: var(--text-dim);
    vertical-align: top;
    overflow-wrap: anywhere;
  }
  .lib-data-table td.mono {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text);
  }
  .lib-data-table td.muted {
    color: var(--text-muted);
  }

  .lib-global-search {
    flex: 1 1 260px;
    max-width: 420px;
    display: flex;
    align-items: center;
    gap: 6px;
    height: 30px;
    padding: 0 8px;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--input-bg);
    color: var(--text-muted);
    min-width: 0;
  }
  .lib-global-search input {
    flex: 1 1 auto;
    min-width: 0;
    border: none;
    background: transparent;
    box-shadow: none;
    padding: 0;
    font-size: 11.5px;
    color: var(--text);
  }
  .lib-global-search input:focus {
    box-shadow: none;
    border: none;
  }
  .lib-clear {
    color: var(--text-muted);
    font-weight: 700;
    font-size: 14px;
    line-height: 1;
    padding: 0 2px;
  }
  .lib-clear:hover {
    color: var(--text);
  }
  .lib-segmented {
    grid-template-columns: 1fr 1fr;
  }
  .lib-search-info {
    font-size: 9.5px;
    color: var(--text-muted);
    padding: 0 3px 6px;
    font-family: var(--mono);
    flex: 0 0 auto;
  }
  .lib-src-tag {
    display: inline-block;
    font-family: var(--mono);
    font-size: 8.5px;
    padding: 0 3px;
    border-radius: 3px;
    border: 1px solid var(--border);
    color: var(--text-muted);
  }
  .lib-source-card {
    padding: 7px 8px;
    border: 1px solid var(--border);
    border-radius: 7px;
    background: var(--panel-2);
    margin-bottom: 4px;
    flex: 0 0 auto;
  }
  .lib-source-name {
    font-size: 11px;
    font-weight: 700;
    color: var(--text);
  }
  .lib-source-meta {
    font-size: 9.5px;
    color: var(--text-muted);
    font-family: var(--mono);
    line-height: 1.45;
    margin-top: 2px;
  }
  .lib-note {
    font-size: 10px;
    color: var(--text-muted);
    padding: 6px 4px;
    line-height: 1.4;
  }
  .lib-link-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 4px 6px;
    border-radius: 5px;
    text-align: left;
    color: var(--accent-strong);
    font-size: 10px;
  }
  .lib-link-row:hover {
    background: var(--hover);
  }
  .lib-link-row .mono {
    font-family: var(--mono);
    overflow-wrap: anywhere;
  }
  .lib-muted {
    font-size: 10px;
    color: var(--text-muted);
    display: flex;
    align-items: center;
    gap: 5px;
  }
  .lib-muted.small {
    font-size: 9px;
    margin-top: 3px;
  }
  .lib-muted.mono,
  .lib-desc.mono {
    font-family: var(--mono);
  }
  .lib-model-ref {
    padding: 5px 0;
    border-bottom: 1px solid color-mix(in srgb, var(--border) 65%, transparent);
  }
  .lib-model-line {
    display: flex;
    align-items: center;
    gap: 5px;
    margin-bottom: 2px;
  }
  .lib-model-path {
    font-family: var(--mono);
    font-size: 9.5px;
    color: var(--text-dim);
    overflow-wrap: anywhere;
  }
  .lib-status {
    flex: 0 0 auto;
    white-space: nowrap;
    font-size: 8.5px;
    font-weight: 800;
    text-transform: uppercase;
    padding: 0 4px;
    border-radius: 4px;
    border: 1px solid var(--border);
  }
  .lib-status.ok {
    color: var(--green, #3fb950);
    border-color: color-mix(in srgb, var(--green, #3fb950) 45%, transparent);
  }
  .lib-status.bad {
    color: var(--red);
    border-color: color-mix(in srgb, var(--red) 45%, transparent);
  }
  .lib-status.warn {
    color: var(--amber, #d29922);
    border-color: color-mix(in srgb, var(--amber, #d29922) 45%, transparent);
  }
  .lib-inline-link {
    color: var(--accent-strong);
    font-family: inherit;
    font-size: inherit;
    padding: 0;
    text-align: left;
    overflow-wrap: anywhere;
  }
  .lib-inline-link:hover {
    text-decoration: underline;
  }
  .lib-copy-btn.as-link {
    display: inline-flex;
    align-items: center;
    text-decoration: none;
  }

  .lib-layout-toggle {
    display: flex;
    gap: 2px;
    padding: 2px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--panel-2);
  }
  .lib-layout-toggle button {
    height: 24px;
    padding: 0 9px;
    border-radius: 6px;
    font-size: 10.5px;
    font-weight: 700;
    color: var(--text-dim);
  }
  .lib-layout-toggle button.active {
    color: var(--accent-strong);
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent-border);
  }
  .lib-main-state.warn {
    color: var(--amber);
  }

  /* --- page layout: sidebar + workspace ------------------------------------ */
  .libbody {
    position: relative;
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    overflow: hidden;
  }
  .sidebar {
    flex: 0 0 auto;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: 8px 8px 0;
    background: color-mix(in srgb, var(--panel) 80%, transparent);
    border-right: 1px solid var(--border);
  }
  .sidebar.hidden {
    display: none;
  }
  .sidebar.drawer {
    position: absolute;
    z-index: 20;
    top: 0;
    bottom: 0;
    left: 0;
    background: var(--panel);
    box-shadow: 0 10px 40px rgba(0, 0, 0, 0.35);
  }
  .drawer-backdrop {
    position: absolute;
    inset: 0;
    z-index: 19;
    background: rgba(0, 0, 0, 0.35);
    border: none;
    padding: 0;
  }
  .side-resizer {
    flex: 0 0 5px;
    margin-left: -3px;
    cursor: col-resize;
    z-index: 2;
    touch-action: none;
  }
  .side-resizer:hover,
  :global(.side-resizer.dragging) {
    background: var(--accent-border);
  }
  .tree-wrap {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .tree-wrap.hidden {
    display: none;
  }
  .lib-project-picker .scope-tool {
    flex: 0 0 auto;
  }
  .lib-project-picker .scope-tool.star.active {
    color: #f5b301;
  }
  .lib-project-picker.in-sidebar {
    max-width: none;
    flex: 0 0 auto;
    margin-bottom: 8px;
  }
  .ws {
    position: relative;
    flex: 1 1 auto;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    padding: 8px;
    gap: 8px;
    background: var(--bg);
  }
  .ws.narrow {
    overflow-y: auto;
  }
  .ws-checks {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: color-mix(in srgb, var(--panel) 60%, transparent);
  }
  .ws-checks.hidden {
    display: none;
  }
  .ws-single,
  .ws-wide,
  .ws-stack {
    flex: 1 1 auto;
    min-height: 0;
    min-width: 0;
    display: flex;
  }
  .ws-wide {
    flex-direction: row;
  }
  .ws-wide-main,
  .col-sec {
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .ws-stack {
    flex-direction: column;
    gap: 8px;
  }
  .col-main {
    flex: 1 1 auto;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .ws-stack > .col-main {
    flex: 62 1 0;
  }
  .sec-row {
    flex: 38 1 0;
    min-height: 220px;
    display: flex;
    gap: 8px;
  }
  .sec-row > .slot {
    flex: 1 1 0;
  }
  .slot {
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .slot-main {
    flex: 1 1 0;
  }
  .slot-details {
    flex: 0 0 auto;
  }
  /* Narrow: one scrolling column, fixed-height windows. */
  .ws.narrow .ws-single,
  .ws.narrow .ws-stack {
    flex: 0 0 auto;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .ws.narrow .col-main {
    flex: 0 0 auto;
    gap: 8px;
  }
  .ws.narrow .slot-main {
    flex: 0 0 auto;
    height: max(300px, 58vh);
  }
  .ws.narrow .slot-details {
    flex: 0 0 auto;
  }
  .ws.narrow .sec-row {
    flex: 0 0 auto;
    flex-direction: column;
    min-height: 0;
  }
  .ws.narrow .sec-row > .slot {
    flex: 0 0 auto;
    height: 300px;
  }
  .ws.narrow .sec-row > .slot:has(.win.empty) {
    height: auto;
  }
  .split {
    flex: 0 0 8px;
    position: relative;
    touch-action: none;
  }
  .split::after {
    content: '';
    position: absolute;
    border-radius: 2px;
    background: transparent;
    transition: background 0.12s;
  }
  .split-x {
    cursor: col-resize;
  }
  .split-x::after {
    top: 0;
    bottom: 0;
    left: 3px;
    width: 2px;
  }
  .split-y {
    cursor: row-resize;
  }
  .split-y::after {
    left: 0;
    right: 0;
    top: 3px;
    height: 2px;
  }
  .split:hover::after,
  :global(.split.dragging)::after {
    background: var(--accent-border);
  }

  /* --- windows --------------------------------------------------------------- */
  .win {
    position: relative;
    flex: 1 1 auto;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
    background: var(--bg);
  }
  .win.main {
    border-color: color-mix(in srgb, var(--accent-border) 70%, var(--border));
  }
  .win.empty {
    background: color-mix(in srgb, var(--panel) 50%, var(--bg));
  }
  .win-3d {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }
  .win-head {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 4px;
    min-height: 32px;
    padding: 3px 6px 3px 8px;
    min-width: 0;
    border-bottom: 1px solid var(--border);
    background: var(--panel-2);
  }
  .win-kind {
    flex: 0 0 auto;
    font-size: 9px;
    font-weight: 800;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .win-title {
    min-width: 0;
    flex: 0 1 auto;
    font-family: var(--mono);
    font-size: 11px;
    font-weight: 600;
    color: var(--text);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .unit-picker {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    margin-left: 6px;
    flex: 0 1 auto;
    min-width: 0;
  }
  .unit-btn {
    min-width: 20px;
    height: 20px;
    padding: 0 5px;
    font-size: 10px;
    font-weight: 700;
    line-height: 1;
    border: 1px solid var(--border);
    border-radius: 4px;
    background: var(--panel-2);
    color: var(--text-muted);
    cursor: pointer;
  }
  .unit-btn:hover:not(:disabled) {
    color: var(--text);
  }
  .unit-btn.active {
    color: var(--accent-strong);
    border-color: var(--accent-strong);
    background: color-mix(in srgb, var(--accent-strong) 12%, var(--panel-2));
  }
  .unit-btn:disabled {
    opacity: 0.4;
    cursor: default;
  }
  .unit-btn.demorgan {
    margin-left: 4px;
  }
  .unit-select {
    height: 20px;
    max-width: 150px;
    padding: 0 18px 0 5px;
    font-size: 10px;
  }
  tr.unit-current td {
    background: color-mix(in srgb, var(--accent-strong) 6%, transparent);
  }
  .win-spacer {
    flex: 1 1 auto;
    min-width: 0;
  }
  .win-btn {
    flex: 0 0 auto;
    height: 22px;
    min-width: 24px;
    padding: 0 6px;
    border-radius: 6px;
    border: 1px solid var(--border);
    background: var(--panel);
    color: var(--text-dim);
    font-size: 12px;
    font-weight: 700;
    display: inline-grid;
    place-items: center;
  }
  .win-btn:hover {
    color: var(--accent-strong);
    border-color: var(--accent-border);
  }
  .win-empty {
    flex: 1 1 auto;
    min-height: 44px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 4px;
    padding: 8px 12px;
    text-align: center;
    font-size: 11px;
    color: var(--text-muted);
  }
  .win-msg.warn {
    color: var(--amber);
  }
  .win-note {
    font-size: 10px;
  }
  .ws.narrow .win.empty .win-empty,
  .sec-row .win.empty .win-empty {
    flex: 0 1 auto;
  }

  /* --- details tabs -------------------------------------------------------- */
  .details {
    flex: 1 1 auto;
    min-height: 0;
    display: flex;
    flex-direction: column;
    border: 1px solid var(--border);
    border-radius: 8px;
    overflow: hidden;
    background: color-mix(in srgb, var(--panel) 72%, var(--bg));
  }
  .details.collapsed {
    flex: 0 0 auto;
  }
  .slot-details:has(.details.collapsed) {
    margin-top: 8px;
  }
  .tabs {
    flex: 0 0 auto;
    display: flex;
    align-items: center;
    gap: 2px;
    min-height: 32px;
    padding: 3px 6px;
    border-bottom: 1px solid var(--border);
    background: var(--panel-2);
    overflow-x: auto;
    scrollbar-width: none;
  }
  .details.collapsed .tabs {
    border-bottom: none;
  }
  .tabs button[role='tab'] {
    flex: 0 0 auto;
    height: 24px;
    padding: 0 9px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 600;
    color: var(--text-dim);
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .tabs button[role='tab']:hover {
    color: var(--text);
    background: var(--hover);
  }
  .tabs button[role='tab'].active {
    color: var(--accent-strong);
    background: var(--accent-soft);
    box-shadow: inset 0 0 0 1px var(--accent-border);
  }
  .tab-count {
    font-family: var(--mono);
    font-size: 9px;
    color: var(--text-muted);
  }
  .chev {
    display: inline-grid;
    transition: transform 0.12s;
  }
  .chev.up {
    transform: rotate(180deg);
  }
  .tab-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow: auto;
    padding: 10px 12px 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .ws.narrow .tab-body {
    max-height: 50vh;
  }
  .lib-detail-head-inline {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 10px;
  }
  .lib-detail-head-inline .lib-detail-badges {
    margin: 0;
  }
  .lib-subhead {
    margin: 6px 0 2px;
    font-size: 9.5px;
    font-weight: 800;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .lib-user-row {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .lib-user-row .lib-link-row {
    flex: 1 1 auto;
    min-width: 0;
  }
  .lib-user-row.current .lib-link-row {
    background: var(--accent-soft);
  }
  .lib-props {
    max-width: 900px;
  }
  .lib-data-table {
    max-width: 900px;
  }

  /* --- focus + compact top bar ------------------------------------------------ */
  .libpage :global(button:focus-visible),
  .libpage :global(a:focus-visible),
  .libpage :global(select:focus-visible),
  .libpage :global(input:focus-visible) {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .libtopbar {
    min-width: 0;
    overflow: hidden;
  }
  .lib-global-search {
    max-width: 520px;
  }
  @media (max-width: 1400px) {
    .lib-stats {
      display: none;
    }
  }
  .libpage.compact .libtopbar {
    gap: 6px;
    padding: 0 8px;
  }
  .libpage.compact .libbrand-text,
  .libpage.compact .lib-link-btn {
    display: none;
  }
  .libpage.compact .lib-project-picker {
    flex: 0 1 200px;
  }
  .libpage.compact .lib-project-picker label {
    display: none;
  }
  .libpage.compact .lib-global-search {
    flex: 1 1 auto;
    max-width: none;
  }
  .libpage.compact .lib-layout-toggle button {
    padding: 0 6px;
  }
  .libpage.tiny .libbrand {
    display: none;
  }
</style>
