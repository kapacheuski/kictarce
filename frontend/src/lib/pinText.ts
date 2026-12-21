// Placement of schematic pin names and numbers, shared by the schematic
// viewer (SceneViewport) and the library symbol preview (LibraryPreview).
//
// Coordinates are page coordinates (Y down). `rotation` follows the Pixi /
// SVG convention (radians, positive = clockwise on screen): vertical pins use
// -π/2 so their texts read bottom-to-top along the pin, like KiCad. `ax`/`ay`
// are text anchors (0 = start/top, 0.5 = centre, 1 = end/bottom) in the
// text's own (unrotated) frame; rotation is about the anchor point.

/** KiCad's default pin name offset (20 mil) when a symbol does not set one. */
export const DEFAULT_PIN_NAME_OFFSET = 0.508;
/** Gap between the pin line and texts placed beside it. */
export const PIN_TEXT_GAP = 0.16;

export interface PinGeometry {
  x: number;
  y: number;
  ex: number;
  ey: number;
}

export interface PinTextPlacement {
  x: number;
  y: number;
  rotation: number;
  ax: number;
  ay: number;
}

export interface PinTextLayout {
  name: PinTextPlacement;
  number: PinTextPlacement;
  vertical: boolean;
  /** Names drawn inside the body (offset > 0) or above/left of the pin line. */
  inside: boolean;
}

/**
 * KiCad rules: with a pin name offset > 0 the name sits inside the body, at
 * that distance from the pin's inner end, and the number sits above (left of,
 * for vertical pins) the pin line. With offset 0 ("outside") the name sits
 * above / left of the pin line and the number below / right of it.
 */
export function pinTextLayout(pin: PinGeometry, nameOffset?: number | null, gap = PIN_TEXT_GAP): PinTextLayout {
  const dx = pin.ex - pin.x;
  const dy = pin.ey - pin.y;
  const len = Math.hypot(dx, dy) || 1;
  const ux = dx / len;
  const uy = dy / len;
  const vertical = Math.abs(uy) > Math.abs(ux);
  const rotation = vertical ? -Math.PI / 2 : 0;
  const offset = nameOffset == null ? DEFAULT_PIN_NAME_OFFSET : nameOffset;
  const inside = offset > 0;
  const midX = (pin.x + pin.ex) / 2;
  const midY = (pin.y + pin.ey) / 2;
  // "Above" the pin line: screen up for horizontal pins, screen left for
  // vertical (rotated) pins; "below" is the opposite side.
  const above = (): PinTextPlacement =>
    vertical
      ? { x: midX - gap, y: midY, rotation, ax: 0.5, ay: 1 }
      : { x: midX, y: midY - gap, rotation, ax: 0.5, ay: 1 };
  const below = (): PinTextPlacement =>
    vertical
      ? { x: midX + gap, y: midY, rotation, ax: 0.5, ay: 0 }
      : { x: midX, y: midY + gap, rotation, ax: 0.5, ay: 0 };

  let name: PinTextPlacement;
  let number: PinTextPlacement;
  if (inside) {
    const nx = pin.ex + ux * offset;
    const ny = pin.ey + uy * offset;
    // The name grows from the body edge into the body: for horizontal pins
    // pointing right it starts at the anchor; rotated vertical names extend
    // along local +x = screen up, so pins pointing down end at the anchor.
    const ax = vertical ? (uy > 0 ? 1 : 0) : ux > 0 ? 0 : 1;
    name = { x: nx, y: ny, rotation, ax, ay: 0.5 };
    number = above();
  } else {
    name = above();
    number = below();
  }
  return { name, number, vertical, inside };
}

/** SVG `text-anchor` for a horizontal anchor fraction. */
export function svgTextAnchor(ax: number): 'start' | 'middle' | 'end' {
  return ax <= 0.25 ? 'start' : ax >= 0.75 ? 'end' : 'middle';
}

/** SVG `dominant-baseline` for a vertical anchor fraction. */
export function svgBaseline(ay: number): 'text-before-edge' | 'central' | 'text-after-edge' {
  return ay <= 0.25 ? 'text-before-edge' : ay >= 0.75 ? 'text-after-edge' : 'central';
}

/** SVG transform rotating a text about its anchor point. */
export function svgRotate(p: PinTextPlacement): string | undefined {
  return p.rotation ? `rotate(${(p.rotation * 180) / Math.PI} ${p.x} ${p.y})` : undefined;
}
