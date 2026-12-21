import { describe, expect, it } from 'vitest';
import { DEFAULT_PIN_NAME_OFFSET, pinTextLayout, svgBaseline, svgRotate, svgTextAnchor } from './pinText';

describe('pinTextLayout', () => {
  it('places horizontal names inside the body and numbers above the pin', () => {
    // Pin on the left side, pointing right into the body (inner end at x=0).
    const l = pinTextLayout({ x: -2.54, y: 0, ex: 0, ey: 0 }, 0.5);
    expect(l.vertical).toBe(false);
    expect(l.name).toEqual({ x: 0.5, y: 0, rotation: 0, ax: 0, ay: 0.5 });
    expect(l.number.rotation).toBe(0);
    expect(l.number.y).toBeLessThan(0);
    expect(l.number.ay).toBe(1);
    // Right-side pin pointing left: name ends at the anchor.
    expect(pinTextLayout({ x: 2.54, y: 0, ex: 0, ey: 0 }, 0.5).name.ax).toBe(1);
  });

  it('rotates vertical pin names and numbers to read bottom-to-top', () => {
    // Top pin pointing down into the body (page Y down).
    const top = pinTextLayout({ x: 0, y: -2.54, ex: 0, ey: 0 }, 0.5);
    expect(top.vertical).toBe(true);
    expect(top.name.rotation).toBeCloseTo(-Math.PI / 2);
    expect(top.name.y).toBeCloseTo(0.5);
    expect(top.name.ax).toBe(1); // grows downward into the body
    expect(top.number.rotation).toBeCloseTo(-Math.PI / 2);
    expect(top.number.x).toBeLessThan(0); // left of the pin line
    // Bottom pin pointing up.
    const bottom = pinTextLayout({ x: 0, y: 2.54, ex: 0, ey: 0 }, 0.5);
    expect(bottom.name.ax).toBe(0);
    expect(bottom.name.y).toBeCloseTo(-0.5);
  });

  it('uses outside placement when the name offset is 0', () => {
    const h = pinTextLayout({ x: -2.54, y: 0, ex: 0, ey: 0 }, 0);
    expect(h.inside).toBe(false);
    expect(h.name.y).toBeLessThan(0); // above
    expect(h.number.y).toBeGreaterThan(0); // below
    const v = pinTextLayout({ x: 0, y: -2.54, ex: 0, ey: 0 }, 0);
    expect(v.name.x).toBeLessThan(0);
    expect(v.number.x).toBeGreaterThan(0);
    expect(v.name.rotation).toBeCloseTo(-Math.PI / 2);
  });

  it('defaults to KiCad offset and maps to SVG attributes', () => {
    const l = pinTextLayout({ x: -2.54, y: 0, ex: 0, ey: 0 }, undefined);
    expect(l.name.x).toBeCloseTo(DEFAULT_PIN_NAME_OFFSET);
    expect(svgTextAnchor(0)).toBe('start');
    expect(svgTextAnchor(1)).toBe('end');
    expect(svgBaseline(1)).toBe('text-after-edge');
    expect(svgRotate({ x: 1, y: 2, rotation: -Math.PI / 2, ax: 0, ay: 0 })).toBe('rotate(-90 1 2)');
    expect(svgRotate({ x: 1, y: 2, rotation: 0, ax: 0, ay: 0 })).toBeUndefined();
  });
});
