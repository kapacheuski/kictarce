/**
 * Vector PDF export for schematic sheets and PCB boards.
 *
 * Everything is emitted as PDF vector operators (paths, beziers and text) in
 * scene millimetres. The PDF page size equals the displayed sheet:
 * - schematic: the KiCad paper size (and origin)
 * - PCB: the board scene extent (same area the viewport fits to)
 */

import { parseKicadText } from './kicadText';
import { isComponentSymbol, isSchematicFieldVisible } from './schematicFields';
import { isCirclePad, padLocalPoints, padWorldFillPolys, transformPoints } from './render/padGeometry';
import { hatchPolygon } from './render/spatialGrid';
import {
  buildDrawingFrame,
  pcbFrameInfo,
  schematicFrameInfo,
  type DrawingFrameInfo,
  type DrawingFrameMeta,
} from './drawingFrame';
import { PALETTES, parseColor, type CanvasPalette } from './theme';
import type {
  HighlightEntry,
  PcbAppearance,
  PcbPad,
  PcbScene,
  PcbText,
  PcbTrack,
  SchematicAppearance,
  SchematicScene,
  SchematicSymbol,
} from './types';

const MM_TO_PT = 72 / 25.4;
const KAPPA = 0.5522847498307936;

export type PdfTheme = 'light' | 'dark';

export type PdfExportMeta = DrawingFrameMeta;

export interface PdfExportState {
  highlighted: HighlightEntry[];
  selectedRef: string;
  selectedRefs?: string[];
  dimStrength: number;
  pcbAppearance?: PcbAppearance;
  schematicAppearance?: SchematicAppearance;
  meta?: PdfExportMeta;
}

function pdfSelectedRefSet(state: PdfExportState): Set<string> {
  const refs = state.selectedRefs && state.selectedRefs.length ? state.selectedRefs : state.selectedRef ? [state.selectedRef] : [];
  return new Set(refs.filter(Boolean));
}

function fmt(n: number, digits = 3): string {
  if (!Number.isFinite(n)) return '0';
  const s = n.toFixed(digits).replace(/\.?0+$/, '');
  return s === '-0' ? '0' : s || '0';
}

function clamp(v: number, lo: number, hi: number): number {
  return Math.max(lo, Math.min(hi, v));
}

function rgbOf(color: string, fallback = 0x000000): { r: number; g: number; b: number; alpha: number } {
  const parsed = parseColor(color, 1);
  const num = parsed ? parsed.color : fallback;
  return {
    r: ((num >> 16) & 255) / 255,
    g: ((num >> 8) & 255) / 255,
    b: (num & 255) / 255,
    alpha: parsed ? parsed.alpha : 1,
  };
}

function mixColor(a: string, b: string, t: number): number {
  const ca = parseColor(a)?.color ?? 0xffffff;
  const cb = parseColor(b)?.color ?? 0xffffff;
  const ar = (ca >> 16) & 255;
  const ag = (ca >> 8) & 255;
  const ab = ca & 255;
  const br = (cb >> 16) & 255;
  const bg = (cb >> 8) & 255;
  const bb = cb & 255;
  const r = Math.round(ar + (br - ar) * t);
  const g = Math.round(ag + (bg - ag) * t);
  const bl = Math.round(ab + (bb - ab) * t);
  return (clamp(r, 0, 255) << 16) | (clamp(g, 0, 255) << 8) | clamp(bl, 0, 255);
}

function mixHex(a: string, b: string, t: number): string {
  return '#' + mixColor(a, b, t).toString(16).padStart(6, '0');
}

function highlightEdgeHex(colorHex: string, mode: PdfTheme): string {
  return mode === 'light' ? mixHex(colorHex, '#000000', 0.4) : mixHex(colorHex, '#ffffff', 0.55);
}

function normalizeRotation(angleDeg: number): number {
  let a = ((angleDeg % 360) + 360) % 360;
  if (a >= 180) a -= 180;
  return (a * Math.PI) / 180;
}

function textAnchor(justify: string): { ax: number; ay: number } {
  const j = (justify || '').toLowerCase();
  let ax = 0.5;
  let ay = 0.5;
  if (/\bleft\b/.test(j)) ax = 0;
  else if (/\bright\b/.test(j)) ax = 1;
  if (/\btop\b/.test(j)) ay = 0;
  else if (/\bbottom\b/.test(j)) ay = 1;
  return { ax, ay };
}

function isMirroredJustify(justify: string): boolean {
  return /\bmirror\b/i.test(justify || '');
}

/** Approximate advance width fraction of an em for Helvetica/Courier. */
function charFraction(ch: string, mono: boolean, bold: boolean): number {
  if (mono) return 0.6;
  if (ch === ' ') return 0.28;
  if ('. , : ; ! | \' `'.includes(ch)) return 0.27;
  if ('i l I j'.includes(ch)) return 0.25;
  if ('m w M W'.includes(ch)) return bold ? 0.88 : 0.84;
  if (ch >= 'A' && ch <= 'Z') return bold ? 0.68 : 0.65;
  if (ch >= '0' && ch <= '9') return 0.56;
  if (ch === '(' || ch === ')' || ch === '[' || ch === ']') return 0.33;
  if (ch === '-' || ch === '/') return 0.34;
  return 0.52;
}

const TEXT_EM_SCALE = 1.35;
const TEXT_BOX_SCALE = 1.55;
const TEXT_BASELINE_SCALE = 1.15;

function measureLine(text: string, sizeMm: number, mono = false, bold = false): number {
  const em = sizeMm * TEXT_EM_SCALE;
  let w = 0;
  for (const ch of text) w += charFraction(ch, mono, bold) * em;
  return w;
}

function measureTextWidth(text: string, sizeMm: number, mono = false, bold = false): number {
  if (!text) return 0;
  return parseKicadText(text)
    .map((s) => measureLine(s.text, sizeMm, mono, bold))
    .reduce((a, b) => a + b, 0);
}

function pdfEscape(text: string): string {
  const replacements: Record<string, string> = {
    'Ω': 'Ohm',
    'ω': 'ohm',
    'μ': 'u',
    '–': '-',
    '—': '-',
    '−': '-',
    '“': '"',
    '”': '"',
    '‘': "'",
    '’': "'",
    '…': '...',
    '×': 'x',
    '→': '->',
    '←': '<-',
    '≤': '<=',
    '≥': '>=',
  };
  let out = '(';
  for (const ch of text) {
    if (replacements[ch] !== undefined) {
      out += replacements[ch];
      continue;
    }
    const code = ch.codePointAt(0) ?? 63;
    if (ch === '\\' || ch === '(' || ch === ')') {
      out += '\\' + ch;
    } else if (code >= 32 && code <= 126) {
      out += ch;
    } else if (code <= 255) {
      out += '\\' + code.toString(8).padStart(3, '0');
    } else {
      out += '?';
    }
  }
  return out + ')';
}

// --- path builders --------------------------------------------------------

function rectPath(x: number, y: number, w: number, h: number): string {
  return `${fmt(x)} ${fmt(y)} ${fmt(w)} ${fmt(h)} re\n`;
}

function polyPath(points: number[][], close = true): string {
  if (!points.length) return '';
  let s = `${fmt(points[0][0])} ${fmt(points[0][1])} m\n`;
  for (let i = 1; i < points.length; i++) s += `${fmt(points[i][0])} ${fmt(points[i][1])} l\n`;
  if (close) s += 'h\n';
  return s;
}

function polygonLoopsPath(polys: number[][][]): string {
  let s = '';
  for (const pts of polys) {
    if (pts.length >= 3) s += polyPath(pts, true);
  }
  return s;
}

function flatToPoints(flat: number[]): number[][] {
  const out: number[][] = [];
  for (let i = 0; i + 1 < flat.length; i += 2) out.push([flat[i], flat[i + 1]]);
  return out;
}

function circlePath(cx: number, cy: number, r: number): string {
  if (r <= 0) return '';
  const k = KAPPA * r;
  return (
    `${fmt(cx + r)} ${fmt(cy)} m\n` +
    `${fmt(cx + r)} ${fmt(cy + k)} ${fmt(cx + k)} ${fmt(cy + r)} ${fmt(cx)} ${fmt(cy + r)} c\n` +
    `${fmt(cx - k)} ${fmt(cy + r)} ${fmt(cx - r)} ${fmt(cy + k)} ${fmt(cx - r)} ${fmt(cy)} c\n` +
    `${fmt(cx - r)} ${fmt(cy - k)} ${fmt(cx - k)} ${fmt(cy - r)} ${fmt(cx)} ${fmt(cy - r)} c\n` +
    `${fmt(cx + k)} ${fmt(cy - r)} ${fmt(cx + r)} ${fmt(cy - k)} ${fmt(cx + r)} ${fmt(cy)} c\nh\n`
  );
}

function roundRectPath(x: number, y: number, w: number, h: number, radius: number): string {
  const r = Math.max(0, Math.min(radius, w / 2, h / 2));
  if (r <= 0.0001) return rectPath(x, y, w, h);
  const k = KAPPA * r;
  const x1 = x + w;
  const y1 = y + h;
  return (
    `${fmt(x + r)} ${fmt(y)} m\n` +
    `${fmt(x1 - r)} ${fmt(y)} l\n` +
    `${fmt(x1 - r + k)} ${fmt(y)} ${fmt(x1)} ${fmt(y + r - k)} ${fmt(x1)} ${fmt(y + r)} c\n` +
    `${fmt(x1)} ${fmt(y1 - r)} l\n` +
    `${fmt(x1)} ${fmt(y1 - r + k)} ${fmt(x1 - r + k)} ${fmt(y1)} ${fmt(x1 - r)} ${fmt(y1)} c\n` +
    `${fmt(x + r)} ${fmt(y1)} l\n` +
    `${fmt(x + r - k)} ${fmt(y1)} ${fmt(x)} ${fmt(y1 - r + k)} ${fmt(x)} ${fmt(y1 - r)} c\n` +
    `${fmt(x)} ${fmt(y + r)} l\n` +
    `${fmt(x)} ${fmt(y + r - k)} ${fmt(x + r - k)} ${fmt(y)} ${fmt(x + r)} ${fmt(y)} c\nh\n`
  );
}

// --- PDF content canvas ---------------------------------------------------

interface StrokeOpts {
  alpha?: number;
  cap?: 'butt' | 'round' | 'square';
  join?: 'miter' | 'round' | 'bevel';
  dash?: [number, number] | null;
}

interface TextOpts {
  mono?: boolean;
  bold?: boolean;
  ax?: number;
  ay?: number;
  rotation?: number;
  mirrorX?: boolean;
  alpha?: number;
}

class PdfCanvas {
  ops: string[] = [];
  gsList: { name: string; alpha: number }[] = [];
  private gsNames = new Map<string, string>();

  private alphaName(alpha: number): string {
    const clamped = clamp(alpha, 0.01, 1);
    const key = clamped.toFixed(2);
    let name = this.gsNames.get(key);
    if (!name) {
      name = `GS${this.gsList.length + 1}`;
      this.gsNames.set(key, name);
      this.gsList.push({ name, alpha: Number(key) });
    }
    return name;
  }

  private setAlpha(alpha: number): void {
    this.ops.push(`/${this.alphaName(alpha)} gs\n`);
  }

  private setFillColor(color: string, fallback = 0x000000): { alpha: number } {
    const c = rgbOf(color, fallback);
    this.ops.push(`${fmt(c.r)} ${fmt(c.g)} ${fmt(c.b)} rg\n`);
    return { alpha: c.alpha };
  }

  private setStrokeColor(color: string, fallback = 0x000000): { alpha: number } {
    const c = rgbOf(color, fallback);
    this.ops.push(`${fmt(c.r)} ${fmt(c.g)} ${fmt(c.b)} RG\n`);
    return { alpha: c.alpha };
  }

  fill(path: string, color: string, alpha = 1, evenOdd = true): void {
    if (!path) return;
    const p = parseColor(color, 1);
    const eff = (p ? p.alpha : 1) * alpha;
    if (eff <= 0.002) return;
    this.setFillColor(color);
    this.setAlpha(eff);
    this.ops.push(path);
    this.ops.push(evenOdd ? 'f*\n' : 'f\n');
  }

  stroke(path: string, color: string, width: number, opts: StrokeOpts = {}): void {
    if (!path || width <= 0) return;
    const p = parseColor(color, 1);
    const eff = (p ? p.alpha : 1) * (opts.alpha ?? 1);
    if (eff <= 0.002) return;
    this.setStrokeColor(color);
    this.setAlpha(eff);
    this.ops.push(`${fmt(width)} w\n`);
    const cap = opts.cap === 'butt' ? 0 : opts.cap === 'square' ? 2 : 1;
    const join = opts.join === 'miter' ? 0 : opts.join === 'bevel' ? 2 : 1;
    this.ops.push(`${cap} J\n${join} j\n`);
    if (opts.dash) this.ops.push(`[${fmt(opts.dash[0])} ${fmt(opts.dash[1])}] 0 d\n`);
    else this.ops.push('[] 0 d\n');
    this.ops.push(path);
    this.ops.push('S\n');
  }

  fillRect(x: number, y: number, w: number, h: number, color: string, alpha = 1): void {
    this.fill(rectPath(x, y, w, h), color, alpha, false);
  }

  fillPoly(points: number[][], color: string, alpha = 1, evenOdd = true): void {
    this.fill(polyPath(points, true), color, alpha, evenOdd);
  }

  fillPolygons(polys: number[][][], color: string, alpha = 1): void {
    this.fill(polygonLoopsPath(polys), color, alpha, true);
  }

  strokePoly(points: number[][], color: string, width: number, opts: StrokeOpts = {}, close = false): void {
    this.stroke(polyPath(points, close), color, width, opts);
  }

  fillCircle(cx: number, cy: number, r: number, color: string, alpha = 1): void {
    this.fill(circlePath(cx, cy, r), color, alpha, false);
  }

  strokeCircle(cx: number, cy: number, r: number, color: string, width: number, opts: StrokeOpts = {}): void {
    this.stroke(circlePath(cx, cy, r), color, width, opts);
  }

  fillRoundRect(x: number, y: number, w: number, h: number, r: number, color: string, alpha = 1): void {
    this.fill(roundRectPath(x, y, w, h, r), color, alpha, false);
  }

  strokeRoundRect(x: number, y: number, w: number, h: number, r: number, color: string, width: number, opts: StrokeOpts = {}): void {
    this.stroke(roundRectPath(x, y, w, h, r), color, width, opts);
  }

  pushTransform(rotation: number, tx: number, ty: number): void {
    const c = Math.cos(rotation);
    const s = Math.sin(rotation);
    this.ops.push(`q\n${fmt(c, 5)} ${fmt(s, 5)} ${fmt(-s, 5)} ${fmt(c, 5)} ${fmt(tx)} ${fmt(ty)} cm\n`);
  }

  popTransform(): void {
    this.ops.push('Q\n');
  }

  private fontName(mono: boolean, bold: boolean): string {
    if (mono) return bold ? 'F4' : 'F3';
    return bold ? 'F2' : 'F1';
  }

  text(text: string, x: number, y: number, sizeMm: number, color: string, opts: TextOpts = {}): void {
    if (!text) return;
    const p = parseColor(color, 1);
    const effAlpha = (p ? p.alpha : 1) * (opts.alpha ?? 1);
    if (effAlpha <= 0.002 || sizeMm <= 0) return;
    const mono = !!opts.mono;
    const bold = !!opts.bold;
    const ax = opts.ax ?? 0.5;
    const ay = opts.ay ?? 0.5;
    const rot = opts.rotation ?? 0;
    const mirrorX = !!opts.mirrorX;
    const lines = text.split('\n');
    const em = sizeMm * TEXT_EM_SCALE;
    const boxH = sizeMm * TEXT_BOX_SCALE;
    const blockH = lines.length * boxH;
    const y0 = -ay * blockH;
    const cos = Math.cos(rot);
    const sin = Math.sin(rot);
    const mapLocal = (lx: number, ly: number): [number, number] => {
      const rx = lx * cos - ly * sin;
      const ry = lx * sin + ly * cos;
      return mirrorX ? [x - rx, y + ry] : [x + rx, y + ry];
    };
    const font = this.fontName(mono, bold);

    lines.forEach((lineText, lineIndex) => {
      const segments = parseKicadText(lineText);
      const widths = segments.map((seg) => measureLine(seg.text, sizeMm, mono, bold));
      const totalW = widths.reduce((a, b) => a + b, 0);
      let cursor = -ax * totalW;
      const baselineY = y0 + lineIndex * boxH + sizeMm * TEXT_BASELINE_SCALE;
      segments.forEach((seg, idx) => {
        const segW = widths[idx];
        if (seg.text) {
          const [e, f] = mapLocal(cursor, baselineY);
          const a = mirrorX ? -cos : cos;
          const b = sin;
          const c = mirrorX ? -sin : sin;
          const d = -cos;
          this.setFillColor(color);
          this.setAlpha(effAlpha);
          this.ops.push(
            `BT\n/${font} ${fmt(em)} Tf\n${fmt(a, 5)} ${fmt(b, 5)} ${fmt(c, 5)} ${fmt(d, 5)} ${fmt(e)} ${fmt(f)} Tm\n${pdfEscape(seg.text)} Tj\nET\n`,
          );
        }
        if (seg.overbar && segW > 0) {
          const barY = baselineY - sizeMm * 1.02;
          const [x1, y1] = mapLocal(cursor, barY);
          const [x2, y2] = mapLocal(cursor + segW, barY);
          this.stroke(
            `${fmt(x1)} ${fmt(y1)} m\n${fmt(x2)} ${fmt(y2)} l\n`,
            color,
            Math.max(0.05 * sizeMm, 0.04),
            { alpha: opts.alpha, cap: 'butt' },
          );
        }
        cursor += segW;
      });
    });
  }
}

// --- schematic geometry helpers ------------------------------------------

function portShapePoints(
  kind: string,
  x0: number,
  y0: number,
  w: number,
  h: number,
  anchorSide: 'left' | 'right' | 'center',
): number[][] | null {
  const k = (kind || '').toLowerCase().replace('-', '_');
  const isInput = k === 'input' || k === 'input_pin';
  const isOutput = k === 'output' || k === 'output_pin';
  const isBidi = k === 'bidirectional' || k === 'tri_state' || k === 'tristate';
  if (!isInput && !isOutput && !isBidi) return null;
  const pointLeft =
    isBidi ||
    (anchorSide === 'center' && isInput) ||
    (anchorSide === 'left' && isInput) ||
    (anchorSide === 'right' && isOutput);
  const pointRight =
    isBidi ||
    (anchorSide === 'center' && isOutput) ||
    (anchorSide === 'right' && isInput) ||
    (anchorSide === 'left' && isOutput);
  if (!pointLeft && !pointRight) return null;
  const depth = Math.max(0.28, Math.min(h * 0.55, w * 0.22));
  const x1 = x0 + w;
  const y1 = y0 + h;
  const cy = y0 + h / 2;
  const tl = pointLeft ? x0 + depth : x0;
  const tr = pointRight ? x1 - depth : x1;
  const pts: number[][] = [];
  if (pointLeft) pts.push([x0, cy]);
  pts.push([tl, y0], [tr, y0]);
  if (pointRight) pts.push([x1, cy]);
  pts.push([tr, y1], [tl, y1]);
  return pts;
}

const PIN_DECO = 0.3175;

function drawPinShapePdf(
  g: PdfCanvas,
  pin: { x: number; y: number; ex: number; ey: number; shape?: string },
  color: string,
  alpha: number,
): void {
  const shape = (pin.shape || '').toLowerCase();
  const dx = pin.ex - pin.x;
  const dy = pin.ey - pin.y;
  const len = Math.hypot(dx, dy);
  if (len < 1e-6) return;
  const ux = -dx / len;
  const uy = -dy / len;
  const horizontal = Math.abs(ux) >= Math.abs(uy);
  const px = horizontal ? 0 : -1;
  const py = horizontal ? -1 : 0;
  const nx = -uy;
  const ny = ux;
  const rx = pin.ex;
  const ry = pin.ey;
  const d = PIN_DECO;
  const lineOpts: StrokeOpts = { alpha, cap: 'round', join: 'round' };
  const line = (x1: number, y1: number, x2: number, y2: number) =>
    g.stroke(`${fmt(x1)} ${fmt(y1)} m\n${fmt(x2)} ${fmt(y2)} l\n`, color, 0.12, lineOpts);
  const inverted = shape === 'inverted' || shape === 'inverted_clock';
  const clock = shape === 'clock' || shape === 'inverted_clock' || shape === 'clock_low';
  const lowIn = shape === 'input_low' || shape === 'clock_low';
  const lowOut = shape === 'output_low';
  if (inverted) {
    g.strokeCircle(rx + ux * d, ry + uy * d, d, color, 0.12, { alpha, cap: 'round', join: 'round' });
  }
  if (clock) {
    line(rx + nx * d, ry + ny * d, rx - ux * d * 2, ry - uy * d * 2);
    line(rx - ux * d * 2, ry - uy * d * 2, rx - nx * d, ry - ny * d);
  }
  if (shape === 'edge_clock_high') {
    line(rx + nx * d + ux * d * 2, ry + ny * d + uy * d * 2, rx, ry);
    line(rx, ry, rx - nx * d + ux * d * 2, ry - ny * d + uy * d * 2);
  }
  if (lowIn) {
    line(rx + ux * d * 2, ry + uy * d * 2, rx + ux * d * 2 + px * d * 2, ry + uy * d * 2 + py * d * 2);
    line(rx + ux * d * 2 + px * d * 2, ry + uy * d * 2 + py * d * 2, rx, ry);
  }
  if (lowOut) {
    line(rx + px * d * 2, ry + py * d * 2, rx + ux * d * 2, ry + uy * d * 2);
  }
  if (shape === 'non_logic') {
    const a = d * 0.9;
    line(rx + (nx + ux) * a, ry + (ny + uy) * a, rx - (nx + ux) * a, ry - (ny + uy) * a);
    line(rx + (nx - ux) * a, ry + (ny - uy) * a, rx - (nx - ux) * a, ry - (ny - uy) * a);
  }
}

function drawSchematicSymbolPdf(
  g: PdfCanvas,
  sym: SchematicSymbol,
  theme: CanvasPalette,
  appearance?: SchematicAppearance | null,
  dim = 1,
): void {
  for (const sh of sym.shapes) {
    if (sh.type === 'polyline' && sh.points && sh.points.length) {
      const fillType = sh.fill || 'none';
      if (fillType !== 'none') {
        const fillColor = fillType === 'background' ? theme.symbolFill : theme.symbol;
        g.fillPoly(sh.points, fillColor, fillType === 'background' ? 0.92 : 0.25, true);
      }
      g.strokePoly(sh.points, theme.symbol, Math.max(0.17, sh.width || 0.18), {
        alpha: dim,
        cap: 'round',
        join: 'round',
      });
    } else if (sh.type === 'circle' && sh.x != null && sh.y != null) {
      const r = sh.radius || 0.1;
      if (sh.fill && sh.fill !== 'none') g.fillCircle(sh.x, sh.y, r, theme.symbolFill, 0.9);
      g.strokeCircle(sh.x, sh.y, r, theme.symbol, Math.max(0.15, sh.width || 0.16), { alpha: dim });
    } else if (sh.type === 'text' && sh.text && sh.x != null && sh.y != null) {
      const { ax, ay } = textAnchor(sh.justify || '');
      g.text(sh.text, sh.x, sh.y, sh.fontSize || 1.27, theme.symbolField, {
        ax,
        ay,
        rotation: normalizeRotation(sh.angle || 0),
      });
    }
  }

  const pinFontSize = 1.0;
  const pinNumberSize = 0.9;
  const symShowNames = sym.showPinNames !== false;
  const symShowNumbers = sym.showPinNumbers !== false;
  for (const pin of sym.pins) {
    if (pin.hidden) continue;
    g.stroke(`${fmt(pin.x)} ${fmt(pin.y)} m\n${fmt(pin.ex)} ${fmt(pin.ey)} l\n`, theme.pin, 0.16, {
      alpha: dim,
      cap: 'round',
    });
    if (pin.net == null) g.fillCircle(pin.x, pin.y, 0.16, theme.pin, dim * 0.85);
    if (pin.shape && pin.shape !== 'line') drawPinShapePdf(g, pin, theme.pin, dim);
    const dx = pin.ex - pin.x;
    const dy = pin.ey - pin.y;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const showName = symShowNames && pin.showName !== false && !!pin.name && pin.name !== '~';
    const showNumber = symShowNumbers && pin.showNumber !== false && !!pin.number;
    if (showName) {
      const tx = pin.ex + ux * 0.55;
      const ty = pin.ey + uy * 0.55;
      const isHorizontalPin = Math.abs(ux) > Math.abs(uy);
      let ax = 0.5;
      let ay = 0.5;
      let rotation = 0;
      if (isHorizontalPin) {
        ax = ux > 0 ? 0 : 1;
      } else {
        rotation = -Math.PI / 2;
        ax = uy > 0 ? 1 : 0;
      }
      g.text(pin.name, tx, ty, pinFontSize, theme.pinText, {
        mono: true,
        ax,
        ay,
        rotation,
      });
    }
    if (showNumber) {
      const midX = (pin.x + pin.ex) / 2;
      const midY = (pin.y + pin.ey) / 2;
      const isHorizontal = Math.abs(ux) >= Math.abs(uy);
      const rotation = isHorizontal ? 0 : -Math.PI / 2;
      const numW = measureTextWidth(pin.number, pinNumberSize, true, false);
      const numH = pinNumberSize * TEXT_BOX_SCALE;
      const lineGap = 0.16;
      const halfW = isHorizontal ? numW / 2 : numH / 2;
      const halfH = isHorizontal ? numH / 2 : numW / 2;
      const mx = isHorizontal ? midX : midX - (halfW + lineGap);
      const my = isHorizontal ? midY - (halfH + lineGap) : midY;
      g.text(pin.number, mx, my, pinNumberSize, theme.pinText, {
        mono: true,
        ax: 0.5,
        ay: 0.5,
        rotation,
      });
    }
  }

  const componentSymbol = isComponentSymbol(sym);
  for (const field of sym.fields) {
    if (!field.value) continue;
    if (field.name === 'Reference' && !componentSymbol) continue;
    if (!isSchematicFieldVisible(field, appearance)) continue;
    const color =
      field.name === 'Reference'
        ? theme.ref || theme.text
        : sym.power && field.name === 'Value'
          ? theme.power
          : field.name === 'Value'
            ? theme.value || theme.symbolField
            : theme.symbolField;
    const { ax, ay } = textAnchor(field.justify || '');
    const fieldAngle = (field.angle || 0) + (sym.angle || 0);
    g.text(field.value, field.x, field.y, field.fontSize || 1.27, color, {
      mono: true,
      bold: field.name === 'Reference',
      ax,
      ay,
      rotation: normalizeRotation(fieldAngle),
    });
  }

  if (sym.dnp) {
    const b = sym.bbox;
    const opts: StrokeOpts = { alpha: 0.85 };
    g.stroke(
      `${fmt(b.x)} ${fmt(b.y)} m\n${fmt(b.x + b.w)} ${fmt(b.y + b.h)} l\n` +
        `${fmt(b.x + b.w)} ${fmt(b.y)} m\n${fmt(b.x)} ${fmt(b.y + b.h)} l\n`,
      theme.selection,
      0.32,
      opts,
    );
  }
}

function drawSchematicOverlay(
  g: PdfCanvas,
  scene: SchematicScene,
  state: PdfExportState,
  theme: CanvasPalette,
): void {
  const mode: PdfTheme = theme.mode;
  const highlightMap = new Map<number, string>();
  for (const h of state.highlighted) {
    if (h.schId != null) highlightMap.set(h.schId, h.hex);
  }
  const hasHighlight = highlightMap.size > 0;
  const { width, height } = scene.paper;
  if (hasHighlight) {
    const veilAlpha = clamp(state.dimStrength ?? 0.66, 0, 0.96);
    if (veilAlpha > 0.001) g.fillRect(0, 0, width, height, theme.canvasBg, veilAlpha);
    const edgeWidth = mode === 'light' ? 0.055 : 0.035;
    for (const wire of scene.wires) {
      const colorHex = wire.net != null ? highlightMap.get(wire.net) : undefined;
      if (!colorHex || wire.points.length < 2) continue;
      const baseW = wire.width > 0 ? wire.width : 0.2;
      g.strokePoly(wire.points, highlightEdgeHex(colorHex, mode), baseW + 0.2, { cap: 'round', join: 'round' });
      g.strokePoly(wire.points, colorHex, Math.max(0.12, baseW), { cap: 'round', join: 'round' });
    }
    for (const j of scene.junctions) {
      const colorHex = j.net != null ? highlightMap.get(j.net) : undefined;
      if (!colorHex) continue;
      const r = j.diameter > 0 ? j.diameter / 2 : 0.48;
      g.fillCircle(j.x, j.y, r, colorHex);
      g.strokeCircle(j.x, j.y, r + 0.03, highlightEdgeHex(colorHex, mode), edgeWidth);
    }
    for (const label of scene.labels) {
      if (label.hidden) continue;
      const colorHex = label.net != null ? highlightMap.get(label.net) : undefined;
      if (!colorHex) continue;
      const rot = normalizeRotation(label.angle);
      const { ax, ay } = textAnchor(label.justify || '');
      const fontSize = label.fontSize || 1.27;
      const isPort = label.kind === 'global' || label.kind === 'hierarchical';
      const textW = Math.max(1.0, measureTextWidth(label.text, fontSize, true, true));
      const textH = fontSize * TEXT_BOX_SCALE;
      let pw = textW + 0.9;
      let ph = textH + 0.45;
      if (isPort) {
        const padX = Math.max(0.72, fontSize * 0.86);
        const padY = Math.max(0.22, fontSize * 0.26);
        pw = textW + padX * 2;
        ph = textH + padY * 2;
      }
      const x0 = ax === 1 ? -pw : ax === 0 ? 0 : -pw / 2;
      const y0 = ay === 1 ? -ph : ay === 0 ? 0 : -ph / 2;
      g.pushTransform(rot, label.x, label.y);
      const fillColor = mixHex(theme.paper, colorHex, mode === 'light' ? 0.15 : 0.24);
      const outlineColor = mode === 'light' ? highlightEdgeHex(colorHex, mode) : colorHex;
      const anchorSide = ax === 1 ? 'right' : ax === 0 ? 'left' : 'center';
      const portPts = isPort ? portShapePoints(label.shape, x0, y0, pw, ph, anchorSide) : null;
      const edge = mode === 'light' ? 0.055 : 0.045;
      if (portPts) {
        g.fillPoly(portPts, fillColor);
        g.strokePoly(portPts, outlineColor, edge, { join: 'round' }, true);
      } else {
        g.fillRoundRect(x0, y0, pw, ph, 0.4, fillColor);
        g.strokeRoundRect(x0, y0, pw, ph, 0.4, outlineColor, edge);
      }
      g.text(label.text, isPort ? x0 + pw / 2 : 0, isPort ? y0 + ph / 2 : 0, fontSize, theme.text, {
        mono: true,
        bold: true,
        ax: isPort ? 0.5 : ax,
        ay: isPort ? 0.5 : ay,
      });
      g.popTransform();
    }
    for (const sym of scene.symbols) {
      for (const pin of sym.pins) {
        const colorHex = pin.net != null ? highlightMap.get(pin.net) : undefined;
        if (!colorHex) continue;
        if (!pin.hidden) {
          g.stroke(`${fmt(pin.x)} ${fmt(pin.y)} m\n${fmt(pin.ex)} ${fmt(pin.ey)} l\n`, highlightEdgeHex(colorHex, mode), 0.26, {
            cap: 'round',
          });
          g.stroke(`${fmt(pin.x)} ${fmt(pin.y)} m\n${fmt(pin.ex)} ${fmt(pin.ey)} l\n`, colorHex, 0.12, { cap: 'round' });
        }
        g.fillCircle(pin.x, pin.y, 0.3, colorHex);
        g.strokeCircle(pin.x, pin.y, 0.44, highlightEdgeHex(colorHex, mode), edgeWidth);
      }
    }
    for (const sheet of scene.sheets) {
      for (const pin of sheet.pins) {
        const colorHex = pin.net != null ? highlightMap.get(pin.net) : undefined;
        if (!colorHex) continue;
        g.fillCircle(pin.x, pin.y, 0.46, colorHex);
        g.strokeCircle(pin.x, pin.y, 0.66, highlightEdgeHex(colorHex, mode), edgeWidth);
      }
    }
  }
  const selected = pdfSelectedRefSet(state);
  if (selected.size) {
    for (const sym of scene.symbols) {
      if (!sym.ref || !selected.has(sym.ref)) continue;
      const b = sym.bbox;
      const pad = 0.8;
      g.strokeRoundRect(b.x - pad, b.y - pad, b.w + 2 * pad, b.h + 2 * pad, 1.0, theme.selection, 0.06);
    }
  }
}

// --- drawing frame and annotations ---------------------------------------

function fitFrameText(
  text: string,
  maxWidth: number,
  baseSize: number,
  opts: { bold?: boolean; mono?: boolean } = {},
): { text: string; size: number } {
  let value = text || '—';
  const minSize = 0.65;
  const widthAt = (size: number) => measureTextWidth(value, size, !!opts.mono, !!opts.bold);
  let size = baseSize;
  const w = widthAt(size);
  if (w > maxWidth && w > 0) size = Math.max(minSize, size * (maxWidth / w));
  if (widthAt(size) > maxWidth) {
    let trimmed = value;
    while (trimmed.length > 1 && measureTextWidth(`${trimmed}...`, size, !!opts.mono, !!opts.bold) > maxWidth) {
      trimmed = trimmed.slice(0, -1);
    }
    value = trimmed.trimEnd() + '...';
  }
  return { text: value, size };
}

function drawDrawingFrame(
  g: PdfCanvas,
  width: number,
  height: number,
  theme: CanvasPalette,
  info: DrawingFrameInfo,
): void {
  const layout = buildDrawingFrame(width, height, info);
  for (const rect of layout.rects) {
    if (rect.fillPaper) g.fillRect(rect.x, rect.y, rect.w, rect.h, theme.paper);
    g.stroke(rectPath(rect.x, rect.y, rect.w, rect.h), theme.paperBorder, rect.width, {
      alpha: rect.alpha,
      cap: 'butt',
    });
  }
  for (const line of layout.lines) {
    g.stroke(
      `${fmt(line.x1)} ${fmt(line.y1)} m\n${fmt(line.x2)} ${fmt(line.y2)} l\n`,
      theme.paperBorder,
      line.width,
      { alpha: line.alpha, cap: 'butt' },
    );
  }
  for (const item of layout.texts) {
    const color =
      item.role === 'title' ? theme.titleText : item.role === 'value' ? theme.text : theme.note;
    let text = item.text;
    let size = item.size;
    if (item.maxWidth != null) {
      const fit = fitFrameText(text, item.maxWidth, size, { bold: item.bold, mono: item.mono });
      text = fit.text;
      size = fit.size;
    }
    g.text(text, item.x, item.y, size, color, {
      bold: item.bold,
      mono: item.mono,
      ax: item.ax,
      ay: 0.5,
    });
  }
}

function drawNetTag(
  g: PdfCanvas,
  text: string,
  x: number,
  y: number,
  rotation: number,
  theme: CanvasPalette,
  color: string,
  size = 0.82,
  background = true,
): void {
  if (!text) return;
  const w = measureTextWidth(text, size, true, true);
  const h = size * TEXT_BOX_SCALE;
  const padX = Math.max(0.26, size * 0.34);
  const padY = Math.max(0.1, size * 0.14);
  g.pushTransform(rotation, x, y);
  if (background) {
    g.fillRoundRect(-w / 2 - padX, -h / 2 - padY, w + 2 * padX, h + 2 * padY, 0.32, theme.paper, 0.86);
    g.strokeRoundRect(
      -w / 2 - padX,
      -h / 2 - padY,
      w + 2 * padX,
      h + 2 * padY,
      0.32,
      color,
      0.05,
      { alpha: 0.55, cap: 'round', join: 'round' },
    );
  }
  g.text(text, 0, 0, size, color, { mono: true, bold: true, ax: 0.5, ay: 0.5 });
  g.popTransform();
}

function renderSchematic(g: PdfCanvas, scene: SchematicScene, state: PdfExportState, theme: CanvasPalette): void {
  const { width, height } = scene.paper;
  g.fillRect(0, 0, width, height, theme.paper);

  let gridLines = '';
  for (let x = 0; x <= width; x += 10) gridLines += `${fmt(x)} 0 m\n${fmt(x)} ${fmt(height)} l\n`;
  for (let y = 0; y <= height; y += 10) gridLines += `0 ${fmt(y)} m\n${fmt(width)} ${fmt(y)} l\n`;
  g.stroke(gridLines, theme.gridColor, 0.06, { alpha: 0.55, cap: 'butt' });
  let majorLines = '';
  for (let x = 0; x <= width; x += 50) majorLines += `${fmt(x)} 0 m\n${fmt(x)} ${fmt(height)} l\n`;
  for (let y = 0; y <= height; y += 50) majorLines += `0 ${fmt(y)} m\n${fmt(width)} ${fmt(y)} l\n`;
  g.stroke(majorLines, theme.gridMajor, 0.09, { alpha: 0.7, cap: 'butt' });


  // Polylines / notes graphics.
  for (const pl of scene.polylines) {
    if (!pl.points.length) continue;
    if (pl.fill && pl.fill !== 'none') g.fillPoly(pl.points, theme.symbolFill, 0.7);
    const width2 = Math.max(0.15, pl.width || 0.15);
    const dashed = (pl.strokeType || '').toLowerCase().includes('dash');
    g.strokePoly(pl.points, theme.symbol, width2, {
      alpha: 0.9,
      cap: dashed ? 'butt' : 'round',
      join: 'round',
      dash: dashed ? [2.4, 1.6] : null,
    });
  }

  // Wires and buses.
  for (const wire of scene.wires) {
    if (wire.points.length < 2) continue;
    const isBus = wire.kind === 'bus';
    const width2 = wire.width > 0 ? wire.width : isBus ? 0.42 : 0.2;
    g.strokePoly(wire.points, isBus ? theme.bus : theme.wire, width2, { cap: 'round', join: 'round' });
  }
  if (scene.busEntries?.length) {
    for (const be of scene.busEntries) {
      const width2 = be.width > 0 ? be.width : 0.2;
      g.stroke(`${fmt(be.x)} ${fmt(be.y)} m\n${fmt(be.x + be.dx)} ${fmt(be.y + be.dy)} l\n`, theme.wire, width2, {
        cap: 'round',
      });
    }
  }

  // Junctions.
  for (const j of scene.junctions) {
    const r = j.diameter > 0 ? j.diameter / 2 : 0.48;
    g.fillCircle(j.x, j.y, r, theme.junction);
  }

  // No-connects.
  for (const nc of scene.noConnects) {
    const s = 0.65;
    g.stroke(
      `${fmt(nc.x - s)} ${fmt(nc.y - s)} m\n${fmt(nc.x + s)} ${fmt(nc.y + s)} l\n` +
        `${fmt(nc.x + s)} ${fmt(nc.y - s)} m\n${fmt(nc.x - s)} ${fmt(nc.y + s)} l\n`,
      theme.noConnect,
      0.22,
      { cap: 'round' },
    );
  }

  // Hierarchical sheet blocks.
  for (const sheet of scene.sheets) {
    g.fillRoundRect(sheet.x, sheet.y, sheet.w, sheet.h, 0.8, theme.sheetFill, 0.96);
    g.strokeRoundRect(sheet.x, sheet.y, sheet.w, sheet.h, 0.8, theme.sheet, 0.28, { alpha: 0.95 });
    g.stroke(
      `${fmt(sheet.x)} ${fmt(sheet.y + 5.4)} m\n${fmt(sheet.x + sheet.w)} ${fmt(sheet.y + 5.4)} l\n`,
      theme.sheet,
      0.16,
      { alpha: 0.45 },
    );
    g.text(sheet.name, sheet.x + 1.3, sheet.y + 2.8, 1.8, theme.sheetText, {
      mono: true,
      bold: true,
      ax: 0,
      ay: 0.5,
    });
    g.text(sheet.file, sheet.x + 1.3, sheet.y + 4.6, 1.1, theme.note, { ax: 0, ay: 0.5 });
    for (const pin of sheet.pins) {
      const fontSize = 1.1;
      const textW = Math.max(0.9, measureTextWidth(pin.name, fontSize, true, false));
      const textH = fontSize * TEXT_BOX_SCALE;
      const onRight = Math.abs(pin.x - (sheet.x + sheet.w)) <= Math.abs(pin.x - sheet.x);
      const nearHorizontalEdge =
        Math.min(Math.abs(pin.x - sheet.x), Math.abs(pin.x - (sheet.x + sheet.w))) <= Math.min(2.5, sheet.w * 0.4);
      if (nearHorizontalEdge) {
        const padX = Math.max(0.56, fontSize * 0.64);
        const padY = Math.max(0.16, fontSize * 0.18);
        const pw = textW + padX * 2;
        const ph = Math.max(1.0, textH) + padY * 2;
        const x0 = onRight ? pin.x - pw : pin.x;
        const y0 = pin.y - ph / 2;
        const pinKind = (pin.kind || '').toLowerCase();
        const shapeKind = pinKind === 'input' ? 'output' : pinKind === 'output' ? 'input' : pin.kind;
        const pts = portShapePoints(shapeKind, x0, y0, pw, ph, onRight ? 'right' : 'left');
        const fillColor = mixHex(theme.sheetFill, theme.sheet, 0.16);
        if (pts) {
          g.fillPoly(pts, fillColor);
          g.strokePoly(pts, theme.sheet, 0.14, { alpha: 0.95, join: 'round' }, true);
        } else {
          g.fillRoundRect(x0, y0, pw, ph, 0.4, fillColor);
          g.strokeRoundRect(x0, y0, pw, ph, 0.4, theme.sheet, 0.14, { alpha: 0.95 });
        }
        g.text(pin.name, x0 + pw / 2, y0 + ph / 2, fontSize, theme.sheetText, {
          mono: true,
          ax: 0.5,
          ay: 0.5,
        });
      } else {
        g.fillCircle(pin.x, pin.y, 0.38, theme.sheet);
        g.strokeCircle(pin.x, pin.y, 0.38, theme.paper, 0.12, { alpha: 0.8 });
        g.text(pin.name, pin.x, pin.y + (pin.y >= sheet.y + sheet.h / 2 ? -1.05 : 1.05), fontSize, theme.sheetText, {
          mono: true,
          ax: 0.5,
          ay: 0.5,
        });
      }
    }
  }

  // Symbols.
  for (const sym of scene.symbols) {
    drawSchematicSymbolPdf(g, sym, theme, state.schematicAppearance, sym.dnp ? 0.55 : 1);
  }

  // Labels.
  for (const label of scene.labels) {
    if (label.hidden) continue;
    const isGlobal = label.kind === 'global';
    const isHier = label.kind === 'hierarchical';
    const color = isGlobal ? theme.globalLabel : isHier ? theme.hierarchicalLabel : theme.label;
    const rot = normalizeRotation(label.angle);
    const { ax, ay } = textAnchor(label.justify || '');
    const fontSize = label.fontSize || 1.27;
    const textW = Math.max(1.0, measureTextWidth(label.text, fontSize, true, isGlobal || isHier));
    const textH = fontSize * TEXT_BOX_SCALE;
    g.pushTransform(rot, label.x, label.y);
    if (isGlobal || isHier) {
      const padX = Math.max(0.72, fontSize * 0.86);
      const padY = Math.max(0.22, fontSize * 0.26);
      const pw = textW + padX * 2;
      const ph = Math.max(1.0, textH) + padY * 2;
      const x0 = ax === 1 ? -pw : ax === 0 ? 0 : -pw / 2;
      const y0 = ay === 1 ? -ph : ay === 0 ? 0 : -ph / 2;
      const fillColor = mixHex(theme.paper, color, isGlobal ? 0.1 : 0.08);
      const anchorSide = ax === 1 ? 'right' : ax === 0 ? 'left' : 'center';
      const portPts = portShapePoints(label.shape, x0, y0, pw, ph, anchorSide);
      if (portPts) {
        g.fillPoly(portPts, fillColor);
        g.strokePoly(portPts, color, 0.16, { alpha: 0.9, join: 'round' }, true);
      } else {
        g.fillRoundRect(x0, y0, pw, ph, 0.4, fillColor);
        g.strokeRoundRect(x0, y0, pw, ph, 0.4, color, 0.16, { alpha: 0.9 });
      }
      g.text(label.text, x0 + pw / 2, y0 + ph / 2, fontSize, color, {
        mono: true,
        bold: true,
        ax: 0.5,
        ay: 0.5,
      });
    } else {
      g.text(label.text, 0, 0, fontSize, color, {
        mono: true,
        bold: false,
        ax,
        ay,
      });
    }
    g.popTransform();
  }

  // Notes / free texts.
  for (const tx of scene.texts) {
    if (tx.hidden || !tx.text) continue;
    const { ax, ay } = textAnchor(tx.justify || '');
    g.text(tx.text, tx.x, tx.y, tx.fontSize || 1.27, theme.note, {
      ax,
      ay,
      rotation: normalizeRotation(tx.angle || 0),
    });
  }

  drawSchematicOverlay(g, scene, state, theme);

  // Draw the frame and title block last so they always stay legible.
  drawDrawingFrame(g, width, height, theme, schematicFrameInfo(scene, state.meta));
}

// --- PCB rendering --------------------------------------------------------

function pcbTextGroup(tx: PcbText): 'reference' | 'value' | 'footprint' | 'other' | 'hidden' {
  if (tx.hidden) return 'hidden';
  if (tx.isReference || tx.field === 'Reference') return 'reference';
  if (tx.isValue || tx.field === 'Value') return 'value';
  if (tx.footprint) return 'footprint';
  return 'other';
}

function drawPcbDrill(g: PdfCanvas, pad: PcbPad, holeColor: string, alpha: number): void {
  if (!pad.drill) return;
  const r = Math.max(0.03, Math.min(pad.drill.w, pad.drill.h) / 2);
  if (pad.drill.oval && !isCirclePad(pad)) {
    const local = padLocalPoints(pad.drill.w, pad.drill.h, Math.min(pad.drill.w, pad.drill.h) / 2);
    g.fillPoly(flatToPoints(transformPoints(local, pad.x, pad.y, pad.angle)), holeColor, alpha);
  } else {
    g.fillCircle(pad.x, pad.y, r, holeColor, alpha);
  }
}

function renderPcb(
  g: PdfCanvas,
  scene: PcbScene,
  state: PdfExportState,
  theme: CanvasPalette,
  themeName: PdfTheme,
): void {
  const ext = scene.extent;
  if (!scene.boardOutline.length) g.fillRect(ext.x, ext.y, ext.w, ext.h, theme.canvasBg);

  const defaults = scene.defaultAppearance;
  const appearance: PcbAppearance =
    state.pcbAppearance ??
    {
      layerStates: Object.fromEntries(
        scene.layers.map((l) => [l.technicalName, { visible: l.visible, color: l.color, opacity: l.opacity }]),
      ),
      collapsedGroups: {},
      objectOpacity: { ...defaults.objectOpacity },
      filters: { ...defaults.filters },
      presetName: 'custom',
      zoneMode: defaults.zoneMode,
      showRatsnest: defaults.showRatsnest,
      activeSide: 'top',
      activeLayer: null,
      mirror: false,
      highContrast: false,
    };

  const layerByTech = new Map(scene.layers.map((l) => [l.technicalName, l]));
  const stackupNames: string[] = [];
  for (const item of scene.stackup ?? []) {
    const name = typeof item.name === 'string' ? item.name : '';
    if (name && layerByTech.has(name) && !stackupNames.includes(name)) stackupNames.push(name);
  }
  const layerOrderFor = (tech: string, side: 'top' | 'bottom'): number => {
    const info = layerByTech.get(tech);
    const base = info?.order ?? 80;
    if (stackupNames.length) {
      const idx = stackupNames.indexOf(tech);
      if (idx >= 0) {
        const rank = side === 'top' ? stackupNames.length - idx : idx + 1;
        return 1000 + rank * 10;
      }
      if (tech === 'Edge.Cuts' || tech === 'Margin') return 5000 + base;
      const isFront = tech.startsWith('F.');
      const isBack = tech.startsWith('B.');
      if (isFront || isBack) {
        const sameSide = side === 'top' ? isFront : isBack;
        return sameSide ? 3000 + base : 500 + base;
      }
      return 2500 + base;
    }
    if (side === 'top') return base;
    if (tech === 'F.Cu') return 10;
    if (tech === 'B.Cu') return 60;
    if (tech.startsWith('In') && tech.endsWith('.Cu')) return 68 - base;
    if (tech.startsWith('B.')) {
      const counterpart = 'F.' + tech.slice(2);
      return layerByTech.get(counterpart)?.order ?? base + 50;
    }
    if (tech.startsWith('F.')) {
      const counterpart = 'B.' + tech.slice(2);
      return layerByTech.get(counterpart)?.order ?? base - 50;
    }
    if (tech === 'Edge.Cuts') return 100;
    return base;
  };
  const effectiveOrder = (tech: string): number => {
    if (appearance.activeLayer === tech) return 100000;
    return layerOrderFor(tech, appearance.activeSide);
  };
  const layerState = (tech: string) => {
    const layer = layerByTech.get(tech);
    return appearance.layerStates[tech] ?? { visible: layer?.visible ?? true, color: layer?.color ?? '#888888', opacity: layer?.opacity ?? 1 };
  };
  const visibleLayers = new Set<string>();
  for (const layer of scene.layers) {
    if (layerState(layer.technicalName).visible) visibleLayers.add(layer.technicalName);
  }
  const footprintById = new Map(scene.footprints.map((fp) => [fp.id, fp]));
  const drawnReferences = new Set<string>();

  // Vias only on their explicitly listed copper layers (fallback F/B).
  const copperTopDown = scene.layers
    .filter((l) => l.group === 'copper')
    .sort((a, b) => b.order - a.order)
    .map((l) => l.technicalName);
  const copperSet = new Set(copperTopDown);
  const viaLayers = new Map<string, string[]>();
  for (const v of scene.vias) {
    const names = v.layers.filter((n) => copperSet.has(n));
    viaLayers.set(v.id, names.length ? names : ['F.Cu', 'B.Cu'].filter((n) => copperSet.has(n)));
  }

  // Board substrate.
  for (let i = 0; i < scene.boardOutline.length; i++) {
    const loop = scene.boardOutline[i];
    if (loop.length < 3) continue;
    g.fillPoly(loop, theme.substrate);
    if (i === 0) g.strokePoly(loop, theme.boardEdge, 0.16, { alpha: 0.45 }, true);
  }

  // Board layers from bottom to top in the same order as the viewport.
  const orderedLayers = [...scene.layers].sort((a, b) => effectiveOrder(a.technicalName) - effectiveOrder(b.technicalName));
  for (const layer of orderedLayers) {
    const tech = layer.technicalName;
    const ls = layerState(tech);
    if (!ls.visible) continue;
    const baseAlpha = clamp(ls.opacity, 0, 1) *
      (appearance.highContrast &&
      ((appearance.activeSide === 'top' && tech.startsWith('B.')) ||
        (appearance.activeSide === 'bottom' && tech.startsWith('F.')))
        ? 0.28
        : 1);
    const color = ls.color || layer.color;

    // Zones / keepouts.
    if (appearance.zoneMode !== 'hidden') {
      const zoneMul = appearance.zoneMode === 'outline' ? Math.max(0.65, appearance.objectOpacity.zones) : appearance.objectOpacity.zones;
      const zoneAlpha = baseAlpha * zoneMul;
      for (const z of scene.zones) {
        if (z.layer !== tech || z.points.length < 3) continue;
        const minX = Math.min(...z.points.map((p) => p[0]));
        const minY = Math.min(...z.points.map((p) => p[1]));
        const maxX = Math.max(...z.points.map((p) => p[0]));
        const maxY = Math.max(...z.points.map((p) => p[1]));
        if (z.keepout) {
          g.strokePoly(z.points, color, 0.06, { alpha: zoneAlpha, join: 'round' }, true);
          const diag = Math.hypot(maxX - minX, maxY - minY);
          const spacing = clamp(diag / 60, 0.4, 2.5);
          const segs = hatchPolygon(z.points, spacing, z.holes ?? []);
          let hatchPath = '';
          for (const [x0, y0, x1, y1] of segs) hatchPath += `${fmt(x0)} ${fmt(y0)} m\n${fmt(x1)} ${fmt(y1)} l\n`;
          if (hatchPath) g.stroke(hatchPath, color, 0.04, { alpha: zoneAlpha * 0.45, cap: 'butt' });
          continue;
        }
        if (appearance.zoneMode === 'outline') {
          if (z.teardrop) continue;
          g.strokePoly(z.points, color, 0.05, { alpha: zoneAlpha, join: 'round' }, true);
          for (const hole of z.holes ?? []) {
            if (hole.length >= 3) g.strokePoly(hole, color, 0.05, { alpha: zoneAlpha, join: 'round' }, true);
          }
        } else {
          if (z.outlineOnly) continue;
          const loops = [z.points, ...(z.holes ?? []).filter((h) => h.length >= 3)];
          g.fillPolygons(loops, color, zoneAlpha);
        }
      }
    }

    // Tracks + arcs grouped by stroke width.
    const trackAlpha = baseAlpha * appearance.objectOpacity.tracks;
    if (trackAlpha > 0.002) {
      const groups = new Map<string, { width: number; path: string }>();
      for (const tr of scene.tracks) {
        if (tr.layer !== tech) continue;
        if (tr.net == null && tr.width <= 0) continue;
        const w = Math.max(0.05, tr.width);
        const key = w.toFixed(3);
        let grp = groups.get(key);
        if (!grp) {
          grp = { width: w, path: '' };
          groups.set(key, grp);
        }
        grp.path += `${fmt(tr.start[0])} ${fmt(tr.start[1])} m\n${fmt(tr.end[0])} ${fmt(tr.end[1])} l\n`;
      }
      for (const arc of scene.arcs) {
        if (arc.layer !== tech || arc.points.length < 2) continue;
        const w = Math.max(0.05, arc.width);
        const key = w.toFixed(3);
        let grp = groups.get(key);
        if (!grp) {
          grp = { width: w, path: '' };
          groups.set(key, grp);
        }
        grp.path += polyPath(arc.points, false);
      }
      for (const grp of groups.values()) {
        g.stroke(grp.path, color, grp.width, { alpha: trackAlpha, cap: 'round', join: 'round' });
      }
    }

    // Vias.
    const viaAlpha = baseAlpha * appearance.objectOpacity.vias;
    if (viaAlpha > 0.002) {
      for (const v of scene.vias) {
        if (!(viaLayers.get(v.id) ?? []).includes(tech)) continue;
        const r = v.size / 2;
        const dr = Math.max(0.03, v.drill / 2);
        g.fillCircle(v.x, v.y, r, color, viaAlpha);
        if (dr > 0.02) g.fillCircle(v.x, v.y, dr, theme.canvasBg, viaAlpha);
      }
    }

    // Pads.
    const padAlpha = baseAlpha * appearance.objectOpacity.pads;
    if (padAlpha > 0.002) {
      for (const pad of scene.pads) {
        if (!pad.layers.includes(tech)) continue;
        if (isCirclePad(pad)) {
          g.fillCircle(pad.x, pad.y, Math.max(pad.w, pad.h) / 2, color, padAlpha);
        } else {
          for (const pts of padWorldFillPolys(pad)) g.fillPoly(flatToPoints(pts), color, padAlpha);
        }
        drawPcbDrill(g, pad, theme.canvasBg, padAlpha);
      }
    }

    // Graphics / silkscreen.
    if (baseAlpha > 0.002) {
      for (const gr of scene.graphics) {
        if (gr.layer !== tech || gr.points.length < 2) continue;
        if (gr.fill) g.fillPoly(gr.points, color, baseAlpha);
        if (gr.width > 0 || !gr.fill) {
          g.strokePoly(gr.points, color, Math.max(0.06, gr.width || 0.12), {
            alpha: baseAlpha,
            cap: 'round',
            join: 'round',
          });
        }
      }
      if (tech === 'Edge.Cuts') {
        for (const loop of scene.boardOutline) {
          if (loop.length >= 3) g.strokePoly(loop, theme.boardEdge, 0.25, { alpha: baseAlpha }, true);
        }
      }
    }

    // Texts.
    if (baseAlpha > 0.002) {
      const filters = appearance.filters;
      for (const tx of scene.texts) {
        if (tx.layer !== tech || !tx.text) continue;
        const group = pcbTextGroup(tx);
        const isReference = group === 'reference' || tx.field === 'Reference';
        if (group === 'value' && !filters.values) continue;
        if (group === 'footprint' && !filters.footprintText) continue;
        if (group === 'hidden' && !filters.hiddenText) continue;
        // Component references are always included in PDFs, even when hidden
        // or switched off in the viewport filters.
        if (group === 'reference' && !filters.references) continue;
        const text = tx.text;
        // Template placeholders (${REFERENCE}/${VALUE}) are not literal
        // text; undrawn references are added by the fallback pass below.
        if (text.includes('${')) continue;
        if (isReference) {
          const fp = (tx.footprint && footprintById.get(tx.footprint)) ||
            scene.footprints.find((f) => f.ref === text) ||
            null;
          if (fp?.ref) drawnReferences.add(fp.ref);
          else if (tx.ref) drawnReferences.add(tx.ref);
          else drawnReferences.add(text);
        }
        const { ax, ay } = textAnchor(tx.justify || '');
        g.text(text, tx.x, tx.y, tx.fontSize || 0.8, color, {
          bold: group === 'reference' || isReference,
          ax,
          ay,
          rotation: normalizeRotation(tx.angle || 0),
          mirrorX: isMirroredJustify(tx.justify || ''),
          alpha: baseAlpha,
        });
      }
    }
  }

  // Ensure every footprint has a visible reference designator.
  for (const fp of scene.footprints) {
    if (!fp.ref || drawnReferences.has(fp.ref)) continue;
    const b = fp.bbox;
    const x = b ? b.x + b.w / 2 : fp.x;
    const y = b ? b.y - 0.32 : fp.y - 0.9;
    g.text(fp.ref, x, y, 0.78, theme.ref || theme.text, {
      mono: true,
      bold: true,
      ax: 0.5,
      ay: 1,
    });
  }

  // Net names on the topmost visible copper layer: one concise label per net
  // (inside the largest fitting pad, otherwise along the longest track).
  const visibleCopper = scene.layers
    .filter((l) => l.group === 'copper' && visibleLayers.has(l.technicalName))
    .sort((a, b) => effectiveOrder(b.technicalName) - effectiveOrder(a.technicalName));
  const topCopper = visibleCopper[0];
  if (topCopper) {
    const tech = topCopper.technicalName;
    const baseColor = layerState(tech).color || topCopper.color || '#888888';
    const parsedColor = parseColor(baseColor, 1)?.color ?? 0x888888;
    const luminance =
      0.299 * ((parsedColor >> 16) & 255) +
      0.587 * ((parsedColor >> 8) & 255) +
      0.114 * (parsedColor & 255);
    const padLabelColor = luminance > 140 ? '#10151c' : '#ffffff';
    const padsByNet = new Map<number, PcbPad[]>();
    for (const pad of scene.pads) {
      if (pad.net == null || !pad.netName || !pad.layers.includes(tech)) continue;
      const arr = padsByNet.get(pad.net);
      if (arr) arr.push(pad);
      else padsByNet.set(pad.net, [pad]);
    }
    const tracksByNet = new Map<number, PcbTrack[]>();
    for (const track of scene.tracks) {
      if (track.net == null || track.layer !== tech) continue;
      const arr = tracksByNet.get(track.net);
      if (arr) arr.push(track);
      else tracksByNet.set(track.net, [track]);
    }
    for (const net of scene.nets) {
      if (!net.name) continue;
      const pads = (padsByNet.get(net.id) || []).slice().sort((a, b) => b.w * b.h - a.w * a.h);
      let labeled = false;
      for (const pad of pads) {
        const unitWidth = measureTextWidth(net.name, 1, true, true);
        if (unitWidth <= 0) continue;
        const availW = pad.w * 0.8;
        const availH = pad.h * 0.58;
        const size = Math.min(availW / unitWidth, availH / TEXT_BOX_SCALE, 1.6);
        if (size < 0.17) continue;
        const rotation = -(((pad.angle || 0) * Math.PI) / 180);
        g.pushTransform(rotation, pad.x, pad.y);
        g.text(net.name, 0, 0, size, padLabelColor, {
          mono: true,
          bold: true,
          ax: 0.5,
          ay: 0.5,
        });
        g.popTransform();
        labeled = true;
        break;
      }
      if (labeled) continue;
      const tracks = tracksByNet.get(net.id) || [];
      if (!tracks.length) continue;
      let bestTrack: PcbTrack | null = null;
      let bestLen = 0;
      for (const track of tracks) {
        const len = Math.hypot(track.end[0] - track.start[0], track.end[1] - track.start[1]);
        if (len > bestLen) {
          bestLen = len;
          bestTrack = track;
        }
      }
      if (!bestTrack || bestLen < 0.05) continue;
      const unitWidth = measureTextWidth(net.name, 1, true, true);
      if (unitWidth <= 0) continue;
      const size = Math.min(0.58, (bestLen * 0.92) / unitWidth);
      if (size < 0.18) continue;
      const x = (bestTrack.start[0] + bestTrack.end[0]) / 2;
      const y = (bestTrack.start[1] + bestTrack.end[1]) / 2;
      const deg =
        (Math.atan2(bestTrack.end[1] - bestTrack.start[1], bestTrack.end[0] - bestTrack.start[0]) * 180) /
        Math.PI;
      drawNetTag(g, net.name, x, y, normalizeRotation(deg), theme, theme.text, size, true);
    }
  }

  // Net highlight / dim + selection.
  const highlightMap = new Map<number, string>();
  for (const h of state.highlighted) {
    if (h.pcbId != null) highlightMap.set(h.pcbId, h.hex);
  }
  if (highlightMap.size) {
    const veilAlpha = clamp(state.dimStrength ?? 0.66, 0, 0.96);
    if (veilAlpha > 0.001) g.fillRect(ext.x, ext.y, ext.w, ext.h, theme.canvasBg, veilAlpha);
    const light = themeName === 'light';
    const edgeWidth = light ? 0.045 : 0.03;
    const highlightedIds = [...highlightMap.keys()];
    for (const netId of highlightedIds) {
      const colorHex = highlightMap.get(netId)!;
      const edge = highlightEdgeHex(colorHex, themeName);
      const zones = scene.zones.filter((z) => z.net === netId && visibleLayers.has(z.layer));
      for (const z of zones) {
        if (z.points.length < 3) continue;
        const loops = [z.points, ...(z.holes ?? []).filter((h) => h.length >= 3)];
        g.fillPolygons(loops, colorHex, light ? 0.28 : 0.12);
        g.strokePoly(z.points, edge, light ? 0.05 : 0.03, { join: 'round' }, true);
      }
      const tracks = scene.tracks.filter((tr) => tr.net === netId && visibleLayers.has(tr.layer));
      const arcs = scene.arcs.filter((a) => a.net === netId && visibleLayers.has(a.layer) && a.points.length >= 2);
      const outlineExtra = light ? 0.08 : 0.06;
      for (const tr of tracks) {
        const w = Math.max(0.12, tr.width);
        g.stroke(`${fmt(tr.start[0])} ${fmt(tr.start[1])} m\n${fmt(tr.end[0])} ${fmt(tr.end[1])} l\n`, edge, w + outlineExtra, {
          cap: 'round',
          join: 'round',
        });
      }
      for (const arc of arcs) {
        const w = Math.max(0.12, arc.width);
        g.strokePoly(arc.points, edge, w + outlineExtra, { cap: 'round', join: 'round' });
      }
      for (const tr of tracks) {
        const w = Math.max(0.12, tr.width);
        g.stroke(`${fmt(tr.start[0])} ${fmt(tr.start[1])} m\n${fmt(tr.end[0])} ${fmt(tr.end[1])} l\n`, colorHex, w, {
          cap: 'round',
        });
      }
      for (const arc of arcs) {
        const w = Math.max(0.12, arc.width);
        g.strokePoly(arc.points, colorHex, w, { cap: 'round' });
      }
      for (const v of scene.vias) {
        if (v.net !== netId) continue;
        const r = v.size / 2;
        g.fillCircle(v.x, v.y, r, colorHex);
        g.strokeCircle(v.x, v.y, r + 0.015, edge, edgeWidth);
      }
      for (const pad of scene.pads) {
        if (pad.net !== netId || !pad.layers.some((l) => visibleLayers.has(l))) continue;
        if (isCirclePad(pad)) {
          const r = Math.max(pad.w, pad.h) / 2;
          g.fillCircle(pad.x, pad.y, r, colorHex);
          g.strokeCircle(pad.x, pad.y, r + 0.015, edge, edgeWidth);
        } else {
          for (const pts of padWorldFillPolys(pad)) {
            const points = flatToPoints(pts);
            g.fillPoly(points, colorHex);
            g.strokePoly(points, edge, edgeWidth, {}, true);
          }
        }
      }
    }
  }
  const selected = pdfSelectedRefSet(state);
  if (selected.size) {
    for (const ref of selected) {
      const fp = scene.footprints.find((f) => f.ref === ref);
      const pads = scene.pads.filter((p) => p.ref === ref);
      let minx = Infinity;
      let miny = Infinity;
      let maxx = -Infinity;
      let maxy = -Infinity;
      if (fp?.bbox) {
        minx = fp.bbox.x;
        miny = fp.bbox.y;
        maxx = fp.bbox.x + fp.bbox.w;
        maxy = fp.bbox.y + fp.bbox.h;
      } else if (pads.length) {
        for (const p of pads) {
          const rad = Math.hypot(p.w / 2, p.h / 2);
          minx = Math.min(minx, p.x - rad);
          miny = Math.min(miny, p.y - rad);
          maxx = Math.max(maxx, p.x + rad);
          maxy = Math.max(maxy, p.y + rad);
        }
      } else if (fp) {
        minx = fp.x - 2;
        miny = fp.y - 2;
        maxx = fp.x + 2;
        maxy = fp.y + 2;
      }
      if (minx !== Infinity) {
        const pad = 0.35;
        g.strokeRoundRect(minx - pad, miny - pad, maxx - minx + 2 * pad, maxy - miny + 2 * pad, 0.7, theme.selection, 0.12);
      }
    }
  }
}

// --- PDF file assembly ----------------------------------------------------

interface PdfPage {
  canvas: PdfCanvas;
  widthPt: number;
  heightPt: number;
}

const PDF_FONT_RESOURCES =
  `/ProcSet [/PDF /Text] ` +
  `/Font << ` +
  `/F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> ` +
  `/F2 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >> ` +
  `/F3 << /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >> ` +
  `/F4 << /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >> ` +
  `>>`;

function pageResources(canvas: PdfCanvas): string {
  const gsEntries = canvas.gsList
    .map((g) => `/${g.name} << /Type /ExtGState /ca ${fmt(g.alpha, 2)} /CA ${fmt(g.alpha, 2)} >>`)
    .join(' ');
  return `<< ${PDF_FONT_RESOURCES} /ExtGState << ${gsEntries} >> >>`;
}

interface PdfOutlineItem {
  title: string;
  pageIndex: number;
  /** Destination in PDF points, origin bottom-left. */
  x?: number;
  y?: number;
  children?: PdfOutlineItem[];
}

interface PdfOutlineNode {
  item: PdfOutlineItem;
  obj: number;
  parentObj: number;
  prev?: PdfOutlineNode;
  next?: PdfOutlineNode;
  firstChild?: PdfOutlineNode;
  lastChild?: PdfOutlineNode;
  children: PdfOutlineNode[];
}

function buildPdfPages(pages: PdfPage[], title: string, outline: PdfOutlineItem[] = []): Uint8Array {
  const encoder = new TextEncoder();
  const chunks: Uint8Array[] = [];
  let offset = 0;
  const pushString = (value: string) => {
    const bytes = encoder.encode(value);
    chunks.push(bytes);
    offset += bytes.length;
  };
  const pushBytes = (bytes: Uint8Array) => {
    chunks.push(bytes);
    offset += bytes.length;
  };

  const pageCount = pages.length;
  const offsets: number[] = [];
  const pageObj = (i: number) => 3 + i * 2;
  const contentObj = (i: number) => 4 + i * 2;
  const infoObj = 3 + pageCount * 2;
  const outlinesRootObj = infoObj + 1;

  const outlineNodes: PdfOutlineNode[] = [];
  let nextOutlineObj = infoObj + 2;
  const collectOutline = (items: PdfOutlineItem[], parentObj: number): PdfOutlineNode[] => {
    const nodes: PdfOutlineNode[] = [];
    let prev: PdfOutlineNode | undefined;
    for (const item of items) {
      const node: PdfOutlineNode = {
        item,
        obj: nextOutlineObj++,
        parentObj,
        prev,
        children: [],
      };
      if (prev) prev.next = node;
      nodes.push(node);
      outlineNodes.push(node);
      if (item.children?.length) {
        const kids = collectOutline(item.children, node.obj);
        node.children = kids;
        node.firstChild = kids[0];
        node.lastChild = kids[kids.length - 1];
      }
      prev = node;
    }
    return nodes;
  };
  const topOutlineNodes = outline.length ? collectOutline(outline, outlinesRootObj) : [];
  const totalObjects = outline.length ? nextOutlineObj : infoObj + 1;

  const addObject = (num: number, body: string) => {
    offsets[num] = offset;
    pushString(`${num} 0 obj\n${body}\nendobj\n`);
  };

  pushString('%PDF-1.4\n');
  const catalogExtra = outline.length
    ? ` /Outlines ${outlinesRootObj} 0 R /PageMode /UseOutlines`
    : '';
  addObject(1, `<< /Type /Catalog /Pages 2 0 R${catalogExtra} >>`);
  const kids = pages.map((_, i) => `${pageObj(i)} 0 R`).join(' ');
  addObject(2, `<< /Type /Pages /Kids [${kids}] /Count ${pageCount} >>`);

  for (let i = 0; i < pageCount; i++) {
    const page = pages[i];
    addObject(
      pageObj(i),
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${fmt(page.widthPt, 2)} ${fmt(page.heightPt, 2)}] ` +
        `/Resources ${pageResources(page.canvas)} /Contents ${contentObj(i)} 0 R >>`,
    );
    const contentBytes = encoder.encode(page.canvas.ops.join(''));
    offsets[contentObj(i)] = offset;
    pushString(`${contentObj(i)} 0 obj\n<< /Length ${contentBytes.length} >>\nstream\n`);
    pushBytes(contentBytes);
    pushString('\nendstream\nendobj\n');
  }

  addObject(infoObj, `<< /Title ${pdfEscape(title)} /Producer (KicTarce) >>`);

  if (outline.length) {
    addObject(
      outlinesRootObj,
      `<< /Type /Outlines /First ${topOutlineNodes[0].obj} 0 R ` +
        `/Last ${topOutlineNodes[topOutlineNodes.length - 1].obj} 0 R /Count ${outlineNodes.length} >>`,
    );
    const openDescendants = (node: PdfOutlineNode): number =>
      node.children.reduce((sum, child) => sum + 1 + openDescendants(child), 0);
    for (const node of outlineNodes) {
      const pageIndex = Math.min(Math.max(node.item.pageIndex, 0), pageCount - 1);
      const page = pages[pageIndex];
      const destX = node.item.x ?? 0;
      const destY = node.item.y ?? page.heightPt;
      const parts = [
        `/Title ${pdfEscape(node.item.title)}`,
        `/Parent ${node.parentObj} 0 R`,
        node.prev ? `/Prev ${node.prev.obj} 0 R` : '',
        node.next ? `/Next ${node.next.obj} 0 R` : '',
        node.firstChild ? `/First ${node.firstChild.obj} 0 R` : '',
        node.lastChild ? `/Last ${node.lastChild.obj} 0 R` : '',
        node.children.length ? `/Count ${openDescendants(node)}` : '',
        `/Dest [${pageObj(pageIndex)} 0 R /XYZ ${fmt(destX, 2)} ${fmt(destY, 2)} null]`,
      ].filter(Boolean);
      addObject(node.obj, `<< ${parts.join(' ')} >>`);
    }
  }

  const xrefOffset = offset;
  pushString(`xref\n0 ${totalObjects}\n0000000000 65535 f \n`);
  for (let i = 1; i < totalObjects; i++) pushString(`${String(offsets[i]).padStart(10, '0')} 00000 n \n`);
  pushString(`trailer\n<< /Size ${totalObjects} /Root 1 0 R /Info ${infoObj} 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`);

  const out = new Uint8Array(offset);
  let pos = 0;
  for (const chunk of chunks) {
    out.set(chunk, pos);
    pos += chunk.length;
  }
  return out;
}

function sanitizeFilename(name: string): string {
  const cleaned = name.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^_+|_+$/g, '');
  return cleaned || 'kictarce-export';
}

interface PcbSheetLayout {
  width: number;
  height: number;
  placeX: number;
  placeY: number;
}

const PCB_STANDARD_SHEETS: [number, number][] = [
  [297, 210], // A4
  [420, 297], // A3
  [594, 420], // A2
  [841, 594], // A1
  [1189, 841], // A0
];

function choosePcbSheet(scene: PcbScene): PcbSheetLayout {
  const ext = scene.extent;
  const landscape = ext.w >= ext.h;
  const margin = 14;
  const bottomReserve = 40;
  for (const [baseW, baseH] of PCB_STANDARD_SHEETS) {
    const width = landscape ? baseW : baseH;
    const height = landscape ? baseH : baseW;
    const availW = width - margin * 2;
    const availH = height - margin - bottomReserve;
    if (ext.w <= availW && ext.h <= availH) {
      return {
        width,
        height,
        placeX: margin + (availW - ext.w) / 2,
        placeY: margin + (availH - ext.h) / 2,
      };
    }
  }
  // Board larger than A0: grow a custom sheet around its actual size.
  const width = Math.max(210, ext.w + margin * 2);
  const height = Math.max(148, ext.h + margin + bottomReserve);
  const availW = width - margin * 2;
  const availH = height - margin - bottomReserve;
  return {
    width,
    height,
    placeX: margin + (availW - ext.w) / 2,
    placeY: margin + (availH - ext.h) / 2,
  };
}

function renderPcbSheet(
  g: PdfCanvas,
  scene: PcbScene,
  state: PdfExportState,
  theme: CanvasPalette,
  themeName: PdfTheme,
  sheet: PcbSheetLayout,
): void {
  const { width, height } = sheet;
  g.fillRect(0, 0, width, height, theme.paper);

  // Faint drawing grid like the schematic sheet.
  let gridLines = '';
  for (let x = 0; x <= width; x += 10) gridLines += `${fmt(x)} 0 m\n${fmt(x)} ${fmt(height)} l\n`;
  for (let y = 0; y <= height; y += 10) gridLines += `0 ${fmt(y)} m\n${fmt(width)} ${fmt(y)} l\n`;
  g.stroke(gridLines, theme.gridColor, 0.06, { alpha: 0.55, cap: 'butt' });
  let majorLines = '';
  for (let x = 0; x <= width; x += 50) majorLines += `${fmt(x)} 0 m\n${fmt(x)} ${fmt(height)} l\n`;
  for (let y = 0; y <= height; y += 50) majorLines += `0 ${fmt(y)} m\n${fmt(width)} ${fmt(y)} l\n`;
  g.stroke(majorLines, theme.gridMajor, 0.09, { alpha: 0.7, cap: 'butt' });

  // Draw the board at true 1:1 scale within the sheet.
  g.pushTransform(0, sheet.placeX - scene.extent.x, sheet.placeY - scene.extent.y);
  renderPcb(g, scene, state, theme, themeName);
  g.popTransform();

  drawDrawingFrame(g, width, height, theme, pcbFrameInfo(scene, state.meta, width, height));
}

function triggerPdfDownload(bytes: Uint8Array, filename: string): void {
  const blob = new Blob([bytes as BlobPart], { type: 'application/pdf' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = sanitizeFilename(filename.endsWith('.pdf') ? filename : `${filename}.pdf`);
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function buildSchematicOutline(scenes: SchematicScene[]): PdfOutlineItem[] {
  return scenes.map((scene, pageIndex) => {
    const heightPt = scene.paper.height * MM_TO_PT;
    const symbols = new Map<string, SchematicSymbol>();
    for (const sym of scene.symbols) {
      if (!sym.ref || !isComponentSymbol(sym)) continue;
      if (!symbols.has(sym.ref)) symbols.set(sym.ref, sym);
    }
    const children: PdfOutlineItem[] = [...symbols.values()]
      .sort((a, b) => a.ref.localeCompare(b.ref, undefined, { numeric: true, sensitivity: 'base' }))
      .map((sym) => {
        const b = sym.bbox;
        const value = sym.value ? ` - ${sym.value}` : '';
        return {
          title: `${sym.ref}${value}${sym.dnp ? ' (DNP)' : ''}`,
          pageIndex,
          x: (b.x + b.w / 2) * MM_TO_PT,
          y: heightPt - (b.y + b.h / 2) * MM_TO_PT,
        };
      });
    return {
      title: `Sheet ${scene.page}: ${scene.sheetName || scene.file}`,
      pageIndex,
      x: 0,
      y: heightPt,
      children,
    };
  });
}

function schematicPdfPage(scene: SchematicScene, state: PdfExportState, theme: CanvasPalette): PdfPage {
  const widthPt = scene.paper.width * MM_TO_PT;
  const heightPt = scene.paper.height * MM_TO_PT;
  const canvas = new PdfCanvas();
  canvas.ops.push(`${fmt(MM_TO_PT, 5)} 0 0 ${fmt(-MM_TO_PT, 5)} 0 ${fmt(heightPt, 4)} cm\n`);
  renderSchematic(canvas, scene, state, theme);
  return { canvas, widthPt, heightPt };
}

export function downloadVectorPdf(
  scene: SchematicScene | PcbScene,
  state: PdfExportState,
  themeName: PdfTheme,
  filename: string,
  title = 'KicTarce export',
): void {
  const theme = PALETTES[themeName];
  let pages: PdfPage[];
  let outline: PdfOutlineItem[] = [];
  if (scene.kind === 'schematic') {
    pages = [schematicPdfPage(scene, state, theme)];
    outline = buildSchematicOutline([scene]);
  } else {
    const pcbSheet = choosePcbSheet(scene);
    const widthPt = pcbSheet.width * MM_TO_PT;
    const heightPt = pcbSheet.height * MM_TO_PT;
    const canvas = new PdfCanvas();
    canvas.ops.push(`${fmt(MM_TO_PT, 5)} 0 0 ${fmt(-MM_TO_PT, 5)} 0 ${fmt(heightPt, 4)} cm\n`);
    renderPcbSheet(canvas, scene, state, theme, themeName, pcbSheet);
    pages = [{ canvas, widthPt, heightPt }];
  }
  triggerPdfDownload(buildPdfPages(pages, title, outline), filename);
}

/** Export every schematic sheet of a project as a single multi-page PDF. */
export function downloadSchematicSheetsPdf(
  scenes: SchematicScene[],
  state: PdfExportState,
  themeName: PdfTheme,
  filename: string,
  title = 'KicTarce export',
): void {
  if (!scenes.length) throw new Error('No schematic sheets to export');
  const theme = PALETTES[themeName];
  const pages = scenes.map((scene) => schematicPdfPage(scene, state, theme));
  triggerPdfDownload(buildPdfPages(pages, title, buildSchematicOutline(scenes)), filename);
}
