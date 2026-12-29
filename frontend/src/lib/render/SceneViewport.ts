import { pinTextLayout } from '../pinText';
import { Application, Container, Graphics, Text, TextStyle } from 'pixi.js';
import { Camera, type Extent } from '../camera';
import {
  isCirclePad,
  padHitTest,
  padLocalFillPolys,
  padLocalPoints,
  padRadius,
  padWorldFillPolys,
  pointInPolygon,
  transformPoints,
} from './padGeometry';
import { SpatialGrid, hatchPolygon } from './spatialGrid';
import {
  buildDrawingFrame,
  schematicFrameInfo,
  type DrawingFrameMeta,
} from '../drawingFrame';
import { hasKicadMarkup, parseKicadText } from '../kicadText';
import { isComponentSymbol, isSchematicFieldVisible } from '../schematicFields';
import {
  type CanvasPalette,
  type ResolvedTheme,
  hexToNumber,
  parseColor,
} from '../theme';
import type {
  HighlightEntry,
  LayerState,
  PcbAppearance,
  PcbArc,
  PcbFootprint,
  PcbGraphic,
  PcbPad,
  PcbScene,
  PcbText,
  PcbTrack,
  PcbVia,
  PcbZone,
  PinRef,
  SchematicAppearance,
  SchematicLabel,
  SchematicScene,
  SchematicSymbol,
} from '../types';

export type PaneKind = 'schematic' | 'pcb';

export interface ViewportState {
  theme: CanvasPalette;
  resolvedTheme: ResolvedTheme;
  highlighted: HighlightEntry[];
  selectedRef: string;
  selectedRefs?: string[];
  /** The pin that was clicked: its mark is wide, those of the other pins are thin. */
  selectedPin?: PinRef | null;
  dimStrength: number;
  /** Total opacity of the copper areas of a highlighted net, all layers together (0..1). */
  highlightFill?: number;
  /** Colour highlighted copper by its layer or by the colour of the net. */
  highlightColors?: 'layer' | 'net';
  rulerActive: boolean;
  /** Box-select tool on: a plain drag selects instead of panning. */
  boxSelectActive?: boolean;
  units: 'mm' | 'mil';
  pcbAppearance?: PcbAppearance;
  schematicAppearance?: SchematicAppearance;
  meta?: DrawingFrameMeta;
}

export interface ViewportCallbacks {
  onClick(hit: HitResult | null, additive: boolean): void;
  /** Components inside a dragged selection box (Alt-drag or box-select tool). */
  onBoxSelect?(refs: string[], additive: boolean): void;
  onHover(
    hit: HitResult | null,
    world: { x: number; y: number },
    screen: { x: number; y: number },
    scale: number,
  ): void;
  onCamera(scale: number, percent: number): void;
  onActivate(): void;
}

export interface HitResult {
  kind: string;
  netId?: number | null;
  netName?: string | null;
  ref?: string;
  symbol?: SchematicSymbol;
  sheet?: any;
  target?: string | null;
  layer?: string;
  label?: string;
  item?: any;
}

const FONT_SANS = 'DejaVu Sans, Inter, system-ui, sans-serif';
const FONT_MONO = 'DejaVu Sans Mono, ui-monospace, monospace';
const TEXT_BASE_PX = 32;
const TEXT_SIZE_RATIO = 1 / 23;

const cameraCache = new Map<string, Camera>();

function clamp(v: number, a: number, b: number): number {
  return Math.max(a, Math.min(b, v));
}

function distPointSegment(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  if (len2 < 1e-12) return Math.hypot(px - ax, py - ay);
  let t = ((px - ax) * dx + (py - ay) * dy) / len2;
  t = clamp(t, 0, 1);
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function normalizeTextRotation(angle: number): number {
  let a = ((angle % 360) + 360) % 360;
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

function selectedRefSet(state: { selectedRef?: string; selectedRefs?: string[] }): Set<string> {
  const refs = state.selectedRefs && state.selectedRefs.length ? state.selectedRefs : state.selectedRef ? [state.selectedRef] : [];
  return new Set(refs.filter(Boolean));
}

/** Mirror is a bottom-view setting; top view is never horizontally flipped. */
function effectivePcbMirror(appearance?: PcbAppearance | null): boolean {
  return !!appearance?.mirror && appearance.activeSide === 'bottom';
}

/**
 * KiCad-style port outline for input/output/bidirectional/tri-state labels and
 * sheet pins. Returns null for passive/unknown shapes (drawn as plain rounded
 * boxes). `anchorSide` is the box edge where the wire connects.
 */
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

/** Frame round a schematic pin: the pin line and the number beside it. */
export function pinFrame(pin: { x: number; y: number; ex: number; ey: number }): { x: number; y: number; w: number; h: number } {
  const x0 = Math.min(pin.x, pin.ex), x1 = Math.max(pin.x, pin.ex);
  const y0 = Math.min(pin.y, pin.ey), y1 = Math.max(pin.y, pin.ey);
  const side = 0.75, number = 1.5, end = 0.55;
  // The number stands above a horizontal pin and left of a vertical one.
  return y1 - y0 > x1 - x0
    ? { x: x0 - number, y: y0 - end, w: x1 - x0 + number + side, h: y1 - y0 + 2 * end }
    : { x: x0 - end, y: y0 - number, w: x1 - x0 + 2 * end, h: y1 - y0 + number + side };
}

/** KiCad pin decoration size (≈ 25 mil, matching eeschema's default). */
const PIN_DECO = 0.3175;

/**
 * Draw KiCad pin graphic styles (inverted bubble, clock wedge, active-low
 * flags, non-logic X). (x, y) is the connection end and (ex, ey) the pin root
 * at the symbol body.
 */
function drawPinShape(
  g: Graphics,
  pin: { x: number; y: number; ex: number; ey: number; shape?: string },
  color: number,
  alpha: number,
): void {
  const shape = (pin.shape || '').toLowerCase();
  const dx = pin.ex - pin.x;
  const dy = pin.ey - pin.y;
  const len = Math.hypot(dx, dy);
  if (len < 1e-6) return;
  // u: unit vector from the root out towards the connection point.
  const ux = -dx / len;
  const uy = -dy / len;
  // KiCad draws the active-low flag above horizontal pins and left of
  // vertical ones.
  const horizontal = Math.abs(ux) >= Math.abs(uy);
  const px = horizontal ? 0 : -1;
  const py = horizontal ? -1 : 0;
  // Perpendicular for symmetric shapes (clock wedge, X).
  const nx = -uy;
  const ny = ux;
  const rx = pin.ex;
  const ry = pin.ey;
  const d = PIN_DECO;
  const stroke = { width: 0.12, color, alpha, cap: 'round' as const, join: 'round' as const };
  const inverted = shape === 'inverted' || shape === 'inverted_clock';
  const clock = shape === 'clock' || shape === 'inverted_clock' || shape === 'clock_low';
  const lowIn = shape === 'input_low' || shape === 'clock_low';
  const lowOut = shape === 'output_low';
  if (inverted) {
    // Bubble just outside the body, tangent to the pin root.
    g.circle(rx + ux * d, ry + uy * d, d).stroke(stroke);
  }
  if (clock) {
    // Wedge inside the body pointing away from the pin.
    g.moveTo(rx + nx * d, ry + ny * d)
      .lineTo(rx - ux * d * 2, ry - uy * d * 2)
      .lineTo(rx - nx * d, ry - ny * d)
      .stroke(stroke);
  }
  if (shape === 'edge_clock_high') {
    // Falling-edge clock: wedge outside the body, pointing at it.
    g.moveTo(rx + nx * d + ux * d * 2, ry + ny * d + uy * d * 2)
      .lineTo(rx, ry)
      .lineTo(rx - nx * d + ux * d * 2, ry - ny * d + uy * d * 2)
      .stroke(stroke);
  }
  if (lowIn) {
    g.moveTo(rx + ux * d * 2, ry + uy * d * 2)
      .lineTo(rx + ux * d * 2 + px * d * 2, ry + uy * d * 2 + py * d * 2)
      .lineTo(rx, ry)
      .stroke(stroke);
  }
  if (lowOut) {
    g.moveTo(rx + px * d * 2, ry + py * d * 2)
      .lineTo(rx + ux * d * 2, ry + uy * d * 2)
      .stroke(stroke);
  }
  if (shape === 'non_logic') {
    const a = d * 0.9;
    g.moveTo(rx + (nx + ux) * a, ry + (ny + uy) * a)
      .lineTo(rx - (nx + ux) * a, ry - (ny + uy) * a)
      .moveTo(rx + (nx - ux) * a, ry + (ny - uy) * a)
      .lineTo(rx - (nx - ux) * a, ry - (ny - uy) * a)
      .stroke(stroke);
  }
}

function addDashedPath(g: Graphics, pts: number[][], dash: number, gap: number): void {
  let drawing = true;
  let remaining = dash;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x0, y0] = pts[i];
    const [x1, y1] = pts[i + 1];
    const segLen = Math.hypot(x1 - x0, y1 - y0);
    if (segLen < 1e-6) continue;
    const ux = (x1 - x0) / segLen;
    const uy = (y1 - y0) / segLen;
    let pos = 0;
    while (pos < segLen - 1e-6) {
      const step = Math.min(remaining, segLen - pos);
      if (drawing) {
        g.moveTo(x0 + ux * pos, y0 + uy * pos);
        g.lineTo(x0 + ux * (pos + step), y0 + uy * (pos + step));
      }
      pos += step;
      remaining -= step;
      if (remaining <= 1e-6) {
        drawing = !drawing;
        remaining = drawing ? dash : gap;
      }
    }
  }
}

class MarkupText extends Container {
  anchor: { x: number; y: number; set: (ax: number, ay: number) => void };
  private content = new Container();
  private layoutWidth = 1;
  private layoutHeight = TEXT_BASE_PX;

  constructor(
    text: string,
    sizeMm: number,
    color: string,
    opts: {
      font?: string;
      weight?: string;
      ax?: number;
      ay?: number;
      rotation?: number;
      stroke?: { color: string; width?: number };
    },
  ) {
    super();
    const style = getTextStyle(color, opts);
    const segments = parseKicadText(text);
    const lines = new Graphics();
    let cursor = 0;
    let maxHeight = TEXT_BASE_PX;
    const overbarSegments: { x: number; w: number }[] = [];
    for (const seg of segments) {
      if (!seg.text) continue;
      const t = new Text({ text: seg.text, style });
      detachStyleListener(t);
      t.anchor.set(0, 0);
      const w = t.width;
      const h = t.height;
      t.position.set(cursor, 0);
      this.content.addChild(t);
      if (seg.overbar) overbarSegments.push({ x: cursor, w });
      cursor += w;
      maxHeight = Math.max(maxHeight, h);
    }
    if (cursor === 0) {
      const empty = new Text({ text: ' ', style });
      detachStyleListener(empty);
      empty.anchor.set(0, 0);
      this.content.addChild(empty);
      cursor = empty.width;
      maxHeight = Math.max(maxHeight, empty.height);
    }
    this.layoutWidth = Math.max(cursor, 1);
    this.layoutHeight = Math.max(maxHeight, TEXT_BASE_PX);
    if (overbarSegments.length) {
      const lineW = Math.max(2, TEXT_BASE_PX * 0.075);
      const y = TEXT_BASE_PX * 0.07;
      for (const seg of overbarSegments) {
        lines.moveTo(seg.x + 1, y).lineTo(seg.x + Math.max(1, seg.w - 1), y);
      }
      lines.stroke({ width: lineW, color: hexToNum(color, 0xffffff), alpha: 1, cap: 'round' });
      this.content.addChild(lines);
    }
    this.addChild(this.content);
    const scale = Math.max(1e-5, sizeMm * TEXT_SIZE_RATIO);
    this.scale.set(scale, scale);
    const self = this;
    this.anchor = {
      x: opts.ax ?? 0.5,
      y: opts.ay ?? 0.5,
      set(ax: number, ay: number) {
        self.anchor.x = ax;
        self.anchor.y = ay;
        self.content.position.set(-self.layoutWidth * ax, -self.layoutHeight * ay);
      },
    };
    this.anchor.set(opts.ax ?? 0.5, opts.ay ?? 0.5);
    if (opts.rotation) this.rotation = opts.rotation;
  }
}

const textStyleCache = new Map<string, TextStyle>();

/**
 * Pixi v8 Text subscribes to its TextStyle 'update' event. Thousands of texts
 * share each cached style, so every destroy() does an O(N) eventemitter3
 * removeListener (rebuilding the listener array) → O(N²) teardown and heavy
 * GC. Cached styles are never mutated, so the subscription is useless: drop
 * it right after the style is assigned (also after pooled-text style swaps).
 */
function detachStyleListener(t: Text): void {
  const style = t.style as unknown as { off?: (e: string, fn: unknown, ctx: unknown) => void } | null;
  style?.off?.('update', (t as unknown as { onViewUpdate: unknown }).onViewUpdate, t);
}

type TextOpts = {
  font?: string;
  weight?: string;
  ax?: number;
  ay?: number;
  rotation?: number;
  align?: 'left' | 'center' | 'right';
  stroke?: { color: string; width?: number };
};

function getTextStyle(color: string, opts: TextOpts): TextStyle {
  const font = opts.font || FONT_SANS;
  const weight = opts.weight || '500';
  const align = opts.align || 'left';
  const strokeColor = opts.stroke?.color;
  const strokeWidth = opts.stroke?.width ?? 3;
  const styleKey = `${font}|${weight}|${color}|${strokeColor ?? ''}|${strokeColor ? strokeWidth : ''}|${align}`;
  let style = textStyleCache.get(styleKey);
  if (!style) {
    style = new TextStyle({
      fontFamily: font,
      fontSize: TEXT_BASE_PX,
      fill: color,
      fontWeight: weight as any,
      align,
      ...(opts.stroke
        ? {
            stroke: {
              color: opts.stroke.color,
              width: opts.stroke.width ?? 3,
            },
          }
        : {}),
    });
    textStyleCache.set(styleKey, style);
  }
  return style;
}

function configureText(t: Text, text: string, sizeMm: number, color: string, opts: TextOpts): Text {
  const style = getTextStyle(color, opts);
  if (t.style !== style) {
    t.style = style;
    detachStyleListener(t);
  }
  if (t.text !== text) t.text = text;
  t.anchor.set(opts.ax ?? 0.5, opts.ay ?? 0.5);
  t.rotation = opts.rotation || 0;
  t.position.set(0, 0);
  t.visible = true;
  t.alpha = 1;
  // Do not clamp this to 0.01: tiny track/property labels must be allowed to
  // shrink to their true world size (0.7 × track width).
  const scale = Math.max(1e-5, sizeMm * TEXT_SIZE_RATIO);
  t.scale.set(scale, scale);
  return t;
}

function makeText(text: string, sizeMm: number, color: string, opts: TextOpts = {}): Text {
  if (hasKicadMarkup(text)) {
    return new MarkupText(text, sizeMm, color, opts) as unknown as Text;
  }
  const style = getTextStyle(color, opts);
  const t = new Text({ text, style });
  detachStyleListener(t);
  return configureText(t, text, sizeMm, color, opts);
}

// --- selection pad-label fitting -----------------------------------------

/** Keep text comfortably inside the pad outline instead of touching its edge. */
const PAD_LABEL_INSET = 0.86;

type PadLabelMetrics = {
  baseW: number;
  charStep: number;
  baseH: number;
  lineStep: number;
};

let padLabelMetrics: PadLabelMetrics | null = null;

/** Measure the monospace label font once at sizeMm=1 (world units). */
function monoPadLabelMetrics(): PadLabelMetrics {
  if (padLabelMetrics) return padLabelMetrics;
  const opts: TextOpts = {
    font: FONT_MONO,
    weight: '700',
    align: 'center',
    ax: 0.5,
    ay: 0.5,
    stroke: { color: '#000000', width: 2.5 },
  };
  const one = makeText('M', 1, '#ffffff', opts);
  const ten = makeText('MMMMMMMMMM', 1, '#ffffff', opts);
  const two = makeText('M\nM', 1, '#ffffff', opts);
  padLabelMetrics = {
    baseW: one.width,
    charStep: Math.max(0, (ten.width - one.width) / 9),
    baseH: one.height,
    lineStep: Math.max(0, two.height - one.height),
  };
  one.destroy();
  ten.destroy();
  two.destroy();
  return padLabelMetrics;
}

function balancedLabelLines(text: string, lineCount: number): string[] {
  const clean = text.trim();
  if (lineCount <= 1 || !clean) return [clean];
  const lines: string[] = [];
  let pos = 0;
  for (let i = 0; i < lineCount && pos < clean.length; i++) {
    const remainingLines = lineCount - i;
    const size = Math.ceil((clean.length - pos) / remainingLines);
    const line = clean.slice(pos, pos + size).trim();
    if (line) lines.push(line);
    pos += size;
  }
  return lines.length ? lines : [clean];
}

function padContainsLocalPoint(
  pad: PcbPad,
  polys: number[][][],
  x: number,
  y: number,
): boolean {
  if (isCirclePad(pad)) {
    const r = Math.max(pad.w, pad.h) / 2;
    return x * x + y * y <= r * r;
  }
  for (const poly of polys) {
    if (pointInPolygon(x, y, poly)) return true;
  }
  return false;
}

function padFitsTextRect(
  pad: PcbPad,
  polys: number[][][],
  halfW: number,
  halfH: number,
): boolean {
  const pts: [number, number][] = [
    [-halfW, -halfH],
    [halfW, -halfH],
    [halfW, halfH],
    [-halfW, halfH],
    [0, -halfH],
    [0, halfH],
    [-halfW, 0],
    [halfW, 0],
    [-halfW * 0.5, -halfH],
    [halfW * 0.5, -halfH],
    [-halfW * 0.5, halfH],
    [halfW * 0.5, halfH],
  ];
  for (const [x, y] of pts) {
    if (!padContainsLocalPoint(pad, polys, x, y)) return false;
  }
  return true;
}

/** Largest text scale whose centred rectangle stays inside the pad outline. */
function fitTextScaleInPad(
  pad: PcbPad,
  polys: number[][][],
  textW: number,
  textH: number,
): number {
  if (!(textW > 0) || !(textH > 0) || pad.w <= 0 || pad.h <= 0) return 0;
  const fits = (scale: number) => {
    const k = scale / PAD_LABEL_INSET;
    return padFitsTextRect(pad, polys, (textW * k) / 2, (textH * k) / 2);
  };
  if (!fits(0)) return 0;
  let lo = 0;
  let hi = (Math.max(pad.w, pad.h) / Math.min(textW, textH)) * 1.5;
  while (fits(hi) && hi < 1e6) hi *= 2;
  for (let i = 0; i < 18; i++) {
    const mid = (lo + hi) / 2;
    if (fits(mid)) lo = mid;
    else hi = mid;
  }
  return lo;
}

/** Pick the line wrapping that allows the largest label inside this pad. */
function choosePadLabelLines(label: string, pad: PcbPad, polys: number[][][]): string[] {
  const metrics = monoPadLabelMetrics();
  const text = label.trim();
  const maxCandidates = Math.min(Math.max(1, text.length), 8);
  let bestLines: string[] = [text];
  let bestScale = -1;
  const seen = new Set<string>();
  for (let count = 1; count <= maxCandidates; count++) {
    const lines = balancedLabelLines(text, count);
    const key = lines.join('\n');
    if (seen.has(key)) continue;
    seen.add(key);
    const maxChars = Math.max(...lines.map((l) => l.length), 1);
    const w = metrics.baseW + (maxChars - 1) * metrics.charStep;
    const h = metrics.baseH + (lines.length - 1) * metrics.lineStep;
    const scale = fitTextScaleInPad(pad, polys, w, h);
    if (scale > bestScale) {
      bestScale = scale;
      bestLines = lines;
    }
  }
  return bestLines;
}

function colorAlpha(css: string | undefined | null, fallback = 0xffffff): { color: number; alpha: number } {
  const parsed = parseColor(css, 1);
  if (!parsed) return { color: fallback, alpha: 1 };
  return parsed;
}

function hexToNum(hex: string, fallback = 0xffffff): number {
  const parsed = parseColor(hex, 1);
  return parsed ? parsed.color : fallback;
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

function mixHexString(a: string, b: string, t: number): string {
  return '#' + mixColor(a, b, t).toString(16).padStart(6, '0');
}

/** Highlight outline color: light in dark theme, dark in light theme. */
function highlightEdgeHex(colorHex: string, mode: 'dark' | 'light'): string {
  return mode === 'light' ? mixHexString(colorHex, '#000000', 0.4) : mixHexString(colorHex, '#ffffff', 0.55);
}

/** Highlight fill/core color: saturated in dark theme, lighter in light theme. */
function highlightFillHex(colorHex: string, _mode: 'dark' | 'light'): string {
  // Light theme keeps the clean highlight color for fills; only the outline is
  // darkened so red highlights stay red instead of turning pastel pink.
  return colorHex;
}

/**
 * Opacity of one area so that `count` areas on top of each other reach `total`.
 * A ground net has an area on every layer; without this they add up and hide the tracks.
 */
export function stackedAlpha(total: number, count: number): number {
  const t = Math.max(0, Math.min(1, total));
  return 1 - Math.pow(1 - t, 1 / Math.max(1, count));
}

/** Vias and drilled pads belong to all layers: a colour of their own, like plated copper. */
const THROUGH_HEX = '#d4a017';

/** True when the point lies on an area: on its copper, or only on its border. */
export function zoneHit(z: { points: number[][]; holes?: number[][][] }, x: number, y: number, tol: number, border: boolean): boolean {
  if (z.points.length < 3) return false;
  if (border) {
    return [z.points, ...(z.holes ?? [])].some((ring) =>
      ring.some((a, i) => {
        const b = ring[(i + 1) % ring.length];
        return distPointSegment(x, y, a[0], a[1], b[0], b[1]) <= tol;
      }),
    );
  }
  return pointInPolygon(x, y, z.points) && !(z.holes ?? []).some((h) => h.length >= 3 && pointInPolygon(x, y, h));
}

/** Track net names sit inside the copper: height is 70% of track width. */
function trackLabelFontSize(trackWidth: number): number {
  return Math.max(0.02, trackWidth * 0.7);
}

function readableTextOn(hex: string): string {
  const c = parseColor(hex)?.color ?? 0xffffff;
  const r = ((c >> 16) & 255) / 255;
  const g = ((c >> 8) & 255) / 255;
  const b = (c & 255) / 255;
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return lum > 0.55 ? '#0b1119' : '#ffffff';
}

function buildTrackChains(segments: { start: number[]; end: number[] }[]): number[][][] {
  const keyOf = (x: number, y: number) => `${Math.round(x * 1000)},${Math.round(y * 1000)}`;
  const map = new Map<string, number[]>();
  const addToMap = (key: string, idx: number) => {
    const arr = map.get(key);
    if (arr) arr.push(idx);
    else map.set(key, [idx]);
  };
  segments.forEach((seg, i) => {
    addToMap(keyOf(seg.start[0], seg.start[1]), i);
    addToMap(keyOf(seg.end[0], seg.end[1]), i);
  });
  const used = new Array(segments.length).fill(false);
  const chains: number[][][] = [];
  for (let i = 0; i < segments.length; i++) {
    if (used[i]) continue;
    used[i] = true;
    const first = segments[i];
    const pts: number[][] = [
      [first.start[0], first.start[1]],
      [first.end[0], first.end[1]],
    ];
    // Extend forward while the next joint has exactly one continuation.
    let guard = segments.length + 2;
    while (guard-- > 0) {
      const end = pts[pts.length - 1];
      const k = keyOf(end[0], end[1]);
      const cand = (map.get(k) || []).filter((j) => !used[j]);
      if (cand.length !== 1) break;
      const j = cand[0];
      used[j] = true;
      const seg = segments[j];
      const next = keyOf(seg.start[0], seg.start[1]) === k ? seg.end : seg.start;
      if (keyOf(next[0], next[1]) === keyOf(pts[0][0], pts[0][1]) && pts.length > 1) {
        pts.push([next[0], next[1]]);
        break;
      }
      pts.push([next[0], next[1]]);
    }
    // Extend backward from the start.
    guard = segments.length + 2;
    while (guard-- > 0) {
      const start = pts[0];
      const k = keyOf(start[0], start[1]);
      const cand = (map.get(k) || []).filter((j) => !used[j]);
      if (cand.length !== 1) break;
      const j = cand[0];
      used[j] = true;
      const seg = segments[j];
      const prev = keyOf(seg.start[0], seg.start[1]) === k ? seg.end : seg.start;
      pts.unshift([prev[0], prev[1]]);
    }
    chains.push(pts);
  }
  return chains;
}

const unitCircleCache = new Map<number, number[]>();

function unitCircle(segments: number): number[] {
  let pts = unitCircleCache.get(segments);
  if (!pts) {
    pts = [];
    for (let i = 0; i < segments; i++) {
      const a = (i / segments) * Math.PI * 2;
      pts.push(Math.cos(a), Math.sin(a));
    }
    unitCircleCache.set(segments, pts);
  }
  return pts;
}

/** Flat polygon points for a circle, using a cached unit circle. */
/** Closed rounded-rectangle outline as [x, y] points (corners sampled). */
function roundRectPoints(x: number, y: number, w: number, h: number, r: number, seg = 4): [number, number][] {
  r = Math.max(0, Math.min(r, w / 2, h / 2));
  const out: [number, number][] = [];
  const corners: [number, number, number][] = [
    [x + w - r, y + r, -Math.PI / 2],
    [x + w - r, y + h - r, 0],
    [x + r, y + h - r, Math.PI / 2],
    [x + r, y + r, Math.PI],
  ];
  for (const [cx, cy, a0] of corners) {
    for (let i = 0; i <= seg; i++) {
      const a = a0 + (i / seg) * (Math.PI / 2);
      out.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
    }
  }
  return out;
}

/** Stroke a closed polyline as dashes (Pixi has no native dash). */
function strokeDashedLoop(
  g: Graphics,
  pts: [number, number][],
  dash: number,
  gap: number,
  style: { width: number; color: number; alpha: number },
): void {
  const period = dash + gap;
  let phase = 0; // distance travelled within the current period
  for (let i = 0; i < pts.length; i++) {
    const [x0, y0] = pts[i];
    const [x1, y1] = pts[(i + 1) % pts.length];
    const len = Math.hypot(x1 - x0, y1 - y0);
    if (len <= 0) continue;
    let t = 0;
    while (t < len) {
      const inDash = phase < dash;
      const step = Math.min(len - t, (inDash ? dash : period) - phase);
      if (inDash) {
        const a = t / len;
        const b = (t + step) / len;
        g.moveTo(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a).lineTo(x0 + (x1 - x0) * b, y0 + (y1 - y0) * b);
      }
      t += step;
      phase = (phase + step) % period;
    }
  }
  g.stroke({ ...style, cap: 'butt', join: 'miter' });
}

function circleFlat(cx: number, cy: number, r: number, segments = 16): number[] {
  const unit = unitCircle(segments);
  const out = new Array<number>(unit.length);
  for (let i = 0; i < unit.length; i += 2) {
    out[i] = cx + unit[i] * r;
    out[i + 1] = cy + unit[i + 1] * r;
  }
  return out;
}

function pointsBBox(points: number[][]): BBox {
  let minx = Infinity;
  let miny = Infinity;
  let maxx = -Infinity;
  let maxy = -Infinity;
  for (const p of points) {
    if (p[0] < minx) minx = p[0];
    if (p[1] < miny) miny = p[1];
    if (p[0] > maxx) maxx = p[0];
    if (p[1] > maxy) maxy = p[1];
  }
  return [minx, miny, maxx, maxy];
}

/** Rendered size estimate of PCB text (base 32 px font scaled by size / 23). */
function pcbTextBox(tx: PcbText): { w: number; h: number } {
  const fs = tx.fontSize || 0.8;
  return { w: Math.max(0.8, tx.text.length * fs * 0.83), h: fs * 1.63 };
}

/** Conservative radius around the text anchor covering any justification. */
function pcbTextRadius(tx: PcbText): number {
  const { w, h } = pcbTextBox(tx);
  return Math.hypot(w, h);
}

function pcbTextGroup(tx: PcbText): 'reference' | 'value' | 'footprint' | 'other' | 'hidden' {
  if (tx.hidden) return 'hidden';
  if (tx.isReference || tx.field === 'Reference') return 'reference';
  if (tx.isValue || tx.field === 'Value') return 'value';
  if (tx.footprint) return 'footprint';
  return 'other';
}

/**
 * Hit test against the box the renderer draws: Pixi rotation +rad about the
 * anchor (text inside an x-mirrored wrapper for `mirror` justification), box
 * offset by the justification anchor.
 */
function pcbTextHit(tx: PcbText, x: number, y: number, tol: number): boolean {
  const { w, h } = pcbTextBox(tx);
  const { ax, ay } = textAnchor(tx.justify || '');
  const rad = normalizeTextRotation(tx.angle || 0);
  let dx = x - tx.x;
  const dy = y - tx.y;
  if (isMirroredJustify(tx.justify || '')) dx = -dx;
  // Inverse of Pixi's rotation matrix [[c, −s], [s, c]].
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  const lx = dx * c + dy * s;
  const ly = -dx * s + dy * c;
  const x0 = -ax * w;
  const y0 = -ay * h;
  return lx >= x0 - tol && lx <= x0 + w + tol && ly >= y0 - tol && ly <= y0 + h + tol;
}

function drawPadDrill(target: Graphics, pad: PcbPad, holeColor: number): void {
  if (!pad.drill) return;
  const r = Math.max(0.03, Math.min(pad.drill.w, pad.drill.h) / 2);
  if (pad.drill.oval && !isCirclePad(pad)) {
    const localDrill = padLocalPoints(pad.drill.w, pad.drill.h, Math.min(pad.drill.w, pad.drill.h) / 2);
    target.poly(transformPoints(localDrill, pad.x, pad.y, pad.angle), true).fill({ color: holeColor, alpha: 1 });
  } else {
    target.poly(circleFlat(pad.x, pad.y, r, 12), true).fill({ color: holeColor, alpha: 1 });
  }
}

type TileKind = 'zones' | 'tracks' | 'vias' | 'detailVias' | 'pads' | 'detailPads' | 'graphics';
const TILE_KINDS: TileKind[] = ['zones', 'tracks', 'vias', 'detailVias', 'pads', 'detailPads', 'graphics'];
/** Tiles per board side for PCB static-geometry culling. */
const PCB_TILE_GRID = 8;
const SCHEMATIC_CACHE_SIZE = 4;

type BBox = [number, number, number, number];

interface PcbLayerNode {
  container: Container;
  zones: Container;
  tracks: Container;
  vias: Container;
  detailVias: Container;
  pads: Container;
  detailPads: Container;
  graphics: Container;
  /** Per kind: tile index → Graphics (index -1 = never-culled "large" bucket). */
  tiles: Record<TileKind, Map<number, Graphics>>;
  /** Cullable tiles with their actual content bounds. */
  tileList: { g: Graphics; bb: BBox }[];
  texts: Container;
  textGroups: Record<string, Container>;
  textItems: { node: Container; thresholdScale: number; bb: BBox }[];
  detailViaMin: number;
  detailPadMin: number;
  builtColor: string;
  builtZoneMode: string;
  builtFilters: string;
  builtTexts: boolean;
}

interface PcbLayerItems {
  tracks: PcbTrack[];
  arcs: PcbArc[];
  zones: PcbZone[];
  graphics: PcbGraphic[];
  texts: PcbText[];
  pads: PcbPad[];
  vias: PcbVia[];
}

interface SchematicFieldEntry {
  sym: SchematicSymbol;
  fieldIndex: number;
  node: Container | null;
}

interface SchematicBuild {
  key: string;
  root: Container;
  texts: Container;
  labelHitBoxes: SceneViewport['labelHitBoxes'];
  netBBoxes: Map<number, BBox>;
  refBBoxes: Map<string, BBox>;
  fields: SchematicFieldEntry[];
  fieldSig: string;
}

export class SceneViewport {
  readonly kind: PaneKind;
  private container: HTMLElement;
  private callbacks: ViewportCallbacks;
  private baseApp: Application | null = null;
  private overlayApp: Application | null = null;
  private worldBase = new Container();
  private worldTrackLabels = new Container();
  private worldOverlay = new Container();
  private baseRoot = new Container();
  private overlayRoot = new Container();
  private dimVeil = new Graphics();
  private dimActive = false;
  private camera = new Camera();
  private width = 1;
  private height = 1;
  private initialized = false;
  private destroyed = false;
  private scene: SchematicScene | PcbScene | null = null;
  private sceneKey = '';
  private lastState: ViewportState | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private pendingFit = true;
  /**
   * True while the camera is still the automatic "fit all" view (no user
   * pan/zoom since): pane resizes then refit instead of keeping the scale
   * computed for the old size (e.g. panes kept mounted across view modes).
   */
  private autoFit = false;
  private baseRafId: number | null = null;
  private overlayRafId: number | null = null;
  private hoverRafId: number | null = null;
  private pendingHover: { x: number; y: number } | null = null;
  private trackLengthCache = new WeakMap<PcbTrack, number>();
  // Signatures used to skip redundant rebuilds / renders.
  private pcbAppearanceSig = '';
  private schematicAppearanceSig = '';
  private dimSig = '';
  private overlayLabelsSig = '';
  private trackLabelsSig = '';
  private lastTrackLabelInputs = '';
  private trackLabelAppearance = '';

  // pointer state
  private pointers = new Map<number, { x: number; y: number }>();
  private dragPointer: number | null = null;
  private lastDrag = { x: 0, y: 0 };
  private dragMoved = false;
  private pointerDownAt = 0;
  private pinchDist = 0;
  private pinchCenter = { x: 0, y: 0 };

  // schematic build caches
  private labelHitBoxes: {
    label: SchematicLabel;
    cx: number;
    cy: number;
    w: number;
    h: number;
    rot: number;
    ax: number;
    ay: number;
  }[] = [];

  // pcb build caches
  private layerNodes = new Map<string, PcbLayerNode>();
  /** Scene items bucketed by layer once per PCB build. */
  private pcbByLayer = new Map<string, PcbLayerItems>();
  /** Static-geometry tile grid (board extent split into PCB_TILE_GRID²). */
  private tileGrid: { minx: number; miny: number; tw: number; th: number; n: number } | null = null;
  private lastCullKey = '';
  private lastLodScale = NaN;
  // Spatial indexes (ids = indices into the scene arrays).
  private padGrid: SpatialGrid | null = null;
  private viaGrid: SpatialGrid | null = null;
  private trackGrid: SpatialGrid | null = null;
  private arcGrid: SpatialGrid | null = null;
  private textGrid: SpatialGrid | null = null;
  // Overlay split: net highlight and selection rebuild independently.
  private highlightRoot = new Container();
  private selectionRoot = new Container();
  /** Dashed PCB selection boxes, redrawn on zoom so dashes keep their screen size. */
  private selBoxGfx: Graphics | null = null;
  /** Mark of the clicked pin, redrawn on zoom so it never gets too thin to see. */
  private pinGfx: Graphics | null = null;
  private pinGfxScale = 0;
  private selBoxes: { x: number; y: number; w: number; h: number }[] = [];
  private selBoxColor = 0;
  private selBoxScale = 0;
  private highlightSig = '';
  private selectionSig = '';
  // Cached container rect for pointer → local conversion.
  private cachedRect: DOMRect | null = null;
  // Ruler objects reused across frames.
  private rulerG: Graphics | null = null;
  private rulerPill: Graphics | null = null;
  private rulerTextWrap: Container | null = null;
  private rulerText: Text | null = null;
  // Schematic: LRU of built sheet containers.
  private schCache = new Map<string, SchematicBuild>();
  private schCurrent: SchematicBuild | null = null;
  private pcbLayerByTech = new Map<string, { order: number; group: string; color: string; name: string }>();
  /** Stackup layer names from top side to bottom side (outermost first). */
  private stackupOrderTopDown: string[] = [];
  private zoneBBoxes = new Map<string, BBox>();
  private padsByFootprint = new Map<string, PcbPad[]>();
  // Precomputed scene indexes so selection/labels/fit never scan the whole board.
  private tracksByNet = new Map<number, PcbTrack[]>();
  private arcsByNet = new Map<number, PcbArc[]>();
  private viasByNet = new Map<number, PcbVia[]>();
  private padsByNet = new Map<number, PcbPad[]>();
  private zonesByNet = new Map<number, PcbZone[]>();
  private graphicsByFootprint = new Map<string, PcbGraphic[]>();
  private textsByFootprint = new Map<string, PcbText[]>();
  private footprintByRef = new Map<string, PcbFootprint>();
  private netBBoxes = new Map<number, BBox>();
  private refBBoxes = new Map<string, BBox>();
  private trackLabelByNet = new Map<number, Container[]>();
  private labelTextPool: Text[] = [];
  private pcbAppearance: PcbAppearance | null = null;
  private viaLayers = new Map<string, string[]>();
  private copperLayersTopDown: string[] = [];
  private builtLayerOrderSig = '';
  private textFilterSig = '';
  private trackLabelsRoot: Container | null = null;
  private trackLabelsTimer: number | null = null;
  private pcbOverlayLabels: Container | null = null;
  private overlayLabelsTimer: number | null = null;
  private rulerRoot = new Container();
  private rulerPoints: { x: number; y: number }[] = [];
  private rulerHover: { x: number; y: number } | null = null;
  private rulerActive = false;
  private boxSelectActive = false;
  private boxDrag: { pointerId: number; start: { x: number; y: number }; end: { x: number; y: number } } | null = null;
  private boxEl: HTMLDivElement | null = null;
  private pointerInside = false;

  private acquireLabelText(text: string, sizeMm: number, color: string, opts: TextOpts): Text {
    if (hasKicadMarkup(text)) return makeText(text, sizeMm, color, opts);
    const pooled = this.labelTextPool.pop();
    if (pooled) return configureText(pooled, text, sizeMm, color, opts);
    return makeText(text, sizeMm, color, opts);
  }

  /** Remove label nodes from a container while recycling their plain Text objects. */
  private releaseLabelRoot(container: Container): void {
    const children = [...container.children];
    container.removeChildren();
    for (const child of children) {
      if (child instanceof Text) {
        if (this.labelTextPool.length < 600) {
          child.parent?.removeChild(child);
          this.labelTextPool.push(child);
        } else {
          try {
            child.destroy();
          } catch {}
        }
        continue;
      }
      if (
        child instanceof Container &&
        Object.getPrototypeOf(child) === Container.prototype &&
        child.children.length === 1 &&
        child.children[0] instanceof Text
      ) {
        const inner = child.children[0] as Text;
        child.removeChild(inner);
        if (this.labelTextPool.length < 600) this.labelTextPool.push(inner);
        else {
          try {
            inner.destroy();
          } catch {}
        }
        try {
          child.destroy({ children: true });
        } catch {}
        continue;
      }
      try {
        child.destroy({ children: true });
      } catch {}
    }
  }

  private addTrackLabelAlong(
    container: Container,
    name: string,
    x1: number,
    y1: number,
    x2: number,
    y2: number,
    fill: string,
    stroke: { color: string; width: number },
    worldFontSize: number,
    placed?: { x1: number; y1: number; x2: number; y2: number }[],
    minVisiblePx = 2.0,
    netId: number | null = null,
  ): boolean {
    if (!name) return false;
    const scale = this.camera.scale;
    const capPx = worldFontSize * scale;
    // Text is world-scaled and only shown when it has become visible at the
    // current zoom (so names appear as you zoom into copper).
    if (capPx < minVisiblePx) return false;
    const dx = x2 - x1;
    const dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 0.05) return false;
    const segPx = len * scale;
    // Monospace advance is ~0.85 × cap height in the chosen font.
    const estWidthPx = name.length * capPx * 0.85;
    // Only place the text when it physically fits along the track segment.
    if (segPx < estWidthPx + 4) return false;
    let angleDeg = (Math.atan2(dy, dx) * 180) / Math.PI;
    // Keep text upright (read left-to-right / bottom-to-top).
    if (angleDeg > 90) angleDeg -= 180;
    if (angleDeg <= -90) angleDeg += 180;
    const angleRad = (angleDeg * Math.PI) / 180;
    // Collision-avoid labels in screen space so dense parallel tracks stay readable.
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2;
    const screenMid = this.camera.worldToScreen(mx, my, this.width, this.height);
    const halfW = (estWidthPx + 3) / 2;
    const halfH = capPx * 0.72;
    const ca = Math.abs(Math.cos(angleRad));
    const sa = Math.abs(Math.sin(angleRad));
    const bx = halfW * ca + halfH * sa;
    const by = halfW * sa + halfH * ca;
    const rect = {
      x1: screenMid.x - bx,
      y1: screenMid.y - by,
      x2: screenMid.x + bx,
      y2: screenMid.y + by,
    };
    if (placed) {
      for (const r of placed) {
        if (!(rect.x2 < r.x1 - 2 || rect.x1 > r.x2 + 2 || rect.y2 < r.y1 - 2 || rect.y1 > r.y2 + 2)) {
          return false;
        }
      }
      placed.push(rect);
    }
    const t = this.acquireLabelText(name, worldFontSize, fill, {
      font: FONT_MONO,
      weight: '600',
      ax: 0.5,
      ay: 0.5,
      rotation: angleRad,
      stroke,
    });
    // Connection/net names stay readable even when the board is mirrored.
    let added: Container;
    if (this.camera.flipX) {
      const wrap = new Container();
      wrap.position.set(mx, my);
      wrap.scale.x = -1;
      t.rotation = -angleRad;
      wrap.addChild(t);
      container.addChild(wrap);
      added = wrap;
    } else {
      t.position.set(mx, my);
      container.addChild(t);
      added = t;
    }
    if (netId != null && container === this.trackLabelsRoot) {
      const list = this.trackLabelByNet.get(netId);
      if (list) list.push(added);
      else this.trackLabelByNet.set(netId, [added]);
    }
    return true;
  }

  private addPadLabel(
    container: Container,
    pad: PcbPad,
    name: string,
    fill: string,
    stroke: { color: string; width: number } | undefined,
    placed?: { x1: number; y1: number; x2: number; y2: number }[],
    minVisiblePx = 2.5,
    netId: number | null = null,
  ): boolean {
    if (!name || pad.w <= 0 || pad.h <= 0) return false;
    const scale = this.camera.scale;
    const padAngle = ((pad.angle || 0) * Math.PI) / 180;
    // Orient text along the pad's longer local axis.
    let length: number;
    let thickness: number;
    let rotation: number;
    if (pad.w >= pad.h) {
      length = pad.w;
      thickness = pad.h;
      rotation = -padAngle;
    } else {
      length = pad.h;
      thickness = pad.w;
      rotation = Math.PI / 2 - padAngle;
    }
    // Keep pad text upright (read left-to-right / bottom-to-top).
    let deg = (rotation * 180) / Math.PI;
    deg = ((deg % 180) + 180) % 180;
    if (deg > 90) deg -= 180;
    rotation = (deg * Math.PI) / 180;
    // Fit inside the pad with margins, shrinking the text to fit if needed.
    const maxHeight = thickness * 0.48;
    const maxByLength = (length * 0.72) / Math.max(1, name.length * 0.85);
    const fontSizeWorld = Math.min(maxHeight, maxByLength);
    const capPx = fontSizeWorld * scale;
    if (capPx < minVisiblePx || fontSizeWorld < 0.012) return false;
    const estWidthPx = name.length * capPx * 0.85;
    if (estWidthPx > length * scale * 0.74) return false;
    const screenMid = this.camera.worldToScreen(pad.x, pad.y, this.width, this.height);
    const halfW = (estWidthPx + 2) / 2;
    const halfH = capPx * 0.72;
    const ca = Math.abs(Math.cos(rotation));
    const sa = Math.abs(Math.sin(rotation));
    const bx = halfW * ca + halfH * sa;
    const by = halfW * sa + halfH * ca;
    const rect = {
      x1: screenMid.x - bx,
      y1: screenMid.y - by,
      x2: screenMid.x + bx,
      y2: screenMid.y + by,
    };
    if (placed) {
      for (const r of placed) {
        if (!(rect.x2 < r.x1 - 1 || rect.x1 > r.x2 + 1 || rect.y2 < r.y1 - 1 || rect.y1 > r.y2 + 1)) {
          return false;
        }
      }
      placed.push(rect);
    }
    const t = this.acquireLabelText(name, fontSizeWorld, fill, {
      font: FONT_MONO,
      weight: '700',
      ax: 0.5,
      ay: 0.5,
      rotation,
      stroke,
    });
    let added: Container;
    if (this.camera.flipX) {
      const wrap = new Container();
      wrap.position.set(pad.x, pad.y);
      wrap.scale.x = -1;
      t.rotation = -rotation;
      wrap.addChild(t);
      container.addChild(wrap);
      added = wrap;
    } else {
      t.position.set(pad.x, pad.y);
      container.addChild(t);
      added = t;
    }
    if (netId != null && container === this.trackLabelsRoot) {
      const list = this.trackLabelByNet.get(netId);
      if (list) list.push(added);
      else this.trackLabelByNet.set(netId, [added]);
    }
    return true;
  }

  private trackLength(tr: PcbTrack): number {
    let len = this.trackLengthCache.get(tr);
    if (len === undefined) {
      len = Math.hypot(tr.end[0] - tr.start[0], tr.end[1] - tr.start[1]);
      this.trackLengthCache.set(tr, len);
    }
    return len;
  }

  private viewportWorldBounds(): { minx: number; maxx: number; miny: number; maxy: number } {
    const p0 = this.camera.screenToWorld(0, 0, this.width, this.height);
    const p1 = this.camera.screenToWorld(this.width, 0, this.width, this.height);
    const p2 = this.camera.screenToWorld(0, this.height, this.width, this.height);
    const p3 = this.camera.screenToWorld(this.width, this.height, this.width, this.height);
    return {
      minx: Math.min(p0.x, p1.x, p2.x, p3.x) - 1,
      maxx: Math.max(p0.x, p1.x, p2.x, p3.x) + 1,
      miny: Math.min(p0.y, p1.y, p2.y, p3.y) - 1,
      maxy: Math.max(p0.y, p1.y, p2.y, p3.y) + 1,
    };
  }

  private scheduleTrackLabels(delay = 250): void {
    if (this.kind !== 'pcb') return;
    if (this.trackLabelsTimer != null) {
      window.clearTimeout(this.trackLabelsTimer);
    }
    this.trackLabelsTimer = window.setTimeout(() => {
      this.trackLabelsTimer = null;
      this.refreshTrackLabels();
    }, delay);
  }

  private scheduleOverlayLabels(delay = 250): void {
    if (this.kind !== 'pcb') return;
    if (this.overlayLabelsTimer != null) {
      window.clearTimeout(this.overlayLabelsTimer);
    }
    this.overlayLabelsTimer = window.setTimeout(() => {
      this.overlayLabelsTimer = null;
      this.refreshPcbOverlayLabels();
    }, delay);
  }

  private refreshPcbOverlayLabels(): void {
    if (!this.pcbOverlayLabels) return;
    if (!this.scene || this.scene.kind !== 'pcb' || !this.lastState) {
      if (this.pcbOverlayLabels.children.length) this.releaseLabelRoot(this.pcbOverlayLabels);
      this.overlayLabelsSig = '';
      this.requestOverlayRender();
      return;
    }
    const scene = this.scene;
    const state = this.lastState;
    const highlightMap = new Map<number, string>();
    const highlightNames = new Map<number, string>();
    for (const h of state.highlighted) {
      if (h.pcbId != null) {
        highlightMap.set(h.pcbId, h.hex);
        highlightNames.set(h.pcbId, h.name);
      }
    }
    const visibleLayers = new Set<string>();
    for (const l of scene.layers) {
      const st = state.pcbAppearance?.layerStates[l.technicalName];
      if (st ? st.visible : l.visible) visibleLayers.add(l.technicalName);
    }
    const sig = [
      scene.revision,
      state.resolvedTheme,
      state.highlightColors === 'net' ? 'net' : this.pcbLayerVisibilitySig(state, true),
      [...highlightMap.entries()]
        .map(([id, hex]) => `${id}:${hex}:${highlightNames.get(id) || ''}`)
        .sort()
        .join(','),
      [...visibleLayers].sort().join(','),
      this.camera.centerX.toFixed(3),
      this.camera.centerY.toFixed(3),
      this.camera.scale.toFixed(4),
      this.camera.flipX ? '1' : '0',
      `${this.width}x${this.height}`,
    ].join('|');
    if (sig === this.overlayLabelsSig) return;
    this.overlayLabelsSig = sig;
    this.releaseLabelRoot(this.pcbOverlayLabels);
    if (!highlightMap.size) {
      this.requestOverlayRender();
      return;
    }
    const { minx, maxx, miny, maxy } = this.viewportWorldBounds();
    const labelTracks: PcbTrack[] = [];
    const labelPads: PcbPad[] = [];
    for (const netId of highlightMap.keys()) {
      const tracks = this.tracksByNet.get(netId);
      if (tracks) {
        for (const tr of tracks) {
          if (!visibleLayers.has(tr.layer)) continue;
          const tx0 = Math.min(tr.start[0], tr.end[0]);
          const tx1 = Math.max(tr.start[0], tr.end[0]);
          const ty0 = Math.min(tr.start[1], tr.end[1]);
          const ty1 = Math.max(tr.start[1], tr.end[1]);
          if (tx1 < minx || tx0 > maxx || ty1 < miny || ty0 > maxy) continue;
          labelTracks.push(tr);
        }
      }
      const pads = this.padsByNet.get(netId);
      if (pads) {
        for (const pad of pads) {
          if (pad.x < minx || pad.x > maxx || pad.y < miny || pad.y > maxy) continue;
          if (pad.layers.some((l) => visibleLayers.has(l))) labelPads.push(pad);
        }
      }
    }
    labelTracks.sort((a, b) => this.trackLength(b) - this.trackLength(a));
    const placed: { x1: number; y1: number; x2: number; y2: number }[] = [];
    const themeMode = state.theme.mode;
    let count = 0;
    // Pads first: if a pad has enough space, its net name sits inside it.
    labelPads.sort((a, b) => b.w * b.h - a.w * a.h);
    for (const pad of labelPads) {
      if (pad.net == null) continue;
      const colorHex = highlightMap.get(pad.net);
      const name = highlightNames.get(pad.net) || pad.netName || '';
      if (!colorHex || !name) continue;
      const fillHex = this.highlightCopperHex(this.padHighlightLayer(pad), colorHex);
      if (
        this.addPadLabel(
          this.pcbOverlayLabels,
          pad,
          name,
          readableTextOn(fillHex),
          { color: themeMode === 'light' ? '#ffffff' : fillHex, width: 1.5 },
          placed,
          2.5,
        )
      ) {
        count++;
        if (count >= 400) break;
      }
    }
    for (const tr of labelTracks) {
      if (count >= 400) break;
      if (tr.net == null) continue;
      const colorHex = highlightMap.get(tr.net);
      const name = highlightNames.get(tr.net);
      if (!colorHex || !name) continue;
      const fontSizeWorld = trackLabelFontSize(tr.width);
      const fillHex = this.highlightCopperHex(tr.layer, colorHex);
      if (
        this.addTrackLabelAlong(
          this.pcbOverlayLabels,
          name,
          tr.start[0],
          tr.start[1],
          tr.end[0],
          tr.end[1],
          readableTextOn(fillHex),
          { color: themeMode === 'light' ? '#ffffff' : fillHex, width: 1.5 },
          fontSizeWorld,
          placed,
          2.5,
        )
      ) {
        count++;
      }
    }
    this.requestOverlayRender();
  }

  private refreshTrackLabels(): void {
    if (!this.trackLabelsRoot) return;
    if (!this.scene || this.scene.kind !== 'pcb' || !this.lastState) {
      if (this.trackLabelsRoot.children.length) this.releaseLabelRoot(this.trackLabelsRoot);
      this.trackLabelsSig = '';
      this.requestOverlayRender();
      return;
    }
    const scene = this.scene;
    const state = this.lastState;
    const appearance = state.pcbAppearance;
    const sig = [
      scene.revision,
      state.resolvedTheme,
      this.trackLabelAppearance,
      this.camera.centerX.toFixed(3),
      this.camera.centerY.toFixed(3),
      this.camera.scale.toFixed(4),
      this.camera.flipX ? '1' : '0',
      `${this.width}x${this.height}`,
    ].join('|');
    if (sig === this.trackLabelsSig) {
      if (this.applyTrackLabelHighlightVisibility()) this.requestOverlayRender();
      return;
    }
    this.trackLabelsSig = sig;
    this.releaseLabelRoot(this.trackLabelsRoot);
    this.trackLabelByNet.clear();
    if (!appearance || appearance.filters.trackNetNames === false) {
      this.requestOverlayRender();
      return;
    }
    const theme = state.theme;
    const { minx, maxx, miny, maxy } = this.viewportWorldBounds();
    const textTint = theme.mode === 'dark' ? '#ffffff' : '#000000';
    // Label only the topmost visible copper layer for the current board side.
    // Labeling every visible inner layer at once turns dense boards into a
    // pile of overlapping text; switch sides or isolate a layer to see others.
    const visibleCopperLayers = scene.layers
      .filter((layer) => {
        const ls = appearance.layerStates[layer.technicalName] ?? { visible: layer.visible, color: layer.color, opacity: layer.opacity };
        return ls.visible && layer.group === 'copper' && layer.technicalName.endsWith('.Cu');
      })
      .sort(
        (a, b) =>
          this.effectiveLayerOrder(b.technicalName, appearance) -
          this.effectiveLayerOrder(a.technicalName, appearance),
      );
    const visibleCopper = new Map<string, string>();
    const topLayer = visibleCopperLayers[0];
    let topColor = theme.symbol;
    if (topLayer) {
      const ls =
        appearance.layerStates[topLayer.technicalName] ?? {
          visible: topLayer.visible,
          color: topLayer.color,
          opacity: topLayer.opacity,
        };
      topColor = ls.color || topLayer.color;
      const tinted = mixHexString(topColor, textTint, theme.mode === 'dark' ? 0.42 : 0.1);
      visibleCopper.set(topLayer.technicalName, tinted);
    }
    const placed: { x1: number; y1: number; x2: number; y2: number }[] = [];
    let count = 0;
    // Pad net names on the active-side top copper layer, when they fit.
    if (topLayer) {
      const padIds = this.padGrid ? this.padGrid.query(minx, miny, maxx, maxy) : scene.pads.map((_, i) => i);
      const padCandidates = padIds
        .map((i) => scene.pads[i])
        .filter((pad) => {
          if (pad.net == null || !pad.netName) return false;
          if (!pad.layers.includes(topLayer.technicalName)) return false;
          const mx = pad.x;
          const my = pad.y;
          return mx >= minx && mx <= maxx && my >= miny && my <= maxy;
        })
        .sort((a, b) => b.w * b.h - a.w * a.h);
      const padTextFill = readableTextOn(topColor);
      for (const pad of padCandidates) {
        if (!pad.netName) continue;
        if (
          this.addPadLabel(
            this.trackLabelsRoot,
            pad,
            pad.netName,
            padTextFill,
            undefined,
            placed,
            2.5,
            pad.net,
          )
        ) {
          count++;
          if (count >= 400) break;
        }
      }
    }
    const trackIds = this.trackGrid ? this.trackGrid.query(minx, miny, maxx, maxy) : scene.tracks.map((_, i) => i);
    const candidates = trackIds
      .map((i) => scene.tracks[i])
      .filter((tr) => {
        if (tr.net == null || !tr.netName) return false;
        if (!visibleCopper.has(tr.layer)) return false;
        const mx = (tr.start[0] + tr.end[0]) / 2;
        const my = (tr.start[1] + tr.end[1]) / 2;
        return mx >= minx && mx <= maxx && my >= miny && my <= maxy;
      })
      .sort((a, b) => this.trackLength(b) - this.trackLength(a));
    const stroke = { color: theme.canvasBg, width: 1.5 };
    for (const tr of candidates) {
      if (!tr.netName) continue;
      const fill = visibleCopper.get(tr.layer) || theme.note;
      const fontSizeWorld = trackLabelFontSize(tr.width);
      if (
        this.addTrackLabelAlong(
          this.trackLabelsRoot,
          tr.netName,
          tr.start[0],
          tr.start[1],
          tr.end[0],
          tr.end[1],
          fill,
          stroke,
          fontSizeWorld,
          placed,
          2.5,
          tr.net,
        )
      ) {
        count++;
        if (count >= 400) break;
      }
    }
    this.applyTrackLabelHighlightVisibility();
    this.requestOverlayRender();
  }

  /** Hide track/pad net labels belonging to highlighted nets without rebuilding them. */
  private applyTrackLabelHighlightVisibility(): boolean {
    if (!this.trackLabelByNet.size || !this.lastState) return false;
    const hidden = new Set<number>();
    for (const h of this.lastState.highlighted) if (h.pcbId != null) hidden.add(h.pcbId);
    let changed = false;
    for (const [netId, nodes] of this.trackLabelByNet) {
      const visible = !hidden.has(netId);
      for (const node of nodes) {
        if (node.visible !== visible) {
          node.visible = visible;
          changed = true;
        }
      }
    }
    return changed;
  }

  constructor(container: HTMLElement, kind: PaneKind, callbacks: ViewportCallbacks) {
    this.container = container;
    this.kind = kind;
    this.callbacks = callbacks;
    this.bindDomEvents();
  }

  get cameraRef(): Camera {
    return this.camera;
  }

  async init(): Promise<void> {
    if (this.initialized) return;
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    const resolution = Math.min(window.devicePixelRatio || 1, 2);
    const baseApp = new Application();
    await baseApp.init({
      width: w,
      height: h,
      backgroundAlpha: 0,
      antialias: true,
      autoDensity: true,
      resolution,
      preference: 'webgl',
      autoStart: false, // render on demand for battery life and smooth static views
    });
    if (this.destroyed) {
      baseApp.destroy(true, { children: true });
      return;
    }
    const overlayApp = new Application();
    await overlayApp.init({
      width: w,
      height: h,
      backgroundAlpha: 0,
      antialias: true,
      autoDensity: true,
      resolution,
      preference: 'webgl',
      autoStart: false,
    });
    if (this.destroyed) {
      baseApp.destroy(true, { children: true });
      overlayApp.destroy(true, { children: true });
      return;
    }
    this.baseApp = baseApp;
    this.overlayApp = overlayApp;
    const styleCanvas = (canvas: HTMLCanvasElement, zIndex: number) => {
      canvas.style.display = 'block';
      canvas.style.position = 'absolute';
      canvas.style.left = '0';
      canvas.style.top = '0';
      canvas.style.width = '100%';
      canvas.style.height = '100%';
      canvas.style.zIndex = String(zIndex);
      canvas.style.pointerEvents = 'none';
    };
    styleCanvas(baseApp.canvas, 0);
    styleCanvas(overlayApp.canvas, 1);
    this.worldBase.addChild(this.baseRoot);
    this.worldTrackLabels = new Container();
    // Camera moves only change these roots' transforms: as render groups the
    // transform is applied on the GPU instead of re-walking every child.
    this.worldBase.isRenderGroup = true;
    this.worldTrackLabels.isRenderGroup = true;
    this.worldOverlay.isRenderGroup = true;
    this.dimVeil.visible = false;
    this.overlayRoot.addChild(this.highlightRoot, this.selectionRoot);
    this.worldOverlay.addChild(this.overlayRoot);
    this.worldOverlay.addChild(this.rulerRoot);
    // Static scene lives in its own WebGL context so selection / highlight
    // changes only redraw the overlay canvas.
    baseApp.stage.addChild(this.worldBase);
    overlayApp.stage.addChild(this.worldTrackLabels);
    overlayApp.stage.addChild(this.dimVeil);
    overlayApp.stage.addChild(this.worldOverlay);
    this.container.appendChild(baseApp.canvas);
    this.container.appendChild(overlayApp.canvas);
    this.width = w;
    this.height = h;
    this.initialized = true;
    this.resizeObserver = new ResizeObserver(() => {
      this.cachedRect = null;
      this.handleResize();
    });
    this.resizeObserver.observe(this.container);
    this.applyCamera();
    if (this.scene) {
      this.buildScene();
      if (this.lastState) this.applyStateToScene(this.lastState);
    }
    this.requestRender();
  }

  private requestBaseRender(): void {
    if (!this.baseApp || this.destroyed || this.baseRafId != null) return;
    this.baseRafId = requestAnimationFrame(() => {
      this.baseRafId = null;
      if (!this.baseApp || this.destroyed) return;
      try {
        this.baseApp.render();
      } catch {}
    });
  }

  private requestOverlayRender(): void {
    if (!this.overlayApp || this.destroyed || this.overlayRafId != null) return;
    this.overlayRafId = requestAnimationFrame(() => {
      this.overlayRafId = null;
      if (!this.overlayApp || this.destroyed) return;
      try {
        this.overlayApp.render();
      } catch {}
    });
  }

  private requestRender(): void {
    this.requestBaseRender();
    this.requestOverlayRender();
  }

  destroy(): void {
    this.destroyed = true;
    window.removeEventListener('resize', this.invalidateRect);
    window.removeEventListener('scroll', this.invalidateRect, true);
    window.removeEventListener('keydown', this.onKeyDown, true);
    window.removeEventListener('keyup', this.onKeyUp, true);
    this.boxDrag = null;
    this.boxEl = null;
    // Cached schematic sheets that are not attached to the stage.
    this.dropSchematicCache();
    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }
    this.resizeObserver = null;
    if (this.baseRafId != null) {
      cancelAnimationFrame(this.baseRafId);
      this.baseRafId = null;
    }
    if (this.overlayRafId != null) {
      cancelAnimationFrame(this.overlayRafId);
      this.overlayRafId = null;
    }
    if (this.hoverRafId != null) {
      cancelAnimationFrame(this.hoverRafId);
      this.hoverRafId = null;
    }
    this.pendingHover = null;
    if (this.trackLabelsTimer != null) {
      window.clearTimeout(this.trackLabelsTimer);
      this.trackLabelsTimer = null;
    }
    if (this.overlayLabelsTimer != null) {
      window.clearTimeout(this.overlayLabelsTimer);
      this.overlayLabelsTimer = null;
    }
    for (const app of [this.baseApp, this.overlayApp]) {
      if (app) {
        try {
          app.destroy(true, { children: true });
        } catch {}
      }
    }
    this.baseApp = null;
    this.overlayApp = null;
    this.container.innerHTML = '';
    for (const t of this.labelTextPool) {
      try {
        t.destroy();
      } catch {}
    }
    this.labelTextPool = [];
  }

  // --- DOM / interaction ---------------------------------------------
  private bindDomEvents(): void {
    this.container.style.touchAction = 'none';
    this.container.addEventListener('wheel', this.onWheel, { passive: false });
    this.container.addEventListener('pointerdown', this.onPointerDown);
    this.container.addEventListener('pointermove', this.onPointerMove);
    this.container.addEventListener('pointerup', this.onPointerUp);
    this.container.addEventListener('pointercancel', this.onPointerUp);
    this.container.addEventListener('pointerleave', this.onPointerLeave);
    this.container.addEventListener('contextmenu', (e) => e.preventDefault());
    this.container.addEventListener('pointerenter', this.onPointerEnter);
    window.addEventListener('keydown', this.onKeyDown, true);
    window.addEventListener('keyup', this.onKeyUp, true);
    window.addEventListener('resize', this.invalidateRect);
    // Capture phase: any scrolling ancestor can move the canvas.
    window.addEventListener('scroll', this.invalidateRect, true);
  }

  private invalidateRect = (): void => {
    this.cachedRect = null;
  };

  private localPoint(e: PointerEvent | WheelEvent | MouseEvent): { x: number; y: number } {
    let rect = this.cachedRect;
    if (!rect) {
      rect = this.container.getBoundingClientRect();
      this.cachedRect = rect;
    }
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  private onWheel = (e: WheelEvent): void => {
    e.preventDefault();
    const p = this.localPoint(e);
    const delta = e.deltaMode === 1 ? e.deltaY * 32 : e.deltaY;
    const factor = Math.exp(-clamp(delta, -1200, 1200) * (e.ctrlKey ? 0.008 : 0.0016));
    this.autoFit = false;
    this.camera.zoomAt(p.x, p.y, factor, this.width, this.height);
    this.applyCamera();
    this.scheduleHover(p.x, p.y);
  };

  private onPointerDown = (e: PointerEvent): void => {
    this.callbacks.onActivate();
    this.cancelScheduledHover();
    // Cheap once per press; guards against layout moves no observer saw.
    this.cachedRect = null;
    const p = this.localPoint(e);
    this.pointers.set(e.pointerId, p);
    try {
      this.container.setPointerCapture(e.pointerId);
    } catch {}
    if (this.pointers.size === 2) {
      // A second finger turns a box drag into a pinch.
      this.cancelBoxDrag();
      const pts = [...this.pointers.values()];
      this.pinchDist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      this.pinchCenter = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
      this.dragPointer = null;
      this.dragMoved = true;
      return;
    }
    if (e.button === 0 && this.pointers.size === 1 && !this.rulerActive && this.scene && (e.altKey || this.boxSelectActive)) {
      e.preventDefault();
      this.boxDrag = { pointerId: e.pointerId, start: p, end: p };
      this.dragPointer = null;
      this.pointerDownAt = performance.now();
      this.container.style.cursor = 'crosshair';
      return;
    }
    if (e.button === 0 || e.button === 1) {
      this.dragPointer = e.pointerId;
      this.lastDrag = p;
      this.dragStart = p;
      this.dragMoved = false;
      this.pointerDownAt = performance.now();
      this.container.style.cursor = 'grabbing';
    }
  };

  private dragStart = { x: 0, y: 0 };

  private onPointerMove = (e: PointerEvent): void => {
    const p = this.localPoint(e);
    if (this.pointers.has(e.pointerId)) {
      this.pointers.set(e.pointerId, p);
    }
    if (this.pointers.size === 2) {
      const pts = [...this.pointers.values()];
      const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      const center = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
      if (this.pinchDist > 0 && dist > 0) {
        // Pan by fingers movement, then zoom around midpoint.
        this.autoFit = false;
        this.camera.panByPixels(center.x - this.pinchCenter.x, center.y - this.pinchCenter.y);
        this.camera.zoomAt(center.x, center.y, dist / this.pinchDist, this.width, this.height);
        this.applyCamera();
      }
      this.pinchDist = dist;
      this.pinchCenter = center;
      return;
    }
    if (this.boxDrag && this.boxDrag.pointerId === e.pointerId) {
      this.boxDrag.end = p;
      this.updateBoxOverlay();
      return;
    }
    if (this.dragPointer === e.pointerId) {
      const dx = p.x - this.lastDrag.x;
      const dy = p.y - this.lastDrag.y;
      if (dx || dy) this.autoFit = false;
      this.camera.panByPixels(dx, dy);
      this.lastDrag = p;
      if (Math.hypot(p.x - this.dragStart.x, p.y - this.dragStart.y) > 3) this.dragMoved = true;
      this.applyCamera();
      return;
    }
    this.scheduleHover(p.x, p.y);
  };

  private onPointerUp = (e: PointerEvent): void => {
    const p = this.localPoint(e);
    const wasDragging = this.dragPointer === e.pointerId;
    const moved = this.dragMoved;
    const downAt = this.pointerDownAt;
    this.pointers.delete(e.pointerId);
    try {
      this.container.releasePointerCapture(e.pointerId);
    } catch {}
    if (this.pointers.size < 2) this.pinchDist = 0;
    if (this.boxDrag && this.boxDrag.pointerId === e.pointerId) {
      const box = this.boxDrag;
      box.end = p;
      this.cancelBoxDrag();
      if (e.type === 'pointercancel') return;
      const additive = e.shiftKey || e.ctrlKey || e.metaKey;
      if (Math.abs(box.end.x - box.start.x) < 4 && Math.abs(box.end.y - box.start.y) < 4) {
        // No drag: behave like a click (Alt-click adds to the selection).
        if (performance.now() - this.pointerDownAt < 700) {
          const world = this.camera.screenToWorld(p.x, p.y, this.width, this.height);
          this.callbacks.onClick(this.hitTest(world.x, world.y, true), additive || e.altKey);
        }
        return;
      }
      this.callbacks.onBoxSelect?.(this.refsInBox(box.start, box.end), additive);
      return;
    }
    if (wasDragging) {
      this.dragPointer = null;
      this.dragMoved = false;
      this.container.style.cursor = 'grab';
      if (!moved && e.button === 0 && p.x >= 0 && p.y >= 0 && p.x <= this.width && p.y <= this.height && performance.now() - downAt < 700) {
        const world = this.camera.screenToWorld(p.x, p.y, this.width, this.height);
        if (this.rulerActive) {
          const snapped = this.snapPoint(world.x, world.y);
          this.handleRulerClick(snapped);
        } else {
          const hit = this.hitTest(world.x, world.y, true);
          this.callbacks.onClick(hit, e.shiftKey || e.ctrlKey || e.metaKey);
        }
      }
    }
  };

  private onPointerEnter = (): void => {
    this.pointerInside = true;
  };

  private onKeyDown = (e: KeyboardEvent): void => {
    if (e.key === 'Escape' && this.boxDrag) {
      e.stopPropagation();
      this.cancelBoxDrag();
      return;
    }
    // Alt-drag box select: stop Alt from focusing the browser menu bar.
    if (e.key === 'Alt' && this.pointerInside) e.preventDefault();
  };

  private onKeyUp = (e: KeyboardEvent): void => {
    if (e.key === 'Alt' && (this.pointerInside || this.boxDrag)) e.preventDefault();
  };

  private cancelBoxDrag(): void {
    this.boxDrag = null;
    if (this.boxEl) this.boxEl.style.display = 'none';
    if (!this.destroyed) this.container.style.cursor = this.boxSelectActive ? 'crosshair' : 'grab';
  }

  /** Left-to-right drag: window (fully inside). Right-to-left: crossing (touching). */
  private updateBoxOverlay(): void {
    const box = this.boxDrag;
    if (!box) return;
    let el = this.boxEl;
    if (!el || !el.isConnected) {
      el = document.createElement('div');
      el.className = 'box-select-rect';
      el.style.cssText = 'position:absolute;pointer-events:none;z-index:5;box-sizing:border-box;';
      this.container.appendChild(el);
      this.boxEl = el;
    }
    const x = Math.min(box.start.x, box.end.x);
    const y = Math.min(box.start.y, box.end.y);
    const crossing = box.end.x < box.start.x;
    el.style.display = 'block';
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
    el.style.width = `${Math.abs(box.end.x - box.start.x)}px`;
    el.style.height = `${Math.abs(box.end.y - box.start.y)}px`;
    el.style.border = crossing ? '1.5px dashed rgba(74, 222, 128, 0.95)' : '1.5px solid rgba(96, 165, 250, 0.95)';
    el.style.background = crossing ? 'rgba(74, 222, 128, 0.10)' : 'rgba(96, 165, 250, 0.10)';
  }

  /** Component references inside a screen-space box. */
  private refsInBox(a: { x: number; y: number }, b: { x: number; y: number }): string[] {
    const scene = this.scene;
    if (!scene) return [];
    const w0 = this.camera.screenToWorld(a.x, a.y, this.width, this.height);
    const w1 = this.camera.screenToWorld(b.x, b.y, this.width, this.height);
    const minx = Math.min(w0.x, w1.x);
    const maxx = Math.max(w0.x, w1.x);
    const miny = Math.min(w0.y, w1.y);
    const maxy = Math.max(w0.y, w1.y);
    const crossing = b.x < a.x;
    const test = (r: { x: number; y: number; w: number; h: number }): boolean =>
      crossing
        ? r.x <= maxx && r.x + r.w >= minx && r.y <= maxy && r.y + r.h >= miny
        : r.x >= minx && r.x + r.w <= maxx && r.y >= miny && r.y + r.h <= maxy;
    const out = new Set<string>();
    if (scene.kind === 'schematic') {
      for (const sym of (scene as SchematicScene).symbols || []) {
        if (!sym.ref || !sym.bbox || !isComponentSymbol(sym)) continue;
        if (test(sym.bbox)) out.add(sym.ref);
      }
    } else {
      for (const fp of (scene as PcbScene).footprints || []) {
        if (!fp.ref || fp.ref.startsWith('#') || fp.ref.includes('*')) continue;
        const r = fp.bbox ?? { x: fp.x, y: fp.y, w: 0, h: 0 };
        if (test(r)) out.add(fp.ref);
      }
    }
    return [...out];
  }

  private onPointerLeave = (): void => {
    this.pointerInside = false;
    this.cancelScheduledHover();
    if (this.dragPointer == null) {
      if (this.rulerActive) {
        this.rulerHover = null;
        this.updateRulerOverlay();
      }
      this.callbacks.onHover(null, { x: 0, y: 0 }, { x: 0, y: 0 }, this.camera.scale);
    }
  };

  private cancelScheduledHover(): void {
    if (this.hoverRafId != null) {
      cancelAnimationFrame(this.hoverRafId);
      this.hoverRafId = null;
    }
    this.pendingHover = null;
  }

  private scheduleHover(sx: number, sy: number): void {
    this.pendingHover = { x: sx, y: sy };
    if (this.hoverRafId != null) return;
    this.hoverRafId = requestAnimationFrame(() => {
      this.hoverRafId = null;
      const p = this.pendingHover;
      this.pendingHover = null;
      if (!p || this.destroyed) return;
      this.emitHover(p.x, p.y);
    });
  }

  private emitHover(sx: number, sy: number): void {
    if (!this.scene) return;
    const world = this.camera.screenToWorld(sx, sy, this.width, this.height);
    if (this.rulerActive) {
      const snapped = this.snapPoint(world.x, world.y);
      this.rulerHover = snapped;
      this.container.style.cursor = 'crosshair';
      this.updateRulerOverlay();
      this.callbacks.onHover(null, snapped, { x: sx, y: sy }, this.camera.scale);
      return;
    }
    const hit = this.hitTest(world.x, world.y, false);
    this.container.style.cursor = this.boxSelectActive ? 'crosshair' : hit ? 'pointer' : 'grab';
    this.callbacks.onHover(hit, world, { x: sx, y: sy }, this.camera.scale);
  }

  // --- ruler / measure tool ------------------------------------------
  private handleRulerClick(point: { x: number; y: number }): void {
    if (this.rulerPoints.length === 0) {
      this.rulerPoints = [point];
      this.rulerHover = point;
    } else if (this.rulerPoints.length === 1) {
      this.rulerPoints = [this.rulerPoints[0], point];
      this.rulerHover = null;
    } else {
      this.rulerPoints = [point];
      this.rulerHover = point;
    }
    this.updateRulerOverlay();
  }

  private snapPoint(wx: number, wy: number): { x: number; y: number } {
    const scene = this.scene;
    if (!scene) return { x: wx, y: wy };
    const tol = 10 / this.camera.scale;
    let best: { x: number; y: number; d: number; priority: number } | null = null;
    const consider = (x: number, y: number, priority = 0) => {
      const d = Math.hypot(x - wx, y - wy);
      if (d > tol) return;
      if (!best || priority < best.priority || (priority === best.priority && d < best.d)) {
        best = { x, y, d, priority };
      }
    };
    const considerSegment = (ax: number, ay: number, bx: number, by: number, priority = 1) => {
      const dx = bx - ax;
      const dy = by - ay;
      const len2 = dx * dx + dy * dy;
      const t = len2 > 1e-12 ? clamp(((wx - ax) * dx + (wy - ay) * dy) / len2, 0, 1) : 0;
      consider(ax + t * dx, ay + t * dy, priority);
    };
    if (scene.kind === 'schematic') {
      for (const sym of scene.symbols) {
        for (const pin of sym.pins) {
          if (pin.hidden) continue;
          consider(pin.x, pin.y, 0);
        }
      }
      for (const label of scene.labels) if (!label.hidden) consider(label.x, label.y, 0);
      for (const j of scene.junctions) consider(j.x, j.y, 0);
      for (const sheet of scene.sheets) {
        for (const pin of sheet.pins) consider(pin.x, pin.y, 0);
      }
      for (const wire of scene.wires) {
        if (wire.points.length < 2) continue;
        for (const p of wire.points) consider(p[0], p[1], 0);
        for (let i = 0; i < wire.points.length - 1; i++) {
          const a = wire.points[i];
          const b = wire.points[i + 1];
          considerSegment(a[0], a[1], b[0], b[1], 1);
        }
      }
    } else {
      const ids: number[] = [];
      const q = (grid: SpatialGrid | null): number[] => {
        ids.length = 0;
        return grid ? grid.query(wx - tol, wy - tol, wx + tol, wy + tol, ids) : ids;
      };
      for (const i of q(this.padGrid)) {
        const pad = scene.pads[i];
        if (!pad.layers.some((l) => this.layerVisible(l))) continue;
        consider(pad.x, pad.y, 0);
      }
      for (const i of q(this.viaGrid)) {
        const v = scene.vias[i];
        const vlayers = this.viaLayers.get(v.id) || v.layers;
        if (!vlayers.some((l) => this.layerVisible(l))) continue;
        consider(v.x, v.y, 0);
      }
      for (const i of q(this.trackGrid)) {
        const tr = scene.tracks[i];
        if (!this.layerVisible(tr.layer)) continue;
        consider(tr.start[0], tr.start[1], 0);
        consider(tr.end[0], tr.end[1], 0);
        considerSegment(tr.start[0], tr.start[1], tr.end[0], tr.end[1], 1);
      }
      for (const i of q(this.arcGrid)) {
        const arc = scene.arcs[i];
        if (!this.layerVisible(arc.layer) || arc.points.length < 2) continue;
        consider(arc.points[0][0], arc.points[0][1], 0);
        consider(arc.points[arc.points.length - 1][0], arc.points[arc.points.length - 1][1], 0);
        for (let k = 0; k < arc.points.length - 1; k++) {
          const a = arc.points[k];
          const b = arc.points[k + 1];
          considerSegment(a[0], a[1], b[0], b[1], 1);
        }
      }
      if (this.layerVisible('Edge.Cuts')) {
        for (const loop of scene.boardOutline) {
          for (const p of loop) consider(p[0], p[1], 0);
          for (let i = 0; i < loop.length - 1; i++) {
            const a = loop[i];
            const b = loop[i + 1];
            considerSegment(a[0], a[1], b[0], b[1], 1);
          }
        }
      }
    }
    const match = best as { x: number; y: number } | null;
    return match ? { x: match.x, y: match.y } : { x: wx, y: wy };
  }

  private hideRuler(): void {
    if (this.rulerG) this.rulerG.clear();
    if (this.rulerPill) this.rulerPill.clear();
    if (this.rulerTextWrap) this.rulerTextWrap.visible = false;
  }

  /** Ruler graphics are created once and redrawn in place on every update. */
  private updateRulerOverlay(): void {
    if (!this.rulerActive || !this.lastState || !this.scene) {
      this.hideRuler();
      this.requestOverlayRender();
      return;
    }
    const p1 = this.rulerPoints[0];
    const p2 = p1 ? (this.rulerPoints.length >= 2 ? this.rulerPoints[1] : this.rulerHover) : null;
    if (!p1 || !p2) {
      this.hideRuler();
      this.requestOverlayRender();
      return;
    }
    if (!this.rulerG || this.rulerG.destroyed) {
      this.rulerG = new Graphics();
      this.rulerPill = new Graphics();
      this.rulerTextWrap = new Container();
      this.rulerText = null;
      this.rulerRoot.addChild(this.rulerG, this.rulerPill, this.rulerTextWrap);
    }
    const g = this.rulerG;
    const pill = this.rulerPill!;
    const wrap = this.rulerTextWrap!;
    g.clear();
    pill.clear();
    const theme = this.lastState.theme;
    const scale = this.camera.scale;
    const accentHex = theme.selection;
    const accent = hexToNum(accentHex);
    const bg = hexToNum(theme.canvasBg);
    const lineW = 1.5 / scale;
    const casingW = 3.6 / scale;
    // Opaque casing + core line.
    g.moveTo(p1.x, p1.y).lineTo(p2.x, p2.y).stroke({ width: casingW, color: bg, alpha: 0.85, cap: 'round' });
    g.moveTo(p1.x, p1.y).lineTo(p2.x, p2.y).stroke({ width: lineW, color: accent, alpha: 1, cap: 'round' });
    const r = 3.6 / scale;
    for (const p of [p1, p2]) {
      g.circle(p.x, p.y, r).fill({ color: accent, alpha: 1 });
      g.circle(p.x, p.y, r + 1.2 / scale).stroke({ width: 1 / scale, color: bg, alpha: 0.9 });
    }
    const dx = p2.x - p1.x;
    const dy = p2.y - p1.y;
    const dist = Math.hypot(dx, dy);
    const mil = this.lastState.units === 'mil';
    const label = mil ? `${(dist / 0.0254).toFixed(1)} mil` : `${dist.toFixed(2)} mm`;
    const textOpts: TextOpts = { font: FONT_MONO, weight: '600', ax: 0.5, ay: 0.5 };
    if (!this.rulerText || this.rulerText.destroyed) {
      this.rulerText = makeText(label, 11 / scale, theme.text, textOpts);
      wrap.addChild(this.rulerText);
    } else {
      configureText(this.rulerText, label, 11 / scale, theme.text, textOpts);
    }
    const text = this.rulerText;
    wrap.visible = true;
    const pillW = text.width + 10 / scale;
    const pillH = Math.max(16 / scale, text.height + 6 / scale);
    const len = dist || 1;
    const nx = -dy / len;
    const ny = dx / len;
    const off = pillH * 0.7 + 2 / scale;
    const lx = (p1.x + p2.x) / 2 + nx * off;
    const ly = (p1.y + p2.y) / 2 + ny * off;
    pill
      .roundRect(lx - pillW / 2, ly - pillH / 2, pillW, pillH, 4 / scale)
      .fill({ color: bg, alpha: 0.94 });
    pill
      .roundRect(lx - pillW / 2, ly - pillH / 2, pillW, pillH, 4 / scale)
      .stroke({ width: 1 / scale, color: accent, alpha: 1 });
    // Keep the label readable when the board is mirrored.
    wrap.position.set(lx, ly);
    wrap.scale.x = this.camera.flipX ? -1 : 1;
    this.requestOverlayRender();
  }

  private handleResize(): void {
    if (!this.baseApp || !this.overlayApp) return;
    // Hidden pane (display: none): keep the last size and camera instead of
    // collapsing to 1×1 and fitting into it.
    if (this.container.clientWidth === 0 || this.container.clientHeight === 0) return;
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    if (w === this.width && h === this.height) return;
    this.width = w;
    this.height = h;
    this.baseApp.renderer.resize(w, h);
    this.overlayApp.renderer.resize(w, h);
    if ((this.pendingFit || this.autoFit) && this.scene) {
      this.fitScene();
      this.pendingFit = false;
    }
    this.applyCamera();
    this.setDim(this.dimActive);
    this.requestRender();
  }

  private applyCamera(): void {
    const sx = this.camera.flipX ? -this.camera.scale : this.camera.scale;
    const tx = this.camera.flipX
      ? this.width / 2 + this.camera.centerX * this.camera.scale
      : this.width / 2 - this.camera.centerX * this.camera.scale;
    const ty = this.height / 2 - this.camera.centerY * this.camera.scale;
    for (const world of [this.worldBase, this.worldTrackLabels, this.worldOverlay]) {
      world.scale.set(sx, this.camera.scale);
      world.position.set(tx, ty);
    }
    // LOD only depends on the zoom; panning just re-culls (cheap, and a
    // no-op unless the visible bounds changed).
    if (this.camera.scale !== this.lastLodScale) {
      this.lastLodScale = this.camera.scale;
      this.applyFeatureLod();
    }
    this.applyCulling();
    this.callbacks.onCamera(this.camera.scale, this.camera.zoomPercent());
    this.requestRender();
    if (this.rulerActive) this.updateRulerOverlay();
    if (this.selBoxGfx && this.camera.scale !== this.selBoxScale) this.drawSelectionBoxes();
    if (this.pinGfx && this.camera.scale !== this.pinGfxScale) this.drawPinMark();
    if (this.kind === 'pcb' && this.initialized && this.scene) {
      this.scheduleTrackLabels();
      if (this.lastState?.highlighted?.length) this.scheduleOverlayLabels();
    }
  }

  /**
   * Dimming is a single screen-space veil above the opaque base scene and
   * below the highlight overlay. This avoids per-primitive alpha blending,
   * which otherwise makes overlapping round caps and pads look darker at
   * track corners and junctions.
   */
  private setDim(active: boolean): boolean {
    let sig = 'off';
    if (active && this.lastState) {
      const veilAlpha = clamp(this.lastState.dimStrength ?? 0.66, 0, 0.96);
      if (veilAlpha > 0.001) {
        sig = `${this.lastState.resolvedTheme}|${this.lastState.theme.canvasBg}|${veilAlpha.toFixed(4)}|${this.width}x${this.height}`;
      }
    }
    this.dimActive = active;
    if (sig === this.dimSig) return false;
    this.dimSig = sig;
    this.dimVeil.clear();
    if (sig === 'off' || !this.lastState) {
      this.dimVeil.visible = false;
      return true;
    }
    const theme = this.lastState.theme;
    const veilAlpha = clamp(this.lastState.dimStrength ?? 0.66, 0, 0.96);
    this.dimVeil.rect(0, 0, this.width, this.height).fill({ color: hexToNum(theme.canvasBg), alpha: veilAlpha });
    this.dimVeil.visible = true;
    return true;
  }

  fitScene(): void {
    if (!this.scene) return;
    const extent: Extent = this.scene.extent;
    this.camera.fit(extent, this.width, this.height, 44);
    this.autoFit = true;
    cameraCache.set(this.sceneKey, this.camera.clone());
    this.applyCamera();
  }

  // --- scene management ----------------------------------------------
  private pcbAppearanceBaseSig(appearance: PcbAppearance): string {
    const lsKeys = Object.keys(appearance.layerStates).sort();
    const layers = lsKeys
      .map((k) => {
        const s = appearance.layerStates[k];
        return `${k}:${s.visible ? 1 : 0}:${s.color}:${s.opacity}`;
      })
      .join(',');
    const f = appearance.filters;
    const o = appearance.objectOpacity;
    return [
      appearance.activeSide,
      appearance.activeLayer || '',
      appearance.activeLayer ? String(this.lastState?.dimStrength ?? 0.66) : '',
      appearance.zoneMode,
      appearance.highContrast ? 1 : 0,
      `${o.tracks},${o.vias},${o.pads},${o.zones}`,
      `${f.references ? 1 : 0}${f.values ? 1 : 0}${f.footprintText ? 1 : 0}${f.hiddenText ? 1 : 0}${f.trackNetNames ? 1 : 0}`,
      layers,
    ].join('|');
  }

  private schematicAppearanceSignature(app?: SchematicAppearance | null): string {
    const visibility = app?.fieldVisibility;
    if (!visibility) return '';
    return Object.keys(visibility)
      .sort()
      .map((key) => `${key}:${visibility[key] ? 1 : 0}`)
      .join(',');
  }

  private pcbLayerVisibilitySig(state: ViewportState, withColor: boolean): string {
    const app = state.pcbAppearance;
    if (!app) return '';
    return Object.keys(app.layerStates)
      .sort()
      .map((k) => {
        const s = app.layerStates[k];
        return withColor ? `${k}:${s.visible ? 1 : 0}:${s.color}` : `${k}:${s.visible ? 1 : 0}`;
      })
      .join(',');
  }

  /** Inputs of the net-highlight overlay only (no selection, no layer colors). */
  private highlightSignature(state: ViewportState): string {
    if (this.kind === 'schematic') {
      const hl = state.highlighted
        .filter((h) => h.schId != null)
        .map((h) => `${h.schId}:${h.hex}`)
        .join(',');
      return `${hl}|${state.resolvedTheme}`;
    }
    const hl = state.highlighted
      .filter((h) => h.pcbId != null)
      .map((h) => `${h.pcbId}:${h.hex}:${h.name}`)
      .join(',');
    if (!hl) return `none|${state.resolvedTheme}`;
    const byLayer = state.highlightColors !== 'net';
    return `${hl}|${state.resolvedTheme}|${this.pcbLayerVisibilitySig(state, byLayer)}|${state.pcbAppearance?.zoneMode}|${state.highlightFill ?? 0.25}|${byLayer ? `layer:${state.pcbAppearance?.activeSide}` : 'net'}`;
  }

  /** Inputs of the component-selection overlay only. */
  private selectionSignature(state: ViewportState): string {
    const pin = this.selectedPinOf(state);
    const refs = [...selectedRefSet(state)].sort().join(',') + (pin ? `#${pin.ref}.${pin.number}` : '');
    if (!refs) return 'none';
    if (this.kind === 'schematic') {
      const hasHl = state.highlighted.some((h) => h.schId != null);
      return `${refs}|${hasHl ? 1 : 0}|${state.resolvedTheme}|${this.schematicAppearanceSignature(state.schematicAppearance)}`;
    }
    const hasHl = state.highlighted.some((h) => h.pcbId != null);
    const app = state.pcbAppearance;
    const f = app?.filters;
    const filters = f
      ? `${f.references ? 1 : 0}${f.values ? 1 : 0}${f.footprintText ? 1 : 0}${f.hiddenText ? 1 : 0}`
      : '';
    return `${refs}|${hasHl ? 1 : 0}|${state.resolvedTheme}|${app?.activeSide || ''}|${effectivePcbMirror(app) ? 'm' : ''}|${app?.activeLayer || ''}|${this.pcbLayerVisibilitySig(state, true)}|${filters}`;
  }

  /** Release every per-scene index so an old board/sheet can be collected. */
  private resetIndexes(): void {
    this.labelHitBoxes = [];
    this.layerNodes = new Map();
    this.pcbByLayer = new Map();
    this.zoneBBoxes = new Map();
    this.padsByFootprint = new Map();
    this.tracksByNet = new Map();
    this.arcsByNet = new Map();
    this.viasByNet = new Map();
    this.padsByNet = new Map();
    this.zonesByNet = new Map();
    this.graphicsByFootprint = new Map();
    this.textsByFootprint = new Map();
    this.footprintByRef = new Map();
    this.netBBoxes = new Map();
    this.refBBoxes = new Map();
    this.trackLabelByNet = new Map();
    this.pcbLayerByTech = new Map();
    this.viaLayers = new Map();
    this.stackupOrderTopDown = [];
    this.copperLayersTopDown = [];
    this.padGrid = null;
    this.viaGrid = null;
    this.trackGrid = null;
    this.arcGrid = null;
    this.textGrid = null;
    this.tileGrid = null;
    this.lastCullKey = '';
    this.lastLodScale = NaN;
    this.trackLengthCache = new WeakMap();
    this.trackLabelsRoot = null;
    this.builtLayerOrderSig = '';
    this.textFilterSig = '';
    this.highlightSig = '';
    this.selectionSig = '';
    this.pcbAppearanceSig = '';
    this.dimSig = '';
    this.overlayLabelsSig = '';
    this.trackLabelsSig = '';
    this.lastTrackLabelInputs = '';
    this.trackLabelAppearance = '';
  }

  setScene(scene: SchematicScene | PcbScene | null, state?: ViewportState): void {
    if (scene === this.scene) {
      // Same scene object: never rebuild the base on a state/selection change.
      return;
    }
    if (state) {
      // Keep the latest state available for the upcoming rebuild without
      // applying it to the old scene first.
      this.lastState = state;
      this.container.style.background = state.theme.canvasBg;
      if (state.pcbAppearance) this.pcbAppearance = state.pcbAppearance;
      this.rulerActive = !!state.rulerActive;
      this.boxSelectActive = !!state.boxSelectActive;
    }
    if (!scene) {
      // Remember where we were looking before dropping the scene.
      if (this.scene && this.sceneKey) cameraCache.set(this.sceneKey, this.camera.clone());
      this.scene = null;
      this.sceneKey = '';
      this.dropSchematicCache();
      this.clearRoot(this.baseRoot);
      this.clearRoot(this.worldTrackLabels);
      this.clearOverlay();
      this.clearRoot(this.rulerRoot);
      this.resetIndexes();
      this.rulerPoints = [];
      this.rulerHover = null;
      this.schematicAppearanceSig = '';
      this.setDim(false);
      this.requestRender();
      return;
    }
    const newKey =
      scene.kind === 'schematic'
        ? `schematic:${scene.projectId}:${scene.sheetId}`
        : `pcb:${scene.projectId}`;
    const sameKey = newKey === this.sceneKey;
    if (!sameKey && this.scene && this.sceneKey) {
      // Save the outgoing sheet/board camera before switching keys so going
      // back restores this view instead of a stale one.
      cameraCache.set(this.sceneKey, this.camera.clone());
    }
    this.scene = scene;
    this.sceneKey = newKey;
    if (!sameKey) {
      this.rulerPoints = [];
      this.rulerHover = null;
      this.clearRoot(this.rulerRoot);
    }
    if (sameKey) {
      // Keep current camera across live updates of the same sheet/board.
      cameraCache.set(newKey, this.camera.clone());
    } else {
      const cached = cameraCache.get(newKey);
      if (cached) {
        this.camera = cached.clone();
        this.autoFit = false;
      } else {
        this.pendingFit = true;
        if (this.width > 10 && this.height > 10) {
          this.fitScene();
          this.pendingFit = false;
        }
      }
      if (this.kind === 'pcb') {
        this.camera.flipX = false;
      }
    }
    if (this.kind === 'pcb') {
      this.camera.flipX = effectivePcbMirror(this.lastState?.pcbAppearance);
    }
    if (this.initialized) {
      this.buildScene();
      if (this.lastState) this.applyStateToScene(this.lastState);
      if (this.pendingFit && this.width > 10 && this.height > 10) {
        this.fitScene();
        this.pendingFit = false;
      }
      this.applyCamera();
      this.requestRender();
    }
  }

  applyState(state: ViewportState): void {
    const themeChanged = this.lastState?.resolvedTheme !== state.resolvedTheme;
    const nextSchematicSig = this.kind === 'schematic' ? this.schematicAppearanceSignature(state.schematicAppearance) : '';
    const schematicChanged = this.kind === 'schematic' && nextSchematicSig !== this.schematicAppearanceSig;
    if (schematicChanged) this.schematicAppearanceSig = nextSchematicSig;
    const rulerWasActive = this.rulerActive;
    this.rulerActive = !!state.rulerActive;
    this.boxSelectActive = !!state.boxSelectActive;
    if (this.boxSelectActive && this.dragPointer == null && !this.boxDrag) this.container.style.cursor = 'crosshair';
    const rulerToggled = rulerWasActive !== this.rulerActive;
    if (!this.rulerActive && rulerWasActive) {
      this.rulerPoints = [];
      this.rulerHover = null;
    }
    this.lastState = state;
    this.container.style.background = state.theme.canvasBg;
    if (state.pcbAppearance) {
      this.pcbAppearance = state.pcbAppearance;
      if (this.kind === 'pcb') {
        const nextFlip = effectivePcbMirror(state.pcbAppearance);
        if (this.camera.flipX !== nextFlip) {
          this.camera.flipX = nextFlip;
          this.applyCamera();
        }
      }
    }
    if (this.initialized && this.scene) {
      if (themeChanged) {
        this.buildScene();
        this.applyStateToScene(state);
        this.updateRulerOverlay();
        this.requestRender();
      } else {
        if (schematicChanged && this.scene.kind === 'schematic') {
          // Field visibility only toggles (or lazily creates) field texts.
          if (this.applySchematicFieldVisibility()) this.requestBaseRender();
        }
        this.applyStateToScene(state);
        if (this.rulerActive || rulerToggled) this.updateRulerOverlay();
      }
    } else if (themeChanged) {
      this.container.style.background = state.theme.canvasBg;
    }
  }

  /** Dashes 6 px / gaps 4 px / 1 px line on screen, whatever the zoom. */
  private drawSelectionBoxes(): void {
    const g = this.selBoxGfx;
    if (!g || g.destroyed) return;
    const px = 1 / Math.max(1e-6, this.camera.scale);
    this.selBoxScale = this.camera.scale;
    g.clear();
    for (const b of this.selBoxes) {
      strokeDashedLoop(g, roundRectPoints(b.x, b.y, b.w, b.h, 0.08, 3), 6 * px, 4 * px, {
        width: px,
        color: this.selBoxColor,
        alpha: 1,
      });
    }
  }

  /** The clicked pin, as long as its part is selected. */
  private selectedPinOf(state: ViewportState): PinRef | null {
    const pin = state.selectedPin;
    return pin && selectedRefSet(state).has(pin.ref) ? pin : null;
  }

  private addPinMark(): void {
    if (!this.lastState || !this.selectedPinOf(this.lastState)) return;
    this.pinGfx = new Graphics();
    this.selectionRoot.addChild(this.pinGfx);
    this.drawPinMark();
  }

  /** Wide mark of the clicked pin: round its pad, or a frame round the pin and its number. */
  private drawPinMark(): void {
    const g = this.pinGfx;
    const state = this.lastState;
    const scene = this.scene;
    if (!g || g.destroyed || !state || !scene) return;
    this.pinGfxScale = this.camera.scale;
    g.clear();
    const pin = this.selectedPinOf(state);
    if (!pin) return;
    const px = 1 / Math.max(1e-6, this.camera.scale);
    // Yellow in both themes: the red of the light theme is lost on a highlighted net.
    const light = state.theme.mode === 'light';
    const color = hexToNum(light ? '#f0a000' : state.theme.selection);
    const back = hexToNum(light ? '#2a1c00' : state.theme.canvasBg);
    if (scene.kind === 'schematic') {
      const w = Math.max(0.22, 2.5 * px);
      for (const sym of scene.symbols) {
        if (sym.ref !== pin.ref) continue;
        for (const p of sym.pins) {
          if (p.number !== pin.number || p.hidden) continue;
          const f = pinFrame(p);
          g.roundRect(f.x, f.y, f.w, f.h, 0.4).fill({ color, alpha: 0.16 });
          g.roundRect(f.x, f.y, f.w, f.h, 0.4).stroke({ width: w, color, alpha: 1 });
        }
      }
      return;
    }
    const visible = this.pcbVisibleLayers(scene, state);
    const w = Math.max(0.1, 4 * px);
    for (const pad of this.padsByFootprint.get(pin.ref) || []) {
      if (pad.number !== pin.number || !pad.layers.some((l) => visible.has(l))) continue;
      const polys = isCirclePad(pad)
        ? [circleFlat(pad.x, pad.y, Math.max(pad.w, pad.h) / 2 + w / 2, 24)]
        : padWorldFillPolys(pad);
      // A dark rim keeps the mark apart from bright copper.
      for (const pts of polys) g.poly(pts, true).stroke({ width: w + 2 * px, color: back, alpha: 1, join: 'round' });
      for (const pts of polys) g.poly(pts, true).stroke({ width: w, color, alpha: 1, join: 'round' });
    }
  }

  private clearRoot(root: Container): void {
    if (root === this.selectionRoot) {
      this.selBoxGfx = null;
      this.selBoxes = [];
      this.pinGfx = null;
    }
    const children = [...root.children];
    root.removeChildren();
    for (const child of children) {
      try {
        child.destroy({ children: true });
      } catch {}
    }
  }

  /** Clear both overlay layers (net highlight and selection). */
  private clearOverlay(): void {
    if (this.pcbOverlayLabels) {
      this.releaseLabelRoot(this.pcbOverlayLabels);
      this.pcbOverlayLabels = null;
    }
    this.clearRoot(this.highlightRoot);
    this.clearRoot(this.selectionRoot);
    this.highlightSig = '';
    this.selectionSig = '';
  }

  private buildScene(): void {
    this.detachSchematicRoot();
    this.clearRoot(this.baseRoot);
    this.clearRoot(this.worldTrackLabels);
    this.clearOverlay();
    this.resetIndexes();
    this.rulerPoints = [];
    this.rulerHover = null;
    this.clearRoot(this.rulerRoot);
    if (!this.scene) return;
    if (this.scene.kind === 'schematic') {
      this.showSchematic(this.scene);
    } else {
      this.buildPcbBase(this.scene);
    }
  }

  // --- schematic sheet cache -----------------------------------------
  private schematicCacheKey(scene: SchematicScene): string {
    const meta = this.lastState?.meta;
    const metaKey = `${meta?.projectTitle ?? ''}|${meta?.projectId ?? ''}|${meta?.revision ?? ''}|${meta?.sheetTotal ?? ''}`;
    return `${scene.projectId}|${scene.sheetId}|${scene.file}|${scene.revision}|${this.lastState?.resolvedTheme ?? ''}|${metaKey}`;
  }

  /** Remove the current cached sheet from the stage without destroying it. */
  private detachSchematicRoot(): void {
    const cur = this.schCurrent;
    if (cur && !cur.root.destroyed && cur.root.parent) cur.root.parent.removeChild(cur.root);
    this.schCurrent = null;
  }

  private dropSchematicCache(): void {
    this.detachSchematicRoot();
    for (const entry of this.schCache.values()) {
      try {
        if (!entry.root.destroyed) entry.root.destroy({ children: true });
      } catch {}
    }
    this.schCache.clear();
  }

  private showSchematic(scene: SchematicScene): void {
    if (!this.lastState?.theme) return;
    const key = this.schematicCacheKey(scene);
    let build = this.schCache.get(key);
    if (build && !build.root.destroyed) {
      // LRU bump.
      this.schCache.delete(key);
      this.schCache.set(key, build);
    } else {
      build = this.buildSchematicSheet(scene, key);
      this.schCache.set(key, build);
      while (this.schCache.size > SCHEMATIC_CACHE_SIZE) {
        const [oldKey, old] = this.schCache.entries().next().value as [string, SchematicBuild];
        this.schCache.delete(oldKey);
        try {
          if (!old.root.destroyed) old.root.destroy({ children: true });
        } catch {}
      }
    }
    this.schCurrent = build;
    this.baseRoot.addChild(build.root);
    this.labelHitBoxes = build.labelHitBoxes;
    this.netBBoxes = build.netBBoxes;
    this.refBBoxes = build.refBBoxes;
    this.applySchematicFieldVisibility();
  }

  private buildSchematicSheet(scene: SchematicScene, key: string): SchematicBuild {
    const root = new Container();
    const fields: SchematicFieldEntry[] = [];
    this.labelHitBoxes = [];
    this.netBBoxes = new Map();
    this.refBBoxes = new Map();
    const texts = this.buildSchematicBase(scene, root, fields);
    return {
      key,
      root,
      texts,
      labelHitBoxes: this.labelHitBoxes,
      netBBoxes: this.netBBoxes,
      refBBoxes: this.refBBoxes,
      fields,
      fieldSig: '\u0000',
    };
  }

  /** Toggle (or lazily create) symbol field texts for the current visibility. */
  private applySchematicFieldVisibility(): boolean {
    const build = this.schCurrent;
    const theme = this.lastState?.theme;
    if (!build || !theme) return false;
    const appearance = this.lastState?.schematicAppearance;
    const sig = this.schematicAppearanceSignature(appearance);
    if (sig === build.fieldSig) return false;
    build.fieldSig = sig;
    for (const entry of build.fields) {
      const field = entry.sym.fields[entry.fieldIndex];
      const visible = isSchematicFieldVisible(field, appearance);
      if (visible && !entry.node) {
        entry.node = this.makeSchematicField(entry.sym, field, theme);
        build.texts.addChild(entry.node);
      } else if (entry.node && entry.node.visible !== visible) {
        entry.node.visible = visible;
      }
    }
    return true;
  }

  // --- schematic rendering -------------------------------------------
  private buildSchematicBase(scene: SchematicScene, root: Container, fields: SchematicFieldEntry[]): Container {
    const theme = this.lastState?.theme;
    const texts = new Container();
    if (!theme) return texts;
    const paper = new Graphics();
    const { width, height } = scene.paper;
    paper.rect(0, 0, width, height).fill({ color: hexToNum(theme.paper) });
    root.addChild(paper);

    // Subtle schematic grid
    const grid = new Graphics();
    const gridColor = hexToNum(theme.gridColor);
    const minorStep = 10;
    for (let x = 0; x <= width; x += minorStep) {
      grid.moveTo(x, 0).lineTo(x, height);
    }
    for (let y = 0; y <= height; y += minorStep) {
      grid.moveTo(0, y).lineTo(width, y);
    }
    grid.stroke({ width: 0.06, color: gridColor, alpha: 0.55 });
    const major = new Graphics();
    for (let x = 0; x <= width; x += 50) {
      major.moveTo(x, 0).lineTo(x, height);
    }
    for (let y = 0; y <= height; y += 50) {
      major.moveTo(0, y).lineTo(width, y);
    }
    major.stroke({ width: 0.09, color: hexToNum(theme.gridMajor), alpha: 0.7 });
    root.addChild(grid);
    root.addChild(major);

    const content = new Graphics();
    root.addChild(content);
    root.addChild(texts);


    // Polylines / schematic notes graphics
    for (const pl of scene.polylines) {
      if (!pl.points.length) continue;
      const pts = pl.points;
      if (pl.fill && pl.fill !== 'none') {
        const flat = pts.flatMap((p) => [p[0], p[1]]);
        content.poly(flat, true).fill({ color: hexToNum(theme.symbolFill), alpha: 0.7 });
      }
      const strokeStyle = {
        width: Math.max(0.15, pl.width || 0.15),
        color: hexToNum(theme.symbol),
        alpha: 0.9,
        cap: pl.strokeType === 'dash' ? ('butt' as const) : ('round' as const),
        join: 'round' as const,
      };
      if ((pl.strokeType || '').toLowerCase().includes('dash')) {
        addDashedPath(content, pts, 2.4, 1.6);
        content.stroke(strokeStyle);
      } else {
        content.moveTo(pts[0][0], pts[0][1]);
        for (let i = 1; i < pts.length; i++) content.lineTo(pts[i][0], pts[i][1]);
        content.stroke(strokeStyle);
      }
    }

    // Wires and buses
    for (const wire of scene.wires) {
      if (wire.points.length < 2) continue;
      const isBus = wire.kind === 'bus';
      const color = hexToNum(isBus ? theme.bus : theme.wire);
      const width = wire.width > 0 ? wire.width : isBus ? 0.42 : 0.2;
      content.moveTo(wire.points[0][0], wire.points[0][1]);
      for (let i = 1; i < wire.points.length; i++) content.lineTo(wire.points[i][0], wire.points[i][1]);
      content.stroke({ width, color, alpha: 1, cap: 'round', join: 'round' });
    }

    // Bus entries (bus-to-wire 45° stubs), drawn like wires.
    if (scene.busEntries?.length) {
      const wireColor = hexToNum(theme.wire);
      for (const be of scene.busEntries) {
        const width = be.width > 0 ? be.width : 0.2;
        content.moveTo(be.x, be.y).lineTo(be.x + be.dx, be.y + be.dy);
        content.stroke({ width, color: wireColor, alpha: 1, cap: 'round' });
      }
    }

    // Junctions
    for (const j of scene.junctions) {
      const r = j.diameter > 0 ? j.diameter / 2 : 0.48;
      content.circle(j.x, j.y, r).fill({ color: hexToNum(theme.junction) });
    }

    // No-connects
    for (const nc of scene.noConnects) {
      const s = 0.65;
      content.moveTo(nc.x - s, nc.y - s).lineTo(nc.x + s, nc.y + s).moveTo(nc.x + s, nc.y - s).lineTo(nc.x - s, nc.y + s);
      content.stroke({ width: 0.22, color: hexToNum(theme.noConnect), cap: 'round' });
    }

    // Sheet blocks
    for (const sheet of scene.sheets) {
      const fill = hexToNum(theme.sheetFill);
      const stroke = hexToNum(theme.sheet);
      content.roundRect(sheet.x, sheet.y, sheet.w, sheet.h, 0.8).fill({ color: fill, alpha: 0.96 });
      content
        .roundRect(sheet.x, sheet.y, sheet.w, sheet.h, 0.8)
        .stroke({ width: 0.28, color: stroke, alpha: 0.95 });
      content.moveTo(sheet.x, sheet.y + 5.4).lineTo(sheet.x + sheet.w, sheet.y + 5.4).stroke({ width: 0.16, color: stroke, alpha: 0.45 });
      const nameText = makeText(sheet.name, 1.8, theme.sheetText, { font: FONT_MONO, weight: '600', ax: 0, ay: 0.5 });
      nameText.position.set(sheet.x + 1.3, sheet.y + 2.8);
      texts.addChild(nameText);
      const fileText = makeText(sheet.file, 1.1, theme.note, { ax: 0, ay: 0.5 });
      fileText.position.set(sheet.x + 1.3, sheet.y + 4.6);
      texts.addChild(fileText);
      for (const pin of sheet.pins) {
        const fontSize = 1.1;
        const pinText = makeText(pin.name, fontSize, theme.sheetText, {
          ax: 0.5,
          ay: 0.5,
          font: FONT_MONO,
          weight: '500',
        });
        const onRight = Math.abs(pin.x - (sheet.x + sheet.w)) <= Math.abs(pin.x - sheet.x);
        const nearHorizontalEdge =
          Math.min(Math.abs(pin.x - sheet.x), Math.abs(pin.x - (sheet.x + sheet.w))) <= Math.min(2.5, sheet.w * 0.4);
        if (nearHorizontalEdge) {
          const padX = Math.max(0.56, fontSize * 0.64);
          const padY = Math.max(0.16, fontSize * 0.18);
          const pw = Math.max(0.9, pinText.width) + padX * 2;
          const ph = Math.max(1.0, pinText.height) + padY * 2;
          const x0 = onRight ? pin.x - pw : pin.x;
          const y0 = pin.y - ph / 2;
          // KiCad draws sheet-pin input/output icons using the opposite
          // hierarchical-label shape: input pins point into the sheet and
          // output pins point out of it.
          const pinKind = (pin.kind || '').toLowerCase();
          const shapeKind =
            pinKind === 'input' ? 'output' : pinKind === 'output' ? 'input' : pin.kind;
          const pts = portShapePoints(shapeKind, x0, y0, pw, ph, onRight ? 'right' : 'left');
          const fillColor = mixColor(theme.sheetFill, theme.sheet, 0.16);
          if (pts) {
            const flat = pts.flatMap((p) => [p[0], p[1]]);
            content.poly(flat, true).fill({ color: fillColor, alpha: 1 });
            content.poly(flat, true).stroke({ width: 0.14, color: stroke, alpha: 0.95, join: 'round' });
          } else {
            content.roundRect(x0, y0, pw, ph, 0.4).fill({ color: fillColor, alpha: 1 });
            content.roundRect(x0, y0, pw, ph, 0.4).stroke({ width: 0.14, color: stroke, alpha: 0.95 });
          }
          pinText.position.set(x0 + pw / 2, y0 + ph / 2);
          texts.addChild(pinText);
        } else {
          // Fallback for pins placed on top/bottom edges.
          content.circle(pin.x, pin.y, 0.38).fill({ color: stroke });
          content.circle(pin.x, pin.y, 0.38).stroke({ width: 0.12, color: hexToNum(theme.paper), alpha: 0.8 });
          pinText.position.set(pin.x, pin.y + (pin.y >= sheet.y + sheet.h / 2 ? -1.05 : 1.05));
          texts.addChild(pinText);
        }
      }
    }

    // Symbols
    for (const sym of scene.symbols) {
      this.drawSchematicSymbol(
        content,
        texts,
        sym,
        theme,
        sym.dnp ? 0.55 : 1,
        this.lastState?.schematicAppearance,
        fields,
      );
    }

    // Labels
    for (const label of scene.labels) {
      if (label.hidden) continue;
      const isGlobal = label.kind === 'global';
      const isHier = label.kind === 'hierarchical';
      const color = isGlobal ? theme.globalLabel : isHier ? theme.hierarchicalLabel : theme.label;
      const rot = normalizeTextRotation(label.angle);
      const { ax, ay } = textAnchor(label.justify || '');
      const labelContainer = new Container();
      labelContainer.position.set(label.x, label.y);
      labelContainer.rotation = rot;
      const fontSize = label.fontSize || 1.27;
      const t = makeText(label.text, fontSize, color, {
        font: FONT_MONO,
        weight: isGlobal || isHier ? '600' : '500',
        ax,
        ay,
      });
      const w = Math.max(1.0, t.width) + 0.8;
      const h = Math.max(1.0, t.height) + 0.35;
      const bg = new Graphics();
      if (isGlobal || isHier) {
        // Ports (global/hierarchical labels): symmetric horizontal and vertical
        // padding around the text, with text centred inside the port shape so
        // letters clear the pointed ends and the first character never touches
        // the left edge.
        const padX = Math.max(0.72, fontSize * 0.86);
        const padY = Math.max(0.22, fontSize * 0.26);
        const pw = Math.max(1.0, t.width) + padX * 2;
        const ph = Math.max(1.0, t.height) + padY * 2;
        const x0 = ax === 1 ? -pw : ax === 0 ? 0 : -pw / 2;
        const y0 = ay === 1 ? -ph : ay === 0 ? 0 : -ph / 2;
        t.anchor.set(0.5, 0.5);
        t.position.set(x0 + pw / 2, y0 + ph / 2);
        // Subtle opaque tint (not a saturated fill): keeps the label text high
        // contrast on both dark and light schematic paper.
        const fillColor = mixColor(theme.paper, color, isGlobal ? 0.1 : 0.08);
        const anchorSide = ax === 1 ? 'right' : ax === 0 ? 'left' : 'center';
        const portPts = portShapePoints(label.shape, x0, y0, pw, ph, anchorSide);
        if (portPts) {
          const flat = portPts.flatMap((p) => [p[0], p[1]]);
          bg.poly(flat, true).fill({ color: fillColor, alpha: 1 });
          bg.poly(flat, true).stroke({ width: 0.16, color: hexToNum(color), alpha: 0.9, join: 'round' });
        } else {
          bg.roundRect(x0, y0, pw, ph, 0.4).fill({ color: fillColor, alpha: 1 });
          bg.roundRect(x0, y0, pw, ph, 0.4).stroke({ width: 0.16, color: hexToNum(color), alpha: 0.9 });
        }
        labelContainer.addChild(bg);
        this.labelHitBoxes.push({
          label,
          cx: label.x,
          cy: label.y,
          w: pw + 0.6,
          h: ph + 0.5,
          rot,
          ax,
          ay,
        });
      } else {
        this.labelHitBoxes.push({
          label,
          cx: label.x,
          cy: label.y,
          w: w + 0.6,
          h: h + 0.5,
          rot,
          ax,
          ay,
        });
      }
      labelContainer.addChild(t);
      texts.addChild(labelContainer);
    }

    // Schematic texts (notes)
    for (const tx of scene.texts) {
      if (tx.hidden || !tx.text) continue;
      const { ax, ay } = textAnchor(tx.justify || '');
      const t = makeText(tx.text, tx.fontSize || 1.27, theme.note, {
        ax,
        ay,
        rotation: normalizeTextRotation(tx.angle || 0),
      });
      t.position.set(tx.x, tx.y);
      texts.addChild(t);
    }

    const expandNet = (net: number | null, x0: number, y0: number, x1: number, y1: number) => {
      if (net == null) return;
      const b = this.netBBoxes.get(net);
      if (!b) {
        this.netBBoxes.set(net, [x0, y0, x1, y1]);
      } else {
        if (x0 < b[0]) b[0] = x0;
        if (y0 < b[1]) b[1] = y0;
        if (x1 > b[2]) b[2] = x1;
        if (y1 > b[3]) b[3] = y1;
      }
    };
    for (const wire of scene.wires) {
      if (wire.net == null) continue;
      for (const p of wire.points) expandNet(wire.net, p[0], p[1], p[0], p[1]);
    }
    for (const label of scene.labels) {
      if (label.net != null) expandNet(label.net, label.x, label.y, label.x, label.y);
    }
    for (const sym of scene.symbols) {
      if (sym.ref) {
        const b = sym.bbox;
        const cur = this.refBBoxes.get(sym.ref);
        if (!cur) {
          this.refBBoxes.set(sym.ref, [b.x, b.y, b.x + b.w, b.y + b.h]);
        } else {
          cur[0] = Math.min(cur[0], b.x);
          cur[1] = Math.min(cur[1], b.y);
          cur[2] = Math.max(cur[2], b.x + b.w);
          cur[3] = Math.max(cur[3], b.y + b.h);
        }
      }
      for (const pin of sym.pins) {
        if (pin.net == null) continue;
        expandNet(pin.net, pin.x, pin.y, pin.x, pin.y);
        expandNet(pin.net, sym.x, sym.y, sym.x, sym.y);
      }
    }
    for (const sh of scene.sheets) {
      for (const pin of sh.pins) {
        if (pin.net != null) expandNet(pin.net, pin.x, pin.y, pin.x, pin.y);
      }
    }

    // Shared drawing frame + title block (same layout as PDF export), drawn
    // above the sheet content so it stays legible.
    const layout = buildDrawingFrame(width, height, schematicFrameInfo(scene, this.lastState?.meta));
    const frameGfx = new Graphics();
    const frameTexts = new Container();
    const borderColor = hexToNum(theme.paperBorder);
    const paperColor = hexToNum(theme.paper);
    for (const rect of layout.rects) {
      if (rect.fillPaper) frameGfx.rect(rect.x, rect.y, rect.w, rect.h).fill({ color: paperColor });
      frameGfx
        .rect(rect.x, rect.y, rect.w, rect.h)
        .stroke({ width: rect.width, color: borderColor, alpha: rect.alpha });
    }
    for (const line of layout.lines) {
      frameGfx
        .moveTo(line.x1, line.y1)
        .lineTo(line.x2, line.y2)
        .stroke({ width: line.width, color: borderColor, alpha: line.alpha });
    }
    for (const item of layout.texts) {
      const color = item.role === 'title' ? theme.titleText : item.role === 'value' ? theme.text : theme.note;
      const t = makeText(item.text, item.size, color, {
        font: item.mono ? FONT_MONO : FONT_SANS,
        weight: item.bold ? '700' : '500',
        ax: item.ax,
        ay: 0.5,
      });
      if (item.maxWidth && t.width > item.maxWidth) {
        const k = item.maxWidth / Math.max(1e-5, t.width);
        t.scale.x *= k;
        t.scale.y *= k;
      }
      t.position.set(item.x, item.y);
      frameTexts.addChild(t);
    }
    root.addChild(frameGfx);
    root.addChild(frameTexts);
    return texts;
  }

  private makeSchematicField(sym: SchematicSymbol, field: SchematicSymbol['fields'][number], theme: CanvasPalette): Container {
    const color =
      field.name === 'Reference'
        ? theme.ref || theme.text
        : sym.power && field.name === 'Value'
          ? theme.power
          : field.name === 'Value'
            ? theme.value || theme.symbolField
            : theme.symbolField;
    const { ax, ay } = textAnchor(field.justify || '');
    // KiCad stores symbol field angles relative to the symbol orientation.
    const fieldAngle = (field.angle || 0) + (sym.angle || 0);
    const t = makeText(field.value, field.fontSize || 1.27, color, {
      font: FONT_MONO,
      weight: field.name === 'Reference' ? '600' : '400',
      ax,
      ay,
      rotation: normalizeTextRotation(fieldAngle),
    });
    t.position.set(field.x, field.y);
    return t;
  }

  private drawSchematicSymbol(
    content: Graphics,
    texts: Container,
    sym: SchematicSymbol,
    theme: CanvasPalette,
    dim = 1,
    appearance?: SchematicAppearance | null,
    fieldSink?: SchematicFieldEntry[],
  ): void {
    // shapes
    for (const sh of sym.shapes) {
      if (sh.type === 'polyline' && sh.points && sh.points.length) {
        const flat = sh.points.flatMap((p) => [p[0], p[1]]);
        const fillType = sh.fill || 'none';
        if (fillType !== 'none') {
          const fillColor = fillType === 'background' ? theme.symbolFill : theme.symbol;
          content.poly(flat, true).fill({ color: hexToNum(fillColor), alpha: fillType === 'background' ? 0.92 : 0.25 });
        }
        content.moveTo(sh.points[0][0], sh.points[0][1]);
        for (let i = 1; i < sh.points.length; i++) content.lineTo(sh.points[i][0], sh.points[i][1]);
        content.stroke({
          width: Math.max(0.17, sh.width || 0.18),
          color: hexToNum(theme.symbol),
          alpha: dim,
          cap: 'round',
          join: 'round',
        });
      } else if (sh.type === 'circle' && sh.x != null && sh.y != null) {
        if (sh.fill && sh.fill !== 'none') {
          content.circle(sh.x, sh.y, sh.radius || 0.1).fill({ color: hexToNum(theme.symbolFill), alpha: 0.9 });
        }
        content.circle(sh.x, sh.y, sh.radius || 0.1).stroke({
          width: Math.max(0.15, sh.width || 0.16),
          color: hexToNum(theme.symbol),
          alpha: dim,
        });
      } else if (sh.type === 'text' && sh.text && sh.x != null && sh.y != null) {
        const { ax, ay } = textAnchor(sh.justify || '');
        const t = makeText(sh.text, sh.fontSize || 1.27, theme.symbolField, {
          ax,
          ay,
          rotation: normalizeTextRotation(sh.angle || 0),
        });
        t.position.set(sh.x, sh.y);
        texts.addChild(t);
      }
    }

    // pins
    const pinFontSize = 1.0;
    const pinNumberSize = 0.9;
    // Follow KiCad's flags: the backend already folds the symbol-level
    // (pin_names hide) / (pin_numbers hide) into each pin's showName /
    // showNumber; the symbol-level flags are honoured too in case a pin
    // record lacks them.
    const symShowNames = sym.showPinNames !== false;
    const symShowNumbers = sym.showPinNumbers !== false;
    const pinColor = hexToNum(theme.pin);
    for (const pin of sym.pins) {
      if (pin.hidden) continue;
      content.moveTo(pin.x, pin.y).lineTo(pin.ex, pin.ey);
      content.stroke({ width: 0.16, color: pinColor, alpha: dim, cap: 'round' });
      if (pin.net == null) {
        content.circle(pin.x, pin.y, 0.16).fill({ color: pinColor, alpha: dim * 0.85 });
      }
      if (pin.shape && pin.shape !== 'line') {
        drawPinShape(content, pin, pinColor, dim);
      }
      const showName = symShowNames && pin.showName !== false && !!pin.name && pin.name !== '~';
      const showNumber = symShowNumbers && pin.showNumber !== false && !!pin.number;
      // Shared with the library preview: vertical pins get texts rotated to
      // read bottom-to-top; names inside (offset > 0) or outside the body.
      const layout = pinTextLayout(pin, sym.pinNameOffset);
      if (showName) {
        const p = layout.name;
        const nt = makeText(pin.name, pinFontSize, theme.pinText, {
          font: FONT_MONO,
          weight: '400',
          ax: p.ax,
          ay: p.ay,
          rotation: p.rotation,
        });
        nt.position.set(p.x, p.y);
        texts.addChild(nt);
      }
      if (showNumber) {
        const p = layout.number;
        const num = makeText(pin.number, pinNumberSize, theme.pinText, {
          font: FONT_MONO,
          weight: '400',
          ax: p.ax,
          ay: p.ay,
          rotation: p.rotation,
        });
        num.position.set(p.x, p.y);
        texts.addChild(num);
      }
    }

    // Fields (all component properties, controlled by per-field visibility).
    const componentSymbol = isComponentSymbol(sym);
    sym.fields.forEach((field, fieldIndex) => {
      if (!field.value) return;
      // Power symbols/flags show their Value (net name), never #PWR/#FLG references.
      if (field.name === 'Reference' && !componentSymbol) return;
      if (fieldSink) {
        // Base sheet: created lazily / toggled by applySchematicFieldVisibility.
        fieldSink.push({ sym, fieldIndex, node: null });
        return;
      }
      if (!isSchematicFieldVisible(field, appearance)) return;
      texts.addChild(this.makeSchematicField(sym, field, theme));
    });

    if (sym.dnp) {
      const b = sym.bbox;
      content
        .moveTo(b.x, b.y)
        .lineTo(b.x + b.w, b.y + b.h)
        .moveTo(b.x + b.w, b.y)
        .lineTo(b.x, b.y + b.h)
        .stroke({ width: 0.32, color: hexToNum(this.lastState?.theme.selection || '#ff6b6b'), alpha: 0.85 });
    }
  }

  /** Schematic component selection layer (focus redraw + outline). */
  private applySchematicSelection(): void {
    if (!this.scene || this.scene.kind !== 'schematic' || !this.lastState) return;
    const scene = this.scene;
    const state = this.lastState;
    const theme = state.theme;
    this.clearRoot(this.selectionRoot);
    const refs = selectedRefSet(state);
    if (!refs.size) return;
    const overlay = new Graphics();
    const overlayTexts = new Container();
    this.selectionRoot.addChild(overlay, overlayTexts);
    const hasHighlight = state.highlighted.some((h) => h.schId != null);
    const selectedSymbols = scene.symbols.filter((sym) => sym.ref && refs.has(sym.ref));
    // Component focus (BOM/probe): redraw selected symbols bright above the
    // dim veil so everything else is dimmed while the parts stay readable.
    if (!hasHighlight) {
      for (const sym of selectedSymbols) {
        this.drawSchematicSymbol(overlay, overlayTexts, sym, theme, 1, state.schematicAppearance);
      }
    }
    // Selection outline around symbols matching selected refs.
    const color = hexToNum(theme.selection);
    for (const sym of selectedSymbols) {
      const b = sym.bbox;
      const pad = 0.8;
      overlay
        .roundRect(b.x - pad, b.y - pad, b.w + 2 * pad, b.h + 2 * pad, 1.0)
        .stroke({ width: 0.06, color, alpha: 1 });
    }
    this.addPinMark();
  }

  /** Schematic net-highlight layer. */
  private applySchematicHighlight(): void {
    if (!this.scene || this.scene.kind !== 'schematic' || !this.lastState) return;
    const scene = this.scene;
    const state = this.lastState;
    const theme = state.theme;
    this.clearRoot(this.highlightRoot);
    const highlightMap = new Map<number, string>();
    for (const h of state.highlighted) {
      if (h.schId != null) highlightMap.set(h.schId, h.hex);
    }
    const hasHighlight = highlightMap.size > 0;
    if (!hasHighlight) return;
    const overlay = new Graphics();
    const overlayTexts = new Container();
    this.highlightRoot.addChild(overlay, overlayTexts);

    if (hasHighlight) {
      const hl = (netId: number | null | undefined): string | null =>
        netId != null ? highlightMap.get(netId) ?? null : null;
      const edgeWidth = theme.mode === 'light' ? 0.055 : 0.035;

      // Wires: opaque two-tone stroke (outer outline + solid core). Overlaps
      // at corners stay clean because nothing is alpha-blended per segment.
      // In light theme the outline is darker and the core lighter for contrast
      // against light schematic paper.
      for (const wire of scene.wires) {
        const colorHex = hl(wire.net);
        if (!colorHex || wire.points.length < 2) continue;
        const color = hexToNum(highlightFillHex(colorHex, theme.mode));
        const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
        const baseW = wire.width > 0 ? wire.width : 0.2;
        overlay.moveTo(wire.points[0][0], wire.points[0][1]);
        for (let i = 1; i < wire.points.length; i++) overlay.lineTo(wire.points[i][0], wire.points[i][1]);
        overlay.stroke({ width: baseW + 0.2, color: bright, alpha: 1, cap: 'round', join: 'round' });
        overlay.moveTo(wire.points[0][0], wire.points[0][1]);
        for (let i = 1; i < wire.points.length; i++) overlay.lineTo(wire.points[i][0], wire.points[i][1]);
        overlay.stroke({ width: Math.max(0.12, baseW), color, alpha: 1, cap: 'round', join: 'round' });
      }

      // Junctions
      for (const j of scene.junctions) {
        const colorHex = hl(j.net);
        if (!colorHex) continue;
        const color = hexToNum(highlightFillHex(colorHex, theme.mode));
        const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
        const r = j.diameter > 0 ? j.diameter / 2 : 0.48;
        overlay.circle(j.x, j.y, r).fill({ color, alpha: 1 });
        overlay.circle(j.x, j.y, r + 0.03).stroke({ width: edgeWidth, color: bright, alpha: 1 });
      }

      // Labels
      for (const label of scene.labels) {
        if (label.hidden) continue;
        const colorHex = hl(label.net);
        if (!colorHex) continue;
        const color = hexToNum(colorHex);
        const rot = normalizeTextRotation(label.angle);
        const { ax, ay } = textAnchor(label.justify || '');
        const c = new Container();
        c.position.set(label.x, label.y);
        c.rotation = rot;
        const fontSize = label.fontSize || 1.27;
        const isPort = label.kind === 'global' || label.kind === 'hierarchical';
        const t = makeText(label.text, fontSize, theme.text, {
          font: FONT_MONO,
          weight: '700',
          ax,
          ay,
        });
        let pw = Math.max(1.0, t.width) + 0.9;
        let ph = Math.max(1.0, t.height) + 0.45;
        if (isPort) {
          const padX = Math.max(0.72, fontSize * 0.86);
          const padY = Math.max(0.22, fontSize * 0.26);
          pw = Math.max(1.0, t.width) + padX * 2;
          ph = Math.max(1.0, t.height) + padY * 2;
          t.anchor.set(0.5, 0.5);
        }
        const x0 = ax === 1 ? -pw : ax === 0 ? 0 : -pw / 2;
        const y0 = ay === 1 ? -ph : ay === 0 ? 0 : -ph / 2;
        if (isPort) t.position.set(x0 + pw / 2, y0 + ph / 2);
        const bg = new Graphics();
        const fillColor = mixColor(theme.paper, colorHex, theme.mode === 'light' ? 0.15 : 0.24);
        const outlineColor =
          theme.mode === 'light' ? hexToNum(highlightEdgeHex(colorHex, theme.mode)) : color;
        const anchorSide = ax === 1 ? 'right' : ax === 0 ? 'left' : 'center';
        const portPts = isPort ? portShapePoints(label.shape, x0, y0, pw, ph, anchorSide) : null;
        if (portPts) {
          const flat = portPts.flatMap((p) => [p[0], p[1]]);
          bg.poly(flat, true).fill({ color: fillColor, alpha: 1 });
          bg.poly(flat, true).stroke({ width: theme.mode === 'light' ? 0.055 : 0.045, color: outlineColor, alpha: 1, join: 'round' });
        } else {
          bg.roundRect(x0, y0, pw, ph, 0.4).fill({ color: fillColor, alpha: 1 });
          bg.roundRect(x0, y0, pw, ph, 0.4).stroke({ width: theme.mode === 'light' ? 0.055 : 0.045, color: outlineColor, alpha: 1 });
        }
        c.addChild(bg);
        c.addChild(t);
        overlayTexts.addChild(c);
      }

      // Symbol pins and sheet pins
      for (const sym of scene.symbols) {
        for (const pin of sym.pins) {
          const colorHex = hl(pin.net);
          if (!colorHex) continue;
          const color = hexToNum(highlightFillHex(colorHex, theme.mode));
          const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
          if (!pin.hidden) {
            overlay.moveTo(pin.x, pin.y).lineTo(pin.ex, pin.ey);
            overlay.stroke({ width: 0.26, color: bright, alpha: 1, cap: 'round' });
            overlay.moveTo(pin.x, pin.y).lineTo(pin.ex, pin.ey);
            overlay.stroke({ width: 0.12, color, alpha: 1, cap: 'round' });
          }
          overlay.circle(pin.x, pin.y, 0.3).fill({ color, alpha: 1 });
          overlay.circle(pin.x, pin.y, 0.44).stroke({ width: edgeWidth, color: bright, alpha: 1 });
        }
      }
      for (const sheet of scene.sheets) {
        for (const pin of sheet.pins) {
          const colorHex = hl(pin.net);
          if (!colorHex) continue;
          const color = hexToNum(highlightFillHex(colorHex, theme.mode));
          const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
          overlay.circle(pin.x, pin.y, 0.46).fill({ color, alpha: 1 });
          overlay.circle(pin.x, pin.y, 0.66).stroke({ width: edgeWidth, color: bright, alpha: 1 });
        }
      }
    }
  }

  // --- PCB rendering -------------------------------------------------
  private layerItems(tech: string): PcbLayerItems {
    let items = this.pcbByLayer.get(tech);
    if (!items) {
      items = { tracks: [], arcs: [], zones: [], graphics: [], texts: [], pads: [], vias: [] };
      this.pcbByLayer.set(tech, items);
    }
    return items;
  }

  /** Tile index for an item bbox, or -1 when it belongs in the uncullable bucket. */
  private tileOf(minx: number, miny: number, maxx: number, maxy: number): number {
    const grid = this.tileGrid;
    if (!grid) return -1;
    if (maxx - minx > grid.tw || maxy - miny > grid.th) return -1;
    const cx = (minx + maxx) / 2;
    const cy = (miny + maxy) / 2;
    const ix = clamp(Math.floor((cx - grid.minx) / grid.tw), 0, grid.n - 1);
    const iy = clamp(Math.floor((cy - grid.miny) / grid.th), 0, grid.n - 1);
    return iy * grid.n + ix;
  }

  private buildPcbBase(scene: PcbScene): void {
    const theme = this.lastState?.theme;
    const appearance = this.lastState?.pcbAppearance;
    if (!theme || !appearance) return;
    this.pcbLayerByTech.clear();
    this.copperLayersTopDown = scene.layers
      .filter((l) => l.group === 'copper')
      .sort((a, b) => b.order - a.order)
      .map((l) => l.technicalName);
    for (const l of scene.layers) {
      this.pcbLayerByTech.set(l.technicalName, { order: l.order, group: l.group, color: l.color, name: l.name });
    }
    const stackupNames: string[] = [];
    for (const item of scene.stackup ?? []) {
      const name = typeof item.name === 'string' ? item.name : '';
      if (name && this.pcbLayerByTech.has(name) && !stackupNames.includes(name)) {
        stackupNames.push(name);
      }
    }
    this.stackupOrderTopDown = stackupNames;

    // Tile grid over the board extent for static-geometry culling.
    const ext = scene.extent;
    const ew = Math.max(1, ext.w);
    const eh = Math.max(1, ext.h);
    this.tileGrid = {
      minx: ext.x,
      miny: ext.y,
      tw: ew / PCB_TILE_GRID,
      th: eh / PCB_TILE_GRID,
      n: PCB_TILE_GRID,
    };

    // Pad lookup for footprint selection/bboxes and hit tests.
    for (const pad of scene.pads) {
      if (!pad.ref) continue;
      const arr = this.padsByFootprint.get(pad.ref) || [];
      arr.push(pad);
      this.padsByFootprint.set(pad.ref, arr);
    }
    // Zone bounding boxes.
    for (const z of scene.zones) {
      let minx = Infinity;
      let miny = Infinity;
      let maxx = -Infinity;
      let maxy = -Infinity;
      for (const [x, y] of z.points) {
        if (x < minx) minx = x;
        if (y < miny) miny = y;
        if (x > maxx) maxx = x;
        if (y > maxy) maxy = y;
      }
      this.zoneBBoxes.set(z.id, [minx, miny, maxx, maxy]);
    }
    // Vias are drawn on their explicitly listed copper layers.
    const copperSet = new Set(this.copperLayersTopDown);
    for (const v of scene.vias) {
      const names = v.layers.filter((n) => copperSet.has(n));
      this.viaLayers.set(v.id, names.length ? names : ['F.Cu', 'B.Cu'].filter((n) => copperSet.has(n)));
    }

    // Bucket every item by layer once; per-layer builds never scan the board.
    for (const tr of scene.tracks) this.layerItems(tr.layer).tracks.push(tr);
    for (const arc of scene.arcs) this.layerItems(arc.layer).arcs.push(arc);
    for (const z of scene.zones) this.layerItems(z.layer).zones.push(z);
    for (const gr of scene.graphics) this.layerItems(gr.layer).graphics.push(gr);
    for (const tx of scene.texts) this.layerItems(tx.layer).texts.push(tx);
    for (const pad of scene.pads) for (const l of pad.layers) this.layerItems(l).pads.push(pad);
    for (const v of scene.vias) for (const l of this.viaLayers.get(v.id) || []) this.layerItems(l).vias.push(v);

    // Spatial indexes for hit testing, snapping and label candidates.
    const gx0 = ext.x - 5;
    const gy0 = ext.y - 5;
    const gx1 = ext.x + ext.w + 5;
    const gy1 = ext.y + ext.h + 5;
    const mkGrid = (count: number) =>
      new SpatialGrid(gx0, gy0, gx1, gy1, SpatialGrid.cellSizeFor(gx1 - gx0, gy1 - gy0, count));
    this.padGrid = mkGrid(scene.pads.length);
    scene.pads.forEach((pad, i) => {
      const r = padRadius(pad);
      this.padGrid!.insert(i, pad.x - r, pad.y - r, pad.x + r, pad.y + r);
    });
    this.viaGrid = mkGrid(scene.vias.length);
    scene.vias.forEach((v, i) => {
      const r = v.size / 2;
      this.viaGrid!.insert(i, v.x - r, v.y - r, v.x + r, v.y + r);
    });
    this.trackGrid = mkGrid(scene.tracks.length);
    scene.tracks.forEach((tr, i) => {
      const hw = tr.width / 2;
      this.trackGrid!.insert(
        i,
        Math.min(tr.start[0], tr.end[0]) - hw,
        Math.min(tr.start[1], tr.end[1]) - hw,
        Math.max(tr.start[0], tr.end[0]) + hw,
        Math.max(tr.start[1], tr.end[1]) + hw,
      );
    });
    this.arcGrid = mkGrid(scene.arcs.length);
    scene.arcs.forEach((arc, i) => {
      if (!arc.points.length) return;
      const bb = pointsBBox(arc.points);
      const hw = arc.width / 2;
      this.arcGrid!.insert(i, bb[0] - hw, bb[1] - hw, bb[2] + hw, bb[3] + hw);
    });
    this.textGrid = mkGrid(scene.texts.length);
    scene.texts.forEach((tx, i) => {
      if (!tx.text) return;
      const r = pcbTextRadius(tx);
      this.textGrid!.insert(i, tx.x - r, tx.y - r, tx.x + r, tx.y + r);
    });

    // Precompute selection/fit/label indexes once per scene build.
    for (const fp of scene.footprints) {
      if (fp.ref && !this.footprintByRef.has(fp.ref)) this.footprintByRef.set(fp.ref, fp);
    }
    const pushTo = <T,>(map: Map<number, T[]>, net: number | null, item: T) => {
      if (net == null) return;
      const arr = map.get(net);
      if (arr) arr.push(item);
      else map.set(net, [item]);
    };
    const expandNet = (net: number | null, x0: number, y0: number, x1: number, y1: number) => {
      if (net == null) return;
      const b = this.netBBoxes.get(net);
      if (!b) {
        this.netBBoxes.set(net, [x0, y0, x1, y1]);
      } else {
        if (x0 < b[0]) b[0] = x0;
        if (y0 < b[1]) b[1] = y0;
        if (x1 > b[2]) b[2] = x1;
        if (y1 > b[3]) b[3] = y1;
      }
    };
    for (const tr of scene.tracks) {
      pushTo(this.tracksByNet, tr.net, tr);
      const sx = tr.start[0];
      const sy = tr.start[1];
      const ex = tr.end[0];
      const ey = tr.end[1];
      expandNet(tr.net, Math.min(sx, ex), Math.min(sy, ey), Math.max(sx, ex), Math.max(sy, ey));
    }
    for (const arc of scene.arcs) {
      pushTo(this.arcsByNet, arc.net, arc);
      if (arc.points.length) {
        const bb = pointsBBox(arc.points);
        expandNet(arc.net, bb[0], bb[1], bb[2], bb[3]);
      }
    }
    for (const v of scene.vias) {
      pushTo(this.viasByNet, v.net, v);
      expandNet(v.net, v.x, v.y, v.x, v.y);
    }
    for (const pad of scene.pads) {
      pushTo(this.padsByNet, pad.net, pad);
      expandNet(pad.net, pad.x - pad.w / 2, pad.y - pad.h / 2, pad.x + pad.w / 2, pad.y + pad.h / 2);
    }
    for (const z of scene.zones) if (!z.keepout) pushTo(this.zonesByNet, z.net, z);
    for (const gr of scene.graphics) {
      const key = gr.footprint;
      if (!key) continue;
      const arr = this.graphicsByFootprint.get(key);
      if (arr) arr.push(gr);
      else this.graphicsByFootprint.set(key, [gr]);
    }
    for (const tx of scene.texts) {
      const key = tx.footprint;
      if (!key) continue;
      const arr = this.textsByFootprint.get(key);
      if (arr) arr.push(tx);
      else this.textsByFootprint.set(key, [tx]);
    }
    for (const [ref, pads] of this.padsByFootprint) {
      let minx = Infinity;
      let miny = Infinity;
      let maxx = -Infinity;
      let maxy = -Infinity;
      for (const p of pads) {
        const r = Math.max(p.w, p.h) / 2 + 1.5;
        minx = Math.min(minx, p.x - r);
        miny = Math.min(miny, p.y - r);
        maxx = Math.max(maxx, p.x + r);
        maxy = Math.max(maxy, p.y + r);
      }
      if (minx !== Infinity) this.refBBoxes.set(ref, [minx, miny, maxx, maxy]);
    }
    for (const fp of scene.footprints) {
      if (fp.ref && !this.refBBoxes.has(fp.ref)) {
        this.refBBoxes.set(fp.ref, [fp.x - 3, fp.y - 3, fp.x + 3, fp.y + 3]);
      }
    }

    // Board substrate fill.
    const substrate = new Graphics();
    const subColor = hexToNum(theme.substrate);
    for (let i = 0; i < scene.boardOutline.length; i++) {
      const loop = scene.boardOutline[i];
      if (loop.length < 3) continue;
      const flat = loop.flatMap((p) => [p[0], p[1]]);
      substrate.poly(flat, true).fill({ color: subColor, alpha: 1 });
      if (i === 0) {
        substrate.poly(flat, true).stroke({ width: 0.16, color: hexToNum(theme.boardEdge), alpha: 0.45 });
      }
    }
    this.baseRoot.addChild(substrate);

    // Build layer containers lazily but create container shells in order.
    for (const layer of scene.layers) {
      const container = new Container();
      const kinds = {} as Record<TileKind, Container>;
      const tiles = {} as Record<TileKind, Map<number, Graphics>>;
      for (const k of TILE_KINDS) {
        kinds[k] = new Container();
        tiles[k] = new Map();
      }
      const texts = new Container();
      const textGroups: Record<string, Container> = {
        reference: new Container(),
        value: new Container(),
        footprint: new Container(),
        other: new Container(),
        hidden: new Container(),
      };
      for (const g of Object.values(textGroups)) texts.addChild(g);
      container.addChild(
        kinds.zones,
        kinds.tracks,
        kinds.vias,
        kinds.detailVias,
        kinds.pads,
        kinds.detailPads,
        kinds.graphics,
        texts,
      );
      container.visible = false;
      this.baseRoot.addChild(container);
      this.layerNodes.set(layer.technicalName, {
        container,
        ...kinds,
        tiles,
        tileList: [],
        texts,
        textGroups,
        textItems: [],
        detailViaMin: Infinity,
        detailPadMin: Infinity,
        builtColor: '',
        builtZoneMode: '',
        builtFilters: '',
        builtTexts: false,
      });
    }
    this.trackLabelsRoot = new Container();
    this.worldTrackLabels.addChild(this.trackLabelsRoot);
    this.applyPcbAppearance(scene, appearance, theme);
  }

  private layerOrderFor(tech: string, activeSide: 'top' | 'bottom'): number {
    const info = this.pcbLayerByTech.get(tech);
    const base = info?.order ?? 80;
    const stack = this.stackupOrderTopDown;
    if (stack.length) {
      const idx = stack.indexOf(tech);
      if (idx >= 0) {
        // Stackup runs from top surface to bottom surface. Draw bottom-most
        // first (lower order) and top-most last (higher order), reversing the
        // whole stack when the board is flipped to the bottom view.
        const rank = activeSide === 'top' ? stack.length - idx : idx + 1;
        return 1000 + rank * 10;
      }
      // Board edge / margin stays visible above the stack.
      if (tech === 'Edge.Cuts' || tech === 'Margin') return 5000 + base;
      // Side-specific non-stackup annotations (Fab, Courtyard, etc.) stay on
      // their own side of the board when viewed and swap with the flip.
      const isFront = tech.startsWith('F.');
      const isBack = tech.startsWith('B.');
      if (isFront || isBack) {
        const sameSide = activeSide === 'top' ? isFront : isBack;
        return sameSide ? 3000 + base : 500 + base;
      }
      return 2500 + base;
    }
    // Fallback when no stackup definition exists.
    if (activeSide === 'top') return base;
    // Bottom view: swap copper order and mirror technical layer stacking.
    if (tech === 'F.Cu') return 10;
    if (tech === 'B.Cu') return 60;
    if (tech.startsWith('In') && tech.endsWith('.Cu')) return 68 - base;
    if (tech.startsWith('B.')) {
      const counterpart = 'F.' + tech.slice(2);
      return this.pcbLayerByTech.get(counterpart)?.order ?? base + 50;
    }
    if (tech.startsWith('F.')) {
      const counterpart = 'B.' + tech.slice(2);
      return this.pcbLayerByTech.get(counterpart)?.order ?? base - 50;
    }
    if (tech === 'Edge.Cuts') return 100;
    return base;
  }

  private effectiveLayerOrder(tech: string, appearance?: PcbAppearance | null): number {
    const app = appearance ?? this.lastState?.pcbAppearance ?? this.pcbAppearance;
    // A layer explicitly clicked in the layer panel is rendered on top.
    if (app?.activeLayer === tech) return 100000;
    return this.layerOrderFor(tech, app?.activeSide ?? 'top');
  }

  private applyPcbAppearance(scene: PcbScene, appearance: PcbAppearance, theme: CanvasPalette): boolean {
    this.pcbAppearance = appearance;
    const baseSig = this.pcbAppearanceBaseSig(appearance);
    if (baseSig === this.pcbAppearanceSig) return false;
    this.pcbAppearanceSig = baseSig;
    const activeSide = appearance.activeSide;
    const layerSig = scene.layers
      .map((l) => l.technicalName + ':' + this.effectiveLayerOrder(l.technicalName, appearance))
      .join('|');
    if (layerSig !== this.builtLayerOrderSig) {
      this.builtLayerOrderSig = layerSig;
      // Reorder children by computed order.
      const ordered = [...scene.layers].sort(
        (a, b) =>
          this.effectiveLayerOrder(a.technicalName, appearance) -
          this.effectiveLayerOrder(b.technicalName, appearance),
      );
      for (const l of ordered) {
        const node = this.layerNodes.get(l.technicalName);
        if (node) this.baseRoot.addChild(node.container);
      }
    }
    const filterSig = JSON.stringify(appearance.filters);
    this.textFilterSig = filterSig;

    for (const layer of scene.layers) {
      const tech = layer.technicalName;
      const node = this.layerNodes.get(tech);
      if (!node) continue;
      const ls = appearance.layerStates[tech] ?? { visible: layer.visible, color: layer.color, opacity: layer.opacity };
      const isVisible = ls.visible;
      node.container.visible = isVisible;
      if (!isVisible) continue;
      const opposite = (activeSide === 'top' && tech.startsWith('B.')) || (activeSide === 'bottom' && tech.startsWith('F.'));
      const hcMul = appearance.highContrast && opposite ? 0.28 : 1;
      // A layer focused in the layer panel: dim every other layer (board
      // outline stays as a reference) by the toolbar's dim strength.
      const focusMul =
        appearance.activeLayer && tech !== appearance.activeLayer && tech !== 'Edge.Cuts'
          ? Math.max(0.06, 1 - clamp(this.lastState?.dimStrength ?? 0.66, 0, 0.95))
          : 1;
      node.container.alpha = clamp(ls.opacity, 0, 1) * hcMul * focusMul;
      node.zones.visible = appearance.zoneMode !== 'hidden';
      node.zones.alpha = appearance.zoneMode === 'outline' ? Math.max(0.65, appearance.objectOpacity.zones) : appearance.objectOpacity.zones;
      node.tracks.alpha = appearance.objectOpacity.tracks;
      node.vias.alpha = appearance.objectOpacity.vias;
      node.detailVias.alpha = appearance.objectOpacity.vias;
      node.pads.alpha = appearance.objectOpacity.pads;
      node.detailPads.alpha = appearance.objectOpacity.pads;
      node.graphics.alpha = 1;

      const filterSig = this.textFilterSig;
      const geometryChanged =
        node.builtColor !== ls.color || node.builtZoneMode !== appearance.zoneMode;
      if (geometryChanged) {
        this.buildPcbLayerGeometry(scene, layer.technicalName, ls, appearance, theme, node);
        node.builtColor = ls.color;
        node.builtZoneMode = appearance.zoneMode;
      }
      if (!node.builtTexts || geometryChanged) {
        this.buildPcbLayerTexts(scene, layer.technicalName, ls, appearance, theme, node);
        node.builtTexts = true;
        node.builtFilters = filterSig;
      }
      // Apply text filters.
      node.textGroups.reference.visible = appearance.filters.references;
      node.textGroups.value.visible = appearance.filters.values;
      node.textGroups.footprint.visible = appearance.filters.footprintText;
      node.textGroups.other.visible = true;
      node.textGroups.hidden.visible = appearance.filters.hiddenText;
    }
    this.lastLodScale = this.camera.scale;
    this.applyFeatureLod();
    this.applyCulling(true);
    return true;
  }

  private buildPcbLayerGeometry(
    _scene: PcbScene,
    tech: string,
    ls: LayerState,
    appearance: PcbAppearance,
    theme: CanvasPalette,
    node: PcbLayerNode,
  ): void {
    const scene = _scene;
    const items = this.pcbByLayer.get(tech) ?? {
      tracks: [],
      arcs: [],
      zones: [],
      graphics: [],
      texts: [],
      pads: [],
      vias: [],
    };
    // Drop previous tiles.
    for (const k of TILE_KINDS) {
      for (const g of node.tiles[k].values()) {
        try {
          g.destroy();
        } catch {}
      }
      node.tiles[k].clear();
      node[k].removeChildren();
    }
    node.tileList = [];
    node.detailViaMin = Infinity;
    node.detailPadMin = Infinity;
    const colorNum = hexToNum(ls.color);
    // Content bounds per (kind, tile) for exact culling tests.
    const bounds = new Map<Graphics, BBox>();
    const gfxTile = (kind: TileKind, tile: number, minx: number, miny: number, maxx: number, maxy: number): Graphics => {
      let g = node.tiles[kind].get(tile);
      if (!g) {
        g = new Graphics();
        node.tiles[kind].set(tile, g);
        node[kind].addChild(g);
        if (tile >= 0) bounds.set(g, [minx, miny, maxx, maxy]);
      } else if (tile >= 0) {
        const bb = bounds.get(g)!;
        if (minx < bb[0]) bb[0] = minx;
        if (miny < bb[1]) bb[1] = miny;
        if (maxx > bb[2]) bb[2] = maxx;
        if (maxy > bb[3]) bb[3] = maxy;
      }
      return g;
    };
    const gfx = (kind: TileKind, minx: number, miny: number, maxx: number, maxy: number): Graphics =>
      gfxTile(kind, this.tileOf(minx, miny, maxx, maxy), minx, miny, maxx, maxy);

    // Zones (filled or outline). Keepouts are rule areas: outline + light
    // diagonal hatch in either mode, never drawn as copper.
    if (appearance.zoneMode !== 'hidden') {
      for (const z of items.zones) {
        if (z.points.length < 3) continue;
        const bb = this.zoneBBoxes.get(z.id) ?? pointsBBox(z.points);
        const target = gfx('zones', bb[0], bb[1], bb[2], bb[3]);
        if (z.keepout) {
          const outline = { width: 0.06, color: colorNum, alpha: 1, join: 'round' as const };
          target.poly(z.points.flatMap((p) => [p[0], p[1]]), true).stroke(outline);
          const diag = Math.hypot(bb[2] - bb[0], bb[3] - bb[1]);
          const spacing = clamp(diag / 60, 0.4, 2.5);
          const segs = hatchPolygon(z.points, spacing, z.holes ?? []);
          if (segs.length) {
            for (const [x0, y0, x1, y1] of segs) target.moveTo(x0, y0).lineTo(x1, y1);
            target.stroke({ width: 0.04, color: colorNum, alpha: 0.45, cap: 'butt' });
          }
          continue;
        }
        if (appearance.zoneMode === 'outline') {
          // Draw the clean outer/hole boundaries of the actual filled copper
          // (same geometry as the filled view), so clearances around pads and
          // tracks are visible without KiCad's fracture-slit artifacts.
          // Teardrops are generated pad/track fillets; their outlines are noisy
          // at zoom and only meaningful when the copper is actually filled.
          if (z.teardrop) continue;
          const stroke = { width: 0.05, color: colorNum, alpha: 1, join: 'round' as const };
          target.poly(z.points.flatMap((p) => [p[0], p[1]]), true).stroke(stroke);
          if (z.holes?.length) {
            for (const hole of z.holes) {
              if (hole.length < 3) continue;
              target.poly(hole.flatMap((p) => [p[0], p[1]]), true).stroke(stroke);
            }
          }
        } else {
          if (z.outlineOnly) continue;
          target.poly(z.points.flatMap((p) => [p[0], p[1]]), true).fill({ color: colorNum, alpha: 1 });
          // Cut true holes (extracted from KiCad's fractured fill polygon)
          // instead of drawing fracture slits as seams.
          if (z.holes?.length) {
            for (const hole of z.holes) {
              if (hole.length < 3) continue;
              target.poly(hole.flatMap((p) => [p[0], p[1]]), true).cut();
            }
          }
        }
      }
    }

    // Tracks grouped by (tile, width) for batching.
    const groups = new Map<string, { tile: number; width: number; items: PcbTrack[]; bb: BBox }>();
    for (const tr of items.tracks) {
      if (tr.net == null && tr.width <= 0) continue;
      const hw = Math.max(0.05, tr.width) / 2;
      const minx = Math.min(tr.start[0], tr.end[0]) - hw;
      const miny = Math.min(tr.start[1], tr.end[1]) - hw;
      const maxx = Math.max(tr.start[0], tr.end[0]) + hw;
      const maxy = Math.max(tr.start[1], tr.end[1]) + hw;
      const tile = this.tileOf(minx, miny, maxx, maxy);
      const key = `${tile}|${tr.width.toFixed(3)}`;
      let g = groups.get(key);
      if (!g) {
        g = { tile, width: Math.max(0.05, tr.width), items: [], bb: [minx, miny, maxx, maxy] };
        groups.set(key, g);
      } else {
        if (minx < g.bb[0]) g.bb[0] = minx;
        if (miny < g.bb[1]) g.bb[1] = miny;
        if (maxx > g.bb[2]) g.bb[2] = maxx;
        if (maxy > g.bb[3]) g.bb[3] = maxy;
      }
      g.items.push(tr);
    }
    for (const g of groups.values()) {
      // Chain connected same-width segments into continuous polylines so
      // corners use a single round join instead of overlapping round caps.
      // This keeps translucent layers clean at bends and branches.
      const target = gfxTile('tracks', g.tile, g.bb[0], g.bb[1], g.bb[2], g.bb[3]);
      const chains = buildTrackChains(g.items);
      for (const chain of chains) {
        if (!chain.length) continue;
        target.moveTo(chain[0][0], chain[0][1]);
        for (let i = 1; i < chain.length; i++) target.lineTo(chain[i][0], chain[i][1]);
      }
      target.stroke({ width: g.width, color: colorNum, alpha: 1, cap: 'round', join: 'round' });
    }
    for (const arc of items.arcs) {
      if (arc.points.length < 2) continue;
      const bb = pointsBBox(arc.points);
      const hw = Math.max(0.05, arc.width) / 2;
      const target = gfx('tracks', bb[0] - hw, bb[1] - hw, bb[2] + hw, bb[3] + hw);
      target.moveTo(arc.points[0][0], arc.points[0][1]);
      for (let i = 1; i < arc.points.length; i++) target.lineTo(arc.points[i][0], arc.points[i][1]);
      target.stroke({ width: Math.max(0.05, arc.width), color: colorNum, alpha: 1, cap: 'round', join: 'round' });
    }

    // Vias that span this layer.
    const holeColor = hexToNum(theme.canvasBg);
    for (const v of items.vias) {
      const r = v.size / 2;
      const dr = Math.max(0.03, v.drill / 2);
      const tiny = v.size < 0.45;
      if (tiny && v.size < node.detailViaMin) node.detailViaMin = v.size;
      const target = gfx(tiny ? 'detailVias' : 'vias', v.x - r, v.y - r, v.x + r, v.y + r);
      target.poly(circleFlat(v.x, v.y, r, 16), true).fill({ color: colorNum, alpha: 1 });
      if (dr > 0.02) target.poly(circleFlat(v.x, v.y, dr, 12), true).fill({ color: holeColor, alpha: 1 });
    }

    // Pads on this layer.
    for (const pad of items.pads) {
      const padMin = Math.min(pad.w, pad.h);
      const tiny = padMin < 0.35 && !pad.polygons?.length;
      if (tiny && padMin < node.detailPadMin) node.detailPadMin = padMin;
      const pr = padRadius(pad);
      const target = gfx(tiny ? 'detailPads' : 'pads', pad.x - pr, pad.y - pr, pad.x + pr, pad.y + pr);
      if (isCirclePad(pad)) {
        const r = Math.max(pad.w, pad.h) / 2;
        target.poly(circleFlat(pad.x, pad.y, r, 16), true).fill({ color: colorNum, alpha: 1 });
      } else {
        for (const pts of padWorldFillPolys(pad)) target.poly(pts, true).fill({ color: colorNum, alpha: 1 });
      }
      drawPadDrill(target, pad, holeColor);
    }

    // Graphics, footprint lines and silkscreen shapes, batched by (tile, width).
    const graphicStrokeGroups = new Map<string, { width: number; target: Graphics; items: PcbGraphic[] }>();
    for (const gr of items.graphics) {
      if (gr.points.length < 2) continue;
      const bb = pointsBBox(gr.points);
      const width = Math.max(0.06, gr.width || 0.12);
      const hw = width / 2;
      const target = gfx('graphics', bb[0] - hw, bb[1] - hw, bb[2] + hw, bb[3] + hw);
      if (gr.fill) {
        target.poly(gr.points.flatMap((p) => [p[0], p[1]]), true).fill({ color: colorNum, alpha: 1 });
      }
      if (gr.width > 0 || !gr.fill) {
        const key = `${target.uid}|${width.toFixed(3)}`;
        let group = graphicStrokeGroups.get(key);
        if (!group) {
          group = { width, target, items: [] };
          graphicStrokeGroups.set(key, group);
        }
        group.items.push(gr);
      }
    }
    for (const group of graphicStrokeGroups.values()) {
      const target = group.target;
      for (const gr of group.items) {
        target.moveTo(gr.points[0][0], gr.points[0][1]);
        for (let i = 1; i < gr.points.length; i++) target.lineTo(gr.points[i][0], gr.points[i][1]);
      }
      target.stroke({
        width: group.width,
        color: colorNum,
        alpha: 1,
        cap: 'round',
        join: 'round',
      });
    }
    // Edge.Cuts thickness boost.
    if (tech === 'Edge.Cuts' && scene.boardOutline.length) {
      const target = gfx('graphics', -Infinity, -Infinity, Infinity, Infinity);
      for (const loop of scene.boardOutline) {
        const flat = loop.flatMap((p) => [p[0], p[1]]);
        target.poly(flat, true).stroke({ width: 0.25, color: hexToNum(theme.boardEdge), alpha: 1 });
      }
    }
    for (const [g, bb] of bounds) node.tileList.push({ g, bb });
  }

  private buildPcbLayerTexts(
    _scene: PcbScene,
    tech: string,
    ls: LayerState,
    _appearance: PcbAppearance,
    _theme: CanvasPalette,
    node: PcbLayerNode,
  ): void {
    for (const group of Object.values(node.textGroups)) {
      const children = [...group.children];
      group.removeChildren();
      for (const c of children) {
        try {
          // MarkupText / mirror wrappers own Text children: destroy them too.
          c.destroy({ children: true });
        } catch {}
      }
    }
    const colorHex = ls.color;
    node.textItems = [];
    for (const tx of this.pcbByLayer.get(tech)?.texts ?? []) {
      if (!tx.text) continue;
      const groupKey = pcbTextGroup(tx);
      const group: Container = node.textGroups[groupKey];
      const { ax, ay } = textAnchor(tx.justify || '');
      const fontSize = tx.fontSize || 0.8;
      const text = makeText(tx.text, fontSize, colorHex, {
        font: FONT_SANS,
        weight: groupKey === 'reference' ? '600' : '400',
        ax,
        ay,
        rotation: normalizeTextRotation(tx.angle || 0),
      });
      // Back-side text is stored mirrored in KiCad. Wrapping it in a mirrored
      // container means top view shows bottom silk mirrored, and flipping the
      // board (mirrored view) shows bottom silk readable while front silk
      // mirrors. (Mirroring via a container avoids Pixi text negative-scale
      // artifacts.)
      let added: Container;
      if (isMirroredJustify(tx.justify || '')) {
        const wrap = new Container();
        wrap.position.set(tx.x, tx.y);
        wrap.scale.x = -1;
        wrap.addChild(text);
        group.addChild(wrap);
        added = wrap;
      } else {
        text.position.set(tx.x, tx.y);
        group.addChild(text);
        added = text;
      }
      // Hide tiny text when its rendered pixel height would be unreadable.
      const thresholdScale = 2.2 / Math.max(0.05, fontSize);
      const r = pcbTextRadius(tx);
      node.textItems.push({ node: added, thresholdScale, bb: [tx.x - r, tx.y - r, tx.x + r, tx.y + r] });
    }
  }

  private applyFeatureLod(): void {
    if (this.kind !== 'pcb') return;
    const scale = this.camera.scale;
    for (const node of this.layerNodes.values()) {
      node.detailVias.visible = node.detailViaMin * scale >= 1.0;
      node.detailPads.visible = node.detailPadMin * scale >= 1.0;
    }
  }

  /**
   * Viewport culling of static PCB tiles and text LOD. Cheap rectangle tests,
   * and a no-op unless the visible world bounds (or zoom) changed.
   */
  private applyCulling(force = false): void {
    if (this.kind !== 'pcb' || !this.layerNodes.size) return;
    const vb = this.viewportWorldBounds();
    const mx = (vb.maxx - vb.minx) * 0.1;
    const my = (vb.maxy - vb.miny) * 0.1;
    const minx = vb.minx - mx;
    const maxx = vb.maxx + mx;
    const miny = vb.miny - my;
    const maxy = vb.maxy + my;
    const scale = this.camera.scale;
    const key = `${minx.toFixed(3)}|${miny.toFixed(3)}|${maxx.toFixed(3)}|${maxy.toFixed(3)}|${scale}`;
    if (!force && key === this.lastCullKey) return;
    this.lastCullKey = key;
    const inView = (bb: BBox) => !(bb[2] < minx || bb[0] > maxx || bb[3] < miny || bb[1] > maxy);
    for (const node of this.layerNodes.values()) {
      for (const { g, bb } of node.tileList) {
        const v = inView(bb);
        if (g.visible !== v) g.visible = v;
      }
      for (const item of node.textItems) {
        const v = scale >= item.thresholdScale && inView(item.bb);
        if (item.node.visible !== v) item.node.visible = v;
      }
    }
  }

  private pcbVisibleLayers(scene: PcbScene, state: ViewportState): Set<string> {
    const visibleLayers = new Set<string>();
    for (const l of scene.layers) {
      const st = state.pcbAppearance?.layerStates[l.technicalName];
      if (st ? st.visible : l.visible) visibleLayers.add(l.technicalName);
    }
    return visibleLayers;
  }

  /** Colour of highlighted copper: that of its layer (null = through all layers), or of the net. */
  private highlightCopperHex(tech: string | null, netHex: string): string {
    const state = this.lastState;
    if (!state || state.highlightColors === 'net') return highlightFillHex(netHex, state?.theme.mode ?? 'dark');
    if (!tech) return THROUGH_HEX;
    const layer = this.scene?.kind === 'pcb' ? this.scene.layers.find((l) => l.technicalName === tech) : undefined;
    return state.pcbAppearance?.layerStates[tech]?.color || layer?.color || netHex;
  }

  /** The layer a pad shows its colour of; null for a pad through the board. */
  private padHighlightLayer(pad: PcbPad): string | null {
    const copper = pad.layers.filter((l) => l.endsWith('.Cu'));
    return copper.length === 1 && !copper[0].includes('*') ? copper[0] : null;
  }

  /** PCB net-highlight layer (geometry + net-name labels). */
  private applyPcbHighlight(): void {
    if (!this.scene || this.scene.kind !== 'pcb' || !this.lastState) return;
    const scene = this.scene;
    const state = this.lastState;
    const theme = state.theme;
    if (this.pcbOverlayLabels) this.releaseLabelRoot(this.pcbOverlayLabels);
    this.clearRoot(this.highlightRoot);
    const overlay = new Graphics();
    this.highlightRoot.addChild(overlay);
    const overlayTexts = new Container();
    this.highlightRoot.addChild(overlayTexts);
    this.pcbOverlayLabels = overlayTexts;
    this.overlayLabelsSig = '';
    const highlightMap = new Map<number, string>();
    for (const h of state.highlighted) {
      if (h.pcbId != null) highlightMap.set(h.pcbId, h.hex);
    }
    const visibleLayers = this.pcbVisibleLayers(scene, state);

    if (highlightMap.size) {
      const hl = (netId: number | null | undefined): string | null =>
        netId != null ? highlightMap.get(netId) ?? null : null;
      const highlightedNetIds = [...highlightMap.keys()];
      const visibleTracks: PcbTrack[] = [];
      const visibleArcs: PcbArc[] = [];
      for (const netId of highlightedNetIds) {
        const tracks = this.tracksByNet.get(netId);
        if (tracks) {
          for (const tr of tracks) if (visibleLayers.has(tr.layer)) visibleTracks.push(tr);
        }
        const arcs = this.arcsByNet.get(netId);
        if (arcs) {
          for (const arc of arcs) {
            if (visibleLayers.has(arc.layer) && arc.points.length >= 2) visibleArcs.push(arc);
          }
        }
      }

      const light = theme.mode === 'light';
      const pcbEdgeWidth = light ? 0.045 : 0.03;
      // The far layers first, the side you look at on top.
      const side = state.pcbAppearance?.activeSide ?? 'top';
      const order = new Map<string, number>();
      for (const l of visibleLayers) order.set(l, this.layerOrderFor(l, side));
      const byOrder = (a: { layer: string }, b: { layer: string }) => (order.get(a.layer) ?? 0) - (order.get(b.layer) ?? 0);
      visibleTracks.sort(byOrder);
      visibleArcs.sort(byOrder);

      // Zones: a light fill, together never stronger than the setting, plus an outline.
      const zoneMode = state.pcbAppearance?.zoneMode ?? 'filled';
      for (const netId of zoneMode === 'hidden' ? [] : highlightedNetIds) {
        const colorHex = highlightMap.get(netId)!;
        const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
        const zones = this.zonesByNet.get(netId);
        if (!zones) continue;
        const shown = zones.filter((z) => visibleLayers.has(z.layer) && z.points.length >= 3).sort(byOrder);
        const alpha = stackedAlpha(state.highlightFill ?? 0.25, new Set(shown.map((z) => z.layer)).size);
        for (const z of shown) {
          const flat = z.points.flatMap((p) => [p[0], p[1]]);
          const color = hexToNum(this.highlightCopperHex(z.layer, colorHex));
          if (alpha > 0 && zoneMode === 'filled') {
            overlay.poly(flat, true).fill({ color, alpha });
            for (const hole of z.holes ?? []) {
              if (hole.length >= 3) overlay.poly(hole.flatMap((p) => [p[0], p[1]]), true).cut();
            }
          }
          overlay.poly(flat, true).stroke({ width: light ? 0.05 : 0.03, color: state.highlightColors === 'net' ? bright : color, alpha: 1 });
        }
      }

      // Tracks & arcs: all outer outlines first, then solid cores, so
      // overlapping segments never punch holes in one another's outline.
      const outlineExtra = light ? 0.08 : 0.06;
      for (const tr of visibleTracks) {
        const colorHex = hl(tr.net)!;
        const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
        const w = Math.max(0.12, tr.width);
        overlay.moveTo(tr.start[0], tr.start[1]).lineTo(tr.end[0], tr.end[1]);
        overlay.stroke({ width: w + outlineExtra, color: bright, alpha: 1, cap: 'round', join: 'round' });
      }
      for (const arc of visibleArcs) {
        const colorHex = hl(arc.net)!;
        const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
        const w = Math.max(0.12, arc.width);
        overlay.moveTo(arc.points[0][0], arc.points[0][1]);
        for (let i = 1; i < arc.points.length; i++) overlay.lineTo(arc.points[i][0], arc.points[i][1]);
        overlay.stroke({ width: w + outlineExtra, color: bright, alpha: 1, cap: 'round', join: 'round' });
      }
      for (const tr of visibleTracks) {
        const color = hexToNum(this.highlightCopperHex(tr.layer, hl(tr.net)!));
        const w = Math.max(0.12, tr.width);
        overlay.moveTo(tr.start[0], tr.start[1]).lineTo(tr.end[0], tr.end[1]);
        overlay.stroke({ width: w, color, alpha: 1, cap: 'round' });
      }
      for (const arc of visibleArcs) {
        const color = hexToNum(this.highlightCopperHex(arc.layer, hl(arc.net)!));
        const w = Math.max(0.12, arc.width);
        overlay.moveTo(arc.points[0][0], arc.points[0][1]);
        for (let i = 1; i < arc.points.length; i++) overlay.lineTo(arc.points[i][0], arc.points[i][1]);
        overlay.stroke({ width: w, color, alpha: 1, cap: 'round' });
      }

      // Vias: solid disc with a thin rim.
      for (const netId of highlightedNetIds) {
        const colorHex = highlightMap.get(netId)!;
        const color = hexToNum(this.highlightCopperHex(null, colorHex));
        const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
        const vias = this.viasByNet.get(netId);
        if (!vias) continue;
        for (const v of vias) {
          const r = v.size / 2;
          overlay.poly(circleFlat(v.x, v.y, r, 16), true).fill({ color, alpha: 1 });
          overlay.poly(circleFlat(v.x, v.y, r + 0.015, 16), true).stroke({ width: pcbEdgeWidth, color: bright, alpha: 1 });
        }
      }

      // Pads: solid highlight shape with an outline; no translucent pad
      // fill so the pad/track overlap stays uniform.
      for (const netId of highlightedNetIds) {
        const colorHex = highlightMap.get(netId)!;
        const bright = hexToNum(highlightEdgeHex(colorHex, theme.mode));
        const pads = this.padsByNet.get(netId);
        if (!pads) continue;
        const padOrder = (p: PcbPad) => order.get(this.padHighlightLayer(p) ?? '') ?? 1e6;
        for (const pad of [...pads].sort((a, b) => padOrder(a) - padOrder(b))) {
          if (!pad.layers.some((l) => visibleLayers.has(l))) continue;
          const color = hexToNum(this.highlightCopperHex(this.padHighlightLayer(pad), colorHex));
          if (isCirclePad(pad)) {
            const r = Math.max(pad.w, pad.h) / 2;
            overlay.poly(circleFlat(pad.x, pad.y, r, 16), true).fill({ color, alpha: 1 });
            overlay.poly(circleFlat(pad.x, pad.y, r + 0.015, 16), true).stroke({ width: pcbEdgeWidth, color: bright, alpha: 1 });
          } else {
            for (const pts of padWorldFillPolys(pad)) {
              overlay.poly(pts, true).fill({ color, alpha: 1 });
              overlay.poly(pts, true).stroke({ width: pcbEdgeWidth, color: bright, alpha: 1 });
            }
          }
        }
      }
    }
    this.refreshPcbOverlayLabels();
  }

  /**
   * PCB component-selection layer. Kept separate from the net highlight so
   * selecting a part while a big net (GND) is highlighted never rebuilds the
   * net geometry, and camera-driven label refreshes never clear these texts.
   */
  private applyPcbSelection(): void {
    if (!this.scene || this.scene.kind !== 'pcb' || !this.lastState) return;
    const state = this.lastState;
    const scene = this.scene;
    const theme = state.theme;
    this.clearRoot(this.selectionRoot);
    const refs = selectedRefSet(state);
    if (!refs.size) return;
    const selectedRefs = [...refs];
    const overlay = new Graphics();
    const overlayTexts = new Container();
    this.selectionRoot.addChild(overlay, overlayTexts);
    const hasHighlight = state.highlighted.some((h) => h.pcbId != null);
    this.selBoxes = [];
    const selectedFootprints = selectedRefs
      .map((ref) => this.footprintByRef.get(ref))
      .filter((fp): fp is PcbFootprint => !!fp);
    const selPads = selectedRefs.flatMap((ref) => this.padsByFootprint.get(ref) || []);
    const hasComponentSelection = selectedFootprints.length > 0 || selPads.length > 0;
    // With one pin clicked the other pins of the part step back.
    const edge = this.selectedPinOf(state) ? 0.025 : 0.08;
    const visibleLayers = this.pcbVisibleLayers(scene, state);
    const color = hexToNum(theme.selection);
    const layerColorHex = (tech: string): string =>
      state.pcbAppearance?.layerStates[tech]?.color ||
      this.pcbLayerByTech.get(tech)?.color ||
      '#c8c8c8';

    // Component focus without a net highlight: dim everywhere else, and
    // redraw this footprint's own graphics, texts and pads bright above the
    // veil so the selected part stays at full brightness.
    if (!hasHighlight && hasComponentSelection) {
      for (const fp of selectedFootprints) {
        const fpId = fp.id;
        if (fpId) {
          for (const gr of this.graphicsByFootprint.get(fpId) || []) {
          if (!visibleLayers.has(gr.layer) || gr.points.length < 2) continue;
          const c = hexToNum(layerColorHex(gr.layer));
          if (gr.fill) overlay.poly(gr.points.flatMap((p) => [p[0], p[1]]), true).fill({ color: c, alpha: 1 });
          if (gr.width > 0 || !gr.fill) {
            overlay.moveTo(gr.points[0][0], gr.points[0][1]);
            for (let i = 1; i < gr.points.length; i++) overlay.lineTo(gr.points[i][0], gr.points[i][1]);
            overlay.stroke({
              width: Math.max(0.06, gr.width || 0.12),
              color: c,
              alpha: 1,
              cap: 'round',
              join: 'round',
            });
          }
        }
        const filters = state.pcbAppearance?.filters;
        for (const tx of this.textsByFootprint.get(fpId) || []) {
          if (!tx.text || !visibleLayers.has(tx.layer)) continue;
          const groupKey = pcbTextGroup(tx);
          const allow =
            groupKey === 'reference'
              ? filters?.references ?? true
              : groupKey === 'value'
                ? filters?.values ?? true
                : groupKey === 'footprint'
                  ? filters?.footprintText ?? true
                  : groupKey === 'hidden'
                    ? filters?.hiddenText ?? true
                    : true;
          if (!allow) continue;
          const { ax, ay } = textAnchor(tx.justify || '');
          const t = makeText(tx.text, tx.fontSize || 0.8, layerColorHex(tx.layer), {
            font: FONT_SANS,
            weight: groupKey === 'reference' ? '600' : '400',
            ax,
            ay,
            rotation: normalizeTextRotation(tx.angle || 0),
          });
          if (isMirroredJustify(tx.justify || '')) {
            const wrap = new Container();
            wrap.position.set(tx.x, tx.y);
            wrap.scale.x = -1;
            wrap.addChild(t);
            overlayTexts.addChild(wrap);
          } else {
            t.position.set(tx.x, tx.y);
            overlayTexts.addChild(t);
          }
        }
      }
      }
      const holeColor = hexToNum(theme.canvasBg);
      for (const pad of selPads) {
        const visiblePadLayers = pad.layers
          .filter((l) => visibleLayers.has(l))
          .sort(
            (a, b) =>
              this.effectiveLayerOrder(b, state.pcbAppearance) -
              this.effectiveLayerOrder(a, state.pcbAppearance),
          );
        if (!visiblePadLayers.length) continue;
        const padColor = hexToNum(layerColorHex(visiblePadLayers[0]));
        if (isCirclePad(pad)) {
          const r = Math.max(pad.w, pad.h) / 2;
          overlay.poly(circleFlat(pad.x, pad.y, r, 16), true).fill({ color: padColor, alpha: 1 });
          drawPadDrill(overlay, pad, holeColor);
          overlay.poly(circleFlat(pad.x, pad.y, r + 0.02, 16), true).stroke({ width: edge, color, alpha: 1 });
        } else {
          const polys = padWorldFillPolys(pad);
          for (const pts of polys) overlay.poly(pts, true).fill({ color: padColor, alpha: 1 });
          drawPadDrill(overlay, pad, holeColor);
          for (const pts of polys) overlay.poly(pts, true).stroke({ width: edge, color, alpha: 1 });
        }
      }
    } else if (hasHighlight) {
      // A net highlight is already drawn on top of the dimmed scene; add
      // only a tint/outline on the selected footprint's pads so we don't
      // cover highlighted net geometry.
      for (const pad of selPads) {
        if (!pad.layers.some((l) => visibleLayers.has(l))) continue;
        if (isCirclePad(pad)) {
          const r = Math.max(pad.w, pad.h) / 2;
          overlay.poly(circleFlat(pad.x, pad.y, r, 16), true).fill({ color, alpha: 0.18 });
          overlay.poly(circleFlat(pad.x, pad.y, r + 0.02, 16), true).stroke({ width: edge, color, alpha: 1 });
        } else {
          for (const pts of padWorldFillPolys(pad)) {
            overlay.poly(pts, true).fill({ color, alpha: 0.18 });
            overlay.poly(pts, true).stroke({ width: edge, color, alpha: 1 });
          }
        }
      }
    }
    for (const ref of selectedRefs) {
      const fp = this.footprintByRef.get(ref);
      const pads = this.padsByFootprint.get(ref) || [];
      let minx = Infinity;
      let miny = Infinity;
      let maxx = -Infinity;
      let maxy = -Infinity;
      // Hug the pads' real outlines; the footprint bbox (courtyard, silk,
      // texts) is only a fallback for pad-less footprints.
      for (const p of pads) {
        if (isCirclePad(p)) {
          const rad = Math.max(p.w, p.h) / 2;
          minx = Math.min(minx, p.x - rad);
          miny = Math.min(miny, p.y - rad);
          maxx = Math.max(maxx, p.x + rad);
          maxy = Math.max(maxy, p.y + rad);
          continue;
        }
        for (const pts of padWorldFillPolys(p)) {
          for (let i = 0; i + 1 < pts.length; i += 2) {
            minx = Math.min(minx, pts[i]);
            maxx = Math.max(maxx, pts[i]);
            miny = Math.min(miny, pts[i + 1]);
            maxy = Math.max(maxy, pts[i + 1]);
          }
        }
      }
      if (minx === Infinity && fp?.bbox) {
        minx = fp.bbox.x;
        miny = fp.bbox.y;
        maxx = fp.bbox.x + fp.bbox.w;
        maxy = fp.bbox.y + fp.bbox.h;
      } else if (minx === Infinity && fp) {
        minx = fp.x - 2;
        miny = fp.y - 2;
        maxx = fp.x + 2;
        maxy = fp.y + 2;
      }
      if (minx !== Infinity) {
        const pad = 0.12;
        this.selBoxes.push({ x: minx - pad, y: miny - pad, w: maxx - minx + 2 * pad, h: maxy - miny + 2 * pad });
      }
    }
    if (this.selBoxes.length) {
      this.selBoxColor = color;
      this.selBoxGfx = new Graphics();
      this.selectionRoot.addChild(this.selBoxGfx);
      this.drawSelectionBoxes();
    }

    // Show "pin number: connected net" inside every pad of the selected
    // component(s). Wrap/shrink each label just enough to fit its own pad.
    for (const pad of selPads) {
      if (!pad.number) continue;
      if (!pad.layers.some((l) => visibleLayers.has(l))) continue;
      const label = `${pad.number}: ${pad.netName || '—'}`;
      const polys = padLocalFillPolys(pad).filter((p) => p.length >= 3);
      const lines = choosePadLabelLines(label, pad, polys);
      const rotation = -(((pad.angle || 0) * Math.PI) / 180);
      const t = makeText(lines.join('\n'), 1, theme.text, {
        font: FONT_MONO,
        weight: '700',
        ax: 0.5,
        ay: 0.5,
        rotation,
        align: 'center',
        stroke: { color: theme.canvasBg, width: 2.5 },
      });
      const fit = fitTextScaleInPad(pad, polys, t.width, t.height);
      if (!(fit > 0)) {
        t.destroy();
        continue;
      }
      t.scale.set(fit * TEXT_SIZE_RATIO, fit * TEXT_SIZE_RATIO);
      if (this.camera.flipX) {
        // Mirrored (bottom) view: un-mirror the label so it stays readable.
        const wrap = new Container();
        wrap.position.set(pad.x, pad.y);
        wrap.scale.x = -1;
        t.rotation = -rotation;
        wrap.addChild(t);
        overlayTexts.addChild(wrap);
      } else {
        t.position.set(pad.x, pad.y);
        overlayTexts.addChild(t);
      }
    }
    this.addPinMark();
  }

  /** Track-label inputs: everything that affects labels except opacities. */
  private trackLabelAppearanceSig(appearance?: PcbAppearance | null): string {
    if (!appearance) return '';
    const layers = Object.keys(appearance.layerStates)
      .sort()
      .map((k) => {
        const s = appearance.layerStates[k];
        return `${k}:${s.visible ? 1 : 0}:${s.color}`;
      })
      .join(',');
    return [
      appearance.activeSide,
      appearance.activeLayer || '',
      appearance.filters.trackNetNames === false ? 0 : 1,
      layers,
    ].join('|');
  }

  private applyStateToScene(state: ViewportState, forceOverlay = false): void {
    if (!this.scene) return;
    let baseDirty = false;
    let overlayDirty = false;
    if (this.scene.kind === 'schematic') {
      const scene = this.scene;
      const refs = selectedRefSet(state);
      const hasHighlight = state.highlighted.some((h) => h.schId != null);
      const hasComponentSelection =
        refs.size > 0 && scene.symbols.some((sym) => sym.ref && refs.has(sym.ref));
      if (this.setDim(hasHighlight || hasComponentSelection)) overlayDirty = true;
      const hSig = this.highlightSignature(state);
      if (forceOverlay || hSig !== this.highlightSig) {
        this.highlightSig = hSig;
        this.applySchematicHighlight();
        overlayDirty = true;
      }
      const sSig = this.selectionSignature(state);
      if (forceOverlay || sSig !== this.selectionSig) {
        this.selectionSig = sSig;
        this.applySchematicSelection();
        overlayDirty = true;
      }
    } else {
      const scene = this.scene;
      const appearance = state.pcbAppearance;
      if (!appearance) return;
      if (this.applyPcbAppearance(scene, appearance, state.theme)) baseDirty = true;
      const hasHighlight = state.highlighted.some((h) => h.pcbId != null);
      const selected = selectedRefSet(state);
      const hasComponentSelection =
        selected.size > 0 &&
        [...selected].some(
          (ref) => this.footprintByRef.has(ref) || (this.padsByFootprint.get(ref)?.length ?? 0) > 0,
        );
      if (this.setDim(hasHighlight || hasComponentSelection)) overlayDirty = true;
      const hSig = this.highlightSignature(state);
      if (forceOverlay || hSig !== this.highlightSig) {
        this.highlightSig = hSig;
        this.applyPcbHighlight();
        overlayDirty = true;
      }
      const sSig = this.selectionSignature(state);
      if (forceOverlay || sSig !== this.selectionSig) {
        this.selectionSig = sSig;
        this.applyPcbSelection();
        overlayDirty = true;
      }
      // Opacity-only changes never rebuild track/pad net labels.
      this.trackLabelAppearance = this.trackLabelAppearanceSig(appearance);
      const labelInputs = `${scene.revision}|${state.resolvedTheme}|${this.trackLabelAppearance}`;
      if (labelInputs !== this.lastTrackLabelInputs) {
        this.lastTrackLabelInputs = labelInputs;
        this.scheduleTrackLabels(0);
      } else if (this.applyTrackLabelHighlightVisibility()) {
        overlayDirty = true;
      }
    }
    if (baseDirty) this.requestBaseRender();
    if (overlayDirty) this.requestOverlayRender();
  }

  // --- hit testing ----------------------------------------------------
  private hitTest(wx: number, wy: number, includeZones: boolean): HitResult | null {
    if (!this.scene) return null;
    const tol = clamp(8 / this.camera.scale, 0.12, 2.2);
    if (this.scene.kind === 'schematic') return this.hitTestSchematic(this.scene, wx, wy, tol);
    return this.hitTestPcb(this.scene, wx, wy, tol, includeZones);
  }

  private hitTestSchematic(scene: SchematicScene, x: number, y: number, tol: number): HitResult | null {
    // Labels first (text pills). Use the same anchor/rotation as the pill background.
    for (const box of this.labelHitBoxes) {
      const dx = x - box.cx;
      const dy = y - box.cy;
      // Container is rotated by box.rot; inverse-transform the pointer into label space.
      // Container local Y matches screen Y (both Y-down) under Pixi rotation.
      const c = Math.cos(box.rot);
      const s = Math.sin(box.rot);
      const lx = dx * c + dy * s;
      const ly = -dx * s + dy * c;
      const x0 = box.ax === 1 ? -box.w : box.ax === 0 ? 0 : -box.w / 2;
      const y0 = box.ay === 1 ? -box.h : box.ay === 0 ? 0 : -box.h / 2;
      if (lx >= x0 - 0.25 && lx <= x0 + box.w + 0.25 && ly >= y0 - 0.25 && ly <= y0 + box.h + 0.25) {
        const l = box.label;
        return { kind: 'label', netId: l.net, netName: l.netName, label: l.text, item: l };
      }
    }
    // Sheet pins.
    for (const sheet of scene.sheets) {
      for (const pin of sheet.pins) {
        if (Math.hypot(x - pin.x, y - pin.y) <= Math.max(0.9, tol)) {
          return {
            kind: 'sheetpin',
            netId: pin.net,
            netName: pin.netName,
            target: sheet.target,
            sheet,
            label: pin.name,
            item: pin,
          };
        }
      }
    }
    // Symbol pins.
    for (const sym of scene.symbols) {
      for (const pin of sym.pins) {
        if (pin.hidden) continue;
        const d = distPointSegment(x, y, pin.x, pin.y, pin.ex, pin.ey);
        if (d <= Math.max(0.32, tol) || Math.hypot(x - pin.x, y - pin.y) <= Math.max(0.45, tol)) {
          return {
            kind: 'pin',
            netId: pin.net,
            netName: pin.netName,
            ref: sym.ref,
            symbol: sym,
            label: `${sym.ref}.${pin.number}${pin.name ? ' ' + pin.name : ''}${pin.netName ? ' · ' + pin.netName : ''}`,
            item: pin,
          };
        }
      }
    }
    // Junctions.
    for (const j of scene.junctions) {
      const r = (j.diameter > 0 ? j.diameter / 2 : 0.48) + tol * 0.5;
      if (Math.hypot(x - j.x, y - j.y) <= r) {
        return { kind: 'junction', netId: j.net, netName: j.netName, item: j };
      }
    }
    // Wires and buses.
    for (const wire of scene.wires) {
      if (wire.points.length < 2) continue;
      const w = (wire.width > 0 ? wire.width : 0.2) / 2 + tol;
      for (let i = 0; i < wire.points.length - 1; i++) {
        const a = wire.points[i];
        const b = wire.points[i + 1];
        if (distPointSegment(x, y, a[0], a[1], b[0], b[1]) <= w) {
          return {
            kind: wire.kind,
            netId: wire.net,
            netName: wire.netName,
            item: wire,
            label: wire.netName || wire.kind,
          };
        }
      }
    }
    // Symbols (body / fields).
    for (let i = scene.symbols.length - 1; i >= 0; i--) {
      if (this.pointInSchematicSymbol(scene.symbols[i], x, y, 0.3)) {
        const sym = scene.symbols[i];
        return { kind: 'symbol', symbol: sym, ref: sym.ref, netId: sym.net, netName: sym.netName, label: sym.ref };
      }
    }
    // Texts with footprint ref? none in schematic.
    // Sheets.
    for (let i = scene.sheets.length - 1; i >= 0; i--) {
      const sh = scene.sheets[i];
      if (x >= sh.x && x <= sh.x + sh.w && y >= sh.y && y <= sh.y + sh.h) {
        return { kind: 'sheet', target: sh.target, sheet: sh, label: sh.name, item: sh };
      }
    }
    return null;
  }

  private pointInSchematicSymbol(sym: SchematicSymbol, x: number, y: number, margin = 0): boolean {
    const b = sym.bbox;
    if (x >= b.x - margin && x <= b.x + b.w + margin && y >= b.y - margin && y <= b.y + b.h + margin) {
      // Test against shape geometry for tighter hits, or fallback bbox if no shapes.
      if (!sym.shapes.length) return true;
      // Allow bbox clicks for convenience (fields/pins make the bbox meaningful).
      return true;
    }
    return false;
  }

  private padHit(pad: PcbPad, x: number, y: number, tol: number): boolean {
    return padHitTest(pad, x, y, tol);
  }

  private layerVisible(tech: string): boolean {
    const appearance = this.pcbAppearance;
    if (!appearance) return true;
    const ls = appearance.layerStates[tech];
    return ls ? ls.visible : true;
  }

  private hitTestPcb(scene: PcbScene, x: number, y: number, tol: number, includeZones: boolean): HitResult | null {
    const appearance = this.lastState?.pcbAppearance ?? this.pcbAppearance;
    const activeSide = appearance?.activeSide ?? 'top';
    const activeLayer = appearance?.activeLayer ?? null;
    const layerRank = (tech: string): number => {
      if (!this.pcbLayerByTech.has(tech)) return -1;
      if (activeLayer === tech) return 100000;
      return this.layerOrderFor(tech, activeSide);
    };
    let best: HitResult | null = null;
    let bestScore = -Infinity;
    // Pick the hit on the visually topmost visible layer; within the same
    // layer mirror drawing order (texts > pads > vias > tracks > zones).
    const consider = (hit: HitResult, layers: string[], intraRank: number): void => {
      let bestLayerRank = -Infinity;
      let chosenLayer: string | undefined;
      for (const layer of layers) {
        if (!this.layerVisible(layer)) continue;
        const rank = layerRank(layer);
        if (rank > bestLayerRank) {
          bestLayerRank = rank;
          chosenLayer = layer;
        }
      }
      if (bestLayerRank === -Infinity) return;
      const score = bestLayerRank * 100 + intraRank;
      if (score > bestScore) {
        bestScore = score;
        best = { ...hit, layer: chosenLayer ?? hit.layer };
      }
    };

    const ids: number[] = [];
    const near = (grid: SpatialGrid | null, count: number, pad: number): number[] => {
      ids.length = 0;
      if (!grid) {
        for (let i = 0; i < count; i++) ids.push(i);
        return ids;
      }
      return grid.query(x - pad, y - pad, x + pad, y + pad, ids);
    };
    // Pads (same-layer reverse order so later-drawn pads win ties).
    const padIds = near(this.padGrid, scene.pads.length, tol).sort((a, b) => b - a);
    for (const i of padIds) {
      const pad = scene.pads[i];
      if (!this.padHit(pad, x, y, tol)) continue;
      consider(
        {
          kind: 'pad',
          netId: pad.net,
          netName: pad.netName,
          ref: pad.ref,
          layer: pad.layers.find((l) => l.endsWith('.Cu')) || pad.layers[0],
          label: `${pad.ref}.${pad.number}${pad.netName ? ' · ' + pad.netName : ''}`,
          item: pad,
        },
        pad.layers,
        4,
      );
    }
    // Vias.
    const viaIds = near(this.viaGrid, scene.vias.length, tol).sort((a, b) => a - b);
    for (const i of viaIds) {
      const v = scene.vias[i];
      if (Math.hypot(x - v.x, y - v.y) > v.size / 2 + tol) continue;
      const vlayers = this.viaLayers.get(v.id) || v.layers;
      const vt = v.viaType && v.viaType !== 'through' ? ` (${v.viaType})` : '';
      consider(
        {
          kind: 'via',
          netId: v.net,
          netName: v.netName,
          layer: vlayers[0],
          label: `Via${vt}${v.netName ? ' · ' + v.netName : ''}`,
          item: v,
        },
        vlayers,
        3,
      );
    }
    // Tracks.
    const trackIds = near(this.trackGrid, scene.tracks.length, tol).sort((a, b) => a - b);
    for (const i of trackIds) {
      const tr = scene.tracks[i];
      if (distPointSegment(x, y, tr.start[0], tr.start[1], tr.end[0], tr.end[1]) > tr.width / 2 + tol) continue;
      consider(
        {
          kind: 'track',
          netId: tr.net,
          netName: tr.netName,
          layer: tr.layer,
          label: `Track${tr.netName ? ' · ' + tr.netName : ''}`,
          item: tr,
        },
        [tr.layer],
        2,
      );
    }
    // Arcs.
    const arcIds = near(this.arcGrid, scene.arcs.length, tol).sort((a, b) => a - b);
    for (const ai of arcIds) {
      const arc = scene.arcs[ai];
      if (arc.points.length < 2) continue;
      for (let i = 0; i < arc.points.length - 1; i++) {
        const a = arc.points[i];
        const b = arc.points[i + 1];
        if (distPointSegment(x, y, a[0], a[1], b[0], b[1]) <= arc.width / 2 + tol) {
          consider(
            {
              kind: 'arc',
              netId: arc.net,
              netName: arc.netName,
              layer: arc.layer,
              label: `Arc${arc.netName ? ' · ' + arc.netName : ''}`,
              item: arc,
            },
            [arc.layer],
            2,
          );
          break;
        }
      }
    }
    // Texts (for selecting footprints by their reference text).
    const filters = appearance?.filters;
    const textIds = near(this.textGrid, scene.texts.length, tol).sort((a, b) => b - a);
    for (const i of textIds) {
      const tx = scene.texts[i];
      if (!tx.text) continue;
      if (tx.hidden && !filters?.hiddenText) continue;
      if ((tx.isReference || tx.field === 'Reference') && !filters?.references) continue;
      if ((tx.isValue || tx.field === 'Value') && !filters?.values) continue;
      if (tx.footprint && tx.field !== 'Reference' && tx.field !== 'Value' && !filters?.footprintText) continue;
      if (pcbTextHit(tx, x, y, tol)) {
        consider({ kind: 'text', ref: tx.ref, layer: tx.layer, label: tx.text, item: tx }, [tx.layer], 6);
      }
    }
    // An area is only caught as it is drawn: not at all when hidden, at its border when
    // only the outline shows, and never in the gap round a track.
    const zoneMode = appearance?.zoneMode ?? 'filled';
    if (includeZones && zoneMode !== 'hidden' && (appearance?.objectOpacity.zones ?? 1) > 0) {
      for (let i = scene.zones.length - 1; i >= 0; i--) {
        const z = scene.zones[i];
        const bb = this.zoneBBoxes.get(z.id);
        if (!bb) continue;
        if (x < bb[0] - tol || x > bb[2] + tol || y < bb[1] - tol || y > bb[3] + tol) continue;
        if (zoneHit(z, x, y, tol, zoneMode === 'outline')) {
          consider(
            {
              kind: 'zone',
              netId: z.net,
              netName: z.netName,
              layer: z.layer,
              label: z.keepout ? 'Keepout area' : `Zone${z.netName ? ' · ' + z.netName : ''}`,
              item: z,
            },
            [z.layer],
            1,
          );
        }
      }
    }
    return best;
  }

  // --- fit helpers ----------------------------------------------------
  fitToRef(ref: string): void {
    if (ref) this.fitToRefs([ref]);
  }

  /** Zoom to fit one or several selected components. */
  fitToRefs(refs: string[]): void {
    if (!this.scene || !refs.length) return;
    let minx = Infinity;
    let miny = Infinity;
    let maxx = -Infinity;
    let maxy = -Infinity;
    for (const ref of refs) {
      const bb = this.refBBoxes.get(ref);
      if (!bb) continue;
      minx = Math.min(minx, bb[0]);
      miny = Math.min(miny, bb[1]);
      maxx = Math.max(maxx, bb[2]);
      maxy = Math.max(maxy, bb[3]);
    }
    if (minx === Infinity) return;
    this.camera.fit(
      { x: minx, y: miny, w: Math.max(4, maxx - minx), h: Math.max(4, maxy - miny) },
      this.width,
      this.height,
      70,
    );
    this.autoFit = false;
    cameraCache.set(this.sceneKey, this.camera.clone());
    this.applyCamera();
  }

  /** Show the clicked pin: with its whole net if that is small enough to see the pin, else with its part. */
  fitToPin(pin: PinRef, netIds: Set<number>): void {
    let part: number[] | undefined = this.refBBoxes.get(pin.ref);
    if (this.scene?.kind === 'schematic') {
      // Of a part drawn in several units, the unit with this pin.
      const unit = this.scene.symbols.find((s) => s.ref === pin.ref && s.pins.some((p) => p.number === pin.number));
      if (unit) part = [unit.bbox.x, unit.bbox.y, unit.bbox.x + unit.bbox.w, unit.bbox.y + unit.bbox.h];
    }
    if (!part) {
      if (netIds.size) this.fitToNetIds(netIds);
      return;
    }
    const size = (b: number[]) => Math.max(b[2] - b[0], b[3] - b[1]);
    const limit = this.kind === 'schematic' ? 110 : 30;
    for (const id of netIds) {
      const net = this.netBBoxes.get(id);
      if (net && size(net) <= limit) {
        this.fitToNetIds(new Set([id]));
        return;
      }
    }
    // A small part is shown with what is around it.
    const least = this.kind === 'schematic' ? 55 : 8;
    const w = Math.max(least, part[2] - part[0]);
    const h = Math.max(least, part[3] - part[1]);
    const box = { x: (part[0] + part[2] - w) / 2, y: (part[1] + part[3] - h) / 2, w, h };
    this.camera.fit(box, this.width, this.height, 70);
    this.autoFit = false;
    cameraCache.set(this.sceneKey, this.camera.clone());
    this.applyCamera();
  }

  fitToNetIds(netIds: Set<number>): void {
    if (!this.scene || !netIds.size) {
      this.fitScene();
      return;
    }
    let minx = Infinity;
    let miny = Infinity;
    let maxx = -Infinity;
    let maxy = -Infinity;
    for (const netId of netIds) {
      const bb = this.netBBoxes.get(netId);
      if (!bb) continue;
      if (bb[0] < minx) minx = bb[0];
      if (bb[1] < miny) miny = bb[1];
      if (bb[2] > maxx) maxx = bb[2];
      if (bb[3] > maxy) maxy = bb[3];
    }
    if (minx === Infinity) {
      this.fitScene();
      return;
    }
    const w = Math.max(4, maxx - minx);
    const h = Math.max(4, maxy - miny);
    this.camera.fit(
      { x: minx - 2, y: miny - 2, w: w + 4, h: h + 4 },
      this.width,
      this.height,
      68,
    );
    this.autoFit = false;
    cameraCache.set(this.sceneKey, this.camera.clone());
    this.applyCamera();
  }
}
