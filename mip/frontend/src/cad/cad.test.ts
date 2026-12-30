import { expect, test } from 'vitest';
import { Group, Mesh } from 'three';
import type { Component, FileVersion } from '../api/types';
import { noPreviewAdvice, revisionProblem } from './files';
import { collectParts, linkParts, pickPart } from './parts';

const group = (name: string, ...children: Group[]) => { const g = new Group(); g.name = name; if (children.length) g.add(...children); return g; };
const body = new Mesh(); body.name = 'solid 1'; body.userData.body = true;
const cell = group('PLC', group('Screw'), group('Screw'));
cell.add(body);
const parts = collectParts(group('file', group('Line', cell, group('drive_filler'))));
const components = [{ id: 'plc-01', name: 'PLC' }, { id: 'drive-filler', name: 'Filler rotor drive' }];

test('parts are identified by their place, also when names repeat, and solids are not parts', () =>
  expect(parts.map((p) => p.path)).toEqual(['Line', 'Line/PLC', 'Line/PLC/Screw', 'Line/PLC/Screw#2', 'Line/drive_filler']));

test('a part with the name or ID of a component is that component, unless an engineer decided otherwise', () => {
  expect([...linkParts(parts, {}, components)]).toEqual([['Line/PLC', { componentId: 'plc-01', byName: true }], ['Line/drive_filler', { componentId: 'drive-filler', byName: true }]]);
  expect([...linkParts(parts, { 'Line/PLC': '', 'Line/drive_filler': 'plc-01', Line: 'removed-component' }, components)]).toEqual([['Line/drive_filler', { componentId: 'plc-01', byName: false }]]);
});

test('a click on a detail selects the component around it', () => {
  const byPath = new Map(parts.map((p) => [p.path, p]));
  const links = linkParts(parts, {}, components);
  expect(pickPart('Line/PLC/Screw#2', byPath, links)).toBe('Line/PLC');
  expect(pickPart('Line', byPath, links)).toBe('Line');
});

test('a file for another hardware revision is pointed out', () => {
  const c = { registeredHardwareRevision: 'A', identity: { hardwareRevision: 'C' } } as Component;
  expect(revisionProblem({ hardwareRevision: 'B' } as FileVersion, c)).toBe('This file is for revision B; revision C is installed.');
  expect(revisionProblem({ hardwareRevision: 'C' } as FileVersion, c)).toBeUndefined();
});

test('native CAD files come with advice', () => expect(noPreviewAdvice('Bracket.SLDPRT')).toMatch(/SolidWorks.*STEP/));
