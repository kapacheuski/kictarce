// three.js scene for KiCad 3D models (STEP via occt-import-js, VRML via
// three's VRMLLoader). Loaded lazily by ModelViewer.svelte only when a 3D view
// is opened, so three/occt stay out of the main bundle.
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { VRMLLoader } from 'three/examples/jsm/loaders/VRMLLoader.js';
import type { FootprintPad, FootprintPreview } from '../libraryTypes';
import type { WorkerMesh } from './occtWorker';

export interface PlacedModel {
  url: string;
  name: string;
  format: 'step' | 'wrl' | 'wrz';
  /** KiCad placement: offset mm, rotate degrees (XYZ), scale factors. */
  offset?: [number, number, number];
  rotate?: [number, number, number];
  scale?: [number, number, number];
  opacity?: number;
}

export interface LoadResult {
  loaded: number;
  errors: string[];
  triangles: number;
}

const BOARD_THICKNESS = 1.6;
// KiCad VRML models use 1 unit = 0.1 inch.
const VRML_UNIT_MM = 2.54;

let worker: Worker | null = null;
let workerSeq = 0;
const pending = new Map<number, { resolve: (m: WorkerMesh[]) => void; reject: (e: Error) => void }>();

function stepWorker(): Worker {
  if (worker) return worker;
  worker = new Worker(new URL('./occtWorker.ts', import.meta.url), { type: 'module' });
  worker.onmessage = (event: MessageEvent<{ id: number; meshes?: WorkerMesh[]; error?: string }>) => {
    const job = pending.get(event.data.id);
    if (!job) return;
    pending.delete(event.data.id);
    if (event.data.error || !event.data.meshes) job.reject(new Error(event.data.error || 'STEP import failed'));
    else job.resolve(event.data.meshes);
  };
  worker.onerror = (event) => {
    for (const job of pending.values()) job.reject(new Error(event.message || 'STEP worker failed'));
    pending.clear();
    worker?.terminate();
    worker = null;
  };
  return worker;
}

function parseStep(buffer: ArrayBuffer): Promise<WorkerMesh[]> {
  const id = ++workerSeq;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    stepWorker().postMessage({ id, buffer }, [buffer]);
  });
}

function colorKey(c: [number, number, number] | null | undefined): string {
  return c ? c.map((v) => Math.round(v * 255)).join(',') : 'default';
}

function stepMeshesToGroup(meshes: WorkerMesh[], opacity: number): { group: THREE.Group; triangles: number } {
  const group = new THREE.Group();
  const materials = new Map<string, THREE.MeshStandardMaterial>();
  const material = (c: [number, number, number] | null | undefined) => {
    const key = colorKey(c);
    let mat = materials.get(key);
    if (!mat) {
      mat = new THREE.MeshStandardMaterial({
        color: c ? new THREE.Color(c[0], c[1], c[2]) : new THREE.Color(0.72, 0.72, 0.74),
        metalness: 0.15,
        roughness: 0.6,
        side: THREE.DoubleSide,
        transparent: opacity < 1,
        opacity,
      });
      materials.set(key, mat);
    }
    return mat;
  };
  let triangles = 0;
  for (const m of meshes) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(m.position, 3));
    if (m.normal) geometry.setAttribute('normal', new THREE.BufferAttribute(m.normal, 3));
    geometry.setIndex(new THREE.BufferAttribute(m.index, 1));
    if (!m.normal) geometry.computeVertexNormals();
    triangles += m.index.length / 3;
    const faceColors = m.faces.filter((f) => f.color);
    if (faceColors.length) {
      // Per-BREP-face colours: one material group per face range.
      const mats: THREE.Material[] = [material(m.color)];
      const indexOf = new Map<string, number>([[colorKey(m.color), 0]]);
      let cursor = 0;
      const total = m.index.length;
      for (const face of m.faces) {
        const start = face.first * 3;
        const count = (face.last - face.first + 1) * 3;
        if (start > cursor) geometry.addGroup(cursor, start - cursor, 0);
        const key = colorKey(face.color ?? m.color);
        let idx = indexOf.get(key);
        if (idx === undefined) {
          idx = mats.length;
          mats.push(material(face.color ?? m.color));
          indexOf.set(key, idx);
        }
        geometry.addGroup(start, count, idx);
        cursor = start + count;
      }
      if (cursor < total) geometry.addGroup(cursor, total - cursor, 0);
      group.add(new THREE.Mesh(geometry, mats));
    } else {
      group.add(new THREE.Mesh(geometry, material(m.color)));
    }
  }
  return { group, triangles };
}

async function fetchBuffer(url: string, signal?: AbortSignal): Promise<ArrayBuffer> {
  const res = await fetch(url, { signal, credentials: 'same-origin' });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.arrayBuffer();
}

async function gunzip(buffer: ArrayBuffer): Promise<ArrayBuffer> {
  const bytes = new Uint8Array(buffer);
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return buffer; // not gzipped after all
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Response(stream).arrayBuffer();
}

function countTriangles(obj: THREE.Object3D): number {
  let n = 0;
  obj.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.isMesh && mesh.geometry) {
      const g = mesh.geometry as THREE.BufferGeometry;
      n += (g.index ? g.index.count : g.getAttribute('position')?.count ?? 0) / 3;
    }
  });
  return Math.round(n);
}

export async function loadModelObject(model: PlacedModel, signal?: AbortSignal): Promise<{ object: THREE.Object3D; triangles: number }> {
  const buffer = await fetchBuffer(model.url, signal);
  const opacity = model.opacity ?? 1;
  if (model.format === 'step') {
    const meshes = await parseStep(buffer);
    const { group, triangles } = stepMeshesToGroup(meshes, opacity);
    return { object: group, triangles };
  }
  const raw = model.format === 'wrz' ? await gunzip(buffer) : buffer;
  const text = new TextDecoder().decode(raw);
  const loader = new VRMLLoader();
  const scene = loader.parse(text, '');
  scene.scale.setScalar(VRML_UNIT_MM);
  scene.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.isMesh) {
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const mat of mats) {
        mat.side = THREE.DoubleSide;
        if (opacity < 1) {
          mat.transparent = true;
          mat.opacity = opacity;
        }
      }
    }
  });
  const wrapper = new THREE.Group();
  wrapper.add(scene);
  return { object: wrapper, triangles: countTriangles(scene) };
}

/** KiCad model transform: T(offset) · Rz(-z) · Ry(-y) · Rx(-x) · S(scale). */
export function kicadPlacement(model: PlacedModel): THREE.Matrix4 {
  const [ox, oy, oz] = model.offset ?? [0, 0, 0];
  const [rx, ry, rz] = model.rotate ?? [0, 0, 0];
  const [sx, sy, sz] = model.scale ?? [1, 1, 1];
  const rad = THREE.MathUtils.degToRad;
  return new THREE.Matrix4()
    .makeTranslation(ox, oy, oz)
    .multiply(new THREE.Matrix4().makeRotationZ(-rad(rz)))
    .multiply(new THREE.Matrix4().makeRotationY(-rad(ry)))
    .multiply(new THREE.Matrix4().makeRotationX(-rad(rx)))
    .multiply(new THREE.Matrix4().makeScale(sx || 1, sy || 1, sz || 1));
}

function padShape(pad: FootprintPad): THREE.Shape {
  const w = pad.w;
  const h = pad.h;
  const shape = new THREE.Shape();
  if (pad.shape === 'circle') {
    shape.absarc(0, 0, Math.max(w, h) / 2, 0, Math.PI * 2, false);
    return shape;
  }
  let r = 0;
  if (pad.shape === 'oval') r = Math.min(w, h) / 2;
  else if (pad.shape === 'roundrect') r = Math.min(w, h) * (pad.roundrectRatio || 0.25);
  r = Math.min(r, Math.min(w, h) / 2);
  const x = -w / 2;
  const y = -h / 2;
  shape.moveTo(x + r, y);
  shape.lineTo(x + w - r, y);
  if (r) shape.quadraticCurveTo(x + w, y, x + w, y + r);
  shape.lineTo(x + w, y + h - r);
  if (r) shape.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  shape.lineTo(x + r, y + h);
  if (r) shape.quadraticCurveTo(x, y + h, x, y + h - r);
  shape.lineTo(x, y + r);
  if (r) shape.quadraticCurveTo(x, y, x + r, y);
  if (pad.drill) {
    const hole = new THREE.Path();
    hole.absarc(0, 0, Math.max(0.05, Math.min(pad.drill.w, pad.drill.h) / 2), 0, Math.PI * 2, true);
    shape.holes.push(hole);
  }
  return shape;
}

function boardGroup(fp: FootprintPreview, dark: boolean): THREE.Group {
  const group = new THREE.Group();
  const ext = fp.extent;
  const margin = 1;
  const w = ext.w + margin * 2;
  const h = ext.h + margin * 2;
  const cx = ext.x + ext.w / 2;
  const cy = -(ext.y + ext.h / 2); // footprint Y-down → 3D Y-up
  const board = new THREE.Mesh(
    new THREE.BoxGeometry(w, h, BOARD_THICKNESS),
    new THREE.MeshStandardMaterial({
      color: dark ? 0x1c4a2e : 0x2f7a46,
      roughness: 0.85,
      metalness: 0.0,
      transparent: true,
      opacity: 0.92,
    }),
  );
  board.position.set(cx, cy, -BOARD_THICKNESS / 2);
  board.name = 'board';
  group.add(board);

  const copper = new THREE.MeshStandardMaterial({ color: 0xd4af37, metalness: 0.6, roughness: 0.35, side: THREE.DoubleSide });
  const bottom = fp.layer === 'B.Cu';
  for (const pad of fp.pads) {
    const onTop = pad.layers.some((l) => l === 'F.Cu') || (!bottom && pad.type !== 'np_thru_hole');
    const onBottom = pad.layers.some((l) => l === 'B.Cu');
    const geom = new THREE.ShapeGeometry(padShape(pad), 12);
    for (const [enabled, z] of [
      [onTop, 0.02],
      [onBottom, -BOARD_THICKNESS - 0.02],
    ] as const) {
      if (!enabled) continue;
      const mesh = new THREE.Mesh(geom, copper);
      mesh.position.set(pad.x, -pad.y, z);
      mesh.rotation.z = THREE.MathUtils.degToRad(pad.angle || 0);
      group.add(mesh);
    }
  }

  const silkPts: number[] = [];
  for (const g of fp.graphics) {
    if (g.layer !== 'F.SilkS' || g.points.length < 2) continue;
    for (let i = 0; i < g.points.length - 1; i++) {
      const [x1, y1] = g.points[i];
      const [x2, y2] = g.points[i + 1];
      silkPts.push(x1, -y1, 0.03, x2, -y2, 0.03);
    }
  }
  if (silkPts.length) {
    const geom = new THREE.BufferGeometry();
    geom.setAttribute('position', new THREE.Float32BufferAttribute(silkPts, 3));
    group.add(new THREE.LineSegments(geom, new THREE.LineBasicMaterial({ color: 0xf2f2f2 })));
  }
  return group;
}

export function disposeObject(obj: THREE.Object3D) {
  obj.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (mesh.geometry) mesh.geometry.dispose();
    const mat = mesh.material as THREE.Material | THREE.Material[] | undefined;
    if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
    else mat?.dispose();
  });
}

export class ModelScene {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private content = new THREE.Group();
  private resizeObserver: ResizeObserver;
  private frame = 0;
  private dark: boolean;

  constructor(private container: HTMLElement, dark: boolean) {
    this.dark = dark;
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    container.appendChild(this.renderer.domElement);
    this.renderer.domElement.style.display = 'block';

    THREE.Object3D.DEFAULT_UP.set(0, 0, 1);
    this.camera = new THREE.PerspectiveCamera(35, 1, 0.01, 10000);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(20, -30, 25);

    this.scene.add(new THREE.HemisphereLight(0xffffff, 0x404050, 1.6));
    const key = new THREE.DirectionalLight(0xffffff, 1.8);
    key.position.set(30, -40, 60);
    this.scene.add(key);
    const fill = new THREE.DirectionalLight(0xffffff, 0.6);
    fill.position.set(-40, 30, -20);
    this.scene.add(fill);
    this.scene.add(this.content);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = false;
    this.controls.screenSpacePanning = true;
    this.controls.addEventListener('change', () => this.render());

    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(container);
    this.setTheme(dark);
    this.resize();
  }

  setTheme(dark: boolean) {
    this.dark = dark;
    this.scene.background = new THREE.Color(dark ? 0x0b1119 : 0xf3f5f8);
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

  clear() {
    for (const child of [...this.content.children]) {
      this.content.remove(child);
      disposeObject(child);
    }
    this.render();
  }

  /** Load models (and optionally the footprint board/pads) replacing the scene. */
  async load(models: PlacedModel[], footprint: FootprintPreview | null, signal?: AbortSignal): Promise<LoadResult> {
    this.clear();
    const result: LoadResult = { loaded: 0, errors: [], triangles: 0 };
    if (footprint) this.content.add(boardGroup(footprint, this.dark));
    const bottom = footprint?.layer === 'B.Cu';
    await Promise.all(
      models.map(async (model) => {
        try {
          const { object, triangles } = await loadModelObject(model, signal);
          if (signal?.aborted) {
            disposeObject(object);
            return;
          }
          const holder = new THREE.Group();
          holder.name = model.name;
          holder.matrixAutoUpdate = false;
          let matrix = footprint ? kicadPlacement(model) : new THREE.Matrix4();
          if (footprint && bottom) {
            // Bottom-side footprint: mirror through the board.
            matrix = new THREE.Matrix4()
              .makeTranslation(0, 0, -BOARD_THICKNESS)
              .multiply(new THREE.Matrix4().makeRotationY(Math.PI))
              .multiply(matrix);
          }
          holder.matrix.copy(matrix);
          holder.add(object);
          this.content.add(holder);
          result.loaded += 1;
          result.triangles += triangles;
        } catch (err) {
          if ((err as Error).name === 'AbortError') return;
          result.errors.push(`${model.name}: ${(err as Error).message}`);
        }
      }),
    );
    if (!signal?.aborted) this.fit();
    return result;
  }

  fit() {
    this.content.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(this.content);
    if (box.isEmpty()) {
      this.render();
      return;
    }
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const radius = Math.max(sphere.radius, 0.5);
    const fov = THREE.MathUtils.degToRad(this.camera.fov);
    const dist = (radius / Math.sin(fov / 2)) * 1.05;
    const dir = new THREE.Vector3(0.55, -0.85, 0.75).normalize();
    this.camera.position.copy(sphere.center).addScaledVector(dir, dist);
    this.camera.near = Math.max(dist / 1000, 0.001);
    this.camera.far = dist * 100;
    this.camera.updateProjectionMatrix();
    this.controls.target.copy(sphere.center);
    this.controls.update();
    this.render();
  }

  /** View from the top (looking down -Z). */
  topView() {
    const box = new THREE.Box3().setFromObject(this.content);
    if (box.isEmpty()) return;
    const sphere = box.getBoundingSphere(new THREE.Sphere());
    const fov = THREE.MathUtils.degToRad(this.camera.fov);
    const dist = (Math.max(sphere.radius, 0.5) / Math.sin(fov / 2)) * 1.05;
    this.camera.position.set(sphere.center.x, sphere.center.y - dist * 0.001, sphere.center.z + dist);
    this.controls.target.copy(sphere.center);
    this.controls.update();
    this.render();
  }

  dispose() {
    if (this.frame) cancelAnimationFrame(this.frame);
    this.resizeObserver.disconnect();
    this.controls.dispose();
    this.clear();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }
}
