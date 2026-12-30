import occt, { type OcctNode } from 'occt-import-js';
import wasm from 'occt-import-js/dist/occt-import-js.wasm?url';

export interface Body { name: string; position: Float32Array; normal?: Float32Array; index: Uint32Array; color?: [number, number, number]; colors?: Float32Array }
export interface Node { name: string; bodies: Body[]; children: Node[] }
export type Answer = { root: Node } | { problem: string };

/** Reads STEP, IGES and BREP files with Open CASCADE, away from the page: a large assembly takes a while. */
self.onmessage = async (e: MessageEvent<{ data: ArrayBuffer; format: string }>) => {
  const answer = (a: Answer, transfer: Transferable[] = []) => self.postMessage(a, { transfer });
  try {
    const reader = await occt({ locateFile: () => wasm });
    const bytes = new Uint8Array(e.data.data);
    const { format } = e.data;
    const result = /^(step|stp)$/.test(format) ? reader.ReadStepFile(bytes, null) : /^(iges|igs)$/.test(format) ? reader.ReadIgesFile(bytes, null) : reader.ReadBrepFile(bytes, null);
    if (!result.success) return answer({ problem: 'The file could not be read. It may be damaged.' });
    const transfer: Transferable[] = [];
    const keep = <T extends Float32Array | Uint32Array>(a: T) => { transfer.push(a.buffer); return a; };
    const bodies = result.meshes.map((m): Body => {
      const position = keep(new Float32Array(m.attributes.position.array));
      const index = keep(new Uint32Array(m.index.array));
      const base = m.color ?? undefined;
      let colors: Float32Array | undefined;
      if (m.brep_faces?.some((f) => f.color)) {
        colors = keep(new Float32Array(position.length));
        for (const f of m.brep_faces) {
          const c = f.color ?? base ?? [0.46, 0.49, 0.53];
          for (let i = f.first * 3; i < (f.last + 1) * 3; i++) colors.set(c, index[i]! * 3);
        }
      }
      return { name: m.name, position, normal: m.attributes.normal && keep(new Float32Array(m.attributes.normal.array)), index, color: base, colors };
    });
    const node = (n: OcctNode): Node => ({ name: n.name, bodies: n.meshes.map((i) => bodies[i]!), children: n.children.map(node) });
    answer({ root: node(result.root) }, transfer);
  } catch (error) {
    answer({ problem: error instanceof RangeError || error instanceof WebAssembly.RuntimeError ? 'The model is too large to show in the browser.' : 'The file could not be read.' });
  }
};
