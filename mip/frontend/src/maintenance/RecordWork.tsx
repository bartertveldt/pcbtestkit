import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { machinePath, request } from '../api/client';
import { useCondition } from '../api/queries';
import type { Component, WorkRecord } from '../api/types';
import { useSimulation } from '../machine/actions';
import { useSession } from '../ui/hooks';
import { Button, Dialog, ErrorNotice, Field, inputClass, Loaded, Notice } from '../ui/parts';

function RecordDialog({ component: c, taskId, onClose }: { component: Component; taskId?: string; onClose: () => void }) {
  const condition = useCondition(c.machineId, c.id);
  const simulation = useSimulation(c.machineId);
  const client = useQueryClient();
  const [chosen, setChosen] = useState(taskId);
  const [work, setWork] = useState('');
  const [note, setNote] = useState('');
  const [improved, setImproved] = useState<string[]>([]);
  const [simulate, setSimulate] = useState(true);
  const measured = c.signals.filter((s) => s.warnAbove !== undefined || s.errorAbove !== undefined);
  const tasks = condition.data?.tasks.map((t) => t.task) ?? [];
  const task = tasks.find((t) => t.id === (chosen ?? tasks[0]?.id));
  const signals = task ? task.signals : improved;
  const canSimulate = c.simulated && simulation.enabled && signals.length > 0;
  const send = useMutation({
    mutationFn: async () => {
      await request<WorkRecord>('POST', `${machinePath(c.machineId, c.id)}/maintenance`, { ...(task ? { taskId: task.id } : { work, signals: improved }), note });
      if (canSimulate && simulate) await simulation.run.mutateAsync({ componentId: c.id, scenario: 'maintain' });
    },
    onSuccess: () => { void client.invalidateQueries({ queryKey: ['machine', c.machineId] }); void client.invalidateQueries({ queryKey: ['machines'] }); onClose(); },
  });
  return (
    <Dialog title={`Record work on ${c.name}`} onClose={onClose}>
      <Loaded query={condition}>{() => (
        <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); send.mutate(); }}>
          <p className="text-muted">For work that has been done at the machine. The forecast starts again from here, and the next measurements show whether it helped.</p>
          <Field label="Work">{(p) => <select {...p} className={inputClass} value={task?.id ?? ''} onChange={(e) => setChosen(e.target.value)}>{tasks.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}<option value="">Other work</option></select>}</Field>
          {!task && <>
            <Field label="What was done">{(p) => <input {...p} className={inputClass} value={work} onChange={(e) => setWork(e.target.value)} required maxLength={200} />}</Field>
            {measured.length > 0 && <fieldset><legend className="mb-1 text-sm font-medium">It should have improved</legend>{measured.map((s) => <label key={s.key} className="mr-4 inline-flex items-center gap-1.5"><input type="checkbox" checked={improved.includes(s.key)} onChange={(e) => setImproved(e.target.checked ? [...improved, s.key] : improved.filter((k) => k !== s.key))} />{s.name}</label>)}</fieldset>}
          </>}
          <Field label="Note" hint="Optional. What was found, parts used.">{(p) => <textarea {...p} rows={2} className={inputClass} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />}</Field>
          {canSimulate && <Notice><label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={simulate} onChange={(e) => setSimulate(e.target.checked)} /><span>This device is simulated: do the work on it too. Without this, the values stay high, as after work that did not help.</span></label></Notice>}
          {send.error && <ErrorNotice error={send.error} />}
          <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={send.isPending}>{send.isPending ? 'Saving…' : 'Record work'}</Button></div>
        </form>)}
      </Loaded>
    </Dialog>
  );
}

export function RecordWorkButton({ component, taskId, primary = false }: { component: Component; taskId?: string; primary?: boolean }) {
  const { can } = useSession();
  const [open, setOpen] = useState(false);
  if (!can('maintenance.record')) return null;
  return <><Button variant={primary ? 'primary' : 'secondary'} onClick={() => setOpen(true)}>Record work done…</Button>{open && <RecordDialog component={component} taskId={taskId} onClose={() => setOpen(false)} />}</>;
}
