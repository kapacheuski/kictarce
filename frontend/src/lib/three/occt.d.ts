declare module 'occt-import-js' {
  interface OcctMesh {
    name?: string;
    color?: [number, number, number];
    brep_faces?: { first: number; last: number; color: [number, number, number] | null }[];
    attributes: {
      position: { array: number[] };
      normal?: { array: number[] };
    };
    index: { array: number[] };
  }
  interface OcctResult {
    success: boolean;
    meshes: OcctMesh[];
  }
  interface Occt {
    ReadStepFile(content: Uint8Array, params: Record<string, unknown> | null): OcctResult;
  }
  const occtimportjs: (options?: { locateFile?: (path: string) => string }) => Promise<Occt>;
  export default occtimportjs;
}
