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
  power: boolean;
  extent: LibraryExtent;
}

export interface FootprintSummary {
  name: string;
  description: string;
  tags: string;
  layer: string;
  padCount: number;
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
}
