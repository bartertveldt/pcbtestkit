import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Download, ExternalLink } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { contentUrl, machinePath, request } from '../api/client';
import { useFiles } from '../api/queries';
import type { EngineeringFile, FileVersion } from '../api/types';
import { AssemblyView } from '../cad/AssemblyView';
import { fileKinds, formatSize, noPreviewAdvice, revisionProblem } from '../cad/files';
import { KicadView } from '../cad/KicadView';
import { useSession } from '../ui/hooks';
import { Ago, Button, Dialog, ErrorNotice, Field, inputClass, Loaded, Notice, Panel, tableClass } from '../ui/parts';
import { UploadDialog } from './FilesPage';
import { useMachineContext } from './MachineLayout';

/** Reading a model this large can take a minute, so it does not start by itself. */
const ASK_ABOVE = 40 * 1024 * 1024;
const linkButton = 'inline-flex min-h-8 items-center gap-1.5 rounded border border-line-strong bg-raised px-3 py-1 text-sm font-medium whitespace-nowrap hover:border-ink';

function View({ file, version }: { file: EngineeringFile; version: FileVersion }) {
  const machine = useMachineContext();
  const [wanted, setWanted] = useState(version.size <= ASK_ABOVE);
  const url = contentUrl(file.machineId, file.id, version.version);
  switch (file.kind) {
    case 'model':
      return wanted ? <AssemblyView file={file} version={version} machine={machine} />
        : <div className="space-y-3 p-4"><p>This model has {formatSize(version.size)}. Your browser needs a while and a lot of memory to read it.</p><Button onClick={() => setWanted(true)}>Show the model</Button></div>;
    case 'kicad':
      if (version.preview === 'ready') return <KicadView file={file} version={version} />;
      return <div className="p-4">{version.preview === 'failed' ? <Notice tone="error">{version.previewProblem} You can still download the file.</Notice>
        : <p role="status" className="text-muted">KiCad is preparing the views. A large board takes a few minutes; this page updates by itself.</p>}</div>;
    case 'drawing':
      return <div className="p-4"><a href={url} target="_blank" rel="noopener noreferrer" className={linkButton}><ExternalLink size={14} aria-hidden />Open the PDF</a></div>;
    case 'image':
      return <img src={url} alt={file.title} className="mx-auto max-h-[75vh] max-w-full bg-white p-3" />;
    default:
      return <p className="max-w-prose p-4">{noPreviewAdvice(version.fileName)}</p>;
  }
}

function EditDialog({ file, onClose }: { file: EngineeringFile; onClose: () => void }) {
  const machine = useMachineContext();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [title, setTitle] = useState(file.title);
  const [component, setComponent] = useState(file.componentId ?? '');
  const [deleting, setDeleting] = useState(false);
  const path = `${machinePath(file.machineId)}/files/${file.id}`;
  const refresh = () => client.invalidateQueries({ queryKey: ['files', file.machineId] });
  const save = useMutation({ mutationFn: () => request('PATCH', path, { title, componentId: component }), onSuccess: async () => { await refresh(); onClose(); } });
  const remove = useMutation({ mutationFn: () => request('DELETE', path), onSuccess: () => { void navigate(`/machines/${file.machineId}/files`); void refresh(); } });
  return (
    <Dialog title={`Change ${file.title}`} onClose={onClose}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <Field label="Title">{(p) => <input {...p} className={inputClass} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} required />}</Field>
        <Field label="Belongs to">{(p) => <select {...p} className={inputClass} value={component} onChange={(e) => setComponent(e.target.value)}><option value="">The whole machine</option>{machine.components.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
        {(save.error ?? remove.error) && <ErrorNotice error={save.error ?? remove.error} />}
        {deleting && <Notice tone="warning">This deletes all {file.versions.length} versions for good. <Button variant="danger" className="mt-2" disabled={remove.isPending} onClick={() => remove.mutate()}>Delete the file</Button></Notice>}
        <div className="flex justify-between gap-2"><Button variant="danger" onClick={() => setDeleting(true)} disabled={deleting}>Delete…</Button><span className="flex gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={save.isPending}>Save</Button></span></div>
      </form>
    </Dialog>
  );
}

function FileDetail({ file }: { file: EngineeringFile }) {
  const machine = useMachineContext();
  const { can } = useSession();
  const [chosen, setChosen] = useState<number>();
  const [dialog, setDialog] = useState<'upload' | 'edit'>();
  const latest = file.versions.at(-1)!;
  const version = file.versions.find((v) => v.version === chosen) ?? latest;
  const component = machine.components.find((c) => c.id === file.componentId);
  const problem = revisionProblem(version, component);
  const download = (v: FileVersion) => `${contentUrl(file.machineId, file.id, v.version)}?download=true`;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm"><Link to={`/machines/${file.machineId}/files`} className="text-accent hover:underline">CAD &amp; files</Link></p>
          <h2 className="text-lg font-semibold">{file.title}</h2>
          <p className="text-muted">{fileKinds[file.kind]} of {component ? <Link to={`/machines/${file.machineId}/components/${component.id}`} className="text-accent hover:underline">{component.name}</Link> : 'the whole machine'}, version {version.version}{version.hardwareRevision && `, for revision ${version.hardwareRevision}`}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a href={download(version)} className={linkButton}><Download size={14} aria-hidden />Download</a>
          {can('files.write') && <><Button onClick={() => setDialog('upload')}>New version</Button><Button onClick={() => setDialog('edit')}>Change</Button></>}
        </div>
      </div>
      {version !== latest && <Notice tone="warning">You are looking at version {version.version}. The latest is {latest.version}.</Notice>}
      {problem && <Notice tone="warning">{problem}</Notice>}
      {/* Not a scrolling panel: the 3D view of the fault finder stays in sight while its list scrolls. */}
      <section aria-label="Content" className="relative min-w-0 rounded border border-line bg-panel"><View key={version.version} file={file} version={version} /></section>
      <Panel title="Versions" flush>
        <table className={tableClass}><thead><tr><th>Version</th><th>File</th><th>Comment</th><th>Uploaded</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>{[...file.versions].reverse().map((v) => (
          <tr key={v.version} className={v === version ? 'bg-accent-soft' : ''}>
            <td>{v.version}{v.hardwareRevision && <span className="block text-sm whitespace-nowrap text-muted">Rev. {v.hardwareRevision}</span>}</td>
            <td>{v.fileName}<span className="block text-sm text-muted">{formatSize(v.size)}, SHA-256 <span className="font-mono" title={v.sha256}>{v.sha256.slice(0, 12)}</span></span></td>
            <td>{v.comment}</td><td><Ago at={v.uploadedAt} /><span className="block text-sm text-muted">{v.uploadedBy}</span></td>
            <td><div className="flex justify-end gap-2">{v !== version && <Button onClick={() => setChosen(v.version)}>Show</Button>}<a href={download(v)} className={linkButton} aria-label={`Download version ${v.version}`}><Download size={14} aria-hidden /></a></div></td>
          </tr>))}</tbody></table>
      </Panel>
      {dialog === 'upload' && <UploadDialog file={file} onClose={() => { setDialog(undefined); setChosen(undefined); }} />}
      {dialog === 'edit' && <EditDialog file={file} onClose={() => setDialog(undefined)} />}
    </div>
  );
}

export default function FilePage() {
  const { machineId = '', fileId = '' } = useParams();
  const files = useFiles(machineId);
  return (
    <Loaded query={files}>{(all) => {
      const file = all.find((f) => f.id === fileId);
      return file ? <FileDetail key={file.id} file={file} /> : <Notice tone="warning">This file does not exist (any more). <Link to={`/machines/${machineId}/files`} className="text-accent hover:underline">All files</Link></Notice>;
    }}</Loaded>
  );
}
