import { isComponentSymbol } from './schematicFields';
import type { PcbScene, SchematicScene } from './types';
/**
 * Shared drawing-sheet frame layout used by both the schematic viewport and
 * PDF export, so the on-screen sheet and exported PDF look identical.
 */

export const FRAME_OUTER = 10;
export const FRAME_BAND = 2;
export const FRAME_INNER = FRAME_OUTER + FRAME_BAND;
export const KICAD_TITLE_BLOCK_WIDTH = 110;
export const KICAD_TITLE_BLOCK_HEIGHT = 34;

export interface DrawingFrameMeta {
  projectTitle?: string;
  projectId?: string;
  revision?: string;
  sheetTotal?: number;
}

export interface DrawingFrameInfo {
  title: string;
  revision: string;
  project: string;
  page: string;
  file: string;
  paper: string;
  sheet: string;
  date: string;
  company: string;
  details: string;
}

export interface FrameRectSpec {
  x: number;
  y: number;
  w: number;
  h: number;
  width: number;
  alpha: number;
  fillPaper: boolean;
}

export interface FrameLineSpec {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  width: number;
  alpha: number;
}

export type FrameTextRole = 'note' | 'title' | 'value';

export interface FrameTextSpec {
  text: string;
  x: number;
  y: number;
  size: number;
  bold: boolean;
  mono: boolean;
  role: FrameTextRole;
  ax: 0 | 0.5 | 1;
  maxWidth?: number;
}

export interface DrawingFrameLayout {
  rects: FrameRectSpec[];
  lines: FrameLineSpec[];
  texts: FrameTextSpec[];
}

interface CellOpts {
  size?: number;
  bold?: boolean;
  mono?: boolean;
  title?: boolean;
  role?: FrameTextRole;
}

function addCell(
  texts: FrameTextSpec[],
  label: string,
  value: string,
  x: number,
  y: number,
  w: number,
  h: number,
  opts: CellOpts = {},
): void {
  const padX = 1.1;
  const maxWidth = Math.max(1, w - padX * 2);
  if (opts.title) {
    texts.push({
      text: label,
      x: x + padX,
      y: y + 1.5,
      size: 0.68,
      bold: true,
      mono: false,
      role: 'note',
      ax: 0,
    });
    texts.push({
      text: value || '—',
      x: x + padX,
      y: y + h - 3.0,
      size: opts.size ?? 2.1,
      bold: true,
      mono: false,
      role: opts.role ?? 'title',
      ax: 0,
      maxWidth,
    });
    return;
  }
  texts.push({
    text: label,
    x: x + padX,
    y: y + 1.35,
    size: 0.64,
    bold: true,
    mono: false,
    role: 'note',
    ax: 0,
  });
  texts.push({
    text: value || '—',
    x: x + padX,
    y: y + h - 1.85,
    size: opts.size ?? 1.15,
    bold: !!opts.bold,
    mono: !!opts.mono,
    role: 'value',
    ax: 0,
    maxWidth,
  });
}

export function buildDrawingFrame(
  width: number,
  height: number,
  info: DrawingFrameInfo,
): DrawingFrameLayout {
  const o = FRAME_OUTER;
  const i = FRAME_INNER;
  const innerW = width - 2 * i;
  const innerH = height - 2 * i;
  const rects: FrameRectSpec[] = [];
  const lines: FrameLineSpec[] = [];
  const texts: FrameTextSpec[] = [];
  if (innerW <= 20 || innerH <= 20) return { rects, lines, texts };

  // Standard KiCad-style frame: 10 mm margins with a 2 mm coordinate band.
  rects.push(
    { x: o, y: o, w: width - 2 * o, h: height - 2 * o, width: 0.2, alpha: 0.85, fillPaper: false },
    { x: i, y: i, w: innerW, h: innerH, width: 0.15, alpha: 0.8, fillPaper: false },
  );

  // Coordinate bands use KiCad's 50 mm grid, starting 25 mm from the frame.
  const rightEdge = width - o;
  const bottomEdge = height - o;
  const colCenters: number[] = [];
  for (let x = o + 25; x < rightEdge; x += 50) colCenters.push(x);
  const rowCenters: number[] = [];
  for (let y = o + 25; y < bottomEdge; y += 50) rowCenters.push(y);
  for (let x = o + 50; x < rightEdge; x += 50) {
    lines.push({ x1: x, y1: o, x2: x, y2: i, width: 0.15, alpha: 0.8 });
    lines.push({ x1: x, y1: height - i, x2: x, y2: height - o, width: 0.15, alpha: 0.8 });
  }
  for (let y = o + 50; y < bottomEdge; y += 50) {
    lines.push({ x1: o, y1: y, x2: i, y2: y, width: 0.15, alpha: 0.8 });
    lines.push({ x1: width - i, y1: y, x2: width - o, y2: y, width: 0.15, alpha: 0.8 });
  }
  const bandMid = (o + i) / 2;
  const labelSize = 1.3;
  colCenters.forEach((x, idx) => {
    const label = String(idx + 1);
    texts.push({ text: label, x, y: bandMid, size: labelSize, bold: false, mono: false, role: 'note', ax: 0.5 });
    texts.push({ text: label, x, y: height - bandMid, size: labelSize, bold: false, mono: false, role: 'note', ax: 0.5 });
  });
  rowCenters.forEach((y, idx) => {
    const label = String.fromCharCode(65 + Math.min(idx, 25));
    texts.push({ text: label, x: bandMid, y, size: labelSize, bold: false, mono: false, role: 'note', ax: 0.5 });
    texts.push({ text: label, x: width - bandMid, y, size: labelSize, bold: false, mono: false, role: 'note', ax: 0.5 });
  });

  // KiCad default title block dimensions: 110 × 34 mm attached to the
  // bottom-right of the outer frame.
  const tbW = KICAD_TITLE_BLOCK_WIDTH;
  const tbH = KICAD_TITLE_BLOCK_HEIGHT;
  const x0 = rightEdge - tbW;
  const y0 = bottomEdge - tbH;
  const titleRowH = 10.5;
  const rowH = (tbH - titleRowH) / 4;
  const xMid = x0 + tbW * 0.68;
  const xRev = x0 + tbW * 0.76;

  rects.push({ x: x0, y: y0, w: tbW, h: tbH, width: 0.2, alpha: 0.9, fillPaper: true });
  for (let r = 1; r <= 4; r++) {
    const y = y0 + titleRowH + (r - 1) * rowH;
    lines.push({ x1: x0, y1: y, x2: x0 + tbW, y2: y, width: 0.15, alpha: 0.8 });
  }
  lines.push({ x1: xMid, y1: y0 + titleRowH, x2: xMid, y2: y0 + tbH, width: 0.15, alpha: 0.8 });
  lines.push({ x1: xRev, y1: y0, x2: xRev, y2: y0 + titleRowH, width: 0.15, alpha: 0.8 });

  addCell(texts, 'TITLE', info.title, x0, y0, xRev - x0, titleRowH, { title: true, size: 2.1 });

  const y1 = y0 + titleRowH;
  addCell(texts, 'REV', info.revision, xRev, y0, x0 + tbW - xRev, titleRowH, {
    title: true,
    size: 1.9,
    role: 'value',
  });
  addCell(texts, 'PROJECT', info.project, x0, y1, xMid - x0, rowH, { size: 1.15 });
  addCell(texts, 'SHEET', info.page, xMid, y1, x0 + tbW - xMid, rowH, { bold: true, size: 1.15 });

  const y2 = y1 + rowH;
  addCell(texts, 'FILE', info.file, x0, y2, xMid - x0, rowH, { mono: true, size: 1.05 });
  addCell(texts, 'PAPER', info.paper, xMid, y2, x0 + tbW - xMid, rowH, { size: 1.05 });

  const y3 = y2 + rowH;
  addCell(texts, 'SHEET NAME', info.sheet, x0, y3, xMid - x0, rowH, { size: 1.1 });
  addCell(texts, 'DATE', info.date, xMid, y3, x0 + tbW - xMid, rowH, { size: 1.05 });

  const y4 = y3 + rowH;
  addCell(texts, 'COMPANY / AUTHOR', info.company, x0, y4, xMid - x0, rowH, { size: 1.05 });
  addCell(texts, 'DETAILS', info.details, xMid, y4, x0 + tbW - xMid, rowH, { size: 0.95 });

  return { rects, lines, texts };
}

export function schematicFrameInfo(
  scene: SchematicScene,
  meta: DrawingFrameMeta = {},
): DrawingFrameInfo {
  const tb = scene.titleBlock || {};
  const componentCount = scene.symbols.filter((sym) => isComponentSymbol(sym)).length;
  return {
    title: tb.title || scene.sheetName || scene.file || 'Schematic',
    revision: tb.rev || meta.revision || '—',
    project: meta.projectTitle || meta.projectId || '—',
    page: `${scene.page}${meta.sheetTotal ? ` / ${meta.sheetTotal}` : ''}`,
    file: scene.file || '—',
    paper: `${scene.paper.name} ${scene.paper.width} × ${scene.paper.height} mm`,
    sheet: scene.sheetPath?.length ? scene.sheetPath.join(' / ') : scene.sheetName || '—',
    date: tb.date || '—',
    company: tb.company || meta.projectTitle || meta.projectId || '—',
    details: `${componentCount} components · ${scene.nets.length} nets`,
  };
}

export function pcbFrameInfo(
  scene: PcbScene,
  meta: DrawingFrameMeta | undefined,
  width: number,
  height: number,
): DrawingFrameInfo {
  const tb = scene.titleBlock || {};
  const info = meta ?? {};
  const copperCount = scene.layers.filter((l) => l.group === 'copper').length;
  return {
    title: tb.title || scene.file || 'PCB',
    revision: tb.rev || info.revision || '—',
    project: info.projectTitle || info.projectId || '—',
    page: '1 / 1',
    file: scene.file || '—',
    paper: `${width} × ${height} mm`,
    sheet: `Board ${scene.extent.w.toFixed(1)} × ${scene.extent.h.toFixed(1)} mm`,
    date: tb.date || '—',
    company: tb.company || info.projectTitle || info.projectId || '—',
    details: `${copperCount} Cu · ${scene.footprints.length} footprints · ${scene.nets.length} nets`,
  };
}
