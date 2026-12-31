import { Link } from 'react-router';
import type { DoneWork } from '../api/types';
import { formatDateTime, formatDay } from '../ui/format';
import { StatusIcon } from '../ui/status';
import { round } from './words';

const VERDICT = { helped: 'It helped.', 'not-enough': 'It did not come down enough: look again.', 'not-needed': 'It was not rising before.' };

export function DoneList({ done, machineId }: { done: DoneWork[]; machineId?: string }) {
  return (
    <ul className="divide-y divide-line">{done.map(({ record: r, componentId, componentName, effects }) => (
      <li key={r.id} className="py-2">
        <p>{machineId && <><Link to={`/machines/${machineId}/components/${componentId}`} className="font-medium text-accent hover:underline">{componentName}</Link>: </>}{r.work}</p>
        <p className="text-sm text-muted"><time dateTime={r.at} title={formatDateTime(r.at)}>{formatDay(r.at)}</time>{r.by === 'device' ? ', reported by the device' : `, ${r.by}`}{r.note && `. ${r.note}`}</p>
        {effects.map((e) => (
          <p key={e.signal} className="mt-0.5 flex items-center gap-1.5 text-sm">{e.verdict === 'not-measured'
            ? <><StatusIcon tone="unknown" size={12} />{e.name}: {e.before === undefined ? 'nothing measured before' : `${round(e.before)} ${e.unit} before`}; the effect shows after a minute of running</>
            : <><StatusIcon tone={e.verdict === 'not-enough' ? 'warning' : 'ok'} size={12} /><span>{e.name} {round(e.before!)} → <strong>{round(e.after!)} {e.unit}</strong>. {VERDICT[e.verdict]}</span></>}</p>))}
      </li>))}</ul>
  );
}
