/**
 * Uniform-grid spatial index over integer item ids (typically indices into a
 * scene array). Built once per scene; queried by hit testing, snapping and
 * label candidate collection so none of them scan the whole board.
 */
export class SpatialGrid {
  readonly minx: number;
  readonly miny: number;
  readonly cell: number;
  readonly cols: number;
  readonly rows: number;
  private cells: (number[] | undefined)[];
  /** Items spanning too many cells; always returned by queries. */
  private oversized: number[] = [];
  private stamps: Uint32Array = new Uint32Array(64);
  private stamp = 0;
  private maxSpan: number;

  constructor(minx: number, miny: number, maxx: number, maxy: number, cellSize: number, maxSpan = 256) {
    const w = Math.max(1e-6, maxx - minx);
    const h = Math.max(1e-6, maxy - miny);
    let cell = Math.max(1e-3, cellSize);
    // Cap the number of cells to keep memory bounded.
    while ((w / cell) * (h / cell) > 1_000_000) cell *= 2;
    this.minx = minx;
    this.miny = miny;
    this.cell = cell;
    this.cols = Math.max(1, Math.ceil(w / cell));
    this.rows = Math.max(1, Math.ceil(h / cell));
    this.cells = new Array(this.cols * this.rows);
    this.maxSpan = maxSpan;
  }

  /** Pick a cell size giving roughly `perCell` items per cell. */
  static cellSizeFor(w: number, h: number, count: number, perCell = 6, minCell = 0.5): number {
    const area = Math.max(1e-6, w * h);
    const cells = Math.max(1, count / perCell);
    return Math.max(minCell, Math.sqrt(area / cells));
  }

  private cx(x: number): number {
    const i = Math.floor((x - this.minx) / this.cell);
    return i < 0 ? 0 : i >= this.cols ? this.cols - 1 : i;
  }

  private cy(y: number): number {
    const i = Math.floor((y - this.miny) / this.cell);
    return i < 0 ? 0 : i >= this.rows ? this.rows - 1 : i;
  }

  insert(id: number, minx: number, miny: number, maxx: number, maxy: number): void {
    if (!(minx <= maxx) || !(miny <= maxy)) return;
    if (id >= this.stamps.length) {
      let n = this.stamps.length;
      while (n <= id) n *= 2;
      const next = new Uint32Array(n);
      next.set(this.stamps);
      this.stamps = next;
    }
    const x0 = this.cx(minx);
    const x1 = this.cx(maxx);
    const y0 = this.cy(miny);
    const y1 = this.cy(maxy);
    if ((x1 - x0 + 1) * (y1 - y0 + 1) > this.maxSpan) {
      this.oversized.push(id);
      return;
    }
    for (let iy = y0; iy <= y1; iy++) {
      for (let ix = x0; ix <= x1; ix++) {
        const k = iy * this.cols + ix;
        const arr = this.cells[k];
        if (arr) arr.push(id);
        else this.cells[k] = [id];
      }
    }
  }

  /** Collect ids whose cells intersect the rectangle (deduplicated, unordered). */
  query(minx: number, miny: number, maxx: number, maxy: number, out: number[] = []): number[] {
    this.stamp++;
    if (this.stamp >= 0xffffffff) {
      this.stamps.fill(0);
      this.stamp = 1;
    }
    const stamp = this.stamp;
    const stamps = this.stamps;
    for (const id of this.oversized) {
      if (stamps[id] !== stamp) {
        stamps[id] = stamp;
        out.push(id);
      }
    }
    if (maxx < this.minx || maxy < this.miny) return out;
    if (minx > this.minx + this.cols * this.cell || miny > this.miny + this.rows * this.cell) return out;
    const x0 = this.cx(minx);
    const x1 = this.cx(maxx);
    const y0 = this.cy(miny);
    const y1 = this.cy(maxy);
    for (let iy = y0; iy <= y1; iy++) {
      for (let ix = x0; ix <= x1; ix++) {
        const arr = this.cells[iy * this.cols + ix];
        if (!arr) continue;
        for (let i = 0; i < arr.length; i++) {
          const id = arr[i];
          if (stamps[id] !== stamp) {
            stamps[id] = stamp;
            out.push(id);
          }
        }
      }
    }
    return out;
  }
}

/**
 * 45° hatch segments clipped to a polygon (even-odd), used for keepout areas.
 * Returns flat [x0, y0, x1, y1] tuples.
 */
export function hatchPolygon(pts: number[][], spacing: number, holes: number[][][] = []): number[][] {
  const rings = [pts, ...holes].filter((r) => r.length >= 3);
  if (!rings.length || spacing <= 0) return [];
  // Lines x − y = k. Parametrise along the line by x.
  let kmin = Infinity;
  let kmax = -Infinity;
  for (const p of pts) {
    const k = p[0] - p[1];
    if (k < kmin) kmin = k;
    if (k > kmax) kmax = k;
  }
  const out: number[][] = [];
  const maxLines = 2000;
  const step = Math.max(spacing, (kmax - kmin) / maxLines);
  const start = Math.ceil(kmin / step) * step;
  const xs: number[] = [];
  for (let k = start; k <= kmax; k += step) {
    xs.length = 0;
    for (const ring of rings) {
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const ax = ring[j][0];
        const ay = ring[j][1];
        const bx = ring[i][0];
        const by = ring[i][1];
        const ka = ax - ay - k;
        const kb = bx - by - k;
        if ((ka > 0) === (kb > 0)) continue;
        const t = ka / (ka - kb);
        xs.push(ax + (bx - ax) * t);
      }
    }
    if (xs.length < 2) continue;
    xs.sort((a, b) => a - b);
    for (let i = 0; i + 1 < xs.length; i += 2) {
      const x0 = xs[i];
      const x1 = xs[i + 1];
      if (x1 - x0 < 1e-6) continue;
      out.push([x0, x0 - k, x1, x1 - k]);
    }
  }
  return out;
}
