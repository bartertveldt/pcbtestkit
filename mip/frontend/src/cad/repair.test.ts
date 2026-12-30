import { expect, test } from 'vitest';
import type { TestKit, TestRecord } from '../api/types';
import { bornWith, diagnose, exampleReadings, measuringOrder } from './repair';
import example from './test-kit.example.json';

const kit = example as unknown as TestKit;   // made by PCB TestKit from the example project: 12 V, U1 makes 5 V, U2 makes 3.3 V
const steps = measuringOrder(kit);

test('points are measured in the order the power takes, at test pads where there are any', () => {
  expect(steps.slice(0, 3).map((s) => s.net.name)).toEqual(['VIN_12V', '+5V', '+3V3']);
  expect(steps[1]!.point.label).toBe('TP2.1');
  expect(steps.every((s) => s.net.kind !== 'ground')).toBe(true);
});

test('the part between the last good and the first bad voltage is the suspect', () => {
  const first = diagnose(kit, steps, { VIN_12V: 12, '+5V': 0.3, '+3V3': 0 });
  expect(first.suspects).toEqual(['U1']);
  expect(first.headline).toContain('between VIN_12V (good) and +5V (missing)');
  expect(first.loads).toEqual(expect.arrayContaining(['C2', 'U2']));
  expect(first.weakPoints[0]!.id).toBe('REL-ELCAP-HEAT');   // C2 on that rail sits next to the hot regulator
  expect(diagnose(kit, steps, { VIN_12V: 12, '+5V': 5, '+3V3': 3 }).suspects).toEqual(['U2']);
});

test('nothing is blamed before what feeds it was measured', () => {
  expect(diagnose(kit, steps, {}).next!.net.name).toBe('VIN_12V');
  const d = diagnose(kit, steps, { '+3V3': 0 });
  expect([d.state, d.next!.net.name, d.suspects]).toEqual(['measure', 'VIN_12V', []]);
});

test('a missing supply does not accuse the board, a high voltage accuses the regulator, good ones acquit the power supply', () => {
  const supply = diagnose(kit, steps, { VIN_12V: 0 });
  expect(supply.suspects).toEqual([]);
  expect(supply.advice[0]).toContain('J3');
  expect(diagnose(kit, steps, { VIN_12V: 12, '+5V': 11.8 }).advice[0]).toContain('U1 does not regulate');
  const fine = diagnose(kit, steps, { VIN_12V: 12, '+5V': 5, '+3V3': 3.3 });
  expect(fine.state).toBe('fine');
  expect(fine.advice.join()).toContain('VBUS');
});

test("the unit's own production values are found by check", () => {
  const records = [{ source: 'field', checks: [{ id: 'V_+5V', value: 1 }] }, { source: 'production', checks: [{ id: 'V_SUPPLY', value: 11.99 }, { id: 'V_+5V', value: 5.01 }] }] as TestRecord[];
  expect(bornWith(steps[1]!.net, records).volts).toBe(5.01);
  expect(diagnose(kit, steps, exampleReadings(steps, records)).suspects).toEqual(['U1']);
});
