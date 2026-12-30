import type { Object3D } from 'three';

/** A named part or subassembly of a 3D model. The path identifies it, also in a later version of the file. */
export interface Part { path: string; name: string; depth: number; parent?: string }

/** Names every part by its place in the assembly, and marks the objects with it. */
export function collectParts(root: Object3D): Part[] {
  const parts: Part[] = [];
  const visit = (object: Object3D, parent: Part | undefined, used: Map<string, number>) => {
    let part = parent;
    const name = object.name.trim();
    if (object !== root && name && !object.userData.body) {
      const count = (used.get(name) ?? 0) + 1;
      used.set(name, count);
      part = { path: `${parent ? `${parent.path}/` : ''}${name}${count > 1 ? `#${count}` : ''}`, name, depth: parent ? parent.depth + 1 : 0, parent: parent?.path };
      parts.push(part);
      object.userData.part = part.path;
    }
    const names = part === parent ? used : new Map<string, number>();
    object.children.forEach((c) => visit(c, part, names));
  };
  visit(root, undefined, new Map());
  return parts;
}

const plain = (s: string) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');

export interface PartLink { componentId: string; byName: boolean }
/** Which part is which component: what an engineer chose, else equal names. An empty choice means none. */
export function linkParts(parts: Part[], chosen: Record<string, string>, components: { id: string; name: string }[]): Map<string, PartLink> {
  const byName = new Map(components.flatMap((c) => [[plain(c.id), c.id], [plain(c.name), c.id]] as [string, string][]));
  const known = new Set(components.map((c) => c.id));
  const links = new Map<string, PartLink>();
  for (const p of parts) {
    const choice = chosen[p.path];
    if (choice !== undefined) { if (known.has(choice)) links.set(p.path, { componentId: choice, byName: false }); continue; }
    const match = byName.get(plain(p.name));
    if (match) links.set(p.path, { componentId: match, byName: true });
  }
  return links;
}

/** The part a click means: the nearest one that is a component, else the innermost. */
export function pickPart(path: string, parts: Map<string, Part>, links: Map<string, PartLink>) {
  for (let p = parts.get(path); p; p = p.parent ? parts.get(p.parent) : undefined) if (links.has(p.path)) return p.path;
  return path;
}
