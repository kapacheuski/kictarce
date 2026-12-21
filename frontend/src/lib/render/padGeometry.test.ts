import { describe, expect, it } from 'vitest';
import { padHitTest, transformPoints, worldToPadLocal } from './padGeometry';

function toWorld(lx: number, ly: number, x: number, y: number, angle: number): [number, number] {
  const flat = transformPoints([[lx, ly]], x, y, angle);
  return [flat[0], flat[1]];
}

describe('pad geometry', () => {
  it('worldToPadLocal is the exact inverse of transformPoints', () => {
    for (const angle of [0, 30, 45, 90, 135, 210, -60]) {
      const [wx, wy] = toWorld(1.3, -0.4, 5, -2, angle);
      const [lx, ly] = worldToPadLocal(wx, wy, 5, -2, angle);
      expect(lx).toBeCloseTo(1.3, 9);
      expect(ly).toBeCloseTo(-0.4, 9);
    }
  });

  it('hits a 45° rotated rect pad along its long axis only', () => {
    const pad = { shape: 'rect', x: 10, y: 10, angle: 45, w: 2, h: 0.5 };
    // Points inside the pad along its local x axis (long side).
    for (const lx of [-0.9, -0.5, 0.5, 0.9]) {
      const [wx, wy] = toWorld(lx, 0, pad.x, pad.y, pad.angle);
      expect(padHitTest(pad, wx, wy, 0)).toBe(true);
    }
    // Same distance along the local y axis is outside (h/2 = 0.25).
    for (const ly of [-0.9, 0.9]) {
      const [wx, wy] = toWorld(0, ly, pad.x, pad.y, pad.angle);
      expect(padHitTest(pad, wx, wy, 0)).toBe(false);
    }
    // A point on the perpendicular diagonal (where a wrong rotation sign
    // would put the long axis) must miss.
    const s = 0.9 / Math.SQRT2;
    expect(padHitTest(pad, pad.x + s, pad.y + s, 0)).toBe(false);
  });

  it('hit-tests custom polygon pads in pad-local coordinates', () => {
    // Triangle primitive extending to local +x; pad rotated 90°.
    const pad = {
      shape: 'custom',
      x: 0,
      y: 0,
      angle: 90,
      w: 0.2,
      h: 0.2,
      polygons: [
        [
          [0, -0.3],
          [2, 0],
          [0, 0.3],
        ],
      ],
    };
    const [wx, wy] = toWorld(1.5, 0, 0, 0, 90);
    expect(padHitTest(pad, wx, wy, 0)).toBe(true);
    const [mx, my] = toWorld(-1.5, 0, 0, 0, 90);
    expect(padHitTest(pad, mx, my, 0)).toBe(false);
  });
});
