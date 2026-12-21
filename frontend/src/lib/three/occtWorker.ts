/// <reference lib="webworker" />
// STEP → triangle meshes with occt-import-js (OpenCascade compiled to wasm,
// LGPL-2.1, used unmodified and loaded dynamically only when a STEP model is
// opened). Runs in a worker so large models do not freeze the page.
import occtimportjs from 'occt-import-js';
import wasmUrl from 'occt-import-js/dist/occt-import-js.wasm?url';

export interface WorkerMesh {
  name: string;
  color: [number, number, number] | null;
  position: Float32Array;
  normal: Float32Array | null;
  index: Uint32Array;
  faces: { first: number; last: number; color: [number, number, number] | null }[];
}

let occtPromise: ReturnType<typeof occtimportjs> | null = null;

function occt() {
  occtPromise ??= occtimportjs({ locateFile: () => wasmUrl });
  return occtPromise;
}

self.onmessage = async (event: MessageEvent<{ id: number; buffer: ArrayBuffer }>) => {
  const { id, buffer } = event.data;
  try {
    const lib = await occt();
    const result = lib.ReadStepFile(new Uint8Array(buffer), {
      linearUnit: 'millimeter',
      linearDeflectionType: 'bounding_box_ratio',
      linearDeflection: 0.002,
      angularDeflection: 0.5,
    });
    if (!result.success) throw new Error('STEP import failed');
    const meshes: WorkerMesh[] = result.meshes.map((m) => ({
      name: m.name || '',
      color: m.color ?? null,
      position: new Float32Array(m.attributes.position.array),
      normal: m.attributes.normal ? new Float32Array(m.attributes.normal.array) : null,
      index: new Uint32Array(m.index.array),
      faces: m.brep_faces ?? [],
    }));
    const transfer: Transferable[] = [];
    for (const m of meshes) {
      transfer.push(m.position.buffer, m.index.buffer);
      if (m.normal) transfer.push(m.normal.buffer);
    }
    (self as unknown as DedicatedWorkerGlobalScope).postMessage({ id, meshes }, transfer);
  } catch (err) {
    (self as unknown as DedicatedWorkerGlobalScope).postMessage({ id, error: (err as Error)?.message || String(err) });
  }
};
