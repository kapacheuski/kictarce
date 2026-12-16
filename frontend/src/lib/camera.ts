/** Camera math with cursor-centred zoom and optional horizontal flip. */

export interface Extent {
  x: number;
  y: number;
  w: number;
  h: number;
}

export class Camera {
  centerX = 0;
  centerY = 0;
  scale = 8; // CSS pixels per mm
  flipX = false;
  minScale = 0.15;
  maxScale = 400;

  clone(): Camera {
    const c = new Camera();
    c.centerX = this.centerX;
    c.centerY = this.centerY;
    c.scale = this.scale;
    c.flipX = this.flipX;
    return c;
  }

  worldToScreen(wx: number, wy: number, vw: number, vh: number): { x: number; y: number } {
    const dx = (wx - this.centerX) * this.scale;
    const dy = (wy - this.centerY) * this.scale;
    return {
      x: vw / 2 + (this.flipX ? -dx : dx),
      y: vh / 2 + dy,
    };
  }

  screenToWorld(sx: number, sy: number, vw: number, vh: number): { x: number; y: number } {
    const sdx = (sx - vw / 2) / this.scale;
    const dx = this.flipX ? -sdx : sdx;
    const dy = (sy - vh / 2) / this.scale;
    return { x: this.centerX + dx, y: this.centerY + dy };
  }

  panByPixels(dxPixels: number, dyPixels: number): void {
    const dx = (this.flipX ? -dxPixels : dxPixels) / this.scale;
    this.centerX -= dx;
    this.centerY -= dyPixels / this.scale;
  }

  zoomAt(sx: number, sy: number, factor: number, vw: number, vh: number): void {
    const before = this.screenToWorld(sx, sy, vw, vh);
    const nextScale = Math.max(this.minScale, Math.min(this.maxScale, this.scale * factor));
    if (nextScale === this.scale) return;
    this.scale = nextScale;
    // Keep the world point that was under the cursor fixed.
    const sdx = (sx - vw / 2) / this.scale;
    const dx = this.flipX ? -sdx : sdx;
    const dy = (sy - vh / 2) / this.scale;
    this.centerX = before.x - dx;
    this.centerY = before.y - dy;
  }

  fit(extent: Extent, vw: number, vh: number, padding = 40): void {
    const w = Math.max(1e-3, extent.w);
    const h = Math.max(1e-3, extent.h);
    const availW = Math.max(20, vw - padding * 2);
    const availH = Math.max(20, vh - padding * 2);
    this.scale = Math.max(this.minScale, Math.min(this.maxScale, Math.min(availW / w, availH / h)));
    this.centerX = extent.x + extent.w / 2;
    this.centerY = extent.y + extent.h / 2;
  }

  zoomPercent(baseScale = 8): number {
    return Math.round((this.scale / baseScale) * 100);
  }
}
