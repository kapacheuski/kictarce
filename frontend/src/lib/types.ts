export interface SheetInfo {
  id: string;
  name: string;
  file: string;
  page: string;
  parent: string | null;
  path: string[];
  children: string[];
  root: boolean;
  netIds: number[];
}

export interface ProjectDetail {
  id: string;
  title: string;
  revision: string;
  rev?: string;
  kind: string;
  rootSch: string;
  board: string | null;
  sheets: SheetInfo[];
  fileHashes: Record<string, string>;
  counts: { sheets: number; nets: number };
  directory?: string;
  boardStats?: {
    layers: number;
    footprints: number;
    pads: number;
    tracks: number;
    zones: number;
    nets: number;
  } | null;
  hasBoard?: boolean;
  error?: string;
}

export interface ProjectListResponse {
  projects: ProjectDetail[];
}

export interface ImportInfo {
  internalDir: string | null;
  gitAvailable: boolean;
  maxUploadBytes: number;
  githubConfigured?: boolean;
  githubMode?: string;
}

export interface ImportResult {
  ok: boolean;
  folder: string;
  projects: string[];
  repo?: GitHubRepo;
}

export interface GitHubAuthInfo {
  configured: boolean;
  mode: 'app' | 'stored_token' | 'env_token' | 'none' | string;
  appConfigured: boolean;
  hasStoredToken: boolean;
  envTokenConfigured: boolean;
  appInstallationId: string | null;
  appId?: string | null;
  lastAppError: string | null;
  appIdConfigured?: boolean;
  appPrivateKeyConfigured?: boolean;
  partialAppConfig?: boolean;
  configHint?: string | null;
  storedAppConfigured?: boolean;
  appIdSource?: 'stored' | 'env' | null | string;
  appKeySource?: 'stored' | 'env' | null | string;
}

export interface GitHubRepo {
  folder: string;
  url: string;
  branch: string | null;
  lastCommit: string | null;
  lastChecked: string | null;
  lastSynced: string | null;
  lastError: string | null;
  autoSync: boolean;
  updatedAt?: string;
  projects: string[];
  exists: boolean;
  isGitHub: boolean;
}

export interface GitHubStatus {
  auth: GitHubAuthInfo;
  pollInterval: number;
  gitAvailable: boolean;
  repos: GitHubRepo[];
}

export interface GitHubAvailableRepo {
  fullName: string;
  name: string;
  owner: string;
  private: boolean;
  defaultBranch: string | null;
  cloneUrl: string;
  sshUrl?: string | null;
  htmlUrl: string;
  updatedAt: string | null;
  archived: boolean;
  tracked: boolean;
  trackedFolder: string | null;
}

export interface GitHubTestResult {
  ok: boolean;
  mode?: string;
  source?: string;
  account?: string;
  login?: string;
  name?: string;
  scopes?: string;
  message: string;
}

export interface GitHubSyncResult {
  ok: boolean;
  changed: boolean;
  commit?: string | null;
  previousCommit?: string | null;
  error?: string | null;
  repo?: GitHubRepo;
  status?: GitHubStatus;
  results?: GitHubSyncResult[];
}

export interface NetInfo {
  id: number;
  name: string;
  kind?: string;
  class?: string;
  color?: string | null;
  classColor?: string | null;
  trackWidth?: number | null;
  pinCount?: number;
  trackCount?: number;
  viaCount?: number;
  length?: number;
  layers?: string[];
}

export interface SymbolShape {
  type: 'polyline' | 'circle' | 'text';
  points?: number[][];
  width?: number;
  fill?: string;
  strokeType?: string;
  x?: number;
  y?: number;
  radius?: number;
  text?: string;
  angle?: number;
  fontSize?: number;
  justify?: string;
}

export interface SymbolField {
  name: string;
  value: string;
  x: number;
  y: number;
  angle: number;
  hidden: boolean;
  fontSize: number;
  justify: string;
}

export interface SymbolPin {
  number: string;
  name: string;
  kind: string;
  x: number;
  y: number;
  ex: number;
  ey: number;
  hidden: boolean;
  showName: boolean;
  showNumber: boolean;
  net: number | null;
  netName: string | null;
  /**
   * KiCad pin graphic style: line, inverted, clock, inverted_clock,
   * input_low, clock_low, output_low, edge_clock_high, non_logic.
   */
  shape?: string;
}

export interface SchematicSymbol {
  id: string;
  kind: 'symbol';
  libId: string;
  ref: string;
  value: string;
  footprint: string;
  unit: number;
  bodyStyle: number;
  x: number;
  y: number;
  angle: number;
  mirror: string | null;
  dnp: boolean;
  inBom: boolean;
  onBoard: boolean;
  power: boolean;
  powerFlag: boolean;
  isPowerFlag: boolean;
  bbox: { x: number; y: number; w: number; h: number };
  net: number | null;
  netName: string | null;
  fields: SymbolField[];
  properties: Record<string, string>;
  shapes: SymbolShape[];
  pins: SymbolPin[];
  showPinNames: boolean;
  showPinNumbers: boolean;
  /** KiCad pin name offset (mm); 0 = names outside, above the pin line. */
  pinNameOffset?: number;
}

export interface SchematicWire {
  id: string;
  kind: 'wire' | 'bus';
  points: number[][];
  width: number;
  strokeType: string;
  net: number | null;
  netName: string | null;
}

export interface SchematicLabel {
  id: string;
  kind: 'local' | 'global' | 'hierarchical';
  text: string;
  x: number;
  y: number;
  angle: number;
  shape: string;
  fontSize: number;
  justify: string;
  hidden: boolean;
  net: number | null;
  netName: string | null;
}

export interface SchematicJunction {
  id: string;
  x: number;
  y: number;
  diameter: number;
  net: number | null;
  netName: string | null;
}

export interface SheetPin {
  name: string;
  kind: string;
  x: number;
  y: number;
  angle: number;
  net: number | null;
  netName: string | null;
}

export interface SchematicSheet {
  id: string;
  name: string;
  file: string;
  target: string | null;
  page: string;
  x: number;
  y: number;
  w: number;
  h: number;
  pins: SheetPin[];
}

/** KiCad bus entry: a stub from (x, y) to (x + dx, y + dy). */
export interface SchematicBusEntry {
  uuid: string;
  x: number;
  y: number;
  dx: number;
  dy: number;
  width: number;
}

export interface SchematicNoConnect {
  id: string;
  x: number;
  y: number;
}

export interface SchematicText {
  id: string;
  text: string;
  x: number;
  y: number;
  angle: number;
  fontSize: number;
  justify: string;
  hidden: boolean;
}

export interface SchematicPolyline {
  id: string;
  points: number[][];
  width: number;
  strokeType: string;
  fill: string;
}

export interface Extent {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface SchematicScene {
  kind: 'schematic';
  projectId: string;
  file: string;
  sheetId: string;
  sheetName: string;
  sheetPath: string[];
  page: string;
  revision: string;
  paper: { name: string; width: number; height: number };
  titleBlock: Record<string, string>;
  extent: Extent;
  symbols: SchematicSymbol[];
  wires: SchematicWire[];
  busEntries?: SchematicBusEntry[];
  labels: SchematicLabel[];
  junctions: SchematicJunction[];
  sheets: SchematicSheet[];
  noConnects: SchematicNoConnect[];
  texts: SchematicText[];
  polylines: SchematicPolyline[];
  nets: NetInfo[];
  netClassStyles: Record<string, unknown>[];
  netColors: Record<string, string>;
  sheetNets: Record<string, number[]>;
}

export interface PcbLayer {
  id: number;
  technicalName: string;
  name: string;
  type: string;
  group: string;
  layerType: string;
  color: string;
  order: number;
  visible: boolean;
  opacity: number;
}

export interface PcbTrack {
  id: string;
  layer: string;
  net: number | null;
  netName: string | null;
  width: number;
  start: number[];
  end: number[];
}

export interface PcbArc {
  id: string;
  layer: string;
  net: number | null;
  netName: string | null;
  width: number;
  points: number[][];
}

export interface PcbVia {
  id: string;
  x: number;
  y: number;
  size: number;
  drill: number;
  layers: string[];
  net: number | null;
  netName: string | null;
  /** KiCad via type (through, blind, buried, micro). */
  viaType?: string;
}

export interface PcbZone {
  id: string;
  layer: string;
  net: number | null;
  netName: string | null;
  points: number[][];
  holes?: number[][][];
  outlineOnly?: boolean;
  teardrop?: boolean;
  /** Rule area / keepout: drawn as outline + hatch, never as copper. */
  keepout?: boolean;
}

export interface PcbZoneOutline {
  id: string;
  layer: string;
  net: number | null;
  netName: string | null;
  points: number[][];
  teardrop?: boolean;
}

export interface PcbPad {
  id: string;
  footprint: string;
  ref: string;
  number: string;
  type: string;
  shape: string;
  x: number;
  y: number;
  angle: number;
  w: number;
  h: number;
  layers: string[];
  net: number | null;
  netName: string | null;
  drill: { w: number; h: number; oval: boolean } | null;
  roundrectRatio: number;
  pinFunction: string;
  /**
   * Pad-local polygons (same frame as w/h, before pad rotation) for custom,
   * chamfered and trapezoid pads.
   */
  polygons?: number[][][];
}

export interface PcbFootprint {
  id: string;
  ref: string;
  value: string;
  libName: string;
  layer: string;
  x: number;
  y: number;
  angle: number;
  dnp: boolean;
  attrs: string[];
  properties: Record<string, string>;
  padCount: number;
  bbox?: { x: number; y: number; w: number; h: number };
  /** 3D model references as written in the board (unresolved paths). */
  models?: PcbModelRef[];
}

export interface PcbModelRef {
  path: string;
  offset: [number, number, number];
  scale: [number, number, number];
  rotate: [number, number, number];
  hide: boolean;
  opacity: number;
}

/** Server-side resolution of each distinct model path of a board. */
export interface BoardModelResolution {
  status: 'ok' | 'missing' | 'unresolved' | 'outside_roots' | 'embedded' | string;
  modelId: string | null;
  format: 'step' | 'wrl' | 'wrz' | null;
  unresolved?: string[];
  substituted?: boolean;
}

export interface BoardModelsResponse {
  models: Record<string, BoardModelResolution>;
}

export interface PcbGraphic {
  id: string;
  kind: 'polyline';
  layer: string;
  points: number[][];
  width: number;
  strokeType: string;
  fill: boolean;
  net: number | null;
  footprint?: string | null;
}

export interface PcbText {
  id: string;
  kind: 'text';
  layer: string;
  x: number;
  y: number;
  angle: number;
  text: string;
  fontSize: number;
  justify: string;
  hidden: boolean;
  footprint: string | null;
  field?: string;
  ref?: string;
  isReference?: boolean;
  isValue?: boolean;
}

export interface PcbAppearanceDefaults {
  objectOpacity: { tracks: number; vias: number; pads: number; zones: number };
  filters: {
    references: boolean;
    values: boolean;
    footprintText: boolean;
    hiddenText: boolean;
    padNumbers: boolean;
    trackNetNames?: boolean;
  };
  zoneMode: 'filled' | 'outline' | 'hidden';
  showRatsnest: boolean;
}

export interface PcbScene {
  kind: 'pcb';
  projectId: string;
  file: string;
  revision: string;
  titleBlock: Record<string, string>;
  layers: PcbLayer[];
  extent: Extent;
  boardOutline: number[][][];
  defaultAppearance: PcbAppearanceDefaults;
  nets: NetInfo[];
  tracks: PcbTrack[];
  arcs: PcbArc[];
  vias: PcbVia[];
  zones: PcbZone[];
  zoneOutlines?: PcbZoneOutline[];
  pads: PcbPad[];
  footprints: PcbFootprint[];
  graphics: PcbGraphic[];
  texts: PcbText[];
  stackup: Record<string, string>[];
  /** Board thickness in mm (from the board setup; 1.6 when absent). */
  boardThickness?: number;
}

export interface LinkNet {
  schematicNetId: number | null;
  schematicName: string | null;
  schematicKind?: string | null;
  pcbNetId: number | null;
  pcbName: string | null;
  matchBy: 'name' | 'pins' | 'normalized' | null;
  sharedPins?: [string, string][] | null;
}

export interface LinkRef {
  symbols: {
    uuid: string;
    sheet: string;
    sheetName?: string;
    value?: string;
    footprint?: string;
    libId?: string;
  }[];
  footprints: {
    uuid?: string;
    ref?: string;
    board?: string;
    value?: string;
    libName?: string;
    layer?: string;
    dnp?: boolean;
  }[];
  matched: boolean;
  schematicName: string | null;
  pcbName: string | null;
}

export interface LinkMap {
  projectId: string;
  revision: string;
  status: 'matched' | 'mismatch';
  mismatch: string[];
  hashes: Record<string, string>;
  refs: Record<string, LinkRef>;
  nets: Record<string, LinkNet>;
  netToSchematic: Record<string, number>;
  unmatched: {
    schematicRefs: string[];
    pcbRefs: string[];
    schematicNets: { name: string; id: number; kind?: string | null; pinCount?: number }[];
    pcbNets: {
      name: string;
      id: number;
      class?: string | null;
      pinCount?: number;
      trackCount?: number;
      viaCount?: number;
      length?: number;
      layers?: string[];
    }[];
  };
}

export interface BomRow {
  reference: string;
  value: string;
  footprint: string;
  manufacturer: string;
  mpn: string;
  description: string;
  datasheet: string;
  /** All merged schematic symbol + PCB footprint properties (values only). */
  properties?: Record<string, string>;
  dnp: boolean;
  inBom: boolean;
  layer?: string;
  sheets: string[];
  hasFootprint?: boolean;
}

export interface BomResponse {
  projectId: string;
  revision: string;
  variant: string;
  rows: BomRow[];
  count: number;
}

export interface StackupResponse {
  projectId: string;
  revision: string;
  layers: Record<string, string>[];
  copperLayers: number;
  netCount: number;
  footprintCount: number;
}

export interface LayerState {
  visible: boolean;
  color: string;
  opacity: number;
}

export interface PcbAppearance {
  layerStates: Record<string, LayerState>;
  collapsedGroups: Record<string, boolean>;
  objectOpacity: { tracks: number; vias: number; pads: number; zones: number };
  filters: {
    references: boolean;
    values: boolean;
    footprintText: boolean;
    hiddenText: boolean;
    padNumbers: boolean;
    trackNetNames?: boolean;
  };
  presetName: string;
  zoneMode: 'filled' | 'outline' | 'hidden';
  showRatsnest: boolean;
  activeSide: 'top' | 'bottom';
  activeLayer: string | null;
  mirror: boolean;
  highContrast: boolean;
}

export interface SchematicAppearance {
  /**
   * Per field-name display override. Absent: follow KiCad visibility (hidden
   * fields stay hidden). true: always show including KiCad-hidden fields.
   * false: always hide.
   */
  fieldVisibility: Record<string, boolean>;
}

export interface SavedPreset {
  name: string;
  layerStates: Record<string, LayerState>;
  objectOpacity: PcbAppearance['objectOpacity'];
  filters: PcbAppearance['filters'];
  zoneMode: PcbAppearance['zoneMode'];
  activeSide: PcbAppearance['activeSide'];
  mirror: boolean;
  highContrast: boolean;
}

export interface HoverInfo {
  pane: 'schematic' | 'pcb';
  worldX: number;
  worldY: number;
  netName?: string | null;
  kind?: string;
  label?: string;
  scale: number;
}

export interface HighlightEntry {
  key: string;
  name: string;
  schId: number | null;
  pcbId: number | null;
  color: string;
  hex: string;
}

/** One pin of a part, the same in the schematic and on the board. */
export interface PinRef {
  ref: string;
  number: string;
}

export interface SelectionInfo {
  pane: 'schematic' | 'pcb';
  kind: string;
  title: string;
  ref?: string;
  value?: string;
  footprint?: string;
  libId?: string;
  netName?: string | null;
  netId?: number | null;
  netClass?: string;
  properties?: Record<string, string>;
  pins?: { ref: string; pin: string; name?: string }[];
  routedLength?: number;
  layers?: string[];
  trackCount?: number;
  viaCount?: number;
  x?: number;
  y?: number;
  layer?: string;
  dnp?: boolean;
}

export type AuthRole = 'admin' | 'viewer';

export interface AuthUser {
  id: number;
  username: string;
  displayName: string;
  role: AuthRole;
  disabled?: boolean;
  createdAt?: string;
  updatedAt?: string;
}

export interface AuthMe {
  authEnabled: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  needsSetup?: boolean;
}
