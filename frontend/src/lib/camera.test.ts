import { describe, expect, it } from 'vitest';
import { Camera } from './camera';

function close(a: number, b: number, eps = 1e-6) {
  expect(Math.abs(a - b)).toBeLessThan(eps);
}

describe('Camera', () => {
  it('keeps the world point under the cursor fixed while zooming', () => {
    const cam = new Camera();
    cam.centerX = 100;
    cam.centerY = 50;
    cam.scale = 10;
    const vw = 800;
    const vh = 600;
    const sx = 620;
    const sy = 140;
    const before = cam.screenToWorld(sx, sy, vw, vh);
    cam.zoomAt(sx, sy, 2.0, vw, vh);
    const after = cam.screenToWorld(sx, sy, vw, vh);
    close(before.x, after.x);
    close(before.y, after.y);
    expect(cam.scale).toBe(20);
  });

  it('keeps the cursor anchor fixed when flipped horizontally', () => {
    const cam = new Camera();
    cam.flipX = true;
    cam.centerX = 25;
    cam.centerY = 10;
    cam.scale = 4;
    const before = cam.screenToWorld(500, 200, 1000, 700);
    cam.zoomAt(500, 200, 0.25, 1000, 700);
    const after = cam.screenToWorld(500, 200, 1000, 700);
    close(before.x, after.x);
    close(before.y, after.y);
  });

  it('fits an extent inside the viewport with padding', () => {
    const cam = new Camera();
    cam.fit({ x: 0, y: 0, w: 420, h: 297 }, 1000, 700, 50);
    expect(cam.centerX).toBeCloseTo(210);
    expect(cam.centerY).toBeCloseTo(148.5);
    expect(cam.scale).toBeCloseTo(600 / 297, 5);
    const tl = cam.worldToScreen(0, 0, 1000, 700);
    const br = cam.worldToScreen(420, 297, 1000, 700);
    expect(tl.x).toBeGreaterThanOrEqual(49);
    expect(br.x).toBeLessThanOrEqual(951);
  });

  it('pans opposite to drag direction in screen space', () => {
    const cam = new Camera();
    cam.scale = 10;
    const before = cam.worldToScreen(10, 10, 800, 600);
    cam.panByPixels(30, -20);
    const after = cam.worldToScreen(10, 10, 800, 600);
    close(after.x, before.x + 30);
    close(after.y, before.y - 20);
  });
});
