import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { machinePath, request } from '../api/client';
import { useFiles } from '../api/queries';
import type { EngineeringFile } from '../api/types';
import { fileKinds, formatSize, revisionProblem } from '../cad/files';
import { useSession } from '../ui/hooks';
import { Ago, Button, Dialog, Empty, ErrorNotice, Field, inputClass, Loaded, Panel, tableClass } from '../ui/parts';
import { StatusIcon } from '../ui/status';
import { useMachineContext } from './MachineLayout';

const MAX_MB = 200;

/** Adds a file, or a new version of one. */
export function UploadDialog({ file, componentId = '', onClose }: { file?: EngineeringFile; componentId?: string; onClose: () => void }) {
  const machine = useMachineContext();
  const client = useQueryClient();
  const navigate = useNavigate();
  const [content, setContent] = useState<File>();
  const [title, setTitle] = useState('');
  const [component, setComponent] = useState(file?.componentId ?? componentId);
  const [revision, setRevision] = useState(file?.versions.at(-1)!.hardwareRevision ?? '');
  const [comment, setComment] = useState('');
  const base = `${machinePath(machine.summary.id)}/files`;
  const upload = useMutation({
    mutationFn: () => {
      const query = new URLSearchParams({ fileName: content!.name, comment, ...(revision && { hardwareRevision: revision }), ...(!file && title && { title }), ...(!file && component && { componentId: component }) });
      return request<EngineeringFile>('POST', `${base}${file ? `/${file.id}/versions` : ''}?${query}`, content);
    },
    onSuccess: async (saved) => {
      await client.invalidateQueries({ queryKey: ['files', machine.summary.id] });
      onClose();
      void navigate(`/machines/${machine.summary.id}/files/${saved.id}`);
    },
  });
  const tooLarge = !!content && content.size > MAX_MB * 1024 * 1024;
  return (
    <Dialog title={file ? `New version of ${file.title}` : 'Add a file'} onClose={onClose}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); upload.mutate(); }}>
        <Field label="File" error={tooLarge ? `The file is larger than ${MAX_MB} MB.` : undefined} hint="Shown here: STEP, IGES, BREP, STL, OBJ, 3MF, GLB, KiCad, PDF and images. Send a KiCad project as a zip of its folder. Other files are kept for download.">{(p) => (
          <input {...p} type="file" className={inputClass} onChange={(e) => setContent(e.target.files?.[0])} required />)}</Field>
        {!file && <>
          <Field label="Title" hint="Empty: the name of the file.">{(p) => <input {...p} className={inputClass} value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />}</Field>
          <Field label="Belongs to">{(p) => <select {...p} className={inputClass} value={component} onChange={(e) => setComponent(e.target.value)}><option value="">The whole machine</option>{machine.components.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>}</Field>
        </>}
        <Field label="Hardware revision" hint="Optional. You are warned when another revision is installed.">{(p) => <input {...p} className={inputClass} value={revision} maxLength={50} onChange={(e) => setRevision(e.target.value)} />}</Field>
        <Field label="Comment" hint="What is new, or where the file comes from. Kept in the audit log.">{(p) => <input {...p} className={inputClass} value={comment} maxLength={500} onChange={(e) => setComment(e.target.value)} required />}</Field>
        {upload.error && <ErrorNotice error={upload.error} />}
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={upload.isPending || !content || tooLarge}>{upload.isPending ? 'Uploading…' : 'Upload'}</Button></div>
      </form>
    </Dialog>
  );
}

export function FilesPage() {
  const machine = useMachineContext();
  const files = useFiles(machine.summary.id);
  const { can } = useSession();
  const [search, setSearch] = useSearchParams();
  const [adding, setAdding] = useState(false);
  const component = search.get('component') ?? '';
  const byId = new Map(machine.components.map((c) => [c.id, c]));
  return (
    <>
      <Panel title="CAD models, KiCad projects and documents" flush actions={
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Belongs to" className={`${inputClass} w-auto!`} value={component} onChange={(e) => setSearch(e.target.value ? { component: e.target.value } : {}, { replace: true })}>
            <option value="">All files</option>{machine.components.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          {can('files.write') && <Button onClick={() => setAdding(true)}>Add file</Button>}
        </div>}>
        <Loaded query={files}>{(all) => {
          const shown = all.filter((f) => !component || f.componentId === component);
          return shown.length === 0 ? <Empty>{component ? 'This component has no files yet.' : 'No files yet.'}</Empty> : (
            <table className={tableClass}>
              <thead><tr><th>File</th><th>Belongs to</th><th>Revision</th><th>Version</th><th>Changed</th></tr></thead>
              <tbody>{shown.map((f) => {
                const latest = f.versions.at(-1)!;
                const owner = f.componentId ? byId.get(f.componentId) : undefined;
                const problem = revisionProblem(latest, owner);
                return (
                  <tr key={f.id}>
                    <td><Link to={f.id} className="font-medium text-accent hover:underline">{f.title}</Link><span className="block text-sm text-muted">{fileKinds[f.kind]}, {latest.fileName}, {formatSize(latest.size)}</span></td>
                    <td>{owner ? <Link to={`../components/${owner.id}`} relative="path" className="text-accent hover:underline">{owner.name}</Link> : f.componentId ?? 'The whole machine'}</td>
                    <td>{latest.hardwareRevision ?? '–'}{problem && <span className="flex items-center gap-1.5 text-sm"><StatusIcon tone="warning" size={12} />{problem}</span>}</td>
                    <td>{latest.version}<span className="block text-sm text-muted">{latest.comment}</span></td>
                    <td><Ago at={latest.uploadedAt} /><span className="block text-sm text-muted">{latest.uploadedBy}</span></td>
                  </tr>);
              })}</tbody>
            </table>);
        }}</Loaded>
      </Panel>
      {adding && <UploadDialog componentId={component} onClose={() => setAdding(false)} />}
    </>
  );
}
