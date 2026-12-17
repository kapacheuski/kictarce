export type ThemeMode = 'dark' | 'light' | 'system';
export type ResolvedTheme = 'dark' | 'light';

export interface CanvasPalette {
  mode: ResolvedTheme;
  canvasBg: string;
  paper: string;
  paperBorder: string;
  gridMinor: string;
  gridMajor: string;
  wire: string;
  bus: string;
  junction: string;
  label: string;
  globalLabel: string;
  hierarchicalLabel: string;
  labelBg: string;
  globalBg: string;
  hierarchicalBg: string;
  symbol: string;
  symbolFill: string;
  symbolField: string;
  ref: string;
  value: string;
  pin: string;
  pinText: string;
  power: string;
  sheet: string;
  sheetFill: string;
  sheetText: string;
  note: string;
  noConnect: string;
  selection: string;
  substrate: string;
  boardEdge: string;
  titleText: string;
  text: string;
  hover: string;
  dimAlpha: number;
  gridColor: string;
  bg: string;
}

export const PALETTES: Record<ResolvedTheme, CanvasPalette> = {
  dark: {
    mode: 'dark',
    canvasBg: '#0b1119',
    bg: '#0b1119',
    paper: '#0e1620',
    paperBorder: '#2a3b50',
    gridMinor: '#162333',
    gridMajor: '#1f3147',
    gridColor: '#162333',
    wire: '#3ecf6e',
    bus: '#4b8dff',
    junction: '#3ecf6e',
    label: '#dce8f5',
    globalLabel: '#f0bf6b',
    hierarchicalLabel: '#c9a0f5',
    labelBg: 'rgba(14, 22, 32, 0.0)',
    globalBg: 'rgba(240, 191, 107, 0.10)',
    hierarchicalBg: 'rgba(201, 160, 245, 0.12)',
    symbol: '#cbd7e4',
    symbolFill: '#162638',
    symbolField: '#9eb1c5',
    ref: '#dce8f5',
    value: '#a9c0d6',
    pin: '#aebdcc',
    pinText: '#92a5b8',
    power: '#e88b7a',
    sheet: '#b78ae5',
    sheetFill: '#121e2d',
    sheetText: '#e0d2f7',
    note: '#a8b8c9',
    noConnect: '#5b9df9',
    selection: '#ffd166',
    substrate: '#0f1a17',
    boardEdge: '#f1df5d',
    titleText: '#b6c6d8',
    text: '#d7e3f0',
    hover: '#ffffff',
    dimAlpha: 0.34,
  },
  light: {
    mode: 'light',
    canvasBg: '#f3f5f8',
    bg: '#f3f5f8',
    paper: '#ffffff',
    paperBorder: '#c3ccd6',
    gridMinor: '#eef1f5',
    gridMajor: '#dde4ec',
    gridColor: '#e8edf3',
    wire: '#0a8f3c',
    bus: '#1d5fd0',
    junction: '#0a8f3c',
    label: '#1b2634',
    globalLabel: '#9a5b00',
    hierarchicalLabel: '#6b3fa0',
    labelBg: 'rgba(255, 255, 255, 0.0)',
    globalBg: 'rgba(154, 91, 0, 0.09)',
    hierarchicalBg: 'rgba(107, 63, 160, 0.09)',
    symbol: '#263445',
    symbolFill: '#f7f1d6',
    symbolField: '#425266',
    ref: '#1b2634',
    value: '#304156',
    pin: '#33465c',
    pinText: '#56677c',
    power: '#b23b3b',
    sheet: '#7a4bb0',
    sheetFill: '#f7f3fc',
    sheetText: '#3c245a',
    note: '#4b5a6c',
    noConnect: '#1d5fd0',
    selection: '#c62828',
    substrate: '#e6efe9',
    boardEdge: '#9a7b00',
    titleText: '#344355',
    text: '#1e2a38',
    hover: '#000000',
    dimAlpha: 0.28,
  },
};

export function resolveTheme(mode: ThemeMode): ResolvedTheme {
  if (mode === 'system') {
    return typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: light)').matches
      ? 'light'
      : 'dark';
  }
  return mode;
}

export function applyTheme(mode: ThemeMode): ResolvedTheme {
  const resolved = resolveTheme(mode);
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = resolved;
  }
  return resolved;
}

export function paletteFor(resolved: ResolvedTheme): CanvasPalette {
  return PALETTES[resolved];
}

export function parseColor(input: string | null | undefined, fallbackAlpha = 1): { color: number; alpha: number } | null {
  if (!input) return null;
  const s = input.trim();
  if (!s) return null;
  if (s.startsWith('#')) {
    let hex = s.slice(1);
    if (hex.length === 3) hex = hex.split('').map((c) => c + c).join('');
    if (hex.length === 6) {
      const num = parseInt(hex, 16);
      if (Number.isNaN(num)) return null;
      return { color: num, alpha: fallbackAlpha };
    }
    if (hex.length === 8) {
      const num = parseInt(hex.slice(0, 6), 16);
      const a = parseInt(hex.slice(6, 8), 16) / 255;
      if (Number.isNaN(num) || Number.isNaN(a)) return null;
      return { color: num, alpha: a * fallbackAlpha };
    }
    return null;
  }
  const m = s.match(/^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)$/i);
  if (m) {
    const r = Math.max(0, Math.min(255, Math.round(Number(m[1]))));
    const g = Math.max(0, Math.min(255, Math.round(Number(m[2]))));
    const b = Math.max(0, Math.min(255, Math.round(Number(m[3]))));
    const a = m[4] !== undefined ? Number(m[4]) : 1;
    if ([r, g, b, a].some((v) => Number.isNaN(v))) return null;
    return { color: (r << 16) | (g << 8) | b, alpha: a * fallbackAlpha };
  }
  return null;
}

export function cssColorToHex(input: string | null | undefined, fallback: string): string {
  const parsed = parseColor(input);
  if (!parsed || parsed.alpha <= 0.001) return fallback;
  return '#' + parsed.color.toString(16).padStart(6, '0');
}

export function hexToNumber(hex: string): number {
  const parsed = parseColor(hex);
  return parsed ? parsed.color : 0xffffff;
}

export function colorForNet(
  index: number,
  resolvedTheme: ResolvedTheme = 'dark',
): { hex: string; number: number } {
  // Dark theme uses bright neon highlight colors; light theme uses darker,
  // high-contrast colors so highlights stay readable on light paper/canvas.
  const darkPalette = ['#ffcc33', '#4fe3e8', '#ff7aa8', '#a78bfa', '#7cff8a', '#ff9f5a', '#7fb3ff'];
  const lightPalette = ['#c62828', '#0e7490', '#be185d', '#b45309', '#15803d', '#c2410c', '#1d4ed8'];
  const palette = resolvedTheme === 'light' ? lightPalette : darkPalette;
  const hex = palette[index % palette.length];
  return { hex, number: hexToNumber(hex) };
}
