import { describe, expect, it } from 'vitest';
import { stackedAlpha } from './SceneViewport';

describe('stackedAlpha', () => {
  it('areas on all layers together are as strong as the setting', () => {
    for (const layers of [1, 2, 4, 6]) {
      const a = stackedAlpha(0.25, layers);
      expect(1 - Math.pow(1 - a, layers)).toBeCloseTo(0.25, 9);
    }
    expect(stackedAlpha(0, 6)).toBe(0);
  });
});
