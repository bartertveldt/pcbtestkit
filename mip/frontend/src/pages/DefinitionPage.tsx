import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Download, Plus } from 'lucide-react';
import { useState, type ChangeEvent } from 'react';
import { useNavigate } from 'react-router';
import { machinePath, request } from '../api/client';
import { useDefinition, useDefinitionVersions } from '../api/queries';
import type { Definition, Issue } from '../api/types';
import { formatDateTime } from '../ui/format';
import { useSession } from '../ui/hooks';
import { Button, Dialog, ErrorNotice, Field, inputClass, Loaded, Notice, Panel, tableClass } from '../ui/parts';
import { useMachineContext } from './MachineLayout';

/** The JSON as a tree that folds: first level open. */
function Tree({ name, value, depth = 0 }: { name: string; value: unknown; depth?: number }) {
  if (value === null || typeof value !== 'object')
    return <div className="py-0.5 pl-4 break-words"><span className="text-muted">{name}: </span>{typeof value === 'string' ? value : <span className="text-accent">{String(value)}</span>}</div>;
  const entries = Object.entries(value);
  const label = Array.isArray(value) ? `${entries.length} ${entries.length === 1 ? 'item' : 'items'}` : ((value as { name?: string; title?: string }).name ?? (value as { title?: string }).title ?? '');
  if (entries.length === 0) return <div className="py-0.5 pl-4"><span className="text-muted">{name}: </span>none</div>;
  return (
    <details open={depth < 1}>
      <summary className="py-0.5 hover:bg-raised"><span className="font-medium">{name}</span> {label !== name && <span className="text-muted">{label}</span>}</summary>
      <div className="ml-1.5 border-l border-line pl-3">{entries.map(([k, v]) => <Tree key={k} name={Array.isArray(value) ? String(Number(k) + 1) : k} value={v} depth={depth + 1} />)}</div>
    </details>
  );
}

function DefinitionEditor({ current, onClose }: { current?: Definition; onClose: () => void }) {
  const [text, setText] = useState(() => (current ? JSON.stringify(current.definition, null, 2) : ''));
  const [comment, setComment] = useState('');
  const client = useQueryClient();
  const navigate = useNavigate();
  const parse = () => { try { return JSON.parse(text) as Record<string, unknown>; } catch (e) { throw new Error(`This is not valid JSON: ${(e as Error).message}`); } };
  const check = useMutation({ mutationFn: async () => request<{ valid: boolean; issues: Issue[] }>('POST', '/machines/definition/validate', parse()) });
  const save = useMutation({
    mutationFn: async () => {
      const body = { definition: parse(), basedOnVersion: current?.version, comment };
      return current ? request<Definition>('PUT', `${machinePath(String(current.definition.id))}/definition`, body) : request<Definition>('POST', '/machines', body);
    },
    onSuccess: (d) => { void client.invalidateQueries(); onClose(); if (!current && d?.definition) void navigate(`/machines/${String(d.definition.id)}`); },
  });
  const load = async (e: ChangeEvent<HTMLInputElement>) => { const file = e.target.files?.[0]; if (file) { setText(await file.text()); check.reset(); save.reset(); } };
  return (
    <Dialog title={current ? 'Edit the machine definition' : 'Add a machine'} onClose={onClose} wide>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        {!current && <Field label="Definition file" hint="Or paste the JSON below.">{(p) => <input {...p} type="file" accept="application/json,.json" onChange={(e) => void load(e)} />}</Field>}
        <Field label="Definition (JSON)">{(p) => <textarea {...p} spellCheck={false} className={`${inputClass} h-[45vh] font-mono text-sm`} value={text} onChange={(e) => { setText(e.target.value); check.reset(); }} required />}</Field>
        <Field label="What changed" hint="Kept with the version and in the audit log.">{(p) => <input {...p} className={inputClass} value={comment} onChange={(e) => setComment(e.target.value)} required maxLength={500} />}</Field>
        {check.data?.valid && <Notice>The definition is valid.</Notice>}
        {check.data && !check.data.valid && <Notice tone="error"><p>{check.data.issues.length === 1 ? 'One problem' : `${check.data.issues.length} problems`}:</p><ul className="mt-1 list-disc pl-5">{check.data.issues.map((i) => <li key={i.path + i.message}><code className="font-mono text-sm">{i.path}</code>: {i.message}</li>)}</ul></Notice>}
        {(save.error ?? check.error) && <ErrorNotice error={save.error ?? check.error} />}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button onClick={() => check.mutate()} disabled={!text || check.isPending}>Check</Button><Button type="submit" variant="primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : current ? 'Save new version' : 'Add machine'}</Button></div>
      </form>
    </Dialog>
  );
}

export function NewMachineButton() {
  const [open, setOpen] = useState(false);
  return <><Button onClick={() => setOpen(true)}><Plus size={15} />Add machine</Button>{open && <DefinitionEditor onClose={() => setOpen(false)} />}</>;
}

export function DefinitionPage() {
  const { summary } = useMachineContext();
  const definition = useDefinition(summary.id);
  const versions = useDefinitionVersions(summary.id);
  const { can } = useSession();
  const [raw, setRaw] = useState(false);
  const [editing, setEditing] = useState<Definition | null>(null);
  return (
    <div className="grid items-start gap-4 xl:grid-cols-[1.6fr_1fr]">
      <Loaded query={definition}>{(d) => (
        <Panel title={`Definition, version ${d.version}`} actions={<div className="flex flex-wrap gap-2">
          <Button variant="quiet" onClick={() => setRaw(!raw)}>{raw ? 'Show as tree' : 'Show as JSON'}</Button>
          <a href={`/api/v1${machinePath(summary.id)}/definition/export`} download className="inline-flex min-h-8 items-center gap-1.5 rounded border border-line-strong bg-raised px-3 py-1 text-sm font-medium hover:border-ink"><Download size={15} />Export</a>
          {can('definition.write') && <Button onClick={() => setEditing(d)}>Edit</Button>}</div>}>
          {raw ? <pre className="max-h-[70vh] overflow-auto font-mono text-sm">{JSON.stringify(d.definition, null, 2)}</pre> : <Tree name={summary.name} value={d.definition} />}
        </Panel>)}
      </Loaded>
      <Panel title="Versions" flush>
        <Loaded query={versions}>{(list) => <table className={tableClass}><thead><tr><th>Version</th><th>Saved</th><th>What changed</th></tr></thead><tbody>{list.map((v) => <tr key={v.version}><td>{v.version}</td><td>{formatDateTime(v.savedAt)}<span className="block text-sm text-muted">{v.savedBy}</span></td><td>{v.comment}</td></tr>)}</tbody></table>}</Loaded>
      </Panel>
      {editing && <DefinitionEditor current={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}
