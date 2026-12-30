import { BufferAttribute, BufferGeometry, Color, Group, Mesh, MeshStandardMaterial, type Object3D } from 'three';
import type { Answer, Body, Node } from './occt.worker';

// Open CASCADE's colours are linear, as three.js works with them.
const steel = 0xb4bac0;

function toMesh(b: Body) {
  const geometry = new BufferGeometry();
  geometry.setAttribute('position', new BufferAttribute(b.position, 3));
  geometry.setIndex(new BufferAttribute(b.index, 1));
  if (b.normal) geometry.setAttribute('normal', new BufferAttribute(b.normal, 3)); else geometry.computeVertexNormals();
  if (b.colors) geometry.setAttribute('color', new BufferAttribute(b.colors, 3));
  const color = b.colors ? new Color(0xffffff) : b.color ? new Color(...b.color) : new Color(steel);
  const mesh = new Mesh(geometry, new MeshStandardMaterial({ color, vertexColors: !!b.colors, roughness: 0.65, metalness: 0.1 }));
  mesh.name = b.name;
  mesh.userData.body = true;   // a solid inside a part, not a part of its own
  return mesh;
}

function toObject(n: Node): Object3D {
  const group = new Group();
  group.name = n.name;
  n.bodies.forEach((b) => group.add(toMesh(b)));
  n.children.forEach((c) => group.add(toObject(c)));
  return group;
}

function readWithOcct(data: ArrayBuffer, format: string, signal: AbortSignal) {
  return new Promise<Object3D>((resolve, reject) => {
    const worker = new Worker(new URL('./occt.worker.ts', import.meta.url), { type: 'module' });
    const done = (act: () => void) => { worker.terminate(); act(); };
    signal.addEventListener('abort', () => done(() => reject(signal.reason as Error)));
    worker.onmessage = (e: MessageEvent<Answer>) => done(() => ('root' in e.data ? resolve(toObject(e.data.root)) : reject(new Error(e.data.problem))));
    worker.onerror = () => done(() => reject(new Error('The 3D reader could not be started.')));
    worker.postMessage({ data, format }, [data]);
  });
}

/** Reads a model, upright (Y up), with every object that has a name keeping it. */
export async function loadModel(url: string, format: string, signal: AbortSignal): Promise<Object3D> {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error('The model could not be loaded.');
  const data = await response.arrayBuffer();
  const root = new Group();
  let model: Object3D;
  switch (format) {
    case 'glb': {
      const { GLTFLoader } = await import('three/examples/jsm/loaders/GLTFLoader.js');
      model = (await new GLTFLoader().parseAsync(data, '')).scene;
      root.add(model);
      return root;
    }
    case 'stl': {
      const { STLLoader } = await import('three/examples/jsm/loaders/STLLoader.js');
      const geometry = new STLLoader().parse(data);
      if (!geometry.getAttribute('normal')) geometry.computeVertexNormals();
      model = new Mesh(geometry, new MeshStandardMaterial({ color: steel, roughness: 0.65, metalness: 0.1 }));
      break;
    }
    case 'obj': {
      const { OBJLoader } = await import('three/examples/jsm/loaders/OBJLoader.js');
      model = new OBJLoader().parse(new TextDecoder().decode(data));
      break;
    }
    case '3mf': {
      const { ThreeMFLoader } = await import('three/examples/jsm/loaders/3MFLoader.js');
      model = new ThreeMFLoader().parse(data);
      break;
    }
    default: model = await readWithOcct(data, format, signal);
  }
  model.rotation.x = -Math.PI / 2;   // CAD systems have Z up
  root.add(model);
  return root;
}
