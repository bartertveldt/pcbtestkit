import { Background, Controls, Handle, MarkerType, Panel as FlowPanel, Position, ReactFlow, ReactFlowProvider, useReactFlow, type Edge, type Node, type NodeProps } from '@xyflow/react';
import '@xyflow/react/dist/base.css';
import { Cable, CircuitBoard, Cog, Cpu, Gauge, ShieldCheck, SlidersHorizontal, Box, Factory } from 'lucide-react';
import { useEffect, useMemo } from 'react';
import { useSearchParams } from 'react-router';
import type { Component, MachineSummary } from '../api/types';
import { ComponentDetail } from '../machine/ComponentDetail';
import { layoutTopology, NODE } from '../machine/topology';
import { deviceState, formatNumber, machineState, typeLabels } from '../ui/format';
import { Panel } from '../ui/parts';
import { StatusLabel } from '../ui/status';
import { useMachineContext } from './MachineLayout';

export const typeIcons = { 'main-controller': Cpu, plc: CircuitBoard, 'motor-controller': Cog, sensor: Gauge, actuator: SlidersHorizontal, 'communication-interface': Cable, 'safety-device': ShieldCheck, other: Box };

type ComponentNode = Node<{ component: Component }, 'component'>;
type MachineNode = Node<{ machine: MachineSummary }, 'machine'>;
const hidden = { opacity: 0, pointerEvents: 'none' } as const;

function ComponentCard({ data: { component: c }, selected }: NodeProps<ComponentNode>) {
  const Icon = typeIcons[c.type];
  const state = deviceState(c.status);
  const signal = c.signals[0], value = signal && c.telemetry?.values[signal.key];
  const edge = { ok: 'border-line-strong', warning: 'border-warn', error: 'border-error', offline: 'border-dashed border-line-strong', unknown: 'border-dashed border-line-strong', busy: 'border-busy' }[state.tone];
  return (
    <div style={NODE} className={`flex flex-col justify-between rounded border bg-panel px-3 py-2 text-left ${edge} ${selected ? 'ring-2 ring-accent' : ''} ${c.freshness.stale ? 'opacity-70' : ''}`}>
      <Handle type="target" position={Position.Left} style={hidden} />
      <div className="flex items-center gap-2"><Icon size={16} className="shrink-0 text-muted" aria-hidden /><span className="truncate font-medium">{c.name}</span></div>
      <p className="truncate text-xs text-muted">{typeLabels[c.type]}{c.simulated && ', simulated'}</p>
      <div className="flex justify-between gap-2 text-sm"><StatusLabel state={state} /><span className="whitespace-nowrap tabular-nums">{value !== undefined && c.status.connectivity === 'online' ? `${formatNumber(value)} ${signal!.unit}` : ''}</span></div>
      <Handle type="source" id="right" position={Position.Right} style={hidden} />
      <Handle type="source" id="left" position={Position.Left} style={hidden} />
    </div>
  );
}
function MachineCard({ data: { machine: m } }: NodeProps<MachineNode>) {
  return (
    <div style={NODE} className="flex flex-col justify-between rounded border-2 border-line-strong bg-raised px-3 py-2 text-left">
      <div className="flex items-center gap-2"><Factory size={16} className="text-muted" aria-hidden /><span className="truncate font-semibold">{m.name}</span></div>
      <p className="truncate text-xs text-muted">{m.model}</p><StatusLabel state={machineState(m)} className="text-sm" />
      <Handle type="source" id="right" position={Position.Right} style={hidden} />
    </div>
  );
}
const nodeTypes = { component: ComponentCard, machine: MachineCard };

const READABLE = 0.8;

function TopologyView() {
  const flow = useReactFlow();
  const machine = useMachineContext();
  const [params, setParams] = useSearchParams();
  const selectedId = params.get('component');
  const { summary, components } = machine;
  const structure = JSON.stringify(components.map((c) => [c.id, c.parentId, c.dependencies]));
  // Live values must not move anything: the layout depends on the structure alone.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const layout = useMemo(() => layoutTopology(summary, components), [summary.id, structure]);
  const byId = new Map(components.map((c) => [c.id, c]));
  const selected = selectedId ? byId.get(selectedId) : undefined;

  // The view changes size when the inspector opens or closes: show everything, or at a readable size what was selected.
  const isOpen = selected !== undefined;
  useEffect(() => {
    const frame = requestAnimationFrame(async () => {
      await flow.fitView({ padding: '32px', maxZoom: 1.1 });
      const place = layout.nodes.find((n) => n.id === selectedId);
      if (place && flow.getZoom() < READABLE) void flow.setCenter(place.x + NODE.width / 2, place.y + NODE.height / 2, { zoom: READABLE });
    });
    return () => cancelAnimationFrame(frame);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, layout, flow]);

  const at = new Map(layout.nodes.map((n) => [n.id, n]));
  const nodes = layout.nodes.flatMap(({ id, x, y }): (ComponentNode | MachineNode)[] => {
    const component = byId.get(id);
    if (component) return [{ id, type: 'component', position: { x, y }, data: { component }, selected: id === selectedId, ariaLabel: `${component.name}, ${deviceState(component.status).label}` }];
    return id.startsWith('machine:') ? [{ id, type: 'machine', position: { x, y }, data: { machine: summary }, selectable: false, focusable: false }] : [];
  });
  const edges: Edge[] = layout.relations.map((r) => {
    const highlighted = selected && (r.source === selected.id || r.target === selected.id);
    const broken = byId.get(r.source)?.status.connectivity === 'offline';
    return r.kind === 'contains'
      ? { id: r.id, source: r.source, target: r.target, sourceHandle: 'right', type: 'smoothstep', focusable: false, style: { stroke: highlighted ? 'var(--accent)' : 'var(--line-strong)', strokeWidth: 1.5, strokeDasharray: broken ? '2 4' : undefined } }
      // Between components in the same column the arrow runs through the gap beside them, not across the others.
      : { id: r.id, source: r.source, target: r.target, sourceHandle: at.get(r.source)!.x < at.get(r.target)!.x ? 'right' : 'left', type: 'smoothstep', pathOptions: { offset: 18 }, focusable: false, hidden: !highlighted, label: `${r.label}${r.required ? '' : ' (optional)'}`, labelStyle: { fill: 'var(--ink)', fontSize: 11 }, labelBgStyle: { fill: 'var(--panel)' }, style: { stroke: 'var(--accent)', strokeWidth: 1.5, strokeDasharray: '6 4' }, markerEnd: { type: MarkerType.ArrowClosed, color: 'var(--accent)' }, zIndex: 5 };
  });
  const select = (id: string | null) => setParams(id ? { component: id } : {}, { replace: true });

  return (
    <div className={`grid gap-4 lg:h-[calc(100vh-9.25rem)] ${selected ? 'lg:grid-cols-[1fr_24rem]' : ''}`}>
      <Panel className="h-[60vh] overflow-hidden lg:h-full [&>div]:h-full [&>div]:p-0">
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} minZoom={0.2} maxZoom={1.6} nodesDraggable={false} nodesConnectable={false} edgesFocusable={false}
          onNodesChange={(changes) => { for (const c of changes) if (c.type === 'select' && c.selected) select(c.id); }}
          onNodeClick={(_, n) => { if (n.type === 'component') select(n.id); }} onPaneClick={() => select(null)}>
          <Background gap={24} color="var(--line)" /><Controls showInteractive={false} />
          {!selected && <FlowPanel position="top-left" className="text-sm text-muted">Select a component for its details and dependencies.</FlowPanel>}
        </ReactFlow>
      </Panel>
      {selected && <div className="min-w-0 rounded border border-line bg-panel lg:overflow-y-auto"><ComponentDetail key={selected.id} component={selected} machine={machine} /></div>}
    </div>
  );
}

export default function TopologyPage() { return <ReactFlowProvider><TopologyView /></ReactFlowProvider>; }
