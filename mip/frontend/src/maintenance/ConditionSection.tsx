import { useCondition } from '../api/queries';
import type { Component } from '../api/types';
import { formatDay, formatNumber } from '../ui/format';
import { Loaded } from '../ui/parts';
import { StatusIcon } from '../ui/status';
import { ConditionChart } from './ConditionChart';
import { DoneList } from './DoneList';
import { RecordWorkButton } from './RecordWork';
import { forecastText } from './words';

/** A component's last weeks and the coming ones, in its own page. */
export function ConditionSection({ component: c }: { component: Component }) {
  const condition = useCondition(c.machineId, c.id);
  return (
    <Loaded query={condition}>{(data) => {
      const watched = data.signals.filter((s) => s.signal.warnAbove !== undefined || s.signal.errorAbove !== undefined);
      return (
        <div className="space-y-4">
          {watched.length === 0 && <p className="text-muted">No signal of this component has a limit, so there is nothing to forecast.</p>}
          {watched.map((s) => (
            <div key={s.signal.key} className="space-y-1.5">
              {s.forecast.trend === 'rising' || data.done.some((d) => d.record.signals.includes(s.signal.key)) ? <ConditionChart condition={data} data={s} height={180} /> : <p className="font-medium">{s.signal.name}</p>}
              <p className="flex gap-2"><span className="mt-0.5"><StatusIcon tone={s.forecast.warning ?? s.forecast.error ? 'warning' : s.forecast.trend === 'not-enough-data' ? 'unknown' : 'ok'} /></span><span>{forecastText(s.forecast, s.signal)}</span></p>
            </div>))}
          {data.tasks.length > 0 && <div><p className="mb-1 font-medium">Planned tasks</p><ul className="space-y-1">{data.tasks.map(({ task, runningHours, since, dueAt }) => (
            <li key={task.id}>{task.name}<span className="block text-sm text-muted">{task.everyRunningHours ? `Every ${formatNumber(task.everyRunningHours)} running hours; ${formatNumber(Math.round(runningHours))} since ${since ? formatDay(since) : 'the start'}${dueAt ? `, due around ${formatDay(dueAt)}` : ''}` : 'When its signals call for it'}</span></li>))}</ul></div>}
          {data.done.length > 0 && <div><p className="mb-1 font-medium">Work done</p><DoneList done={data.done} /></div>}
          <RecordWorkButton component={c} />
        </div>);
    }}</Loaded>
  );
}
