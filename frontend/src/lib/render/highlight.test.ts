import { describe, expect, it } from 'vitest';
import { stackedAlpha, zoneHit } from './SceneViewport';

describe('stackedAlpha', () => {
  it('areas on all layers together are as strong as the setting', () => {
    for (const layers of [1, 2, 4, 6]) {
      const a = stackedAlpha(0.25, layers);
      expect(1 - Math.pow(1 - a, layers)).toBeCloseTo(0.25, 9);
    }
    expect(stackedAlpha(0, 6)).toBe(0);
  });
});

describe('zoneHit', () => {
  const z = { points: [[0, 0], [10, 0], [10, 10], [0, 10]], holes: [[[4, 4], [6, 4], [6, 6], [4, 6]]] };
  it('catches copper, not the gap in it', () => {
    expect(zoneHit(z, 2, 2, 0.1, false)).toBe(true);
    expect(zoneHit(z, 5, 5, 0.1, false)).toBe(false);
  });
  it('with only the outline shown, catches only the border', () => {
    expect(zoneHit(z, 2, 2, 0.1, true)).toBe(false);
    expect(zoneHit(z, 0.05, 5, 0.1, true)).toBe(true);
    expect(zoneHit(z, 4.05, 5, 0.1, true)).toBe(true);
  });
});
