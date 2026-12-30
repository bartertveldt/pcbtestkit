import type { Component, EngineeringFile, FileKind, FileVersion } from '../api/types';

export const fileKinds: Record<FileKind, string> = { model: '3D model', kicad: 'KiCad project', drawing: 'PDF', image: 'Image', other: 'File' };
export const extension = (name: string) => name.slice(name.lastIndexOf('.') + 1).toLowerCase();
export const formatSize = (bytes: number) => (bytes < 1024 ? `${bytes} B` : bytes < 1024 * 1024 ? `${Math.round(bytes / 1024)} kB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`);

const native: Record<string, string> = {
  sldprt: 'SolidWorks', sldasm: 'SolidWorks', slddrw: 'SolidWorks', ipt: 'Inventor', iam: 'Inventor', idw: 'Inventor', catpart: 'CATIA', catproduct: 'CATIA', prt: 'NX or Creo', asm: 'Creo',
  par: 'Solid Edge', psm: 'Solid Edge', f3d: 'Fusion', f3z: 'Fusion', fcstd: 'FreeCAD', x_t: 'Parasolid', x_b: 'Parasolid', dwg: 'AutoCAD', dxf: 'DXF', jt: 'JT', schdoc: 'Altium', pcbdoc: 'Altium', brd: 'Eagle or Allegro', sch: 'Eagle',
};
/** Why a file has no preview, and what to do about it. */
export function noPreviewAdvice(fileName: string) {
  const program = native[extension(fileName)];
  if (!program) return 'This kind of file is kept with its versions, but it cannot be shown here. Download it to open it.';
  const board = /altium|eagle/i.test(program);
  return `${program} files are kept with their versions, but only their own program can open them. To see the design here, ${board ? 'import it in KiCad and add that project, or add a PDF' : program === 'DXF' || program === 'AutoCAD' ? 'add a PDF' : 'export it as STEP and add that file too'}.`;
}

/** A file drawn for another hardware revision than the one installed is easy to miss and expensive. */
export function revisionProblem(version: FileVersion, component?: Component) {
  if (!version.hardwareRevision || !component) return undefined;
  const installed = component.identity?.hardwareRevision ?? component.registeredHardwareRevision;
  return installed === version.hardwareRevision ? undefined : `This file is for revision ${version.hardwareRevision}; revision ${installed} is installed.`;
}

/** Where the fault of a component can be looked for on its circuit board. */
export function boardLink(files: EngineeringFile[] | undefined, component: Component) {
  const board = files?.find((f) => f.kind === 'kicad' && f.componentId === component.id && f.versions.at(-1)!.preview === 'ready');
  return board && `/machines/${component.machineId}/files/${board.id}?view=repair`;
}
