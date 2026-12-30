import type { TestKit, TestRecord } from '../api/types';

type Net = TestKit['nets'][number];
type WeakPoint = TestKit['weakPoints'][number];
export interface Step { number: number; net: Net; point: TestKit['points'][number] }
export type Judgement = 'good' | 'low' | 'high' | 'measured';
export interface Diagnosis {
  state: 'start' | 'measure' | 'found' | 'fine';
  headline: string; advice: string[];
  /** What to measure next. */
  next?: Step;
  /** Parts that deliver the missing voltage, and parts that could pull it down. */
  suspects: string[]; loads: string[];
  weakPoints: WeakPoint[];
}

const refOf = (pad: string) => pad.slice(0, pad.lastIndexOf('.'));
/** Connectors, test points and holes carry a voltage but make none. */
const passes = (ref: string) => !/^(J|P|CN|CON|X|TP|H|MH|FID)\d/i.test(ref);
const refsOf = (net: Net) => [...new Set(net.pads.map(refOf))];
/** A connection through parts, without ground: every part touches that. */
const between = (a: Net, b: Net) => refsOf(a).filter((r) => passes(r) && refsOf(b).includes(r));

/** The points to measure, in the order the power takes: a voltage can only be good when the one it is made from is. */
export function measuringOrder(kit: TestKit): Step[] {
  const points = new Map<string, TestKit['points'][number]>();
  for (const p of kit.points) {
    // A test pad is easier to hit than the pin of a part.
    const known = points.get(p.net);
    if (!known || (/^TP/i.test(p.label) && !/^TP/i.test(known.label))) points.set(p.net, p);
  }
  const live = kit.nets.filter((n) => n.kind !== 'ground');
  const distance = new Map<string, number>();
  let front = live.filter((n) => n.name === kit.supply?.net);
  // Rails first: a signal joins them only through its load, which says nothing about where a rail comes from.
  const rails = live.filter((n) => n.kind === 'power');
  for (let d = 0; front.length; d++) {
    front.forEach((n) => distance.set(n.name, d));
    front = rails.filter((n) => !distance.has(n.name) && front.some((f) => between(f, n).length));
  }
  const rank = (n: Net) => distance.get(n.name) ?? (n.kind === 'power' ? 1000 : 2000);
  return live.filter((n) => points.has(n.name)).sort((a, b) => rank(a) - rank(b)).map((net, i) => ({ number: i + 1, net, point: points.get(net.name)! }));
}

export function judge(net: Net, volts: number): Judgement {
  if (net.min == null && net.max == null) return 'measured';
  return net.min != null && volts < net.min ? 'low' : net.max != null && volts > net.max ? 'high' : 'good';
}

const list = (refs: string[]) => (refs.length < 2 ? refs.join('') : `${refs.slice(0, -1).join(', ')} and ${refs.at(-1)}`);
const ranks: Record<string, number> = { critical: 0, major: 1, minor: 2, info: 3 };

/** Known weaknesses of the design that concern these parts or this voltage: what wears out in use first, then the most serious. */
export function relevantWeakPoints(kit: TestKit, suspects: string[], others: string[], net: string) {
  const near = (w: WeakPoint) => (w.refs.some((r) => suspects.includes(r)) ? 0 : w.nets.includes(net) ? 1 : w.refs.some((r) => others.includes(r)) ? 2 : 9);
  return kit.weakPoints.filter((w) => w.severity !== 'info' && !/^(DOC|TEST)-/.test(w.id) && near(w) < 9).sort((a, b) => Number(a.category !== 'reliability') - Number(b.category !== 'reliability') || (ranks[a.severity] ?? 9) - (ranks[b.severity] ?? 9) || near(a) - near(b));
}

/**
 * Where the fault is, from the voltages measured so far. Fixed rules: the first bad voltage on the way from the supply
 * counts, and what lies between it and the last good one is the suspect.
 */
export function diagnose(kit: TestKit, steps: Step[], volts: Record<string, number>): Diagnosis {
  const nothing = { suspects: [], loads: [], weakPoints: [] };
  const judged = steps.filter((s) => s.net.min != null || s.net.max != null);
  if (judged.length === 0) return { state: 'fine', headline: 'No expected voltages are known for this board.', advice: ['Compare with a good unit instead.'], ...nothing };
  const known = (s: Step) => volts[s.net.name] !== undefined;
  const bad = judged.find((s) => known(s) && judge(s.net, volts[s.net.name]!) !== 'good');
  const open = judged.find((s) => !known(s) && (!bad || s.number < bad.number));
  if (!bad) {
    if (open) return { state: judged.some(known) ? 'measure' : 'start', headline: judged.some(known) ? `Good so far. Next: ${open.net.name}.` : `Start with the supply, ${open.net.name}.`, advice: [], next: open, ...nothing };
    const unseen = kit.nets.filter((n) => n.kind === 'power' && !steps.some((s) => s.net.name === n.name)).map((n) => n.name);
    return { state: 'fine', headline: 'Every measured supply voltage is good.', advice: [
      'The power supply of this board is not the cause. Look at the connectors, the cable and the firmware next.',
      ...(unseen.length ? [`Not covered: ${list(unseen)} cannot be reached with a probe.`] : [])], ...nothing };
  }
  const { net } = bad;
  const value = volts[net.name]!;
  const high = judge(net, value) === 'high';
  if (open) return { state: 'measure', headline: `${net.name} is ${high ? 'too high' : 'too low'}. Measure ${open.net.name} too: it comes first.`, advice: [], next: open, ...nothing };

  const upstream = judged.filter((s) => s.number < bad.number && between(s.net, net).length);
  const suspects = [...new Set(upstream.flatMap((s) => between(s.net, net)))];
  const loads = refsOf(net).filter((r) => passes(r) && !suspects.includes(r));
  const connector = refsOf(net).filter((r) => !passes(r) && !/^(TP|H|MH|FID)/i.test(r));
  const advice: string[] = [];
  if (net.name === kit.supply?.net) {
    advice.push(high ? 'The supply itself is too high. Switch it off before anything else is damaged.' : `Check the supply, its cable and ${connector.length ? list(connector) : 'the connector'} before the board.`);
  } else if (high) advice.push(`${suspects.length ? list(suspects) : 'The regulator'} does not regulate. Check its ground pin and its feedback parts before replacing it.`);
  if (!high) advice.push(`Or something pulls ${net.name} down${loads.length ? `: ${list(loads)} ${loads.length > 1 ? 'are' : 'is'} connected to it` : ''}. With the power off, measure the resistance from ${bad.point.label} to ground${net.minOhm ? `: below ${net.minOhm} Ω means a short circuit` : ''}.`);
  const from = upstream.at(-1);
  return {
    state: 'found',
    headline: suspects.length && from ? `The fault is between ${from.net.name} (good) and ${net.name} (${high ? 'too high' : Math.abs(value) < 0.1 * (net.nominal ?? net.min ?? 0) ? 'missing' : 'too low'}): suspect ${list(suspects)}.`
      : `${net.name} is ${high ? 'too high' : 'too low'}.`,
    advice, suspects, loads, weakPoints: relevantWeakPoints(kit, suspects, loads, net.name),
  };
}

/** What this very unit had at the end of production. */
export function bornWith(net: Net, records: TestRecord[]) {
  const test = records.find((r) => r.source === 'production');
  const find = (id?: string | null) => (id ? test?.checks.find((c) => c.id === id)?.value : undefined);
  // The runner writes check names of signals without the slash.
  return { volts: find(net.voltageCheck) ?? find(`V_${net.name}`), ohms: find(net.resistanceCheck), at: test?.at, simulated: test?.simulated };
}

/** Readings as a broken first regulator would give them, to try this without a board. */
export function exampleReadings(steps: Step[], records: TestRecord[]): Record<string, number> {
  const judged = steps.filter((s) => s.net.nominal != null);
  return Object.fromEntries(judged.map((s, i) => [s.net.name, i === 0 ? Number((bornWith(s.net, records).volts ?? s.net.nominal!).toFixed(2)) : i === 1 ? 0.31 : 0.02]));
}
