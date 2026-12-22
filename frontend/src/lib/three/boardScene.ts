// three.js scene for a whole board: extruded outline with drill holes, solder
// mask, exposed copper, copper under the mask, silkscreen, and the footprints'
// 3D models (STEP / VRML) placed like KiCad's 3D viewer. Loaded lazily by
// Board3DView.svelte so three.js stays out of the main bundle.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { BoardModelResolution, PcbFootprint, PcbScene } from '../types';
import { isCirclePad, padWorldFillPolys } from '../render/padGeometry';
import { disposeObject, kicadPlacement, loadModelObject, type PlacedModel } from './modelScene';

export interface BoardLoadProgress {
  /** Model instances placed so far / to place. */
  placed: number;
  total: number;
  /** Footprints whose model(s) could not be found or loaded. */
  missing: { ref: string; path: string; reason: string }[];
  triangles: number;
  done: boolean;
}

export interface BoardLayerToggles {
  components: boolean;
  silkscreen: boolean;
}

type V2 = [number, number];

// --- colours -----------------------------------------------------------------

const MASK_COLORS: Record<string, number> = {
  green: 0x14532d,
  'light green': 0x3c8c46,
  'saturated green': 0x0f7a2a,
  red: 0x8c1414,
  'light red': 0xc83c3c,
  'red/orange': 0xb4461e,
  blue: 0x0f2f7a,
  'light blue': 0x3c6eb4,
  'dark blue': 0x0a1446,
  purple: 0x3c145a,
  'light purple': 0x7846a0,
  black: 0x141414,
  'matte black': 0x0f0f0f,
  white: 0xe6e6e6,
  yellow: 0xbebe1e,
};

const SILK_COLORS: Record<string, number> = {
  white: 0xf0f0f0,
  black: 0x141414,
  yellow: 0xe6d214,
  blue: 0x2850c8,
  red: 0xc81e1e,
  green: 0x28a03c,
};

function parseColor(raw: string | undefined, table: Record<string, number>, fallback: number): THREE.Color {
  const v = (raw || '').trim();
  if (/^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(v)) return new THREE.Color(v.slice(0, 7));
  const named = table[v.toLowerCase()];
  return new THREE.Color(named ?? fallback);
}

function stackupColor(scene: PcbScene, type: RegExp): string | undefined {
  return scene.stackup.find((l) => type.test(l.type || ''))?.color;
}

// --- flat geometry builder ---------------------------------------------------

/** Accumulates triangulated flat polygons at fixed Z into one geometry. */
class FlatBuilder {
  private pos: number[] = [];
  constructor(private z: number, private up: boolean) {}

  polygon(contour: V2[], holes: V2[][] = []) {
    if (contour.length < 3) return;
    const c = contour.map(([x, y]) => new THREE.Vector2(x, y));
    const h = holes.filter((p) => p.length >= 3).map((p) => p.map(([x, y]) => new THREE.Vector2(x, y)));
    if (THREE.ShapeUtils.isClockWise(c)) c.reverse();
    for (const hole of h) if (!THREE.ShapeUtils.isClockWise(hole)) hole.reverse();
    const tris = THREE.ShapeUtils.triangulateShape(c, h);
    const all = [...c, ...h.flat()];
    for (const [a, b, d] of tris) {
      const order = this.up ? [a, b, d] : [a, d, b];
      for (const i of order) this.pos.push(all[i].x, all[i].y, this.z);
    }
  }

  circle(cx: number, cy: number, r: number, segments = 16) {
    if (r <= 0) return;
    for (let i = 0; i < segments; i++) {
      const a0 = (i / segments) * Math.PI * 2;
      const a1 = ((i + 1) / segments) * Math.PI * 2;
      const p0: V2 = [cx + r * Math.cos(a0), cy + r * Math.sin(a0)];
      const p1: V2 = [cx + r * Math.cos(a1), cy + r * Math.sin(a1)];
      if (this.up) this.pos.push(cx, cy, this.z, p0[0], p0[1], this.z, p1[0], p1[1], this.z);
      else this.pos.push(cx, cy, this.z, p1[0], p1[1], this.z, p0[0], p0[1], this.z);
    }
  }

  /** Stroke with round caps/joins. */
  segment(a: V2, b: V2, width: number) {
    const r = width / 2;
    if (r <= 0) return;
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const len = Math.hypot(dx, dy);
    const seg = r > 0.3 ? 16 : 8;
    this.circle(a[0], a[1], r, seg);
    if (len < 1e-6) return;
    const nx = (-dy / len) * r;
    const ny = (dx / len) * r;
    this.polygon([
      [a[0] + nx, a[1] + ny],
      [b[0] + nx, b[1] + ny],
      [b[0] - nx, b[1] - ny],
      [a[0] - nx, a[1] - ny],
    ]);
    this.circle(b[0], b[1], r, seg);
  }

  polyline(points: V2[], width: number) {
    for (let i = 0; i < points.length - 1; i++) this.segment(points[i], points[i + 1], width);
  }

  get empty() {
    return this.pos.length === 0;
  }

  build(): THREE.BufferGeometry {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.pos, 3));
    const n = new Float32Array(this.pos.length);
    for (let i = 2; i < n.length; i += 3) n[i] = this.up ? 1 : -1;
    g.setAttribute('normal', new THREE.BufferAttribute(n, 3));
    return g;
  }
}

// --- board outline -----------------------------------------------------------

/** KiCad Y-down mm → 3D Y-up. */
const flip = (p: number[]): V2 => [p[0], -p[1]];

function signedArea(loop: V2[]): number {
  let a = 0;
  for (let i = 0, j = loop.length - 1; i < loop.length; j = i++) a += (loop[j][0] - loop[i][0]) * (loop[j][1] + loop[i][1]);
  return a / 2;
}

function pointInLoop(x: number, y: number, loop: V2[]): boolean {
  let inside = false;
  for (let i = 0, j = loop.length - 1; i < loop.length; j = i++) {
    const [xi, yi] = loop[i];
    const [xj, yj] = loop[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

interface Outer {
  loop: V2[];
  holes: V2[][];
  box: [number, number, number, number];
}

function bbox(loop: V2[]): [number, number, number, number] {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of loop) {
    if (x < x0) x0 = x;
    if (y < y0) y0 = y;
    if (x > x1) x1 = x;
    if (y > y1) y1 = y;
  }
  return [x0, y0, x1, y1];
}

/** Nest Edge.Cuts loops: even depth = board outline, odd depth = cutout. */
function nestOutline(loops: number[][][]): Outer[] {
  const items = loops
    .map((l) => l.map(flip))
    .filter((l) => l.length >= 3)
    .map((loop) => ({ loop, area: Math.abs(signedArea(loop)) }))
    .sort((a, b) => b.area - a.area);
  const outers: Outer[] = [];
  const depth: number[] = [];
  const parent: number[] = [];
  items.forEach((item, i) => {
    const [px, py] = item.loop[0];
    let d = 0;
    let p = -1;
    for (let j = 0; j < i; j++) {
      if (pointInLoop(px, py, items[j].loop)) {
        d++;
        p = j; // smallest container so far (sorted by area desc)
      }
    }
    depth.push(d);
    parent.push(p);
  });
  const outerIndex = new Map<number, number>();
  items.forEach((item, i) => {
    if (depth[i] % 2 === 0) {
      outerIndex.set(i, outers.length);
      outers.push({ loop: item.loop, holes: [], box: bbox(item.loop) });
    }
  });
  items.forEach((item, i) => {
    if (depth[i] % 2 === 1 && parent[i] >= 0) outers[outerIndex.get(parent[i])!]?.holes.push(item.loop);
  });
  return outers;
}

function circleLoop(cx: number, cy: number, r: number, segments: number): V2[] {
  const out: V2[] = [];
  for (let i = 0; i < segments; i++) {
    const a = (i / segments) * Math.PI * 2;
    out.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
  }
  return out;
}

/** Slot (oval drill) as a closed loop in 3D coordinates. */
function slotLoop(cx: number, cy: number, w: number, h: number, angleDeg: number): V2[] {
  const r = Math.min(w, h) / 2;
  const half = Math.max(w, h) / 2 - r;
  const local: V2[] = [];
  const steps = 8;
  const along = w >= h; // slot axis along pad x
  for (let i = 0; i <= steps; i++) {
    const a = -Math.PI / 2 + (i / steps) * Math.PI;
    local.push([half + r * Math.cos(a), r * Math.sin(a)]);
  }
  for (let i = 0; i <= steps; i++) {
    const a = Math.PI / 2 + (i / steps) * Math.PI;
    local.push([-half + r * Math.cos(a), r * Math.sin(a)]);
  }
  const rad = THREE.MathUtils.degToRad(angleDeg) + (along ? 0 : Math.PI / 2);
  const c = Math.cos(rad);
  const s = Math.sin(rad);
  return local.map(([x, y]) => [cx + x * c - y * s, cy + x * s + y * c]);
}

const MAX_BOARD_HOLES = 4000;

// --- scene -------------------------------------------------------------------

interface ModelInstance {
  ref: string;
  footprint: PcbFootprint;
  holder: THREE.Group;
}

export class BoardScene {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private boardGroup = new THREE.Group();
  private silkGroup = new THREE.Group();
  private componentGroup = new THREE.Group();
  private selectionGroup = new THREE.Group();
  private resizeObserver: ResizeObserver;
  private frame = 0;
  private instances: ModelInstance[] = [];
  private modelCache = new Map<string, Promise<{ object: THREE.Object3D; triangles: number }>>();
  private boardBox = new THREE.Box3();
  private thickness = 1.6;
  private down: { x: number; y: number } | null = null;
  onPick: ((ref: string | null) => void) | null = null;

  constructor(private container: HTMLElement, dark: boolean) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(this.renderer.domElement);
    this.renderer.domElement.style.display = 'block';
    this.renderer.domElement.style.touchAction = 'none';

    THREE.Object3D.DEFAULT_UP.set(0, 0, 1);
    this.camera = new THREE.PerspectiveCamera(30, 1, 0.1, 100000);
    this.camera.up.set(0, 0, 1);

    // Symmetric lighting so the bottom side reads as well as the top.
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0xb0b0bc, 1.3));
    const key = new THREE.DirectionalLight(0xffffff, 1.6);
    key.position.set(60, -80, 120);
    this.scene.add(key);
    const under = new THREE.DirectionalLight(0xffffff, 1.3);
    under.position.set(-60, 80, -120);
    this.scene.add(under);
    this.scene.add(this.boardGroup, this.silkGroup, this.componentGroup, this.selectionGroup);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = false;
    this.controls.screenSpacePanning = true;
    this.controls.zoomToCursor = true;
    this.controls.addEventListener('change', () => this.render());

    const el = this.renderer.domElement;
    el.addEventListener('pointerdown', this.onPointerDown);
    el.addEventListener('pointerup', this.onPointerUp);

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(container);
    this.setTheme(dark);
    this.resize();
  }

  setTheme(dark: boolean) {
    this.scene.background = new THREE.Color(dark ? 0x0b1119 : 0xe9edf2);
    this.render();
  }

  setToggles(t: BoardLayerToggles) {
    this.componentGroup.visible = t.components;
    this.silkGroup.visible = t.silkscreen;
    this.render();
  }

  private resize() {
    const w = Math.max(1, this.container.clientWidth);
    const h = Math.max(1, this.container.clientHeight);
    this.renderer.setSize(w, h, false);
    this.renderer.domElement.style.width = `${w}px`;
    this.renderer.domElement.style.height = `${h}px`;
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.render();
  }

  render() {
    if (this.frame) return;
    this.frame = requestAnimationFrame(() => {
      this.frame = 0;
      this.renderer.render(this.scene, this.camera);
    });
  }

  private clearGroup(group: THREE.Group, dispose = true) {
    for (const child of [...group.children]) {
      group.remove(child);
      if (dispose) disposeObject(child);
    }
  }

  private clearModels() {
    // Instances share geometry/materials with the cached originals: drop the
    // instances, then dispose each cached original once.
    this.clearGroup(this.componentGroup, false);
    this.clearGroup(this.selectionGroup);
    for (const p of this.modelCache.values()) p.then(({ object }) => disposeObject(object)).catch(() => {});
    this.modelCache.clear();
    this.instances = [];
  }

  // --- board body and flat layers ---------------------------------------

  buildBoard(pcb: PcbScene) {
    this.clearGroup(this.boardGroup);
    this.clearGroup(this.silkGroup);
    const t = (this.thickness = pcb.boardThickness && pcb.boardThickness > 0 ? pcb.boardThickness : 1.6);
    const maskTop = parseColor(stackupColor(pcb, /top solder mask/i), MASK_COLORS, MASK_COLORS.green);
    const maskBottom = parseColor(stackupColor(pcb, /bottom solder mask/i), MASK_COLORS, maskTop.getHex());
    const silkTop = parseColor(stackupColor(pcb, /top silk/i), SILK_COLORS, SILK_COLORS.white);
    const silkBottom = parseColor(stackupColor(pcb, /bottom silk/i), SILK_COLORS, silkTop.getHex());

    // Outline (fallback: the scene extent as a rectangle).
    let outers = nestOutline(pcb.boardOutline || []);
    if (!outers.length) {
      const e = pcb.extent;
      const loop: V2[] = [
        [e.x, -e.y],
        [e.x + e.w, -e.y],
        [e.x + e.w, -(e.y + e.h)],
        [e.x, -(e.y + e.h)],
      ];
      outers = [{ loop, holes: [], box: bbox(loop) }];
    }

    // Drill holes: plated/non-plated pads, then vias (largest first so the cap
    // keeps the visually important ones).
    const holes: { x: number; y: number; loop: () => V2[]; size: number }[] = [];
    for (const pad of pcb.pads) {
      if (!pad.drill || pad.drill.w <= 0) continue;
      const x = pad.x;
      const y = -pad.y;
      const d = pad.drill;
      const oval = d.oval && Math.abs(d.w - d.h) > 1e-3;
      holes.push({
        x,
        y,
        size: Math.max(d.w, d.h),
        loop: () => (oval ? slotLoop(x, y, d.w, d.h, pad.angle) : circleLoop(x, y, d.w / 2, d.w > 1 ? 24 : 12)),
      });
    }
    for (const via of pcb.vias) {
      if (via.drill <= 0) continue;
      const x = via.x;
      const y = -via.y;
      holes.push({ x, y, size: via.drill, loop: () => circleLoop(x, y, via.drill / 2, 8) });
    }
    holes.sort((a, b) => b.size - a.size);
    for (const h of holes.slice(0, MAX_BOARD_HOLES)) {
      const outer = outers.find(
        (o) => h.x >= o.box[0] && h.x <= o.box[2] && h.y >= o.box[1] && h.y <= o.box[3] && pointInLoop(h.x, h.y, o.loop),
      );
      outer?.holes.push(h.loop());
    }

    const fr4 = new THREE.MeshStandardMaterial({ color: 0x6b5a2e, roughness: 0.9, metalness: 0 });
    const maskMatTop = new THREE.MeshStandardMaterial({ color: maskTop, roughness: 0.45, metalness: 0.05 });
    const maskMatBottom = new THREE.MeshStandardMaterial({ color: maskBottom, roughness: 0.45, metalness: 0.05 });
    for (const o of outers) {
      const shape = new THREE.Shape(o.loop.map(([x, y]) => new THREE.Vector2(x, y)));
      for (const hole of o.holes) shape.holes.push(new THREE.Path(hole.map(([x, y]) => new THREE.Vector2(x, y))));
      let geom: THREE.BufferGeometry;
      try {
        geom = new THREE.ExtrudeGeometry(shape, { depth: t, bevelEnabled: false, curveSegments: 8 });
      } catch {
        geom = new THREE.ExtrudeGeometry(new THREE.Shape(o.loop.map(([x, y]) => new THREE.Vector2(x, y))), {
          depth: t,
          bevelEnabled: false,
        });
      }
      // ExtrudeGeometry: group 0 = caps (both), group 1 = sides. Split caps by
      // facing so top and bottom can carry their own mask colour.
      const mesh = new THREE.Mesh(geom, [maskMatTop, fr4, maskMatBottom]);
      splitCapGroups(geom);
      mesh.position.z = -t;
      mesh.name = 'board';
      this.boardGroup.add(mesh);
    }

    // Copper under the mask (tracks/zones on outer layers) shows as a lighter mask tint.
    const eps = Math.max(0.004, t * 0.004);
    const tint = (c: THREE.Color) => c.clone().lerp(new THREE.Color(0xffffff), 0.12).multiplyScalar(1.15);
    const under = { top: new FlatBuilder(eps, true), bottom: new FlatBuilder(-t - eps, false) };
    const side = (layer: string) => (layer === 'F.Cu' ? under.top : layer === 'B.Cu' ? under.bottom : null);
    for (const z of pcb.zones) {
      if (z.outlineOnly || z.keepout) continue;
      const b = side(z.layer);
      if (b) b.polygon(z.points.map(flip), (z.holes || []).map((h) => h.map(flip)));
    }
    for (const tr of pcb.tracks) side(tr.layer)?.segment(flip(tr.start), flip(tr.end), tr.width);
    for (const ar of pcb.arcs) side(ar.layer)?.polyline(ar.points.map(flip), ar.width);
    this.addFlat(under.top, tint(maskTop), 1);
    this.addFlat(under.bottom, tint(maskBottom), 1);

    // Exposed copper: pads and via annular rings (vias are tented in most
    // boards, so only pads count as exposed).
    const copper = { top: new FlatBuilder(eps * 2, true), bottom: new FlatBuilder(-t - eps * 2, false) };
    for (const pad of pcb.pads) {
      const onTop = pad.layers.includes('F.Cu') || pad.layers.includes('*.Cu');
      const onBottom = pad.layers.includes('B.Cu') || pad.layers.includes('*.Cu');
      if (!onTop && !onBottom) continue;
      const drill = pad.drill && pad.drill.w > 0 ? pad.drill : null;
      const holeLoops: V2[][] = drill
        ? [drill.oval && Math.abs(drill.w - drill.h) > 1e-3 ? slotLoop(pad.x, -pad.y, drill.w, drill.h, pad.angle) : circleLoop(pad.x, -pad.y, drill.w / 2, 16)]
        : [];
      for (const [enabled, b] of [
        [onTop, copper.top],
        [onBottom, copper.bottom],
      ] as const) {
        if (!enabled) continue;
        if (isCirclePad(pad)) {
          const r = Math.max(pad.w, pad.h) / 2;
          if (holeLoops.length) b.polygon(circleLoop(pad.x, -pad.y, r, 24), holeLoops);
          else b.circle(pad.x, -pad.y, r, 24);
        } else {
          const polys = padWorldFillPolys(pad);
          polys.forEach((flat, i) => {
            const loop: V2[] = [];
            for (let k = 0; k < flat.length; k += 2) loop.push([flat[k], -flat[k + 1]]);
            b.polygon(loop, i === 0 ? holeLoops : []);
          });
        }
      }
    }
    this.addFlat(copper.top, new THREE.Color(0xc9a33a), 2, 0.75, 0.3);
    this.addFlat(copper.bottom, new THREE.Color(0xc9a33a), 2, 0.75, 0.3);

    // Silkscreen.
    const silk = { top: new FlatBuilder(eps * 3, true), bottom: new FlatBuilder(-t - eps * 3, false) };
    for (const g of pcb.graphics) {
      const b = g.layer === 'F.SilkS' ? silk.top : g.layer === 'B.SilkS' ? silk.bottom : null;
      if (!b || g.points.length < 2) continue;
      const pts = g.points.map(flip);
      if (g.fill && pts.length >= 3) b.polygon(pts);
      if (g.width > 0) b.polyline(pts, g.width);
    }
    this.addFlat(silk.top, silkTop, 3, 0, 0.7, this.silkGroup);
    this.addFlat(silk.bottom, silkBottom, 3, 0, 0.7, this.silkGroup);

    this.boardGroup.updateMatrixWorld(true);
    this.boardBox = new THREE.Box3().setFromObject(this.boardGroup);
    this.render();
  }

  private addFlat(b: FlatBuilder, color: THREE.Color, order: number, metalness = 0.05, roughness = 0.5, group = this.boardGroup) {
    if (b.empty) return;
    const mat = new THREE.MeshStandardMaterial({
      color,
      metalness,
      roughness,
      polygonOffset: true,
      polygonOffsetFactor: -order,
      polygonOffsetUnits: -order * 4,
    });
    group.add(new THREE.Mesh(b.build(), mat));
  }

  // --- component models ---------------------------------------------------

  private modelFor(url: string, format: PlacedModel['format'], signal?: AbortSignal) {
    let p = this.modelCache.get(url);
    if (!p) {
      p = loadModelObject({ url, name: url, format }, signal);
      this.modelCache.set(url, p);
      p.catch(() => this.modelCache.delete(url));
    }
    return p;
  }

  /** Footprint frame like KiCad's 3D viewer: T(pos, side) · Rz(angle) · [flip]. */
  private footprintMatrix(fp: PcbFootprint): THREE.Matrix4 {
    const bottom = fp.layer === 'B.Cu';
    const m = new THREE.Matrix4().makeTranslation(fp.x, -fp.y, bottom ? -this.thickness : 0);
    m.multiply(new THREE.Matrix4().makeRotationZ(THREE.MathUtils.degToRad(fp.angle || 0)));
    if (bottom) {
      m.multiply(new THREE.Matrix4().makeRotationY(Math.PI));
      m.multiply(new THREE.Matrix4().makeRotationZ(Math.PI));
    }
    return m;
  }

  async loadModels(
    pcb: PcbScene,
    resolved: Record<string, BoardModelResolution>,
    urlFor: (modelId: string) => string,
    onProgress: (p: BoardLoadProgress) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    this.clearModels();
    const progress: BoardLoadProgress = { placed: 0, total: 0, missing: [], triangles: 0, done: false };
    const jobs: { fp: PcbFootprint; ref: string; url: string; format: PlacedModel['format']; model: PlacedModel }[] = [];
    for (const fp of pcb.footprints) {
      for (const m of fp.models || []) {
        if (m.hide) continue;
        const res = resolved[m.path];
        if (!res || res.status !== 'ok' || !res.modelId || !res.format) {
          const reason = !res
            ? 'not resolved'
            : res.status === 'unresolved'
              ? `unknown variable ${res.unresolved?.join(', ') || ''}`.trim()
              : res.status === 'embedded'
                ? 'embedded models are not supported'
                : res.status.replace('_', ' ');
          progress.missing.push({ ref: fp.ref, path: m.path, reason });
          continue;
        }
        const url = urlFor(res.modelId);
        jobs.push({
          fp,
          ref: fp.ref,
          url,
          format: res.format,
          model: { url, name: m.path, format: res.format, offset: m.offset, rotate: m.rotate, scale: m.scale, opacity: m.opacity },
        });
      }
    }
    progress.total = jobs.length;
    onProgress({ ...progress });

    // Load distinct files a few at a time, smallest share of work first: files
    // used by many footprints (passives) appear early.
    const byUrl = new Map<string, typeof jobs>();
    for (const j of jobs) {
      const list = byUrl.get(j.url) ?? [];
      list.push(j);
      byUrl.set(j.url, list);
    }
    const queue = [...byUrl.entries()].sort((a, b) => b[1].length - a[1].length);
    let lastPush = 0;
    const push = (force = false) => {
      const now = performance.now();
      if (force || now - lastPush > 150) {
        lastPush = now;
        onProgress({ ...progress, missing: [...progress.missing] });
      }
    };
    const worker = async () => {
      while (queue.length) {
        if (signal?.aborted) return;
        const [url, list] = queue.shift()!;
        try {
          const { object, triangles } = await this.modelFor(url, list[0].format, signal);
          if (signal?.aborted) return;
          for (const j of list) {
            const inst = object.clone(true);
            if ((j.model.opacity ?? 1) < 1) makeTransparent(inst, j.model.opacity ?? 1);
            const holder = new THREE.Group();
            holder.matrixAutoUpdate = false;
            holder.matrix.copy(this.footprintMatrix(j.fp).multiply(kicadPlacement(j.model)));
            holder.userData.ref = j.ref;
            holder.add(inst);
            this.componentGroup.add(holder);
            this.instances.push({ ref: j.ref, footprint: j.fp, holder });
            progress.placed += 1;
            progress.triangles += triangles;
          }
          this.render();
        } catch (err) {
          if ((err as Error).name === 'AbortError' || signal?.aborted) return;
          for (const j of list) progress.missing.push({ ref: j.ref, path: j.model.name, reason: (err as Error).message });
        }
        push();
      }
    };
    await Promise.all([worker(), worker(), worker(), worker()]);
    if (signal?.aborted) return;
    progress.done = true;
    push(true);
    this.render();
  }

  // --- selection / picking -----------------------------------------------

  highlight(refs: string[]) {
    this.clearGroup(this.selectionGroup);
    if (!refs.length) {
      this.render();
      return;
    }
    const want = new Set(refs);
    for (const inst of this.instances) {
      if (!want.has(inst.ref)) continue;
      inst.holder.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(inst.holder);
      if (box.isEmpty()) continue;
      const helper = new THREE.Box3Helper(box, new THREE.Color(0xffc83c));
      (helper.material as THREE.LineBasicMaterial).depthTest = false;
      helper.renderOrder = 10;
      this.selectionGroup.add(helper);
    }
    this.render();
  }

  private onPointerDown = (e: PointerEvent) => {
    this.down = e.isPrimary ? { x: e.clientX, y: e.clientY } : null;
  };

  private onPointerUp = (e: PointerEvent) => {
    const d = this.down;
    this.down = null;
    if (!d || !e.isPrimary || Math.hypot(e.clientX - d.x, e.clientY - d.y) > 5 || !this.onPick) return;
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
    const ray = new THREE.Raycaster();
    ray.setFromCamera(ndc, this.camera);
    const targets: THREE.Object3D[] = [this.boardGroup];
    if (this.componentGroup.visible) targets.push(this.componentGroup);
    const hit = ray.intersectObjects(targets, true)[0];
    let obj: THREE.Object3D | null = hit?.object ?? null;
    while (obj && obj.userData.ref === undefined) obj = obj.parent;
    this.onPick(obj ? (obj.userData.ref as string) : null);
  };

  // --- camera ----------------------------------------------------------------

  private frameBox(): THREE.Box3 {
    return this.boardBox.isEmpty() ? new THREE.Box3().setFromObject(this.scene) : this.boardBox.clone();
  }

  private place(dir: THREE.Vector3, up = new THREE.Vector3(0, 0, 1)) {
    const box = this.frameBox();
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const radius = Math.max(sphere.radius, 1);
    const fov = THREE.MathUtils.degToRad(this.camera.fov);
    const fit = Math.min(1, this.camera.aspect);
    const dist = (radius / Math.sin(fov / 2) / fit) * 1.02;
    this.camera.up.copy(up);
    this.camera.position.copy(sphere.center).addScaledVector(dir.normalize(), dist);
    this.camera.near = Math.max(dist / 2000, 0.01);
    this.camera.far = dist * 50;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(sphere.center);
    this.controls.update();
    this.render();
  }

  fit() {
    this.place(new THREE.Vector3(0.35, -0.9, 1.0));
  }

  topView() {
    this.place(new THREE.Vector3(0, -0.0001, 1), new THREE.Vector3(0, 1, 0));
  }

  bottomView() {
    this.place(new THREE.Vector3(0, 0.0001, -1), new THREE.Vector3(0, 1, 0));
  }

  /** Centre the view on a footprint (keeps the current viewing direction). */
  focusRef(ref: string) {
    const inst = this.instances.filter((i) => i.ref === ref);
    let box = new THREE.Box3();
    for (const i of inst) box.union(new THREE.Box3().setFromObject(i.holder));
    if (box.isEmpty()) {
      const fp = inst[0]?.footprint;
      if (!fp) return;
      box = new THREE.Box3(new THREE.Vector3(fp.x - 1, -fp.y - 1, -1), new THREE.Vector3(fp.x + 1, -fp.y + 1, 1));
    }
    const center = box.getCenter(new THREE.Vector3());
    const offset = this.camera.position.clone().sub(this.controls.target);
    this.controls.target.copy(center);
    this.camera.position.copy(center).add(offset);
    this.controls.update();
    this.render();
  }

  dispose() {
    if (this.frame) cancelAnimationFrame(this.frame);
    const el = this.renderer.domElement;
    el.removeEventListener('pointerdown', this.onPointerDown);
    el.removeEventListener('pointerup', this.onPointerUp);
    this.resizeObserver.disconnect();
    this.controls.dispose();
    this.clearModels();
    this.clearGroup(this.boardGroup);
    this.clearGroup(this.silkGroup);
    this.renderer.dispose();
    el.remove();
  }
}

/** Split ExtrudeGeometry's cap group (0) into top caps (0) and bottom caps (2). */
function splitCapGroups(geom: THREE.BufferGeometry) {
  const pos = geom.getAttribute('position');
  const groups = geom.groups.slice();
  geom.clearGroups();
  for (const g of groups) {
    if (g.materialIndex !== 0) {
      geom.addGroup(g.start, g.count, g.materialIndex ?? 1);
      continue;
    }
    // Caps are emitted as triangles; classify each by its Z (top = depth).
    let runStart = g.start;
    let runTop: boolean | null = null;
    for (let i = g.start; i < g.start + g.count; i += 3) {
      const top = pos.getZ(i) > 1e-6;
      if (runTop === null) runTop = top;
      if (top !== runTop) {
        geom.addGroup(runStart, i - runStart, runTop ? 0 : 2);
        runStart = i;
        runTop = top;
      }
    }
    if (runTop !== null) geom.addGroup(runStart, g.start + g.count - runStart, runTop ? 0 : 2);
  }
}

function makeTransparent(obj: THREE.Object3D, opacity: number) {
  obj.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const cloned = mats.map((m) => {
      const c = m.clone();
      c.transparent = true;
      c.opacity = opacity;
      return c;
    });
    mesh.material = Array.isArray(mesh.material) ? cloned : cloned[0];
  });
}
