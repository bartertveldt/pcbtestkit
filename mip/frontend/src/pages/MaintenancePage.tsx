import { Link, useSearchParams } from 'react-router';
import { useCapabilities, useCondition, usePlan } from '../api/queries';
import type { Component, Job, MaintenancePlan } from '../api/types';
import { ConditionChart } from '../maintenance/ConditionChart';
import { DoneList } from '../maintenance/DoneList';
import { RecordWorkButton } from '../maintenance/RecordWork';
import { Timeline } from '../maintenance/Timeline';
import { daysTo, forecastText, inDays, losses, minutes, round } from '../maintenance/words';
import { componentState, formatDay, formatNumber } from '../ui/format';
import { Empty, Loaded, Panel } from '../ui/parts';
import { StatusIcon, StatusLabel } from '../ui/status';
import { useMachineContext } from './MachineLayout';

const counted = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function Summary({ plan }: { plan: MaintenancePlan }) {
  const now = Date.parse(plan.at), [stop] = plan.stops, names = new Map(plan.jobs.map((j) => [j.id, j]));
  return (
    <Panel>
      {!stop ? <p className="flex items-center gap-2 text-lg font-semibold"><StatusIcon tone="ok" />Nothing is coming up.</p> : <>
        <p className="text-lg font-semibold">{daysTo(stop.before, now) <= 0 ? 'Work is due now' : `Plan a stop before ${formatDay(stop.before)}`}{stop.minutes > 0 && `: ${stop.jobs.length > 1 ? `${stop.jobs.length} jobs, ` : ''}about ${minutes(stop.minutes)}`}</p>
        <p className="mt-1 text-muted">{stop.jobs.map((id) => names.get(id)!).map((j) => `${j.componentName}: ${j.work.charAt(0).toLowerCase()}${j.work.slice(1)}`).join('. ')}.{stop.jobs.length > 1 && ` Doing them together saves ${stop.jobs.length === 2 ? 'another stop' : `${stop.jobs.length - 1} more stops`}.`}{plan.stops.length > 1 && ` ${counted(plan.stops.length - 1, 'further stop')} later.`}</p>
      </>}
      <p className="mt-2 text-sm text-muted">{counted(plan.watched, 'signal')} watched{plan.learning > 0 && `, ${plan.learning} with too little history for a forecast`}. Forecasts continue the trend of the last weeks; they are no guarantee.{plan.simulatedHistory && ' The past weeks of this machine are simulated.'}</p>
    </Panel>
  );
}

function JobDetail({ job: j, component: c, now }: { job: Job; component: Component; now: number }) {
  const condition = useCondition(j.machineId, j.componentId);
  const report = useCapabilities(j.machineId).data;
  const data = condition.data?.signals.find((s) => s.signal.key === j.sign?.key);
  const steps = [
    ...(j.sign?.warning ? [{ at: j.sign.warning.expected, tone: 'warning' as const, title: `${j.sign.name} passes ${round(j.sign.warning.limit)} ${j.sign.unit}`, effects: losses(j.atWarning, report), none: 'A warning, but the machine loses nothing yet.' }] : []),
    ...(j.sign?.error ? [{ at: j.sign.error.expected, tone: 'error' as const, title: `It trips at ${round(j.sign.error.limit)} ${j.sign.unit}`, effects: losses(j.atFailure, report), none: 'The machine keeps its functions.' }] : []),
  ];
  return (
    <Panel title={<>{j.componentName}: {j.work}</>} actions={<StatusLabel state={componentState(c)} className="text-sm" />}>
      <div className="grid gap-x-8 gap-y-5 xl:grid-cols-[1.6fr_1fr]">
        <div className="min-w-0">
          {j.sign ? <Loaded query={condition}>{(full) => data ? <><ConditionChart condition={full} data={data} height={280} /><p className="mt-3">{forecastText(data.forecast, data.signal)}</p>
            {data.forecast.check && <p className="mt-1 text-sm text-muted">Put to the test: {data.forecast.check.daysAgo} days ago the same calculation would have expected {round(data.forecast.check.predicted)} {data.signal.unit} for today. It is {round(data.forecast.check.measured)} {data.signal.unit}.</p>}</> : null}</Loaded>
            : j.hours && <div>
              <p className="text-2xl font-semibold">{formatNumber(j.hours.done)} <span className="text-base font-normal text-muted">of {formatNumber(j.hours.every)} running hours since {formatDay(j.hours.since)}</span></p>
              <div role="meter" aria-label="Running hours used" aria-valuemin={0} aria-valuemax={j.hours.every} aria-valuenow={j.hours.done} className="mt-3 h-2 overflow-hidden rounded-full bg-accent-soft"><div className="h-full rounded-full bg-accent" style={{ width: `${Math.min(100, (j.hours.done / j.hours.every) * 100)}%` }} /></div>
              <p className="mt-3">At the pace of the last two weeks the hours are up around {formatDay(j.before)}. Only time in which the component ran is counted.</p></div>}
        </div>
        <div className="space-y-4">
          {steps.length > 0 && <section><h3 className="mb-2 font-semibold">If nothing is done</h3>
            <ol className="space-y-3">{steps.map((s) => <li key={s.tone} className="flex gap-2.5"><span className="mt-0.5"><StatusIcon tone={s.tone} /></span><div><p><strong className="font-semibold">Around {formatDay(s.at)}</strong> <span className="text-muted">({inDays(s.at, now)})</span></p><p>{s.title}</p>{(s.effects.length ? s.effects : [s.none]).map((e) => <p key={e} className="text-sm text-muted">{e}</p>)}</div></li>)}</ol></section>}
          <section><h3 className="mb-1 font-semibold">What to do</h3><p>{j.work}{j.durationMinutes && <span className="text-muted">, about {minutes(j.durationMinutes)}</span>}</p><p>Before <strong className="font-semibold">{formatDay(j.before)}</strong>{j.sign && <span className="text-muted">, the earliest date the limit is likely to be reached</span>}</p></section>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2"><RecordWorkButton component={c} taskId={j.taskId} primary />
            {j.sign && <Link to={`../explore?lens=ahead&day=${Math.max(0, Math.ceil(daysTo((j.sign.warning ?? j.sign.error)!.expected, now)))}`} className="text-accent hover:underline">See it on the machine</Link>}
            <Link to={`../components/${c.id}`} className="text-accent hover:underline">Open component</Link></div>
        </div>
      </div>
    </Panel>
  );
}

export function MaintenancePage() {
  const { summary, components } = useMachineContext();
  const plan = usePlan(summary.id);
  const [params, setParams] = useSearchParams();
  return (
    <Loaded query={plan}>{(p) => {
      const job = p.jobs.find((j) => j.id === params.get('job')) ?? p.jobs[0];
      const component = components.find((c) => c.id === job?.componentId);
      return (
        <div className="space-y-4">
          <Summary plan={p} />
          {job && component && <>
            <Panel title="Coming up" flush><Timeline plan={p} selected={job.id} onSelect={(id) => setParams({ job: id }, { replace: true })} /></Panel>
            <JobDetail key={job.id} job={job} component={component} now={Date.parse(p.at)} />
          </>}
          <Panel title="Work done" flush>{p.done.length === 0 ? <Empty>No work was recorded yet.</Empty> : <div className="px-4"><DoneList done={p.done} machineId={summary.id} /></div>}</Panel>
        </div>);
    }}</Loaded>
  );
}
