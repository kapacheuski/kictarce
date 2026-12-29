import {
  fetchBom,
  fetchLinkMap,
  fetchPcbScene,
  fetchProject,
  fetchProjects,
  fetchSchematicScene,
  fetchStackup,
} from './api';
import { fetchAuthMe } from './authApi';
import { applyTheme, colorForNet, resolveTheme, type ResolvedTheme, type ThemeMode } from './theme';
import {
  applyBuiltinPreset,
  makeDefaultLayerStates,
} from './presets';
import type {
  BomResponse,
  HighlightEntry,
  PinRef,
  HoverInfo,
  LayerState,
  LinkMap,
  LinkNet,
  PcbAppearance,
  PcbFootprint,
  PcbScene,
  ProjectDetail,
  SavedPreset,
  SchematicAppearance,
  SchematicScene,
  SchematicSymbol,
  SelectionInfo,
  StackupResponse,
} from './types';

const THEME_KEY = 'kv-theme';
const LAST_PROJECT_KEY = 'kv-last-project';
const STARRED_KEY = 'kv-starred-projects';
const PRESETS_KEY = 'kv-pcb-presets';
const APPEARANCE_KEY = (projectId: string) => `kv-pcb-appearance:${projectId}`;
const SCHEMATIC_APPEARANCE_KEY = (projectId: string) => `kv-schematic-appearance:${projectId}`;

function loadStarredProjects(): string[] {
  try {
    const raw = localStorage.getItem(STARRED_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) return parsed.filter((v): v is string => typeof v === 'string');
    }
  } catch {}
  return [];
}

function defaultAppearance(pcb: PcbScene | null): PcbAppearance {
  const defaults = pcb?.defaultAppearance;
  return {
    layerStates: pcb ? makeDefaultLayerStates(pcb.layers) : {},
    collapsedGroups: { mask: true, paste: true, adhesive: true, mechanical: false, fabrication: true, documentation: true, user: true },
    objectOpacity: { ...(defaults?.objectOpacity ?? { tracks: 1, vias: 1, pads: 1, zones: 0.35 }) },
    filters: {
      ...(defaults?.filters ?? {
        references: true,
        values: false,
        footprintText: false,
        hiddenText: false,
        padNumbers: false,
        trackNetNames: true,
      }),
      trackNetNames: defaults?.filters?.trackNetNames ?? true,
    },
    presetName: 'usual',
    zoneMode: defaults?.zoneMode ?? 'filled',
    showRatsnest: defaults?.showRatsnest ?? true,
    activeSide: 'top',
    activeLayer: null,
    mirror: false,
    highContrast: false,
  };
}

function loadUserPresets(): Record<string, SavedPreset> {
  try {
    const raw = localStorage.getItem(PRESETS_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === 'object') return parsed as Record<string, SavedPreset>;
    }
  } catch {}
  return {};
}

export type ViewPane = 'schematic' | 'pcb' | '3d';
const VIEW_PANES: ViewPane[] = ['schematic', 'pcb', '3d'];

export class AppState {
  // project + data
  projects = $state.raw<ProjectDetail[]>([]);
  projectsLoading = $state(true);
  projectId = $state('');
  starredProjects = $state<string[]>([]);
  projectBrowserOpen = $state(false);
  importDialogOpen = $state(false);
  githubDialogOpen = $state(false);
  showMismatchReport = $state(false);
  project = $state.raw<ProjectDetail | null>(null);
  schScene = $state.raw<SchematicScene | null>(null);
  pcbScene = $state.raw<PcbScene | null>(null);
  linkMap = $state.raw<LinkMap | null>(null);
  bom = $state.raw<BomResponse | null>(null);
  stackup = $state.raw<StackupResponse | null>(null);
  loadingProject = $state(false);
  loadingSch = $state(false);
  loadingPcb = $state(false);
  loadingBom = $state(false);
  loadingStackup = $state(false);
  errorMessage = $state('');
  toast = $state<{ message: string; kind: 'info' | 'warn' | 'error' } | null>(null);
  saving = $state(false);

  // navigation / view
  viewMode = $state<'schematic' | 'split' | 'pcb' | '3d'>('split');
  sheetId = $state('');
  activePane = $state<'schematic' | 'pcb'>('schematic');
  splitOrientation = $state<'vertical' | 'horizontal'>('vertical');
  divider = $state(0.5);
  /** Panes shown in split view (canonical order schematic, pcb, 3d; 2–3 of them). */
  splitPanes = $state<ViewPane[]>(['schematic', 'pcb']);
  divider3d = $state(0.5);
  sidebarLeft = $state(true);
  sidebarRight = $state(true);
  leftWidth = $state(276);
  rightWidth = $state(326);
  inspectorExpanded = $state(true);
  inspectorHeight = $state(220);
  private _sidebarResizeCleanup: (() => void) | null = null;
  private _inspectorResizeCleanup: (() => void) | null = null;
  rightTab = $state<'nets' | 'bom' | 'stackup'>('nets');
  netFilter = $state('');
  netClassFilter = $state('');
  netScope = $state<'all' | 'schematic' | 'pcb'>('all');
  bomFilter = $state('');
  bomDnpOnly = $state(false);
  revealOther = $state(true);
  showShortcuts = $state(false);
  commandOpen = $state(false);
  showDiagnostics = $state(false);

  // theme
  themeMode = $state<ThemeMode>('system');
  resolvedTheme = $state<ResolvedTheme>('dark');

  // interaction
  highlighted = $state<HighlightEntry[]>([]);
  selectedRefs = $state<string[]>([]);
  /** Primary selected reference (kept in sync with selectedRefs for single selection). */
  get selectedRef(): string {
    return this.selectedRefs[0] || '';
  }
  set selectedRef(value: string) {
    this.selectedRefs = value ? [value] : [];
  }
  /** The clicked pin; it counts only while its part is selected. */
  selectedPin = $state<PinRef | null>(null);
  selection = $state<SelectionInfo | null>(null);
  hover = $state<HoverInfo | null>(null);
  bomGroupByPart = $state(false);
  /** null = automatic default fields; array = explicit selected field names (may be empty). */
  bomPartFields = $state<string[] | null>(null);
  units = $state<'mm' | 'mil'>('mm');
  probeMode = $state<'net' | 'component'>('net');
  rulerMode = $state(false);
  /** Box-select tool: a plain drag draws a selection rectangle instead of panning. */
  boxSelectMode = $state(false);
  /** How much non-highlighted content is dimmed (veil opacity, 0..0.95). */
  dimStrength = $state(0.66);
  /** Opacity of the copper areas of a highlighted net, all layers together (0..1). */
  highlightFill = $state(0.25);
  /** Colour highlighted copper by its layer or by the colour of the net. */
  highlightColors = $state<'layer' | 'net'>('layer');

  // pcb appearance
  pcbAppearance = $state<PcbAppearance>(defaultAppearance(null));
  userPresets = $state<Record<string, SavedPreset>>({});

  // schematic appearance / field visibility
  schematicAppearance = $state<SchematicAppearance>({ fieldVisibility: {} });

  // realtime / status
  liveStatus = $state<'connecting' | 'connected' | 'reconnecting' | 'offline'>('connecting');
  lastUpdate = $state<Date | null>(null);
  revision = $state('');
  updateCounter = $state(0);

  private _loadSeq = 0;
  /** Incremented per sheet request (loadSheet / reloadFromDisk). */
  private _sheetSeq = 0;
  /** Incremented per BOM / stackup request. */
  private _bomSeq = 0;
  private _stackupSeq = 0;
  private _persistTimer: number | null = null;
  private _persistProjectId = '';
  private _eventSource: EventSource | null = null;
  private _reloadTimer: number | null = null;
  private _toastTimer: number | null = null;
  private _pollTimer: number | null = null;
  // Cached link-map indexes, rebuilt when the link map changes.
  private _linkIndexKey = '';
  private _linkBySchId = new Map<number, LinkNet>();
  private _linkBySchName = new Map<string, LinkNet>();
  private _linkByPcbId = new Map<number, LinkNet>();
  private _linkByPcbName = new Map<string, LinkNet>();

  async init(): Promise<void> {
    const params = new URLSearchParams(window.location.search);
    let hasSavedStarred = false;
    try {
      hasSavedStarred = localStorage.getItem(STARRED_KEY) != null;
    } catch {}
    this.starredProjects = loadStarredProjects();
    const savedTheme = (localStorage.getItem(THEME_KEY) as ThemeMode) || 'system';
    const urlTheme = params.get('theme') as ThemeMode | null;
    this.themeMode = urlTheme && ['dark', 'light', 'system'].includes(urlTheme) ? urlTheme : savedTheme;
    this.resolvedTheme = applyTheme(this.themeMode);
    try {
      const savedDim = localStorage.getItem('kv-dim-strength');
      if (savedDim != null) {
        const val = Number(savedDim);
        if (!Number.isNaN(val)) this.dimStrength = Math.max(0, Math.min(0.95, val));
      }
      const savedFill = Number(localStorage.getItem('kv-highlight-fill') ?? NaN);
      if (!Number.isNaN(savedFill)) this.highlightFill = Math.max(0, Math.min(1, savedFill));
      if (localStorage.getItem('kv-highlight-colors') === 'net') this.highlightColors = 'net';
      const savedLeft = localStorage.getItem('kv-left-width');
      if (savedLeft != null) {
        const val = Number(savedLeft);
        if (!Number.isNaN(val)) this.leftWidth = this.clampLeftWidth(val);
      }
      const savedRight = localStorage.getItem('kv-right-width');
      if (savedRight != null) {
        const val = Number(savedRight);
        if (!Number.isNaN(val)) this.rightWidth = this.clampRightWidth(val);
      }
      const savedInspectorOpen = localStorage.getItem('kv-inspector-expanded');
      if (savedInspectorOpen != null) this.inspectorExpanded = savedInspectorOpen !== '0';
      const savedInspectorHeight = localStorage.getItem('kv-inspector-height');
      if (savedInspectorHeight != null) {
        const val = Number(savedInspectorHeight);
        if (!Number.isNaN(val)) this.inspectorHeight = this.clampInspectorHeight(val);
      }
      const savedProbeMode = localStorage.getItem('kv-probe-mode');
      if (savedProbeMode === 'net' || savedProbeMode === 'component') this.probeMode = savedProbeMode;
    } catch {}
    window.matchMedia('(prefers-color-scheme: light)').addEventListener('change', () => {
      if (this.themeMode === 'system') {
        this.resolvedTheme = applyTheme('system');
      }
    });
    this.userPresets = loadUserPresets();

    try {
      this.projects = await fetchProjects();
    } catch (err) {
      this.errorMessage = `Could not list projects: ${(err as Error).message}`;
    } finally {
      this.projectsLoading = false;
    }

    const urlProject = params.get('project');
    const lastProject = localStorage.getItem(LAST_PROJECT_KEY);
    let chosen = '';
    if (urlProject) {
      const match = this.projects.find((p) => p.id === urlProject || p.id.endsWith('/' + urlProject) || p.id.split('/').pop() === urlProject);
      chosen = match ? match.id : urlProject;
    } else if (lastProject && this.projects.some((p) => p.id === lastProject)) {
      chosen = lastProject;
    } else if (this.projects.length) {
      chosen = this.projects[0].id;
    }
    if (chosen) {
      if (!hasSavedStarred && !this.starredProjects.includes(chosen)) {
        this.starredProjects = [chosen];
        this.persistStarred();
      }
      await this.openProject(chosen, { fromUrl: true });
    }
    this.connectEvents();
  }

  async refreshProjects(): Promise<void> {
    try {
      this.projects = await fetchProjects();
    } catch {}
  }

  persistStarred(): void {
    try {
      localStorage.setItem(STARRED_KEY, JSON.stringify(this.starredProjects));
    } catch {}
  }

  isStarred(projectId: string): boolean {
    return !!projectId && this.starredProjects.includes(projectId);
  }

  toggleStarProject(projectId: string): void {
    if (!projectId) return;
    this.starredProjects = this.starredProjects.includes(projectId)
      ? this.starredProjects.filter((id) => id !== projectId)
      : [...this.starredProjects, projectId];
    this.persistStarred();
  }

  openProjectBrowser(): void {
    this.projectBrowserOpen = true;
    void this.refreshProjects();
  }

  closeProjectBrowser(): void {
    this.projectBrowserOpen = false;
  }

  openImportDialog(): void {
    this.projectBrowserOpen = false;
    this.importDialogOpen = true;
  }

  closeImportDialog(): void {
    this.importDialogOpen = false;
  }

  openGithubDialog(): void {
    this.githubDialogOpen = true;
  }

  closeGithubDialog(): void {
    this.githubDialogOpen = false;
  }

  openMismatchReport(): void {
    this.showMismatchReport = true;
  }

  closeMismatchReport(): void {
    this.showMismatchReport = false;
  }

  async openProject(projectId: string, opts: { fromUrl?: boolean } = {}): Promise<void> {
    const seq = ++this._loadSeq;
    // Write any pending (debounced) appearance before switching projects.
    this.flushPersistAppearance();
    this.projectId = projectId;
    this.initSchematicAppearance();
    this.loadingProject = true;
    this.errorMessage = '';
    this.toast = null;
    this.schScene = null;
    this.pcbScene = null;
    this.linkMap = null;
    this.bom = null;
    this.stackup = null;
    this.highlighted = [];
    this.selectedRefs = [];
    this.selection = null;
    this.sheetId = '';
    this.revision = '';
    localStorage.setItem(LAST_PROJECT_KEY, projectId);

    const params = new URLSearchParams(window.location.search);
    const urlView = params.get('view');
    if (urlView && ['schematic', 'split', 'pcb', '3d'].includes(urlView)) {
      this.viewMode = urlView as typeof this.viewMode;
    }
    const urlPanes = (params.get('panes') || '').split(',').filter((p): p is ViewPane => (VIEW_PANES as string[]).includes(p));
    if (params.get('split3d') === '1') urlPanes.push('schematic', 'pcb', '3d');
    if (new Set(urlPanes).size >= 2) this.splitPanes = VIEW_PANES.filter((p) => urlPanes.includes(p));
    try {
      const project = await fetchProject(projectId);
      if (seq !== this._loadSeq) return;
      this.project = project;
      this.revision = project.rev || project.revision;
      const urlSheet = params.get('sheet');
      const sheet =
        (urlSheet && project.sheets.find((s) => s.id === urlSheet || s.name === urlSheet || s.file === urlSheet)?.id) ||
        project.sheets.find((s) => s.root)?.id ||
        project.sheets[0]?.id ||
        '';
      this.sheetId = sheet;

      const tasks: Promise<unknown>[] = [];
      this.loadingSch = true;
      this.loadingPcb = !!project.board;
      tasks.push(
        fetchSchematicScene(projectId, sheet)
          .then((scene) => {
            if (seq !== this._loadSeq) return;
            this.schScene = scene;
            this.sheetId = scene.sheetId;
          })
          .catch((err) => {
            if (seq === this._loadSeq) this.errorMessage = `Schematic failed: ${(err as Error).message}`;
          })
          .finally(() => {
            if (seq === this._loadSeq) this.loadingSch = false;
          }),
      );
      if (project.board) {
        tasks.push(
          fetchPcbScene(projectId)
            .then((scene) => {
              if (seq !== this._loadSeq) return;
              this.pcbScene = scene;
              this.initAppearance(scene);
            })
            .catch((err) => {
              if (seq === this._loadSeq) this.errorMessage = `Board failed: ${(err as Error).message}`;
            })
            .finally(() => {
              if (seq === this._loadSeq) this.loadingPcb = false;
            }),
        );
      } else {
        this.initAppearance(null);
      }
      tasks.push(
        fetchLinkMap(projectId)
          .then((lm) => {
            if (seq !== this._loadSeq) return;
            this.linkMap = lm;
            this.reconcileHighlights();
          })
          .catch(() => {}),
      );
      await Promise.allSettled(tasks);
      if (seq !== this._loadSeq) return;
      // URL net / preset / side overrides.
      const netParam = params.get('net');
      if (netParam) this.highlightByName(netParam, true);
      this.applyUrlAppearance(params);
      this.lastUpdate = new Date();
      this.syncUrl();
      this.connectEvents();
      this.updateCounter++;
    } catch (err) {
      if (seq === this._loadSeq) {
        this.errorMessage = `Could not open project: ${(err as Error).message}`;
      }
    } finally {
      if (seq === this._loadSeq) this.loadingProject = false;
    }
  }

  private applyUrlAppearance(params: URLSearchParams): void {
    const side = params.get('side');
    if (side === 'top' || side === 'bottom') {
      this.setActiveSide(side);
    }
    if (params.get('mirror') === '1') {
      this.pcbAppearance = { ...this.pcbAppearance, mirror: true };
    }
    const preset = params.get('preset');
    if (preset && this.pcbScene) {
      if (this.userPresets[preset]) this.applyUserPreset(preset);
      else this.applyPreset(preset);
    }
  }

  async reloadFromDisk(reason = 'Files changed on disk'): Promise<void> {
    if (!this.projectId) return;
    this.saving = true;
    const seq = this._loadSeq;
    const projectId = this.projectId;
    try {
      const project = await fetchProject(projectId);
      if (seq !== this._loadSeq || projectId !== this.projectId) return;
      this.project = project;
      this.revision = project.rev || project.revision;
      const sheet = this.sheetId || project.sheets.find((s) => s.root)?.id || project.sheets[0]?.id || '';
      // Claim the sheet slot so an in-flight loadSheet cannot overwrite the
      // reloaded scene, and a newer loadSheet supersedes this reload's sheet.
      const sheetSeq = ++this._sheetSeq;
      const [sch, pcb, lm] = await Promise.allSettled([
        fetchSchematicScene(projectId, sheet),
        project.board ? fetchPcbScene(projectId) : Promise.resolve(null),
        fetchLinkMap(projectId),
      ]);
      if (seq !== this._loadSeq || projectId !== this.projectId) return;
      if (sch.status === 'fulfilled' && sheetSeq === this._sheetSeq && this.sheetId === sheet) {
        this.schScene = sch.value;
        this.sheetId = sch.value.sheetId;
      }
      if (pcb.status === 'fulfilled' && pcb.value) {
        const prevAppearance = this.pcbAppearance;
        this.pcbScene = pcb.value;
        this.mergeLayersIntoAppearance(pcb.value, prevAppearance);
      }
      if (lm.status === 'fulfilled') {
        this.linkMap = lm.value;
        this.reconcileHighlights();
      }
      this.lastUpdate = new Date();
      this.updateCounter++;
      this.saving = false;
      this.showToast(`${reason} — updated to ${project.revision}`, 'info');
      if (this.rightTab === 'bom' && project.board) this.loadBom(true);
    } catch (err) {
      this.errorMessage = `Update failed: ${(err as Error).message}`;
      this.showToast(`Update failed: ${(err as Error).message}`, 'error');
    } finally {
      this.saving = false;
    }
  }

  showToast(message: string, kind: 'info' | 'warn' | 'error' = 'info'): void {
    this.toast = { message, kind };
    if (this._toastTimer) window.clearTimeout(this._toastTimer);
    this._toastTimer = window.setTimeout(() => {
      this.toast = null;
    }, 4200);
  }

  connectEvents(): void {
    if (this._eventSource) {
      this._eventSource.close();
      this._eventSource = null;
    }
    if (this._pollTimer) {
      window.clearInterval(this._pollTimer);
      this._pollTimer = null;
    }
    try {
      const es = new EventSource('/api/events');
      this._eventSource = es;
      this.liveStatus = 'connecting';
      es.addEventListener('hello', () => {
        this.liveStatus = 'connected';
      });
      es.addEventListener('heartbeat', () => {
        this.liveStatus = 'connected';
      });
      es.addEventListener('project.changed', (ev) => {
        this.liveStatus = 'connected';
        try {
          const data = JSON.parse((ev as MessageEvent).data);
          if (data.projectId === this.projectId) {
            if (this._reloadTimer) window.clearTimeout(this._reloadTimer);
            this._reloadTimer = window.setTimeout(() => {
              this.reloadFromDisk('Updated from disk');
            }, 120);
          }
        } catch {}
      });
      es.addEventListener('parse.error', (ev) => {
        try {
          const data = JSON.parse((ev as MessageEvent).data);
          if (data.projectId === this.projectId) {
            this.errorMessage = `Parse error: ${data.message}`;
            this.showToast(`Parse error: ${data.message}`, 'error');
          }
        } catch {}
      });
      es.onerror = () => {
        this.liveStatus = 'reconnecting';
        // Detect an expired session while the SSE stream retries.
        void fetchAuthMe()
          .then((me) => {
            if (me.authEnabled && !me.authenticated) {
              window.dispatchEvent(new CustomEvent('kictarce:auth-required'));
            }
          })
          .catch(() => {});
      };
      es.onopen = () => {
        this.liveStatus = 'connected';
      };
    } catch {
      this.liveStatus = 'offline';
    }
  }

  async loadSheet(sheetId: string): Promise<void> {
    if (!sheetId || !this.projectId || sheetId === this.sheetId) return;
    const seq = this._loadSeq;
    const sheetSeq = ++this._sheetSeq;
    const isLatest = () => seq === this._loadSeq && sheetSeq === this._sheetSeq;
    this.loadingSch = true;
    this.activePane = 'schematic';
    try {
      const scene = await fetchSchematicScene(this.projectId, sheetId);
      if (!isLatest()) return;
      this.schScene = scene;
      this.sheetId = scene.sheetId;
      this.syncUrl();
      this.updateCounter++;
    } catch (err) {
      if (isLatest()) this.showToast(`Sheet failed: ${(err as Error).message}`, 'error');
    } finally {
      // Only the latest sheet request clears the spinner.
      if (isLatest()) this.loadingSch = false;
    }
  }

  async loadBom(force = false): Promise<void> {
    if (!this.projectId) return;
    if (this.bom && !force) return;
    const projectId = this.projectId;
    const seq = ++this._bomSeq;
    const isLatest = () => seq === this._bomSeq && projectId === this.projectId;
    this.loadingBom = true;
    try {
      const bom = await fetchBom(projectId);
      if (isLatest()) this.bom = bom;
    } catch (err) {
      if (isLatest()) this.showToast(`BOM failed: ${(err as Error).message}`, 'error');
    } finally {
      if (isLatest()) this.loadingBom = false;
    }
  }

  async loadStackup(force = false): Promise<void> {
    if (!this.projectId) return;
    if (this.stackup && !force) return;
    const projectId = this.projectId;
    const seq = ++this._stackupSeq;
    const isLatest = () => seq === this._stackupSeq && projectId === this.projectId;
    this.loadingStackup = true;
    try {
      const stackup = await fetchStackup(projectId);
      if (isLatest()) this.stackup = stackup;
    } catch (err) {
      if (isLatest()) this.showToast(`Stackup failed: ${(err as Error).message}`, 'error');
    } finally {
      if (isLatest()) this.loadingStackup = false;
    }
  }

  // --- theme ----------------------------------------------------------
  setTheme(mode: ThemeMode): void {
    this.themeMode = mode;
    localStorage.setItem(THEME_KEY, mode);
    this.resolvedTheme = applyTheme(mode);
    // Re-map existing highlight colors to the theme's readable palette.
    if (this.highlighted.length) {
      this.highlighted = this.highlighted.map((h, idx) => {
        const c = colorForNet(idx, this.resolvedTheme);
        return { ...h, color: c.hex, hex: c.hex };
      });
    }
  }

  // --- appearance -----------------------------------------------------
  initAppearance(pcb: PcbScene | null): void {
    const base = defaultAppearance(pcb);
    if (!pcb) {
      this.pcbAppearance = base;
      return;
    }
    try {
      const raw = localStorage.getItem(APPEARANCE_KEY(this.projectId));
      if (raw) {
        const saved = JSON.parse(raw) as Partial<PcbAppearance>;
        const merged: PcbAppearance = {
          ...base,
          ...saved,
          layerStates: { ...base.layerStates },
          objectOpacity: { ...base.objectOpacity, ...(saved.objectOpacity ?? {}) },
          filters: { ...base.filters, ...(saved.filters ?? {}) },
          collapsedGroups: { ...base.collapsedGroups, ...(saved.collapsedGroups ?? {}) },
        };
        for (const l of pcb.layers) {
          const s = saved.layerStates?.[l.technicalName];
          if (s) {
            merged.layerStates[l.technicalName] = {
              visible: !!s.visible,
              color: s.color || l.color,
              opacity: typeof s.opacity === 'number' ? Math.max(0, Math.min(1, s.opacity)) : l.opacity,
            };
          }
        }
        this.pcbAppearance = merged;
        return;
      }
    } catch {}
    this.pcbAppearance = base;
  }

  private mergeLayersIntoAppearance(pcb: PcbScene, prev: PcbAppearance): void {
    const layerStates: Record<string, LayerState> = {};
    for (const l of pcb.layers) {
      const existing = prev.layerStates[l.technicalName];
      layerStates[l.technicalName] = existing
        ? { ...existing }
        : { visible: l.visible, color: l.color, opacity: l.opacity };
    }
    const activeLayer =
      prev.activeLayer && pcb.layers.some((l) => l.technicalName === prev.activeLayer) ? prev.activeLayer : null;
    this.pcbAppearance = { ...prev, activeLayer, layerStates };
    this.persistAppearance();
  }

  // --- schematic appearance -------------------------------------------
  initSchematicAppearance(): void {
    const empty: SchematicAppearance = { fieldVisibility: {} };
    if (!this.projectId) {
      this.schematicAppearance = empty;
      return;
    }
    try {
      const raw = localStorage.getItem(SCHEMATIC_APPEARANCE_KEY(this.projectId));
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<SchematicAppearance> | null;
        const vis = parsed && typeof parsed.fieldVisibility === 'object' && parsed.fieldVisibility ? parsed.fieldVisibility : {};
        const fieldVisibility: Record<string, boolean> = {};
        for (const [name, value] of Object.entries(vis)) {
          if (typeof value === 'boolean') fieldVisibility[name] = value;
        }
        this.schematicAppearance = { fieldVisibility };
        return;
      }
    } catch {}
    this.schematicAppearance = empty;
  }

  persistSchematicAppearance(): void {
    if (!this.projectId) return;
    try {
      localStorage.setItem(SCHEMATIC_APPEARANCE_KEY(this.projectId), JSON.stringify(this.schematicAppearance));
    } catch {}
  }

  setSchematicFieldVisible(name: string, visible: boolean): void {
    this.schematicAppearance = {
      ...this.schematicAppearance,
      fieldVisibility: { ...this.schematicAppearance.fieldVisibility, [name]: visible },
    };
    this.persistSchematicAppearance();
  }

  setSchematicFields(visibility: Record<string, boolean>): void {
    this.schematicAppearance = {
      ...this.schematicAppearance,
      fieldVisibility: { ...visibility },
    };
    this.persistSchematicAppearance();
  }

  resetSchematicFields(): void {
    this.schematicAppearance = { fieldVisibility: {} };
    this.persistSchematicAppearance();
  }

  /** Debounced (~300 ms) localStorage write of the PCB appearance. */
  persistAppearance(): void {
    if (!this.projectId) return;
    if (this._persistTimer != null && this._persistProjectId !== this.projectId) {
      // Project switched while a write was pending: flush it for the old one.
      this.flushPersistAppearance();
    }
    this._persistProjectId = this.projectId;
    this._pendingAppearance = this.pcbAppearance;
    if (this._persistTimer != null) window.clearTimeout(this._persistTimer);
    this._persistTimer = window.setTimeout(() => this.flushPersistAppearance(), 300);
  }

  private _pendingAppearance: PcbAppearance | null = null;

  flushPersistAppearance(): void {
    if (this._persistTimer != null) {
      window.clearTimeout(this._persistTimer);
      this._persistTimer = null;
    }
    const pid = this._persistProjectId;
    const appearance = this._pendingAppearance;
    this._pendingAppearance = null;
    if (!pid || !appearance) return;
    try {
      localStorage.setItem(APPEARANCE_KEY(pid), JSON.stringify(appearance));
    } catch {}
  }

  setLayerVisible(tech: string, visible: boolean): void {
    const cur = this.pcbAppearance.layerStates[tech];
    if (!cur) return;
    this.pcbAppearance = {
      ...this.pcbAppearance,
      presetName: 'custom',
      activeLayer: !visible && this.pcbAppearance.activeLayer === tech ? null : this.pcbAppearance.activeLayer,
      layerStates: { ...this.pcbAppearance.layerStates, [tech]: { ...cur, visible } },
    };
    this.persistAppearance();
  }

  /**
   * Clicking a layer in the panel: make it visible, render it on top and dim
   * the other layers. Clicking the focused layer again clears the focus.
   */
  activateLayer(tech: string): void {
    const cur = this.pcbAppearance.layerStates[tech];
    if (!cur) return;
    if (this.pcbAppearance.activeLayer === tech) {
      this.clearActiveLayer();
      return;
    }
    this.pcbAppearance = {
      ...this.pcbAppearance,
      presetName: 'custom',
      activeLayer: tech,
      layerStates: { ...this.pcbAppearance.layerStates, [tech]: { ...cur, visible: true } },
    };
    this.persistAppearance();
  }

  clearActiveLayer(): void {
    if (!this.pcbAppearance.activeLayer) return;
    this.pcbAppearance = { ...this.pcbAppearance, activeLayer: null };
    this.persistAppearance();
  }

  setLayerColor(tech: string, color: string): void {
    const cur = this.pcbAppearance.layerStates[tech];
    if (!cur) return;
    this.pcbAppearance = {
      ...this.pcbAppearance,
      presetName: 'custom',
      layerStates: { ...this.pcbAppearance.layerStates, [tech]: { ...cur, color } },
    };
    this.persistAppearance();
  }

  setLayerOpacity(tech: string, opacity: number): void {
    const cur = this.pcbAppearance.layerStates[tech];
    if (!cur) return;
    this.pcbAppearance = {
      ...this.pcbAppearance,
      presetName: 'custom',
      layerStates: { ...this.pcbAppearance.layerStates, [tech]: { ...cur, opacity } },
    };
    this.persistAppearance();
  }

  toggleGroupVisibility(group: string): void {
    const layers = this.pcbScene?.layers.filter((l) => l.group === group) ?? [];
    if (!layers.length) return;
    const allVisible = layers.every((l) => this.pcbAppearance.layerStates[l.technicalName]?.visible);
    const layerStates = { ...this.pcbAppearance.layerStates };
    for (const l of layers) {
      const cur = layerStates[l.technicalName];
      if (cur) layerStates[l.technicalName] = { ...cur, visible: !allVisible };
    }
    this.pcbAppearance = { ...this.pcbAppearance, presetName: 'custom', layerStates };
    this.persistAppearance();
  }

  toggleGroupCollapsed(group: string): void {
    const cur = !!this.pcbAppearance.collapsedGroups[group];
    this.pcbAppearance = {
      ...this.pcbAppearance,
      collapsedGroups: { ...this.pcbAppearance.collapsedGroups, [group]: !cur },
    };
    this.persistAppearance();
  }

  setObjectOpacity(key: keyof PcbAppearance['objectOpacity'], value: number): void {
    this.pcbAppearance = {
      ...this.pcbAppearance,
      presetName: 'custom',
      objectOpacity: { ...this.pcbAppearance.objectOpacity, [key]: Math.max(0, Math.min(1, value)) },
    };
    this.persistAppearance();
  }

  setFilter(key: keyof PcbAppearance['filters'], value: boolean): void {
    this.pcbAppearance = {
      ...this.pcbAppearance,
      filters: { ...this.pcbAppearance.filters, [key]: value },
    };
    this.persistAppearance();
  }

  setZoneMode(mode: PcbAppearance['zoneMode']): void {
    this.pcbAppearance = { ...this.pcbAppearance, zoneMode: mode };
    this.persistAppearance();
  }

  get boardView(): 'top' | 'bottom' | 'flip' {
    if (this.pcbAppearance.activeSide === 'top') return 'top';
    return this.pcbAppearance.mirror ? 'flip' : 'bottom';
  }

  setActiveSide(side: 'top' | 'bottom'): void {
    // Side switching only changes which side is active. The Mirror toggle is
    // an independent user setting ("mirror on bottom view") and must not be
    // switched on/off implicitly by flipping the board.
    this.pcbAppearance = {
      ...this.pcbAppearance,
      activeSide: side,
      activeLayer: null,
    };
    this.persistAppearance();
  }

  /** Board view modes: Top, Bottom (side flipped, unmirrored), Flip (bottom mirrored). */
  setBoardView(view: 'top' | 'bottom' | 'flip'): void {
    this.pcbAppearance = {
      ...this.pcbAppearance,
      activeSide: view === 'top' ? 'top' : 'bottom',
      mirror: view === 'flip',
      activeLayer: null,
    };
    this.persistAppearance();
  }

  /** Physical flip gesture: switches between Top and mirrored Flip view. */
  flipBoardView(): void {
    this.setBoardView(this.boardView === 'top' ? 'flip' : 'top');
  }

  setMirror(mirror: boolean): void {
    this.pcbAppearance = { ...this.pcbAppearance, mirror };
    this.persistAppearance();
  }

  setHighContrast(highContrast: boolean): void {
    this.pcbAppearance = { ...this.pcbAppearance, highContrast };
    this.persistAppearance();
  }

  setShowRatsnest(show: boolean): void {
    this.pcbAppearance = { ...this.pcbAppearance, showRatsnest: show };
    this.persistAppearance();
  }

  applyPreset(presetId: string): void {
    if (!this.pcbScene) return;
    this.pcbAppearance = applyBuiltinPreset(presetId, this.pcbScene.layers, this.pcbAppearance);
    this.persistAppearance();
  }

  saveUserPreset(name: string): void {
    const clean = name.trim();
    if (!clean) return;
    const preset: SavedPreset = {
      name: clean,
      layerStates: JSON.parse(JSON.stringify(this.pcbAppearance.layerStates)),
      objectOpacity: { ...this.pcbAppearance.objectOpacity },
      filters: { ...this.pcbAppearance.filters },
      zoneMode: this.pcbAppearance.zoneMode,
      activeSide: this.pcbAppearance.activeSide,
      mirror: this.pcbAppearance.mirror,
      highContrast: this.pcbAppearance.highContrast,
    };
    this.userPresets = { ...this.userPresets, [clean]: preset };
    try {
      localStorage.setItem(PRESETS_KEY, JSON.stringify(this.userPresets));
    } catch {}
    this.pcbAppearance = { ...this.pcbAppearance, presetName: clean };
    this.persistAppearance();
    this.showToast(`Saved preset “${clean}”`, 'info');
  }

  applyUserPreset(name: string): void {
    const preset = this.userPresets[name];
    if (!preset) return;
    const layerStates: Record<string, LayerState> = { ...this.pcbAppearance.layerStates };
    for (const [tech, state] of Object.entries(preset.layerStates)) {
      if (layerStates[tech]) layerStates[tech] = { ...state };
    }
    this.pcbAppearance = {
      ...this.pcbAppearance,
      layerStates,
      objectOpacity: { ...this.pcbAppearance.objectOpacity, ...preset.objectOpacity },
      filters: { ...this.pcbAppearance.filters, ...preset.filters },
      zoneMode: preset.zoneMode,
      activeSide: preset.activeSide,
      activeLayer: null,
      mirror: preset.mirror,
      highContrast: preset.highContrast,
      presetName: name,
    };
    this.persistAppearance();
  }

  deleteUserPreset(name: string): void {
    const next = { ...this.userPresets };
    delete next[name];
    this.userPresets = next;
    try {
      localStorage.setItem(PRESETS_KEY, JSON.stringify(next));
    } catch {}
    if (this.pcbAppearance.presetName === name) {
      this.pcbAppearance = { ...this.pcbAppearance, presetName: 'custom' };
    }
  }

  exportUserPresetsJson(): string {
    return JSON.stringify(this.userPresets, null, 2);
  }

  importUserPresetsJson(json: string): boolean {
    try {
      const parsed = JSON.parse(json);
      if (!parsed || typeof parsed !== 'object') return false;
      const next = { ...this.userPresets, ...(parsed as Record<string, SavedPreset>) };
      this.userPresets = next;
      localStorage.setItem(PRESETS_KEY, JSON.stringify(next));
      this.showToast('Presets imported', 'info');
      return true;
    } catch {
      this.showToast('Invalid preset JSON', 'error');
      return false;
    }
  }

  // --- view / navigation ---------------------------------------------
  setViewMode(mode: 'schematic' | 'split' | 'pcb' | '3d'): void {
    if (this.viewMode === mode) return;
    this.viewMode = mode;
    if (mode !== 'split') this.activePane = mode === '3d' ? 'pcb' : mode;
    else this.fixActivePane();
    this.syncUrl();
  }

  /** Whether a pane is on screen in the current view mode. */
  isPaneVisible(pane: ViewPane): boolean {
    return this.viewMode === 'split' ? this.splitPanes.includes(pane) : this.viewMode === pane;
  }

  /** Keep the active (sidebar/shortcut) pane on a visible 2D pane. */
  private fixActivePane(): void {
    if (this.isPaneVisible(this.activePane)) return;
    this.activePane = this.isPaneVisible('schematic') ? 'schematic' : 'pcb';
  }

  /**
   * Schematic / PCB / 3D buttons: outside split they pick a single view; in
   * split view they add or remove that pane (leaving split when one remains).
   */
  togglePane(pane: ViewPane): void {
    if (this.viewMode !== 'split') {
      this.setViewMode(pane);
      return;
    }
    if (this.splitPanes.includes(pane)) {
      const rest = this.splitPanes.filter((p) => p !== pane);
      if (rest.length < 2) {
        // Keep the pair remembered for the next time split is turned on.
        this.setViewMode(rest[0] ?? 'schematic');
        return;
      }
      this.splitPanes = rest;
    } else {
      this.splitPanes = VIEW_PANES.filter((p) => p === pane || this.splitPanes.includes(p));
    }
    this.fixActivePane();
    this.syncUrl();
  }

  /** Split button: turn split on (remembered panes + current view) or off. */
  toggleSplit(): void {
    if (this.viewMode === 'split') {
      const keep: ViewPane = this.splitPanes.includes(this.activePane) ? this.activePane : this.splitPanes[0];
      this.setViewMode(keep);
      return;
    }
    const current = this.viewMode as ViewPane;
    if (!this.splitPanes.includes(current)) {
      const panes = VIEW_PANES.filter((p) => p === current || this.splitPanes.includes(p));
      this.splitPanes = panes;
    }
    this.setViewMode('split');
  }

  setSplitOrientation(o: 'vertical' | 'horizontal'): void {
    this.splitOrientation = o;
  }

  setActivePane(pane: 'schematic' | 'pcb'): void {
    this.activePane = pane;
  }

  setUnits(units: 'mm' | 'mil'): void {
    this.units = units;
  }

  setProbeMode(mode: 'net' | 'component'): void {
    this.probeMode = mode;
    try {
      localStorage.setItem('kv-probe-mode', mode);
    } catch {}
  }

  toggleProbeMode(): void {
    this.setProbeMode(this.probeMode === 'net' ? 'component' : 'net');
  }

  toggleRuler(force?: boolean): void {
    this.rulerMode = typeof force === 'boolean' ? force : !this.rulerMode;
    if (this.rulerMode) this.boxSelectMode = false;
  }

  toggleBoxSelect(force?: boolean): void {
    this.boxSelectMode = typeof force === 'boolean' ? force : !this.boxSelectMode;
    if (this.boxSelectMode) this.rulerMode = false;
  }

  /** Result of a box selection: replace the selection, or add to it (Shift). */
  selectBoxRefs(refs: string[], additive: boolean): void {
    if (additive) {
      const current = this.selectedRefs;
      const added = refs.filter((r) => !current.includes(r));
      if (!added.length) return;
      this.selectRefs([...current, ...added], current[0] || added[0]);
    } else {
      this.selectRefs(refs);
    }
    const n = this.selectedRefs.length;
    if (n > 1) this.showToast(`${n} components selected`, 'info');
  }

  setHighlightFill(value: number): void {
    this.highlightFill = Math.max(0, Math.min(1, value));
    try { localStorage.setItem('kv-highlight-fill', String(this.highlightFill)); } catch {}
  }

  setHighlightColors(value: 'layer' | 'net'): void {
    this.highlightColors = value;
    try { localStorage.setItem('kv-highlight-colors', value); } catch {}
  }

  setDimStrength(value: number): void {
    this.dimStrength = Math.max(0, Math.min(0.95, value));
    try {
      localStorage.setItem('kv-dim-strength', String(this.dimStrength));
    } catch {}
  }

  toggleSidebar(side: 'left' | 'right'): void {
    if (side === 'left') this.sidebarLeft = !this.sidebarLeft;
    else this.sidebarRight = !this.sidebarRight;
  }

  private clampLeftWidth(value: number): number {
    const max = typeof window !== 'undefined' ? Math.max(240, Math.min(620, window.innerWidth * 0.42)) : 620;
    return Math.max(200, Math.min(max, value));
  }

  private clampRightWidth(value: number): number {
    const max = typeof window !== 'undefined' ? Math.max(260, Math.min(680, window.innerWidth * 0.45)) : 680;
    return Math.max(230, Math.min(max, value));
  }

  setLeftWidth(value: number): void {
    this.leftWidth = this.clampLeftWidth(value);
    try {
      localStorage.setItem('kv-left-width', String(this.leftWidth));
    } catch {}
  }

  setRightWidth(value: number): void {
    this.rightWidth = this.clampRightWidth(value);
    try {
      localStorage.setItem('kv-right-width', String(this.rightWidth));
    } catch {}
  }

  resetSidebarWidths(): void {
    this.setLeftWidth(276);
    this.setRightWidth(326);
  }

  /** Start dragging a sidebar edge. `side` is the sidebar being resized. */
  startSidebarResize(side: 'left' | 'right', event: PointerEvent): void {
    event.preventDefault();
    this._sidebarResizeCleanup?.();
    const startX = event.clientX;
    const startWidth = side === 'left' ? this.leftWidth : this.rightWidth;
    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - startX;
      if (side === 'left') this.setLeftWidth(startWidth + dx);
      else this.setRightWidth(startWidth - dx);
    };
    const onUp = () => {
      this._sidebarResizeCleanup?.();
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp, { once: true });
    window.addEventListener('pointercancel', onUp, { once: true });
    this._sidebarResizeCleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      this._sidebarResizeCleanup = null;
    };
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
  }

  private clampInspectorHeight(value: number): number {
    const max = typeof window !== 'undefined' ? Math.max(160, Math.min(560, window.innerHeight * 0.55)) : 560;
    return Math.max(110, Math.min(max, value));
  }

  setInspectorHeight(value: number): void {
    this.inspectorHeight = this.clampInspectorHeight(value);
    try {
      localStorage.setItem('kv-inspector-height', String(this.inspectorHeight));
    } catch {}
  }

  toggleInspector(): void {
    this.inspectorExpanded = !this.inspectorExpanded;
    try {
      localStorage.setItem('kv-inspector-expanded', this.inspectorExpanded ? '1' : '0');
    } catch {}
  }

  resetInspectorHeight(): void {
    this.setInspectorHeight(220);
    this.inspectorExpanded = true;
    try {
      localStorage.setItem('kv-inspector-expanded', '1');
    } catch {}
  }

  startInspectorResize(event: PointerEvent): void {
    event.preventDefault();
    this._inspectorResizeCleanup?.();
    const startY = event.clientY;
    const startHeight = this.inspectorHeight;
    const onMove = (ev: PointerEvent) => {
      this.setInspectorHeight(startHeight - (ev.clientY - startY));
    };
    const onUp = () => {
      this._inspectorResizeCleanup?.();
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp, { once: true });
    window.addEventListener('pointercancel', onUp, { once: true });
    this._inspectorResizeCleanup = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      document.body.style.cursor = '';
      document.body.style.userSelect = '';
      this._inspectorResizeCleanup = null;
    };
    document.body.style.cursor = 'row-resize';
    document.body.style.userSelect = 'none';
  }

  syncUrl(): void {
    const params = new URLSearchParams(window.location.search);
    if (this.projectId) params.set('project', this.projectId);
    params.set('view', this.viewMode);
    params.delete('split3d');
    if (this.viewMode === 'split') params.set('panes', this.splitPanes.join(','));
    else params.delete('panes');
    if (this.sheetId && this.schScene) params.set('sheet', this.sheetId);
    else params.delete('sheet');
    const themeParam = params.get('theme');
    if (themeParam) params.delete('theme');
    if (this.highlighted.length) {
      params.set('net', this.highlighted[0].name);
    } else {
      params.delete('net');
    }
    const url = `${window.location.pathname}?${params.toString()}`;
    window.history.replaceState(null, '', url);
  }

  // --- highlight / selection -----------------------------------------
  private ensureLinkIndexes(): void {
    const lm = this.linkMap;
    if (!lm) {
      if (this._linkIndexKey) {
        this._linkIndexKey = '';
        this._linkBySchId.clear();
        this._linkBySchName.clear();
        this._linkByPcbId.clear();
        this._linkByPcbName.clear();
      }
      return;
    }
    const key = `${lm.projectId}|${lm.revision}`;
    if (key === this._linkIndexKey) return;
    this._linkIndexKey = key;
    this._linkBySchId.clear();
    this._linkBySchName.clear();
    this._linkByPcbId.clear();
    this._linkByPcbName.clear();
    for (const n of Object.values(lm.nets)) {
      if (n.schematicNetId != null && !this._linkBySchId.has(n.schematicNetId)) {
        this._linkBySchId.set(n.schematicNetId, n);
      }
      if (n.schematicName && !this._linkBySchName.has(n.schematicName)) {
        this._linkBySchName.set(n.schematicName, n);
      }
      if (n.pcbNetId != null && !this._linkByPcbId.has(n.pcbNetId)) {
        this._linkByPcbId.set(n.pcbNetId, n);
      }
      if (n.pcbName && !this._linkByPcbName.has(n.pcbName)) {
        this._linkByPcbName.set(n.pcbName, n);
      }
    }
  }

  private linkEntryForSch(netId: number | null, netName: string | null): LinkNet | undefined {
    if (!this.linkMap) return undefined;
    this.ensureLinkIndexes();
    return (
      (netId != null ? this._linkBySchId.get(netId) : undefined) ||
      (netName ? this._linkBySchName.get(netName) : undefined)
    );
  }

  private linkEntryForPcb(netId: number | null, netName: string | null): LinkNet | undefined {
    if (!this.linkMap) return undefined;
    this.ensureLinkIndexes();
    return (
      (netId != null ? this._linkByPcbId.get(netId) : undefined) ||
      (netName ? this._linkByPcbName.get(netName) : undefined)
    );
  }

  private addHighlightEntry(entry: Omit<HighlightEntry, 'color' | 'hex'>): void {
    if (this.highlighted.some((h) => h.key === entry.key)) return;
    const color = colorForNet(this.highlighted.length, this.resolvedTheme);
    this.highlighted = [...this.highlighted, { ...entry, color: color.hex, hex: color.hex }];
  }

  toggleSchNet(netId: number | null, netName: string | null, additive = false): void {
    this.selectedPin = null;
    if (netId == null && !netName) return;
    const link = this.linkEntryForSch(netId, netName);
    const key = link?.schematicName || link?.pcbName || netName || `sch:${netId}`;
    const existing = this.highlighted.find((h) => h.key === key);
    if (additive) {
      if (existing) {
        this.highlighted = this.highlighted.filter((h) => h.key !== key);
        return;
      }
    } else {
      if (this.highlighted.length === 1 && this.highlighted[0].key === key) {
        // Clicking the same sole net keeps it highlighted.
        return;
      }
      this.highlighted = [];
    }
    this.addHighlightEntry({
      key,
      name: (link?.schematicName || netName || key) as string,
      schId: link?.schematicNetId ?? netId,
      pcbId: link?.pcbNetId ?? null,
    });
    this.syncUrl();
  }

  togglePcbNet(netId: number | null, netName: string | null, additive = false): void {
    this.selectedPin = null;
    if (netId == null && !netName) return;
    const link = this.linkEntryForPcb(netId, netName);
    const key = link?.schematicName || link?.pcbName || netName || `pcb:${netId}`;
    const existing = this.highlighted.find((h) => h.key === key);
    if (additive) {
      if (existing) {
        this.highlighted = this.highlighted.filter((h) => h.key !== key);
        return;
      }
    } else {
      if (this.highlighted.length === 1 && this.highlighted[0].key === key) {
        return;
      }
      this.highlighted = [];
    }
    this.addHighlightEntry({
      key,
      name: (link?.schematicName || link?.pcbName || netName || key) as string,
      schId: link?.schematicNetId ?? null,
      pcbId: link?.pcbNetId ?? netId,
    });
    this.syncUrl();
  }

  reconcileHighlights(): void {
    if (!this.highlighted.length) return;
    if (this.linkMap) this.ensureLinkIndexes();
    const next: HighlightEntry[] = [];
    for (const h of this.highlighted) {
      let link: LinkNet | undefined;
      if (this.linkMap) {
        link =
          (h.schId != null ? this._linkBySchId.get(h.schId) : undefined) ||
          (h.pcbId != null ? this._linkByPcbId.get(h.pcbId) : undefined) ||
          this._linkBySchName.get(h.name) ||
          this._linkByPcbName.get(h.name);
      }
      const schExists =
        h.schId != null
          ? !!this.schScene?.nets.some((n) => n.id === h.schId)
          : !!this.schScene?.nets.some((n) => n.name === h.name);
      const pcbExists =
        h.pcbId != null
          ? !!this.pcbScene?.nets.some((n) => n.id === h.pcbId)
          : !!this.pcbScene?.nets.some((n) => n.name === h.name);
      if (!schExists && !pcbExists && (this.schScene || this.pcbScene)) {
        continue;
      }
      next.push({
        ...h,
        key: link?.schematicName || link?.pcbName || h.key,
        schId: link?.schematicNetId ?? (schExists ? h.schId : null),
        pcbId: link?.pcbNetId ?? (pcbExists ? h.pcbId : null),
      });
    }
    this.highlighted = next;
    this.syncUrl();
  }

  highlightByName(name: string, replace = true): void {
    const schNet = this.schScene?.nets.find((n) => n.name === name);
    const pcbNet = this.pcbScene?.nets.find((n) => n.name === name);
    if (schNet) this.toggleSchNet(schNet.id, schNet.name, !replace);
    else if (pcbNet) this.togglePcbNet(pcbNet.id, pcbNet.name, !replace);
    else if (this.highlighted.length) this.showToast(`Net “${name}” not found in this revision`, 'warn');
  }

  clearHighlights(): void {
    this.selectedPin = null;
    this.highlighted = [];
    this.syncUrl();
  }

  removeHighlight(key: string): void {
    this.highlighted = this.highlighted.filter((h) => h.key !== key);
    this.syncUrl();
  }

  fitHighlight(): void {
    window.dispatchEvent(new CustomEvent('kv-fit-highlight'));
  }

  fitAll(): void {
    window.dispatchEvent(new CustomEvent('kv-fit-all'));
  }

  // --- hits from panes ------------------------------------------------
  selectSymbol(sym: SchematicSymbol): void {
    this.selectedRef = sym.ref || '';
    this.selection = {
      pane: 'schematic',
      kind: 'symbol',
      title: sym.ref || sym.value || 'Symbol',
      ref: sym.ref,
      value: sym.value,
      footprint: sym.footprint,
      libId: sym.libId,
      netName: sym.netName,
      properties: sym.properties,
      dnp: sym.dnp,
      pins: sym.pins.filter((p) => p.name || p.number).map((p) => ({ ref: sym.ref, pin: p.number, name: p.name })),
    };
    if (this.highlighted.length) {
      this.highlighted = [];
    }
    this.syncUrl();
  }

  selectFootprintByRef(ref: string): void {
    this.selectedPin = null;
    const fp = this.pcbScene?.footprints.find((f) => f.ref === ref);
    if (!fp) {
      // Still allow selecting schematic ref if board hasn't one.
      this.selectedRef = ref;
      const sym = this.schScene?.symbols.find((s) => s.ref === ref);
      if (sym) {
        this.selectSymbol(sym);
        return;
      }
      // Symbol may live on another sheet (or be absent from the board): still
      // replace any previous selection and clear net highlights.
      const row = this.bom?.rows.find((r) => r.reference === ref);
      this.selection = {
        pane: 'schematic',
        kind: 'symbol',
        title: ref,
        ref,
        value: row?.value || '',
        footprint: row?.footprint || '',
        layer: row?.layer || '',
        dnp: row?.dnp,
        properties: row
          ? {
              Value: row.value || '—',
              Footprint: row.footprint || '—',
              Layer: row.layer || '—',
              ...(row.mpn ? { MPN: row.mpn } : {}),
              ...(row.manufacturer ? { Manufacturer: row.manufacturer } : {}),
            }
          : {},
      };
      if (this.highlighted.length) this.highlighted = [];
      this.syncUrl();
      return;
    }
    this.selectFootprint(fp);
  }

  selectFootprint(fp: PcbFootprint): void {
    this.selectedRef = fp.ref;
    const sym = this.schScene?.symbols.find((s) => s.ref === fp.ref);
    const props = { ...(sym?.properties ?? {}), ...fp.properties };
    this.selection = {
      pane: 'pcb',
      kind: 'footprint',
      title: fp.ref || fp.value || 'Footprint',
      ref: fp.ref,
      value: fp.value || sym?.value || '',
      footprint: fp.libName,
      libId: sym?.libId ?? fp.libName,
      properties: props,
      dnp: fp.dnp || !!sym?.dnp,
      x: fp.x,
      y: fp.y,
      layer: fp.layer,
    };
    if (this.highlighted.length) {
      this.highlighted = [];
    }
    this.syncUrl();
  }

  /** Select one component or a whole group of components (primary is shown in Inspector). */
  /** Shift-click: add a component to the selection, or remove it if already selected. */
  toggleRefSelection(ref: string): void {
    if (!ref) return;
    const current = this.selectedRefs;
    if (current.includes(ref)) {
      this.selectRefs(current.filter((r) => r !== ref));
      return;
    }
    // Keep the existing primary (inspector) and append the new one.
    this.selectRefs([...current, ref], current[0] || ref);
  }

  selectRefs(refs: string[], primary?: string): void {
    this.selectedPin = null;
    const unique = [...new Set(refs.filter(Boolean))];
    if (!unique.length) {
      this.selectedRefs = [];
      this.selection = null;
      this.syncUrl();
      return;
    }
    const first = primary && unique.includes(primary) ? primary : unique[0];
    this.selectFootprintByRef(first);
    this.selectedRefs = [first, ...unique.filter((ref) => ref !== first)];
    if (this.highlighted.length) this.highlighted = [];
    this.syncUrl();
  }

  selectNet(pane: 'schematic' | 'pcb', netId: number | null, netName: string | null, ref?: string): void {
    const schNet = (netId != null ? this.schScene?.nets.find((n) => n.id === netId) : undefined) || this.schScene?.nets.find((n) => n.name === netName);
    const pcbNet = (netId != null && pane === 'pcb' ? this.pcbScene?.nets.find((n) => n.id === netId) : undefined) || this.pcbScene?.nets.find((n) => n.name === netName);
    const link = pane === 'pcb' ? this.linkEntryForPcb(netId, netName) : this.linkEntryForSch(netId, netName);
    const name = netName || schNet?.name || pcbNet?.name || link?.schematicName || link?.pcbName || 'Net';
    this.selection = {
      pane,
      kind: 'net',
      title: name,
      ref: ref || undefined,
      netName: name,
      netId: pane === 'schematic' ? (schNet?.id ?? netId) : (pcbNet?.id ?? netId),
      netClass: pcbNet?.class || schNet?.class,
      routedLength: pcbNet?.length,
      layers: pcbNet?.layers,
      trackCount: pcbNet?.trackCount,
      viaCount: pcbNet?.viaCount,
      properties: {
        pins: String(pcbNet?.pinCount ?? schNet?.pinCount ?? ''),
        schematicNet: link?.schematicName || '—',
        pcbNet: link?.pcbName || '—',
        match: link?.matchBy
          ? link.matchBy === 'pins'
            ? 'matched by pins'
            : link.matchBy === 'normalized'
              ? 'matched by name (normalized)'
              : 'matched by name'
          : 'not linked',
      },
    };
    // Do not switch the right panel automatically when a net is clicked; keep
    // the current panel (usually Nets) visible. The Inspector tab updates if
    // it is already open, and can be opened manually.
  }

  /** The pin of a click on a pad or a schematic pin, null for anything else. */
  private pinOf(hit: any): PinRef | null {
    const number = hit?.kind === 'pad' || hit?.kind === 'pin' ? String(hit.item?.number ?? '') : '';
    return number && hit.ref ? { ref: hit.ref, number } : null;
  }

  handleSchematicHit(hit: any, additive: boolean): void {
    this.applySchematicHit(hit, additive);
    this.selectedPin = this.pinOf(hit);
  }

  handlePcbHit(hit: any, additive: boolean): void {
    this.applyPcbHit(hit, additive);
    this.selectedPin = this.pinOf(hit);
  }

  private applySchematicHit(hit: any, additive: boolean): void {
    if (!hit) {
      if (!additive) {
        this.clearHighlights();
        this.selection = null;
        this.selectedRef = '';
      }
      return;
    }
    if (hit.kind === 'sheet' && hit.target) {
      this.loadSheet(hit.target);
      return;
    }
    if (hit.kind === 'symbol' && hit.symbol) {
      if (additive && hit.symbol.ref) this.toggleRefSelection(hit.symbol.ref);
      else this.selectSymbol(hit.symbol);
      return;
    }
    if (hit.kind === 'text' && hit.ref) {
      if (additive) this.toggleRefSelection(hit.ref);
      else this.selectFootprintByRef(hit.ref);
      return;
    }
    if (hit.kind === 'sheetpin' && hit.netId == null && hit.target) {
      this.loadSheet(hit.target);
      return;
    }
    if (this.probeMode === 'component' && hit.ref) {
      if (additive) {
        this.toggleRefSelection(hit.ref);
        return;
      }
      this.clearHighlights();
      if (hit.symbol) this.selectSymbol(hit.symbol);
      else this.selectFootprintByRef(hit.ref);
      return;
    }
    if (hit.kind === 'pin' && hit.netId == null && hit.symbol) {
      this.selectSymbol(hit.symbol);
      return;
    }
    if (hit.netId != null || hit.netName) {
      this.toggleSchNet(hit.netId ?? null, hit.netName ?? null, additive);
      this.selectNet('schematic', hit.netId ?? null, hit.netName ?? null, hit.ref);
      if (hit.ref) this.selectedRef = hit.ref;
      return;
    }
    if (!additive) {
      this.clearHighlights();
      this.selection = null;
    }
  }

  private applyPcbHit(hit: any, additive: boolean): void {
    if (!hit) {
      if (!additive) {
        this.clearHighlights();
        this.selection = null;
        this.selectedRef = '';
      }
      return;
    }
    if (hit.kind === 'text') {
      if (hit.ref) {
        if (additive) {
          this.toggleRefSelection(hit.ref);
          return;
        }
        if (this.probeMode === 'component') this.clearHighlights();
        this.selectFootprintByRef(hit.ref);
      }
      return;
    }
    if (this.probeMode === 'component' && hit.ref) {
      if (additive) {
        this.toggleRefSelection(hit.ref);
        return;
      }
      this.clearHighlights();
      this.selectFootprintByRef(hit.ref);
      this.selectedRef = hit.ref;
      return;
    }
    if (hit.kind === 'footprint' && hit.ref) {
      if (hit.netId != null || hit.netName) {
        this.togglePcbNet(hit.netId ?? null, hit.netName ?? null, additive);
        this.selectNet('pcb', hit.netId ?? null, hit.netName ?? null, hit.ref);
        if (!additive) this.selectedRef = hit.ref;
      } else if (additive) {
        this.toggleRefSelection(hit.ref);
      } else {
        this.selectedRef = hit.ref;
      }
      return;
    }
    if (hit.netId != null || hit.netName) {
      this.togglePcbNet(hit.netId ?? null, hit.netName ?? null, additive);
      this.selectNet('pcb', hit.netId ?? null, hit.netName ?? null, hit.ref);
      if (hit.ref) this.selectedRef = hit.ref;
      return;
    }
    if (!additive) {
      this.clearHighlights();
      this.selection = null;
    }
  }

  updateHover(info: HoverInfo | null): void {
    this.hover = info;
  }

  // --- BOM / stackup lazy load ---------------------------------------
  openRightTab(tab: 'nets' | 'bom' | 'stackup'): void {
    this.rightTab = tab;
    if (tab === 'bom') this.loadBom();
    if (tab === 'stackup') this.loadStackup();
  }

  get sheetById(): (id: string) => ProjectDetail['sheets'][number] | undefined {
    return (id) => this.project?.sheets.find((s) => s.id === id);
  }
}

export const app = new AppState();

if (typeof window !== 'undefined') {
  // Never lose a debounced appearance write when the page goes away.
  window.addEventListener('pagehide', () => app.flushPersistAppearance());
}
