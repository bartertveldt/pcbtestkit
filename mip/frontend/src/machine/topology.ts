import dagre from '@dagrejs/dagre';
import type { Component, MachineSummary } from '../api/types';

export const NODE = { width: 204, height: 84 };
export interface Placed { id: string; x: number; y: number }
export interface Relation { id: string; source: string; target: string; kind: 'contains' | 'depends'; label?: string; required?: boolean }

/** Nodes and relations follow from the definition alone, so any machine draws itself. */
export function layoutTopology(machine: Pick<MachineSummary, 'id'>, components: Pick<Component, 'id' | 'parentId' | 'dependencies'>[]): { nodes: Placed[]; relations: Relation[] } {
  const root = `machine:${machine.id}`;
  const relations: Relation[] = components.map((c) => ({ id: `in-${c.id}`, source: c.parentId ?? root, target: c.id, kind: 'contains' }));
  for (const c of components) for (const d of c.dependencies) {
    if (d.componentId === c.parentId && d.kind !== 'safety') continue; // already drawn as the line from its parent
    relations.push({ id: `dep-${c.id}-${d.componentId}-${d.kind}`, source: d.componentId, target: c.id, kind: 'depends', label: d.kind, required: d.required });
  }
  const graph = new dagre.graphlib.Graph({ multigraph: true }).setGraph({ rankdir: 'LR', nodesep: 18, ranksep: 72 }).setDefaultEdgeLabel(() => ({}));
  for (const id of [root, ...components.map((c) => c.id)]) graph.setNode(id, { ...NODE });
  for (const r of relations) if (r.kind === 'contains') graph.setEdge(r.source, r.target, {}, r.id);
  dagre.layout(graph);
  return { nodes: graph.nodes().map((id) => { const n = graph.node(id)!; return { id, x: n.x! - NODE.width / 2, y: n.y! - NODE.height / 2 }; }), relations };
}
