import { useState } from 'react';
import { NavLink, useNavigate, useParams } from 'react-router';
import type { Component } from '../api/types';
import { ComponentDetail } from '../machine/ComponentDetail';
import { componentState, typeLabels } from '../ui/format';
import { Empty, inputClass, Notice, tableClass } from '../ui/parts';
import { StatusLabel } from '../ui/status';
import { useMachineContext } from './MachineLayout';

export function ComponentsPage() {
  const machine = useMachineContext();
  const { componentId } = useParams();
  const navigate = useNavigate();
  const [filter, setFilter] = useState('');
  const [type, setType] = useState('');
  const base = `/machines/${machine.summary.id}/components`;
  const text = filter.trim().toLowerCase();
  const matches = (c: Component) => (!type || c.type === type) && [c.name, c.id, c.manufacturer, c.model, c.registeredSerialNumber].some((v) => v.toLowerCase().includes(text));
  const shown = machine.components.filter(matches);
  const selected = machine.components.find((c) => c.id === componentId);
  return (
    <div className={`grid items-start gap-4 ${componentId ? 'lg:grid-cols-[minmax(0,1fr)_minmax(24rem,32rem)]' : ''}`}>
      <section className="min-w-0 rounded border border-line bg-panel">
        <div className="flex flex-wrap gap-2 border-b border-line p-3">
          <input type="search" aria-label="Filter components" placeholder="Name, model or serial number" className={`${inputClass} max-w-72`} value={filter} onChange={(e) => setFilter(e.target.value)} />
          <select aria-label="Type" className={`${inputClass} max-w-52`} value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">All types</option>{[...new Set(machine.components.map((c) => c.type))].map((t) => <option key={t} value={t}>{typeLabels[t]}</option>)}
          </select>
        </div>
        <div className="overflow-x-auto">
          {shown.length === 0 ? <Empty>No component matches.</Empty> : (
            <table className={tableClass}>
              <thead><tr><th>Component</th><th>State</th><th>Model</th><th>Hardware</th><th>Firmware</th></tr></thead>
              <tbody>{shown.map((c) => (
                <tr key={c.id} className={`cursor-pointer hover:bg-raised ${c.id === componentId ? 'bg-accent-soft' : ''}`} onClick={() => void navigate(`${base}/${c.id}`)}>
                  <td><NavLink to={`${base}/${c.id}`} className="font-medium text-accent hover:underline">{c.name}</NavLink><span className="block text-sm text-muted">{typeLabels[c.type]}</span></td>
                  <td><StatusLabel state={componentState(c)} /></td>
                  <td>{c.model}<span className="block text-sm text-muted">{c.manufacturer}</span></td>
                  <td>Rev. {c.identity?.hardwareRevision ?? c.registeredHardwareRevision}<span className="block text-sm text-muted">{c.identity?.serialNumber ?? c.registeredSerialNumber}</span></td>
                  <td>{c.firmware.reportedVersion ?? '–'}{c.firmware.assessment.status === 'compatible' && <span className="block text-sm whitespace-nowrap text-muted">{c.firmware.assessment.release!.version} available</span>}</td>
                </tr>))}</tbody>
            </table>)}
        </div>
      </section>
      {componentId && <div className="order-first min-w-0 rounded border border-line bg-panel lg:order-none lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto">
        {selected ? <ComponentDetail key={selected.id} component={selected} machine={machine} /> : <div className="p-4"><Notice tone="warning">This machine has no component “{componentId}”.</Notice></div>}
      </div>}
    </div>
  );
}
