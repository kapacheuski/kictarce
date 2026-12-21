export interface LibraryExtent {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface LibraryEntry {
  name: string;
  kind: 'symbol' | 'footprint';
  description: string;
  format: 'file' | 'directory';
  symbolCount?: number;
  footprintCount?: number;
  available: boolean;
}

export interface LibrariesResponse {
  projectId: string;
  directory: string;
  symbolLibraries: LibraryEntry[];
  footprintLibraries: LibraryEntry[];
}

export interface SymbolSummary {
  name: string;
  value: string;
  description: string;
  keywords: string;
  footprint: string;
  datasheet: string;
  pinCount: number;
  extends: string;
}

export interface SymbolShape {
  type: 'polyline' | 'circle' | 'text';
  points?: number[][];
  x?: number;
  y?: number;
  radius?: number;
  width?: number;
  fill?: string;
  strokeType?: string;
  text?: string;
  fontSize?: number;
  angle?: number;
  justify?: string;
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
  /** In SymbolPreview.allPins: the unit (1 = A); 0 = common to all units. */
  unit?: number;
}

export interface SymbolGeometry {
  shapes: SymbolShape[];
  pins: SymbolPin[];
  extent: LibraryExtent;
}

export interface SymbolUnit extends SymbolGeometry {
  unit: number;
  /** KiCad unit_name, if set. */
  name: string;
  /** Alternate (DeMorgan) body style geometry, when the symbol has one. */
  demorgan?: SymbolGeometry;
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

export interface SymbolPreview {
  library: string;
  name: string;
  properties: Record<string, string>;
  fields: SymbolField[];
  shapes: SymbolShape[];
  pins: SymbolPin[];
  pinCount: number;
  unitCount: number;
  /** Geometry per unit; top-level shapes/pins/extent are unit A. */
  units?: SymbolUnit[];
  /** Pins of all units (with `unit`), shared pins listed once. */
  allPins?: SymbolPin[];
  hasDemorgan?: boolean;
  power: boolean;
  /** KiCad pin name offset (mm); 0 = names outside, above the pin line. */
  pinNameOffset?: number;
  extent: LibraryExtent;
  libraryId?: string;
  source?: string;
}

export interface FootprintSummary {
  name: string;
  description: string;
  tags: string;
  layer: string;
  padCount: number;
  /** File stem: the name used in "Library:Footprint" references. */
  file?: string;
  models?: string[];
}

export interface FootprintPad {
  number: string;
  type: string;
  shape: string;
  x: number;
  y: number;
  angle: number;
  w: number;
  h: number;
  layers: string[];
  drill: { w: number; h: number; oval: boolean } | null;
  roundrectRatio: number;
}

export interface FootprintGraphic {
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

export interface FootprintText {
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
}

export interface FootprintPreview {
  library: string;
  name: string;
  description: string;
  tags: string;
  layer: string;
  attributes: string[];
  properties: Record<string, string>;
  graphics: FootprintGraphic[];
  texts: FootprintText[];
  pads: FootprintPad[];
  padCount: number;
  layers: string[];
  extent: LibraryExtent;
  /** Resolved 3D model references (catalog and project routes). */
  models?: FootprintModel[];
  libraryId?: string;
  source?: string;
}

// --- Library catalog (all accessible libraries) ---------------------------

export type CatalogSourceKind = 'uls' | 'kicad' | 'extra' | 'project';

export interface CatalogLibrary extends LibraryEntry {
  id: string;
  source: string;
  path: string;
  projects: string[];
  count: number;
}

export interface CatalogSource {
  key: string;
  kind: CatalogSourceKind;
  label: string;
  paths: string[];
  symbolLibraries: number;
  symbols: number;
  footprintLibraries: number;
  footprints: number;
  modelRoots: string[];
}

export interface ModelRootInfo {
  key: string;
  source: string;
  label: string;
  path: string;
}

export interface CatalogResponse {
  sources: CatalogSource[];
  symbolLibraries: CatalogLibrary[];
  footprintLibraries: CatalogLibrary[];
  modelRoots: ModelRootInfo[];
  variables: Record<string, string>;
  stock: Record<string, string | null>;
  elapsedMs: number;
}

export interface LibraryFileError {
  file: string;
  message: string;
}

export interface FootprintModel {
  path: string;
  resolved: string | null;
  exists: boolean;
  status: 'ok' | 'embedded' | 'missing' | 'unresolved' | 'outside_roots';
  unresolved: string[];
  format: 'step' | 'wrl' | 'wrz' | null;
  offset: [number, number, number];
  scale: [number, number, number];
  rotate: [number, number, number];
  hide: boolean;
  opacity: number;
  modelId: string | null;
}

export interface SearchResult {
  libraryId: string;
  library: string;
  source: string;
  name: string;
  description: string;
  value?: string;
  pinCount?: number;
  padCount?: number;
  layer?: string;
}

export interface ModelFile {
  id: string;
  name: string;
  path: string;
  folder: string;
  size: number;
  format: 'step' | 'wrl' | 'wrz' | null;
  root?: string;
  source?: string;
}

export interface SearchResponse<T = SearchResult> {
  query: string;
  kind: string;
  results: T[];
  total: number;
  truncated: boolean;
  elapsedMs: number;
  librariesSearched: number;
}

export interface ModelFolder {
  path: string;
  count: number;
  size: number;
}

export interface ModelListing {
  root: ModelRootInfo;
  fileCount: number;
  folders: ModelFolder[];
  folder?: string;
  files?: ModelFile[];
}

export interface ModelUsage {
  libraryId: string;
  library: string;
  footprint: string;
  source: string;
}

export interface ModelInfo {
  id: string;
  name: string;
  path: string;
  root: { key: string; label: string; source: string };
  size: number;
  format: 'step' | 'wrl' | 'wrz' | null;
  usedBy: ModelUsage[];
  usedByScope: string[];
}

export type IssueSeverity = 'error' | 'warning' | 'info';

export interface IssueTarget {
  mode: 'symbols' | 'footprints' | 'models';
  library?: string;
  name?: string;
  modelId?: string;
  root?: string;
  folder?: string;
}

export interface CheckIssue {
  severity: IssueSeverity;
  kind: string;
  source: string;
  library: string | null;
  libraryName: string | null;
  libraryKind: 'symbol' | 'footprint' | null;
  item: string | null;
  message: string;
  target: IssueTarget | null;
}

export interface CheckSourceResult {
  source: string;
  libraries: number;
  symbols: number;
  footprints: number;
  models: number;
  computeMs: number;
  elapsedMs: number;
  cached: boolean;
  issueCount: number;
}

export interface ChecksResponse {
  sources: CheckSourceResult[];
  summary: {
    total: number;
    bySeverity: Record<IssueSeverity, number>;
    byKind: Record<string, number>;
    bySource: Record<string, number>;
  };
  issues: CheckIssue[];
  truncated: boolean;
  elapsedMs: number;
}

// --- Combined component view ------------------------------------------------

export interface FootprintTarget {
  /** Key for loading: catalog library id, or the project library nickname. */
  library: string;
  libraryId: string | null;
  libraryName: string;
  name: string;
  source: string;
  /** Matched only ignoring case (KiCad would not find it). */
  caseMismatch?: boolean;
}

export interface FootprintResolution {
  status: 'ok' | 'empty' | 'invalid' | 'library_not_found' | 'footprint_not_found';
  ref: string;
  message: string;
  target: FootprintTarget | null;
  alternatives: FootprintTarget[];
  /** The footprint was found only ignoring case; `message` explains. */
  caseMismatch?: boolean;
}

export interface ComponentInfo {
  symbol: {
    libraryId: string | null;
    library: string;
    source: string;
    name: string;
    footprint: string;
    fpFilters: string[];
  };
  footprint: FootprintResolution;
  candidates: FootprintTarget[];
}

export interface FootprintUser {
  libraryId: string;
  library: string;
  name: string;
  source: string;
  /** The symbol's Footprint field as written. */
  footprintRef?: string;
  /** The field matches this footprint only ignoring case. */
  caseMismatch?: boolean;
}

export interface FootprintUsers {
  ref: string;
  users: FootprintUser[];
  scope: string[];
}
