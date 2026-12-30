import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { Link } from 'react-router';
import { contentUrl, machinePath, request } from '../api/client';
import { useFiles } from '../api/queries';
import type { EngineeringFile, FileVersion, Machine } from '../api/types';
import { componentState } from '../ui/format';
import { useSession, useTheme } from '../ui/hooks';
import { Button, ErrorNotice, Field, inputClass } from '../ui/parts';
import { StaleNote, StatusIcon, StatusLabel } from '../ui/status';
import { boardLink, extension } from './files';
import { ModelView } from './ModelView';
import { linkParts, pickPart, type Part } from './parts';

const MAX_LISTED = 500;
const toneVariables = { warning: '--warn', error: '--error', offline: '--muted', unknown: '--muted', busy: '--busy' } as const;

/** A 3D model whose parts are the machine's components: they show their state and lead to their data. */
export function AssemblyView({ file, version, machine }: { file: EngineeringFile; version: FileVersion; machine: Machine }) {
  const client = useQueryClient();
  const { can } = useSession();
  const [theme] = useTheme();
  const [parts, setParts] = useState<Part[]>([]);
  const [selected, setSelected] = useState<string>();
  const [hidden, setHidden] = useState(new Set<string>());
  const [showState, setShowState] = useState(true);
  const [filter, setFilter] = useState('');
  const byPath = useMemo(() => new Map(parts.map((p) => [p.path, p])), [parts]);
  const names = machine.components.map((c) => `${c.id}\n${c.name}`).join('\n');
  const links = useMemo(() => linkParts(parts, file.partLinks, machine.components), [parts, file.partLinks, names]);
  const states = new Map(machine.components.map((c) => [c.id, componentState(c)]));

  // Colour means "look here": a part that is fine keeps the colour it has in the CAD system.
  const tones = [...links].map(([path, l]) => [path, states.get(l.componentId)!.tone] as const).filter(([, tone]) => tone !== 'ok');
  const toneKey = showState ? JSON.stringify(tones) : '';
  const tint = useMemo(() => {
    const style = getComputedStyle(document.documentElement);
    return new Map((toneKey ? JSON.parse(toneKey) as typeof tones : []).map(([path, tone]) => [path, style.getPropertyValue(toneVariables[tone as keyof typeof toneVariables]).trim()]));
  }, [toneKey, theme]);

  const link = useMutation({
    mutationFn: ({ path, componentId }: { path: string; componentId: string | undefined }) => {
      const next = { ...file.partLinks };
      if (componentId === undefined) delete next[path]; else next[path] = componentId;
      return request('PATCH', `${machinePath(file.machineId)}/files/${file.id}`, { partLinks: next });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ['files', file.machineId] }),
  });

  const part = selected ? byPath.get(selected) : undefined;
  const chosen = selected ? file.partLinks[selected] : undefined;
  const linked = selected ? links.get(selected) : undefined;
  const component = machine.components.find((c) => c.id === linked?.componentId);
  const board = boardLink(useFiles(file.machineId).data, component ?? machine.components[0]!);
  const text = filter.trim().toLowerCase();
  const shown = parts.filter((p) => p.name.toLowerCase().includes(text));
  const automatic = part && linkParts([part], {}, machine.components).get(part.path);
  const nameOf = (id: string) => machine.components.find((c) => c.id === id)?.name ?? id;

  return (
    <div className="grid lg:h-[calc(100vh-15rem)] lg:min-h-[30rem] lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="h-[60vh] min-w-0 border-line max-lg:border-b lg:h-full lg:border-r">
        <ModelView url={contentUrl(file.machineId, file.id, version.version)} format={extension(version.fileName)} label={`3D model of ${file.title}. The parts are also in the list.`}
          onParts={setParts} onPick={(p) => setSelected(p && pickPart(p, byPath, links))} selected={selected} tint={tint} hidden={hidden}>
          <label className="ml-2 flex items-center gap-1.5 text-sm"><input type="checkbox" checked={showState} onChange={(e) => setShowState(e.target.checked)} />Colour by state</label>
          {hidden.size > 0 && <Button variant="quiet" onClick={() => setHidden(new Set())}>Show hidden parts ({hidden.size})</Button>}
        </ModelView>
      </div>
      <div className="flex min-h-0 flex-col">
        {part ? (
          <section aria-label="Selected part" className="space-y-3 border-b border-line p-4">
            <div className="flex items-start justify-between gap-2"><h3 className="min-w-0 font-semibold break-words">{part.name}</h3><Button variant="quiet" onClick={() => setHidden(new Set([...hidden, part.path]))}>Hide</Button></div>
            {component && <div className="space-y-1">
              <div><StatusLabel state={componentState(component)} /></div>
              <StaleNote freshness={component.freshness} />
              {component.status.errors.map((e) => <p key={e.code} className="text-sm">{e.message}</p>)}
              <Link to={`/machines/${machine.summary.id}/components/${component.id}`} className="text-accent hover:underline">Open {component.name}</Link>
              {board && <Link to={board} className="block text-accent hover:underline">Find a fault on its circuit board</Link>}
            </div>}
            {can('files.write') ? (
              <Field label="This part is" hint={linked?.byName ? 'Matched by its name.' : undefined}>{(p) => (
                <select {...p} className={inputClass} disabled={link.isPending} value={chosen ?? 'auto'} onChange={(e) => link.mutate({ path: part.path, componentId: e.target.value === 'auto' ? undefined : e.target.value })}>
                  <option value="auto">{automatic ? `${nameOf(automatic.componentId)} (same name)` : 'Not linked'}</option>
                  {automatic && <option value="">Not a component</option>}
                  {machine.components.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>)}
              </Field>
            ) : !component && <p className="text-muted">Not linked to a component.</p>}
            {link.error && <ErrorNotice error={link.error} />}
          </section>
        ) : <p className="border-b border-line p-4 text-muted">Click a part to see which component it is.</p>}
        <div className="p-3"><input type="search" aria-label="Filter parts" placeholder={`Filter ${parts.length} parts`} className={inputClass} value={filter} onChange={(e) => setFilter(e.target.value)} /></div>
        <ul aria-label="Parts" className="min-h-0 flex-1 overflow-y-auto pb-2 max-lg:max-h-80">
          {shown.slice(0, MAX_LISTED).map((p) => {
            const l = links.get(p.path);
            return (
              <li key={p.path}><button type="button" aria-pressed={p.path === selected} onClick={() => setSelected(p.path === selected ? undefined : p.path)} style={{ paddingLeft: `${1 + (text ? 0 : p.depth * 0.9)}rem` }}
                className={`flex w-full items-center gap-2 py-1 pr-3 text-left hover:bg-raised ${p.path === selected ? 'bg-accent-soft' : ''} ${hidden.has(p.path) ? 'line-through' : ''}`}>
                <span className="min-w-0 flex-1 truncate" title={p.name}>{p.name}</span>
                {l && <span title={`${nameOf(l.componentId)}: ${states.get(l.componentId)!.label}`}><StatusIcon tone={states.get(l.componentId)!.tone} size={12} /><span className="sr-only">{nameOf(l.componentId)}: {states.get(l.componentId)!.label}</span></span>}
              </button></li>);
          })}
          {shown.length > MAX_LISTED && <li className="px-4 py-1 text-sm text-muted">{shown.length - MAX_LISTED} more. Filter to find them.</li>}
        </ul>
      </div>
    </div>
  );
}
