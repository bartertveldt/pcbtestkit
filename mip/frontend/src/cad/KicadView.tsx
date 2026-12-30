import { Minus, Plus } from 'lucide-react';
import { useState } from 'react';
import { useSearchParams } from 'react-router';
import { previewUrl } from '../api/client';
import { useKicadPreview } from '../api/queries';
import type { CheckReport, EngineeringFile, FileVersion, KicadPreview } from '../api/types';
import { Button, Empty, inputClass, Loaded, Notice, tableClass } from '../ui/parts';
import { StatusIcon } from '../ui/status';
import { ModelView } from './ModelView';
import { RepairView } from './RepairView';

function Drawings({ pages, url, dark, label }: { pages: { name: string; file: string }[]; url: (part: string) => string; dark?: boolean; label: string }) {
  const [file, setFile] = useState(pages[0]!.file);
  const [zoom, setZoom] = useState(1);
  const page = pages.find((p) => p.file === file) ?? pages[0]!;
  return (
    <div className="flex h-[70vh] flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-2 py-1.5">
        {pages.length > 1 && <select aria-label={label} className={`${inputClass} max-w-64`} value={page.file} onChange={(e) => setFile(e.target.value)}>{pages.map((p) => <option key={p.file} value={p.file}>{p.name}</option>)}</select>}
        <Button variant="quiet" aria-label="Zoom out" disabled={zoom <= 1} onClick={() => setZoom(zoom / 1.5)}><Minus size={14} /></Button>
        <span className="w-12 text-center text-sm">{Math.round(zoom * 100)} %</span>
        <Button variant="quiet" aria-label="Zoom in" disabled={zoom > 8} onClick={() => setZoom(zoom * 1.5)}><Plus size={14} /></Button>
      </div>
      {/* In KiCad's own colours: schematics are drawn for light paper, boards for a dark background. */}
      <div className="min-h-0 flex-1 overflow-auto" style={{ background: dark ? '#001023' : '#ffffff' }} tabIndex={0} role="region" aria-label={`${label}: ${page.name}`}>
        <img src={url(page.file)} alt={`${label}: ${page.name}`} className="max-w-none p-3" style={{ width: `${zoom * 100}%`, height: `${zoom * 100}%`, objectFit: 'contain' }} />
      </div>
    </div>
  );
}

function Checks({ title, report }: { title: string; report: CheckReport }) {
  const clean = report.errors + report.warnings === 0;
  return (
    <section>
      <h3 className="flex items-center gap-2 px-4 pt-4 pb-2 font-semibold"><StatusIcon tone={report.errors ? 'error' : clean ? 'ok' : 'warning'} />{title}: {clean ? 'nothing found' : `${report.errors} errors, ${report.warnings} warnings`}</h3>
      {!clean && <div className="overflow-x-auto"><table className={tableClass}><thead><tr><th>Finding</th><th>Where</th></tr></thead><tbody>{report.items.map((i, n) => (
        <tr key={n}><td><span className="flex gap-2"><span className="mt-1"><StatusIcon tone={i.severity === 'error' ? 'error' : 'warning'} size={12} /><span className="sr-only">{i.severity}: </span></span>{i.message}</span></td><td className="text-sm text-muted">{i.where}</td></tr>))}</tbody></table></div>}
      {report.errors + report.warnings > report.items.length && <p className="px-4 py-2 text-sm text-muted">Only the first {report.items.length} are listed. KiCad shows all of them.</p>}
    </section>
  );
}

function Preview({ preview: p, file, version }: { preview: KicadPreview; file: EngineeringFile; version: FileVersion }) {
  const checks = [p.designRules, p.electricalRules].filter((c) => !!c);
  const found = checks.reduce((n, c) => n + c.errors, 0);
  const tabs = [
    ...(p.sheets.length ? [['schematic', 'Schematic']] : []), ...(p.board?.length ? [['board', 'Board']] : []), ...(p.model ? [['3d', '3D']] : []),
    ...(p.testKit ? [['repair', 'Find a fault']] : []), ...(p.parts ? [['parts', 'Parts list']] : []), ...(checks.length ? [['checks', found ? `Checks (${found} errors)` : 'Checks']] : []),
  ] as [string, string][];
  const [search, setSearch] = useSearchParams();
  const asked = search.get('view');
  const tab = tabs.some(([id]) => id === asked) ? asked! : p.board?.length ? 'board' : tabs[0]![0];
  const setTab = (id: string) => setSearch({ view: id }, { replace: true });
  const url = (part: string) => previewUrl(file.machineId, file.id, version.version, part);
  return (
    <div>
      <div role="tablist" aria-label="Views" className="flex overflow-x-auto border-b border-line px-2">
        {tabs.map(([id, label]) => <button key={id} type="button" role="tab" aria-selected={id === tab} onClick={() => setTab(id)} className={`border-b-2 px-3 py-2 whitespace-nowrap ${id === tab ? 'border-accent font-medium' : 'border-transparent text-muted hover:text-ink'}`}>{label}</button>)}
      </div>
      {p.notes.length > 0 && <div className="p-3"><Notice tone="warning">{p.notes.map((n) => <p key={n}>{n}</p>)}</Notice></div>}
      <div role="tabpanel">
        {tab === 'schematic' && <Drawings key="s" pages={p.sheets} url={url} label="Sheet" />}
        {tab === 'board' && <Drawings key="b" pages={p.board!} url={url} dark label="Board side" />}
        {tab === '3d' && <><div className="h-[70vh]"><ModelView url={url(p.model!)} format="glb" label={`3D model of the board ${p.project}`} /></div>
          {!!p.withoutModel?.length && <p className="border-t border-line px-4 py-2 text-sm text-muted">Shown without these parts, whose 3D models are not in the project or in KiCad’s library: {p.withoutModel.join(', ')}.</p>}</>}
        {tab === 'repair' && <RepairView file={file} version={version} model={p.model && url(p.model)} />}
        {tab === 'parts' && (p.parts!.length === 0 ? <Empty>The schematic has no parts.</Empty> : <div className="overflow-x-auto"><table className={tableClass}><thead><tr><th>References</th><th>Value</th><th>Footprint</th><th className="text-right!">Quantity</th></tr></thead><tbody>{p.parts!.map((r) => (
          <tr key={r.references}><td className="max-w-96 break-words">{r.references}</td><td>{r.value}{r.notFitted && <span className="text-muted"> (not fitted)</span>}</td><td className="text-muted">{r.footprint}</td><td className="text-right">{r.quantity}</td></tr>))}</tbody></table></div>)}
        {tab === 'checks' && <div className="pb-2">{p.electricalRules && <Checks title="Schematic (electrical rules)" report={p.electricalRules} />}{p.designRules && <Checks title="Board (design rules)" report={p.designRules} />}</div>}
      </div>
      <p className="border-t border-line px-4 py-2 text-sm text-muted">Drawn and checked by {p.tool} from project “{p.project}”.</p>
    </div>
  );
}

export function KicadView({ file, version }: { file: EngineeringFile; version: FileVersion }) {
  const preview = useKicadPreview(file.machineId, file.id, version.version);
  return <Loaded query={preview}>{(p) => <Preview preview={p} file={file} version={version} />}</Loaded>;
}
