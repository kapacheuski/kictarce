/**
 * Pad geometry helpers shared by the PCB renderer and hit testing.
 *
 * Pad-local frame: x along the pad width (w), y along the pad height (h),
 * centred on the pad position, before the pad rotation is applied.
 */

export interface PadGeometry {
  shape: string;
  x: number;
  y: number;
  angle: number;
  w: number;
  h: number;
  roundrectRatio?: number;
  polygons?: number[][][];
}

export function padLocalPoints(w: number, h: number, radius: number): number[][] {
  const hw = w / 2;
  const hh = h / 2;
  const r = Math.max(0, Math.min(radius, hw, hh));
  if (r < 1e-4) {
    return [
      [-hw, -hh],
      [hw, -hh],
      [hw, hh],
      [-hw, hh],
    ];
  }
  const pts: number[][] = [];
  const corners: [number, number, number][] = [
    [hw - r, -hh + r, -90],
    [hw - r, hh - r, 0],
    [-hw + r, hh - r, 90],
    [-hw + r, -hh + r, 180],
  ];
  const steps = 4;
  for (const [cx, cy, startDeg] of corners) {
    for (let i = 0; i <= steps; i++) {
      const a = ((startDeg + (i * 90) / steps) * Math.PI) / 180;
      pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
    }
  }
  return pts;
}

/**
 * Pad-local → world, flattened. KiCad angles are counter-clockwise on screen
 * (Y down), so: wx = x + lx·c + ly·s, wy = y − lx·s + ly·c.
 */
export function transformPoints(local: number[][], x: number, y: number, angleDeg: number): number[] {
  const rad = (angleDeg * Math.PI) / 180;
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  const flat: number[] = [];
  for (const [lx, ly] of local) {
    flat.push(x + lx * c + ly * s, y - lx * s + ly * c);
  }
  return flat;
}

/** Exact inverse of {@link transformPoints}: world → pad-local. */
export function worldToPadLocal(
  wx: number,
  wy: number,
  x: number,
  y: number,
  angleDeg: number,
): [number, number] {
  const rad = (angleDeg * Math.PI) / 180;
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  const dx = wx - x;
  const dy = wy - y;
  // Forward matrix is [[c, s], [-s, c]]; its inverse is the transpose.
  return [dx * c - dy * s, dx * s + dy * c];
}

export function pointInPolygon(px: number, py: number, pts: number[][]): boolean {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const xi = pts[i][0];
    const yi = pts[i][1];
    const xj = pts[j][0];
    const yj = pts[j][1];
    const intersect = yi > py !== yj > py && px < ((xj - xi) * (py - yi)) / (yj - yi) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

function distPointSegment(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax;
  const dy = by - ay;
  const len2 = dx * dx + dy * dy;
  if (len2 < 1e-12) return Math.hypot(px - ax, py - ay);
  let t = ((px - ax) * dx + (py - ay) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

function nearPolygon(px: number, py: number, pts: number[][], tol: number): boolean {
  if (pts.length < 3) return false;
  if (pointInPolygon(px, py, pts)) return true;
  if (tol <= 0) return false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    if (distPointSegment(px, py, pts[j][0], pts[j][1], pts[i][0], pts[i][1]) <= tol) return true;
  }
  return false;
}

function hasPolygons(pad: PadGeometry): boolean {
  return !!pad.polygons && pad.polygons.some((p) => p.length >= 3);
}

/** True when the pad is drawn as a plain circle (no custom polygons). */
export function isCirclePad(pad: PadGeometry): boolean {
  return pad.shape === 'circle' && !hasPolygons(pad);
}

/** Outline of the pad's primitive shape in pad-local coordinates. */
export function padPrimitiveOutline(pad: PadGeometry): number[][] {
  if (pad.shape === 'oval') return padLocalPoints(pad.w, pad.h, Math.min(pad.w, pad.h) / 2);
  if (pad.shape === 'roundrect') {
    return padLocalPoints(pad.w, pad.h, Math.min(pad.w, pad.h) * (pad.roundrectRatio || 0.25));
  }
  return padLocalPoints(pad.w, pad.h, 0);
}

/**
 * Pad-local polygons to fill for a non-circle pad:
 * - custom pads: anchor shape plus the custom primitives;
 * - chamfered / trapezoid (any other shape with polygons): the polygons only;
 * - otherwise: the primitive outline.
 */
export function padLocalFillPolys(pad: PadGeometry): number[][][] {
  if (hasPolygons(pad)) {
    const polys = pad.polygons!.filter((p) => p.length >= 3);
    if (pad.shape === 'custom') {
      const anchor = pad.w > 0 && pad.h > 0 ? [padLocalPoints(pad.w, pad.h, 0)] : [];
      return [...anchor, ...polys];
    }
    return polys;
  }
  return [padPrimitiveOutline(pad)];
}

/** World-space flat polygons to fill for a non-circle pad. */
export function padWorldFillPolys(pad: PadGeometry): number[][] {
  return padLocalFillPolys(pad).map((poly) => transformPoints(poly, pad.x, pad.y, pad.angle));
}

/** Pad hit test in world coordinates with a tolerance (mm). */
export function padHitTest(pad: PadGeometry, x: number, y: number, tol: number): boolean {
  if (isCirclePad(pad)) {
    const r = Math.max(pad.w, pad.h) / 2 + tol;
    return Math.hypot(x - pad.x, y - pad.y) <= r;
  }
  const [lx, ly] = worldToPadLocal(x, y, pad.x, pad.y, pad.angle);
  if (hasPolygons(pad)) {
    for (const poly of padLocalFillPolys(pad)) {
      if (nearPolygon(lx, ly, poly, tol)) return true;
    }
    return false;
  }
  const hw = pad.w / 2 + tol;
  const hh = pad.h / 2 + tol;
  return Math.abs(lx) <= hw && Math.abs(ly) <= hh;
}

/** Conservative world-space radius of a pad around its centre. */
export function padRadius(pad: PadGeometry): number {
  let r = Math.hypot(pad.w / 2, pad.h / 2);
  if (pad.polygons) {
    for (const poly of pad.polygons) {
      for (const p of poly) {
        const d = Math.hypot(p[0], p[1]);
        if (d > r) r = d;
      }
    }
  }
  return r;
}
