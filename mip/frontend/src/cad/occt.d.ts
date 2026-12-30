declare module 'occt-import-js' {
  type Colour = [number, number, number];
  export interface OcctNode { name: string; meshes: number[]; children: OcctNode[] }
  interface OcctMesh {
    name: string; color?: Colour | null; index: { array: number[] };
    attributes: { position: { array: number[] }; normal?: { array: number[] } };
    brep_faces?: { first: number; last: number; color: Colour | null }[];
  }
  interface OcctResult { success: boolean; root: OcctNode; meshes: OcctMesh[] }
  type Read = (content: Uint8Array, params: null) => OcctResult;
  export default function occt(options: { locateFile: (name: string) => string }): Promise<{ ReadStepFile: Read; ReadIgesFile: Read; ReadBrepFile: Read }>;
}
