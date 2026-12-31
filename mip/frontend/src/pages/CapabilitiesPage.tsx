import { Link } from 'react-router';
import { useCapabilities } from '../api/queries';
import type { ComponentCapability, Layer, LayerResult, MachineCapability } from '../api/types';
import { capabilityValue, currentCapability } from '../machine/ComponentDetail';
import { Empty, Loaded, Panel, tableClass } from '../ui/parts';
import { useMachineContext } from './MachineLayout';

const layers: [Layer, string][] = [['hardware', 'Hardware'], ['firmware', 'Firmware'], ['configured', 'Configured'], ['operational', 'Now']];

/** Emphasises the layers where something was lost, because that is what the reader looks for. */
function Cells({ capability, stale }: { capability: ComponentCapability | MachineCapability; stale: boolean }) {
  return layers.map(([layer], i) => {
    const value: LayerResult = capability[layer];
    const before = i > 0 ? capability[layers[i - 1]![0]] : value;
    const reduced = value.available !== before.available || value.max !== before.max;
    return <td key={layer} className={`whitespace-nowrap ${reduced ? 'font-semibold text-warn' : ''}`}>{reduced && <span aria-hidden>↓ </span>}{layer === 'operational' ? currentCapability(capability, stale) : capabilityValue(value, capability.unit)}{reduced && <span className="sr-only"> (reduced)</span>}</td>;
  });
}

export function CapabilitiesPage() {
  const { summary, components } = useMachineContext();
  const report = useCapabilities(summary.id);
  const names = new Map(components.map((c) => [c.id, c.name]));
  const head = <tr><th>Capability</th>{layers.map(([, l]) => <th key={l}>{l}</th>)}<th>Reason</th></tr>;
  return (
    <div className="space-y-4">
      <p className="max-w-3xl text-muted">Calculated with the fixed rules of the machine definition. Each column starts from the one before it: what the hardware allows, then what the installed firmware, the configuration and the current state leave of it. <Link to={`/machines/${summary.id}/explore?lens=what-if`} className="text-accent hover:underline">Try what a change would do</Link></p>
      <Loaded query={report}>{(r) => <>
        <Panel title="Machine" flush>{r.machine.length === 0 ? <Empty>No machine capabilities defined.</Empty> : (
          <table className={tableClass}><thead>{head}</thead><tbody>{r.machine.map((c) => (
            <tr key={c.id}><td className="min-w-48"><span className="font-medium">{c.name}</span><span className="block text-sm text-muted">{c.description}</span></td><Cells capability={c} stale={summary.freshness.stale} /><td className="min-w-56 text-sm">{c.operational.reason ?? '–'}</td></tr>))}</tbody></table>)}
        </Panel>
        <Panel title="Components" flush>
          <table className={tableClass}><thead>{head}</thead><tbody>{r.components.map((c) => (
            <tr key={c.componentId + c.capabilityId}><td className="min-w-48"><span className="font-medium">{c.name}</span><Link to={`/machines/${summary.id}/components/${c.componentId}`} className="block text-sm text-accent hover:underline">{names.get(c.componentId)}</Link></td><Cells capability={c} stale={summary.freshness.stale} /><td className="min-w-56 text-sm">{c.limitedBy ? c[c.limitedBy].reason : '–'}</td></tr>))}</tbody></table>
        </Panel>
      </>}</Loaded>
    </div>
  );
}
