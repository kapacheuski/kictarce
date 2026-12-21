import { describe, expect, it } from 'vitest';
import { SpatialGrid, hatchPolygon } from './spatialGrid';

describe('SpatialGrid', () => {
  it('returns items intersecting the query rectangle exactly once', () => {
    const g = new SpatialGrid(0, 0, 100, 100, 5);
    g.insert(0, 1, 1, 2, 2);
    g.insert(1, 50, 50, 60, 60);
    g.insert(2, 0, 0, 100, 100); // spans everything → oversized
    g.insert(3, 98, 98, 99, 99);
    expect(g.query(0, 0, 3, 3).sort()).toEqual([0, 2]);
    expect(g.query(55, 55, 56, 56).sort()).toEqual([1, 2]);
    expect(g.query(40, 40, 99, 99).sort()).toEqual([1, 2, 3]);
  });

  it('matches a linear scan on random data', () => {
    const g = new SpatialGrid(-10, -10, 110, 110, 3);
    const boxes: number[][] = [];
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 500; i++) {
      const x = rnd() * 100;
      const y = rnd() * 100;
      const b = [x, y, x + rnd() * 4, y + rnd() * 4];
      boxes.push(b);
      g.insert(i, b[0], b[1], b[2], b[3]);
    }
    const q = [30, 30, 45, 41];
    const got = new Set(g.query(q[0], q[1], q[2], q[3]));
    for (let i = 0; i < boxes.length; i++) {
      const b = boxes[i];
      const hit = !(b[2] < q[0] || b[0] > q[2] || b[3] < q[1] || b[1] > q[3]);
      if (hit) expect(got.has(i)).toBe(true);
    }
  });
});

describe('hatchPolygon', () => {
  it('clips 45° hatch lines to a square', () => {
    const segs = hatchPolygon(
      [
        [0, 0],
        [10, 0],
        [10, 10],
        [0, 10],
      ],
      1,
    );
    expect(segs.length).toBeGreaterThan(10);
    for (const [x0, y0, x1, y1] of segs) {
      for (const v of [x0, y0, x1, y1]) {
        expect(v).toBeGreaterThanOrEqual(-1e-9);
        expect(v).toBeLessThanOrEqual(10 + 1e-9);
      }
      expect(x0 - y0).toBeCloseTo(x1 - y1, 9);
    }
  });
});
