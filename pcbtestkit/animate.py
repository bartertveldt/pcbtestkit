"""Animated 3D shots for the explainer video, rendered frame by frame with KiCad's own 3D renderer.

Each frame is an ordinary .kicad_pcb scene, written just before it is rendered and deleted afterwards,
so the board, parts, jig and fixture look exactly as they do in KiCad's 3D viewer. Motion comes from 3D-model
offsets and rotations, and kicad-cli is the only tool needed. Frames render in parallel.

Shots, in production order (two-jig workflow, the default):
  orbit   the finished board with the camera circling it (intro)
  place   bare PCB; the parts the jig does not hold drop onto their pads
  print2  both jigs being 3D-printed layer by layer
  place2  the PCB drops top side up into the placement jig, the hand-soldered parts drop into their holes
  cover   the holding jig comes down over them, pockets first
  flip    the whole stack turns over
  unload  the placement jig lifts off: every lead points up
  solder  a soldering iron works along the leads; solder joints appear
  lift2   the finished board lifts out and turns over
  pogo    the pogo pins drop into the fixture PCB
  press   the finished board slides over the fixture and lowers onto the pins
Single-jig workflow: print, load (parts into the jig), slide (PCB onto them) and lift instead of print2 .. lift2.
Boards with hand-soldered parts on both sides: the jig shots run again for the second side's jig set, with the
board turned over (shot names get the side, e.g. place2_bottom).

Two stages hold still while things move over them: a thin plate under the jig (jig shots) and the fixture
PCB (fixture shots). The moving PCB is the DUT exported once as VRML. The hand-soldered parts in the jig
are placed from the DUT's own 3D models through the same flip that turns the PCB over onto the jig. A jig set
for the bottom side is shown on the board turned over (pcbtestkit.sides.view): its geometry is the top-side
case, and only the exported DUT is turned with it.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from . import kicad_writer as W
from .kicad_cli import sexpr_path
from .sexpr import dumps, fmt_num
from .sides import view
from .visuals import (Renderer, _block_end, cylinder, footprint_spans, hide_models, model_footprint, read_stl,
                      render_choice, write_wrl)

ISO = -38.0                 # camera tilt (deg) used by all shots


# --------------------------------------------------------------------------- #
# timing
# --------------------------------------------------------------------------- #
def clamp(t: float) -> float:
    return 0.0 if t < 0 else 1.0 if t > 1 else t


def smooth(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def ease_out(t: float) -> float:
    t = clamp(t)
    return 1 - (1 - t) ** 3


def phase(t: float, a: float, b: float) -> float:
    """Progress 0..1 of t within [a, b]."""
    return clamp((t - a) / (b - a)) if b > a else float(t >= a)


def stagger(i: int, n: int, t: float, span: float) -> float:
    """Progress of item i of n when the items start one after another and each takes ``span`` of the shot."""
    span = min(1.0, max(span, 1e-6))
    start = (1.0 - span) * (i / float(n - 1) if n > 1 else 0.0)
    return clamp((t - start) / span)


def drop(p: float) -> float:
    """Height factor 1 -> 0 for an item coming down into place: fast at first, settling gently."""
    return 1.0 - ease_out(p)


# --------------------------------------------------------------------------- #
# rotations in KiCad's 3D frame (y up); KiCad applies model rotations X, then Y, then Z, with negated angles
# --------------------------------------------------------------------------- #
def _rx(a):
    c, s = math.cos(a), math.sin(a)
    return [[1, 0, 0], [0, c, -s], [0, s, c]]


def _ry(a):
    c, s = math.cos(a), math.sin(a)
    return [[c, 0, s], [0, 1, 0], [-s, 0, c]]


def _rz(a):
    c, s = math.cos(a), math.sin(a)
    return [[c, -s, 0], [s, c, 0], [0, 0, 1]]


def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def kicad_rotation(rot: Sequence[float]):
    rx, ry, rz = (math.radians(-v) for v in rot)
    return _mul(_rz(rz), _mul(_ry(ry), _rx(rx)))


def kicad_angles(m) -> Tuple[float, float, float]:
    """Inverse of :func:`kicad_rotation`: the (x, y, z) model rotation KiCad needs for matrix m."""
    sy = -m[2][0]
    if abs(sy) < 0.999999:
        b = math.asin(max(-1.0, min(1.0, sy)))
        a = math.atan2(m[2][1], m[2][2])
        g = math.atan2(m[1][0], m[0][0])
    else:                                   # gimbal lock: put everything into x
        b = math.copysign(math.pi / 2, sy)
        a = math.atan2(-m[1][2], m[1][1])
        g = 0.0
    return tuple(round(-math.degrees(v), 6) + 0.0 for v in (a, b, g))  # type: ignore[return-value]


FLIP_X = _rx(math.pi)


class Xf:
    """Rigid transform (rotation R, translation t) in KiCad's 3D frame (mm, y up, z up from the stage)."""

    __slots__ = ("R", "t")

    def __init__(self, R=None, t=(0.0, 0.0, 0.0)):
        self.R = R or [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        self.t = (float(t[0]), float(t[1]), float(t[2]))

    def __mul__(self, o: "Xf") -> "Xf":                     # self after o
        return Xf(_mul(self.R, o.R), tuple(sum(self.R[i][k] * o.t[k] for k in range(3)) + self.t[i] for i in range(3)))

    def apply(self, p) -> Tuple[float, float, float]:
        return tuple(sum(self.R[i][k] * p[k] for k in range(3)) + self.t[i] for i in range(3))  # type: ignore[return-value]

    def inv(self) -> "Xf":
        Rt = [[self.R[j][i] for j in range(3)] for i in range(3)]
        return Xf(Rt, tuple(-sum(Rt[i][k] * self.t[k] for k in range(3)) for i in range(3)))

    @staticmethod
    def T(x: float, y: float, z: float) -> "Xf":
        return Xf(None, (x, y, z))

    @staticmethod
    def Rx(a: float) -> "Xf":
        return Xf(_rx(a))

    @staticmethod
    def Rz(a: float) -> "Xf":
        return Xf(_rz(a))

    @staticmethod
    def Ry(a: float) -> "Xf":
        return Xf(_ry(a))


def place(ref: str, path: str, xf: Xf, scale=(1.0, 1.0, 1.0)) -> list:
    """A scene footprint that puts a 3D model at world pose xf (KiCad applies scale, then rotation, then offset)."""
    return model_footprint(ref, xf.t[0], -xf.t[1], path, offset=(0.0, 0.0, xf.t[2]), rotate=kicad_angles(xf.R), scale=scale)
_ZVAL = 98765.4321          # placeholder z offset in cached footprint text
_ZMARK = "@Z@"


# --------------------------------------------------------------------------- #
# board text templates
# --------------------------------------------------------------------------- #
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_OFFSET = re.compile(r"\((offset|at)\s+\(xyz\s+(%s)\s+(%s)\s+(%s)\s*\)\s*\)" % (_NUM, _NUM, _NUM))
_TRANSPARENCY = re.compile(r"transparency\s+%s" % _NUM)
_MODEL_HEAD = re.compile(r'(\(model\s+(?:"(?:[^"\\]|\\.)*"|[^\s()]+))')


def _edit_model(block: str, dz: float, hide: bool) -> str:
    if dz:
        m = _OFFSET.search(block)
        if m:
            unit = 25.4 if m.group(1) == "at" else 1.0          # KiCad 5 files store the offset in inches
            z = float(m.group(4)) + dz / unit
            block = block[:m.start()] + "(%s (xyz %s %s %.5f))" % (m.group(1), m.group(2), m.group(3), z) + block[m.end():]
        else:
            block = _MODEL_HEAD.sub(lambda h: h.group(1) + " (offset (xyz 0 0 %.5f))" % dz, block, count=1)
    if hide:
        block = _MODEL_HEAD.sub(lambda h: h.group(1) + " (hide yes)", block, count=1)
    return block


class Template:
    """Board text split so the 3D models of chosen footprints can be lifted or hidden per frame cheaply."""

    def __init__(self, text: str, refs: Optional[Sequence[str]] = None):
        want = None if refs is None else set(refs)
        self.chunks: List[Any] = []
        last = 0
        for s, e, ref in footprint_spans(text):
            if want is not None and ref not in want:
                continue
            for m in re.finditer(r"\(model\s", text[s:e]):
                ms = s + m.start()
                if ms < last:
                    continue
                me = _block_end(text, ms)
                self.chunks.append(text[last:ms])
                self.chunks.append((ref, text[ms:me]))
                last = me
        tail = text[last:]
        end = tail.rstrip().rfind(")")
        self.chunks.append(tail[:end])
        self.close = tail[end:]
        self.refs = sorted({c[0] for c in self.chunks if isinstance(c, tuple)})

    def text(self, edits: Optional[Dict[str, Tuple[float, bool]]] = None, items: Sequence[list] = ()) -> str:
        """edits: {ref: (dz_mm, hidden)}; items: extra footprints appended to the board."""
        edits = edits or {}
        out = []
        for c in self.chunks:
            if isinstance(c, tuple):
                e = edits.get(c[0])
                out.append(_edit_model(c[1], e[0], e[1]) if e else c[1])
            else:
                out.append(c)
        out.append("".join("\t" + dumps(it, 1).lstrip() + "\n" for it in items))
        out.append(self.close)
        return "".join(out)


# --------------------------------------------------------------------------- #
# VRML meshes written per frame
# --------------------------------------------------------------------------- #
_S = 1.0 / 2.54             # KiCad reads VRML models in 0.1 inch units
CLAY_T = 0.25               # squeezed clay over a part: in the colour of the room left, the part seen through it
CLAY_BOARD_T = 0.6          # squeezed clay over the bare board: the same colour, fainter, so the parts stand out
CLAY_FRESH, CLAY_FRESH_T = (0.72, 0.7, 0.86), 0.45     # clay the jig has not reached: a soft lilac, see-through


def _rgb01(value: Any, default: Tuple[float, float, float]) -> Tuple[float, float, float]:
    """A colour from a setting: "#RRGGBB", or [r, g, b] in 0..1 or 0..255; the default when it is not one."""
    try:
        if isinstance(value, str):
            h = value.strip().lstrip("#")
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            if len(h) == 6:
                return tuple(int(h[k:k + 2], 16) / 255.0 for k in (0, 2, 4))  # type: ignore[return-value]
        elif isinstance(value, (list, tuple)) and len(value) == 3:
            c = [float(x) for x in value]
            if max(c) > 1.0:
                c = [x / 255.0 for x in c]
            return tuple(max(0.0, min(1.0, x)) for x in c)  # type: ignore[return-value]
    except (TypeError, ValueError):
        pass
    return default


def _shape_wrl(verts, faces_txt: str, col, shininess=0.3) -> str:
    return _shape_pts_wrl(",\n".join("%.4f %.4f %.4f" % (x * _S, y * _S, z * _S) for x, y, z in verts), faces_txt, col,
                          shininess)


def _shape_pts_wrl(pts: str, faces_txt: str, col, shininess=0.3) -> str:
    return ("Shape { appearance Appearance { material Material { diffuseColor %.3f %.3f %.3f "
            "specularColor 0.25 0.25 0.25 shininess %.2f } }\n geometry IndexedFaceSet { solid FALSE creaseAngle 0.6 "
            "coord Coordinate { point [\n%s ] }\n coordIndex [\n%s ] } }\n" % (col[0], col[1], col[2], shininess, pts, faces_txt))


def _faces_txt(faces) -> str:
    return ",\n".join(",".join(str(i) for i in f) + ",-1" for f in faces)


class JigMesh:
    """The jig STL in its print orientation (jig X, Y, Z), cut off at any print height."""

    COLOR = (0.95, 0.55, 0.12)

    @classmethod
    def from_grid(cls, grid: Dict[str, Any]) -> "JigMesh":
        """Light render mesh straight from a jig heightmap (see jig.render_mesh), much faster to raytrace."""
        from .jig import render_mesh
        m = cls.__new__(cls)
        m.mats_extra = []
        if grid.get("overlay") and grid.get("mm"):
            # E5: the rigid body in the jig's colour, every other body in its material's colour
            from . import material as M
            from .multimat import to_layered
            # the video draws the jig unwoven: the weaves lie inside (even a frame cut at a print height shows
            # the materials' zones, not their beams), and their faces would only cost triangles and time
            ov = grid["overlay_plain"] if grid.get("overlay_plain") is not None else grid["overlay"]
            L = to_layered(grid["H"], grid["nx"], grid["ny"], grid["res"], ov, grid["mm"]["mats"])

            def bodies(outer: bool):
                """The rigid body (verts, faces) and the others (verts, faces, colour): ``outer``, only their faces
                on air (what a picture can see: the weaves inside add nothing), else closed (to cut open)."""
                rigid, others = None, []
                for mi in L.used():
                    idx: Dict[Tuple[float, float, float], int] = {}
                    vs: List[Tuple[float, float, float]] = []
                    fs = []
                    for tri in L.mesh(mi, grid.get("warp"), outer=outer):
                        f = []
                        for q in tri:
                            if q not in idx:
                                idx[q] = len(vs)
                                vs.append(q)
                            f.append(idx[q])
                        fs.append(f)
                    if mi == 0:
                        rigid = (vs, fs)
                    else:
                        col = str((M.get(L.materials[mi]) or {}).get("color") or "#3b7dd8")
                        rgb = tuple(int(col[k:k + 2], 16) / 255.0 for k in (1, 3, 5)) if len(col) == 7 else \
                            (0.23, 0.49, 0.85)
                        others.append((vs, fs, rgb))
                return rigid, others
            rigid, m.mats_extra = bodies(True)
            m._closed_bodies = lambda: bodies(False)
            if rigid is not None:
                verts, faces = rigid
            else:
                verts, faces = render_mesh(grid["H"], grid["nx"], grid["ny"], grid["res"], grid.get("warp"))
        else:
            verts, faces = render_mesh(grid["H"], grid["nx"], grid["ny"], grid["res"], grid.get("warp"))
        m.verts = verts
        m.faces = _faces_txt(faces)
        m.zmax = max(v[2] for v in verts) if verts else 0.0
        xs, ys = [v[0] for v in verts], [v[1] for v in verts]
        m.bbox = (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)
        m._full = None
        return m

    mats_extra: List[Tuple[list, list, tuple]] = []
    _closed_bodies = None          # E5: the bodies closed, for frames cut at a print height (made on first use)
    _cut_with = None

    def __init__(self, stl_path: str):
        idx: Dict[Tuple[float, float, float], int] = {}
        self.verts: List[Tuple[float, float, float]] = []
        faces = []
        for tri in read_stl(stl_path):
            f = []
            for p in tri:
                q = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
                if q not in idx:
                    idx[q] = len(self.verts)
                    self.verts.append(q)
                f.append(idx[q])
            faces.append(f)
        self.faces = _faces_txt(faces)
        xs = [v[0] for v in self.verts]
        ys = [v[1] for v in self.verts]
        self.zmax = max(v[2] for v in self.verts) if self.verts else 0.0
        self.bbox = (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0)
        self._full: Optional[str] = None

    def wrl(self, zcap: Optional[float] = None, extra: Sequence[Tuple[list, list, tuple]] = ()) -> str:
        """VRML text. The jig is a heightmap (pockets cut from the top), so capping every vertex at ``zcap``
        gives exactly the part printed so far: top faces above the cap collapse into the current layer."""
        if zcap is None and not extra and self._full is not None:
            return self._full
        others = getattr(self, "mats_extra", None) or ()
        faces_txt = self.faces
        if zcap is None:
            out = ["#VRML V2.0 utf8\n", _shape_wrl(self.verts, self.faces, self.COLOR)]
        else:                       # printed so far: each vertex's x y (and z) written once, the cap once a frame
            if self._closed_bodies is not None:
                # E5: a cut shows inside the jig, so the bodies are drawn closed there (all faces, made once)
                if self._cut_with is None:
                    rigid, extra_c = self._closed_bodies()
                    rv, rf = rigid if rigid is not None else (self.verts, None)
                    self._cut_with = (rv, _faces_txt(rf) if rf is not None else self.faces, extra_c)
                    self._pt_txt = None
                verts, faces_txt, others = self._cut_with
            else:
                verts = self.verts
            if getattr(self, "_pt_txt", None) is None:
                self._pt_txt = [("%.4f %.4f " % (x * _S, y * _S), z, "%.4f" % (z * _S)) for x, y, z in verts]
            cz = "%.4f" % (zcap * _S)
            pts = ",\n".join(xy + (zt if z < zcap else cz) for xy, z, zt in self._pt_txt)
            out = ["#VRML V2.0 utf8\n", _shape_pts_wrl(pts, faces_txt, self.COLOR)]
        for v, f, col in others:                                        # E5: the other materials' bodies
            if zcap is not None:
                if min(p[2] for p in v) >= zcap:
                    continue
                v = [(x, y, z if z < zcap else zcap) for x, y, z in v]
            out.append(_shape_wrl(v, _faces_txt(f), col, 0.4))
        for v, f, col in extra:
            out.append(_shape_wrl(v, _faces_txt(f), col, 0.6))
        txt = "".join(out)
        if zcap is None and not extra:
            self._full = txt
        return txt


def _box(x0, y0, z0, x1, y1, z1):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, f


def _sheet_with_holes(x0: float, y0: float, x1: float, y1: float, holes: Sequence[Tuple[float, float, float, float]],
                      z0: float, z1: float) -> Tuple[list, list]:
    """A flat sheet (a stencil) from z0 to z1 with rectangular openings: its top and bottom merged into as few
    rectangles as the openings allow, the walls of every opening and of its outline."""
    import bisect
    hs = [(max(x0, a), max(y0, b), min(x1, c), min(y1, d)) for a, b, c, d in holes if c > x0 and a < x1 and d > y0 and b < y1]
    xs = sorted({x0, x1} | {h[0] for h in hs} | {h[2] for h in hs})
    ys = sorted({y0, y1} | {h[1] for h in hs} | {h[3] for h in hs})
    nx, ny = len(xs) - 1, len(ys) - 1
    full = [[True] * nx for _ in range(ny)]
    for a, b, c, d in hs:
        i0, i1 = bisect.bisect_left(xs, a), bisect.bisect_left(xs, c)
        j0, j1 = bisect.bisect_left(ys, b), bisect.bisect_left(ys, d)
        for j in range(j0, j1):
            row = full[j]
            for i in range(i0, i1):
                row[i] = False
    rects = []
    open_: Dict[Tuple[int, int], int] = {}
    for j in range(ny + 1):
        runs = set()
        if j < ny:
            i = 0
            while i < nx:
                if full[j][i]:
                    k = i
                    while k < nx and full[j][k]:
                        k += 1
                    runs.add((i, k))
                    i = k
                else:
                    i += 1
        for r in list(open_):
            if r not in runs:
                rects.append((r[0], open_.pop(r), r[1], j))
        for r in runs:
            open_.setdefault(r, j)
    v: List[Tuple[float, float, float]] = []
    f: List[Tuple[int, ...]] = []
    for i0, j0, i1, j1 in rects:
        k = len(v)
        a, b, c, d = xs[i0], ys[j0], xs[i1], ys[j1]
        v += [(a, b, z1), (c, b, z1), (c, d, z1), (a, d, z1), (a, b, z0), (c, b, z0), (c, d, z0), (a, d, z0)]
        f += [(k, k + 1, k + 2, k + 3), (k + 7, k + 6, k + 5, k + 4)]
    for a, b, c, d in hs + [(x0, y0, x1, y1)]:
        k = len(v)
        v += [(a, b, z0), (c, b, z0), (c, d, z0), (a, d, z0), (a, b, z1), (c, b, z1), (c, d, z1), (a, d, z1)]
        f += [(k, k + 1, k + 5, k + 4), (k + 1, k + 2, k + 6, k + 5), (k + 2, k + 3, k + 7, k + 6), (k + 3, k, k + 4, k + 7)]
    return v, f


def _roll(x: float, y0: float, y1: float, z: float, r: float, n: int = 16) -> Tuple[list, list]:
    """A round bead (a cylinder along y) of radius r, its axis at (x, z)."""
    v, f = [], []
    for i in range(n):
        a = 2 * math.pi * i / n
        v += [(x + r * math.cos(a), y0, z + r * math.sin(a)), (x + r * math.cos(a), y1, z + r * math.sin(a))]
    for i in range(n):
        j = (i + 1) % n
        f.append((2 * i, 2 * j, 2 * j + 1, 2 * i + 1))
    f.append(tuple(2 * i for i in range(n))[::-1])
    f.append(tuple(2 * i + 1 for i in range(n)))
    return v, f


def hotend(x: float, y: float, z: float) -> List[Tuple[list, list, tuple]]:
    """A small print head whose nozzle tip touches (x, y, z)."""
    out = []
    v, f = cylinder(x, y, z, z + 2.0, 0.3, 1.2, 16)
    out.append((v, f, (0.86, 0.64, 0.22)))             # brass nozzle
    v, f = _box(x - 5, y - 4, z + 2.0, x + 5, y + 6, z + 8.0)
    out.append((v, f, (0.82, 0.83, 0.86)))             # aluminium heater block
    v, f = cylinder(x, y + 1, z + 8.0, z + 14.0, 1.6, 1.6, 16)
    out.append((v, f, (0.7, 0.72, 0.75)))              # heat break
    v, f = _box(x - 8, y - 7, z + 14.0, x + 8, y + 9, z + 28.0)
    out.append((v, f, (0.42, 0.45, 0.5)))              # fan shroud
    return out


SOLDER = (0.80, 0.81, 0.84)


def joints_wrl(pads: Sequence[Tuple[float, float, float]], t: float) -> str:
    """Solder joints on the PCB's bottom side, in the PCB frame D (bottom surface at z = -t): a shiny cone
    around each lead, from the pad (radius r) to the lead."""
    verts: List[Tuple[float, float, float]] = []
    faces: List[Tuple[int, ...]] = []
    for x, y, r in pads:
        v, f = cylinder(x, y, -t, -t - 0.95, r, 0.38, 14)
        b = len(verts)
        verts += v
        faces += [tuple(i + b for i in fc) for fc in f]
    if not verts:
        return "#VRML V2.0 utf8\n"
    return "#VRML V2.0 utf8\n" + _shape_wrl(verts, _faces_txt(faces), SOLDER, 0.9)


def iron_wrl(tilt_deg: float = 38.0, yaw_deg: float = 35.0) -> str:
    """A soldering iron with its tip at the origin, leaning back from the vertical."""
    tl, yw = math.radians(tilt_deg), math.radians(yaw_deg)
    rot = _mul(_rz(yw), _ry(tl))
    out = ["#VRML V2.0 utf8\n"]
    for z0, z1, r0, r1, col, sh in ((0.0, 6.0, 0.28, 1.3, (0.75, 0.47, 0.22), 0.7),   # copper tip
                                    (6.0, 32.0, 1.3, 1.3, (0.76, 0.77, 0.80), 0.8),   # steel shaft
                                    (32.0, 37.0, 3.4, 3.4, (0.25, 0.26, 0.28), 0.3),  # collar
                                    (37.0, 96.0, 5.0, 5.4, (0.13, 0.32, 0.62), 0.3),  # grip
                                    (96.0, 118.0, 1.6, 1.6, (0.08, 0.08, 0.09), 0.2)):  # cable
        v, f = cylinder(0.0, 0.0, z0, z1, r0, r1, 18)
        v = [tuple(sum(rot[i][k] * p[k] for k in range(3)) for i in range(3)) for p in v]
        out.append(_shape_wrl(v, _faces_txt(f), col, sh))
    return "".join(out)


# test shot: the copper of the nets being tested glows (colour by phase)
# (strong colours that stand out on green, blue, red, black and white solder mask)
GLOW = {"unpowered": (1.0, 0.42, 0.0), "power": (1.0, 0.12, 0.08), "program": (1.0, 0.2, 0.95),
        "during_program": (0.2, 1.0, 0.25), "after_program": (1.0, 0.95, 0.15), "powered": (0.2, 1.0, 0.25)}
GLOW_MIN_W = 0.6            # half-width (mm) of a lit track at least: thin tracks must still show in a wide shot
GLOW_PAD_GROW = 0.3         # lit pads grow by this much (mm) all round


def glow_wrl(board, nets, col, t: float, side: str = "top", level: float = 1.0, outline: bool = False) -> str:
    """The copper of ``nets`` on one side (tracks, pads, vias) as thin strips just above the solder mask that give
    off light, in the exported DUT's frame (origin at the board centre, z = 0 at mid-thickness). outline=True also
    lights the board's edge, so the board being tested stands out in a wide shot."""
    nets = set(nets)
    bb = board.outline_bbox()
    cx, cy = bb.cx, bb.cy
    lay = "F.Cu" if side == "top" else "B.Cu"
    z = (t / 2 + 0.045) * (1 if side == "top" else -1)
    verts: List[Tuple[float, float, float]] = []
    faces: List[Tuple[int, ...]] = []

    up = 1.0 if side == "top" else -1.0

    def poly(pts) -> None:
        # KiCad's ray tracer draws a face only from the side its winding points to: every face points away from
        # the board, so it shows from above the copper it lights (also once a bottom-up board is turned over)
        q = [(x - cx, -(y - cy), z) for x, y in pts]
        area = sum(q[i][0] * q[(i + 1) % len(q)][1] - q[(i + 1) % len(q)][0] * q[i][1] for i in range(len(q)))
        if area * up < 0:
            q.reverse()
        b0 = len(verts)
        verts.extend(q)
        faces.append(tuple(range(b0, b0 + len(q))))

    def disk(x: float, y: float, r: float, n: int = 10) -> None:
        poly([(x + r * math.cos(2 * math.pi * k / n), y + r * math.sin(2 * math.pi * k / n)) for k in range(n)])

    for tr in board.tracks:
        if tr.net in nets and tr.layer == lay:
            w = max(GLOW_MIN_W, tr.width / 2)
            for x1, y1, x2, y2 in tr.segments():
                L = math.hypot(x2 - x1, y2 - y1)
                if L < 1e-6:
                    continue
                nx, ny = -(y2 - y1) / L * w, (x2 - x1) / L * w
                poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)])
                disk(x1, y1, w, 8)
                disk(x2, y2, w, 8)
    for fp in board.footprints:
        for pd in fp.pads:
            if pd.net in nets and pd.on_copper(side):
                pts = pd.polygon()
                mx, my = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
                grown = []
                for x, y in pts:
                    d = math.hypot(x - mx, y - my) or 1.0
                    grown.append((x + (x - mx) / d * GLOW_PAD_GROW, y + (y - my) / d * GLOW_PAD_GROW))
                poly(grown)
    for v in board.vias:
        if v.net in nets:
            disk(v.x, v.y, v.size / 2)
    if outline:
        for sg in board.edge_segs:
            x1, y1, x2, y2 = sg[0], sg[1], sg[2], sg[3]
            L = math.hypot(x2 - x1, y2 - y1)
            if L < 1e-6:
                continue
            nx, ny = -(y2 - y1) / L * 0.9, (x2 - x1) / L * 0.9
            poly([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)])
    if not faces:
        return "#VRML V2.0 utf8\n"
    pts = ",\n".join("%.4f %.4f %.4f" % (x * _S, y * _S, zz * _S) for x, y, zz in verts)
    e = [min(1.0, c * level) for c in col]
    col = [min(1.0, 0.6 * c + 0.4 * level) for c in col]       # a light core: the strip reads as glowing
    return ("#VRML V2.0 utf8\nShape { appearance Appearance { material Material { diffuseColor %.3f %.3f %.3f "
            "emissiveColor %.3f %.3f %.3f specularColor 0 0 0 shininess 0.05 } }\n geometry IndexedFaceSet { solid FALSE "
            "coord Coordinate { point [\n%s ] }\n coordIndex [\n%s ] } }\n" % (col[0], col[1], col[2], e[0], e[1], e[2], pts,
                                                                          _faces_txt(faces)))


# --------------------------------------------------------------------------- #
# frames and rendering
# --------------------------------------------------------------------------- #
class Shot:
    def __init__(self, name: str, fps: float, hold: float = 1.0):
        self.name, self.fps, self.hold = name, fps, hold
        self.jobs: List[Dict[str, Any]] = []
        self.files: List[str] = []
        self.meta: Dict[str, Any] = {}

    def add(self, png: str, cam: Dict[str, Any], scene: Optional[str] = None,
            make: Optional[Callable[[str], Tuple[str, Dict[str, str]]]] = None) -> None:
        self.jobs.append({"png": png, "cam": cam, "scene": scene, "make": make})


def _render_job(rd: Renderer, job: Dict[str, Any], tmp: str, key: str) -> bool:
    scene, temp = job.get("scene"), []
    try:
        if scene is None:
            prefix = os.path.join(tmp, key)
            text, files = job["make"](prefix)
            for p, content in files.items():
                with open(p, "w", encoding="ascii", errors="replace") as fh:
                    fh.write(content)
                temp.append(p)
            scene = prefix + ".kicad_pcb"
            with open(scene, "w", encoding="utf-8") as fh:
                fh.write(text)
            temp += [scene, prefix + ".kicad_prl", prefix + ".kicad_pro"]
        return rd.render(scene, job["png"], **job["cam"])
    finally:
        for p in temp:
            try:
                os.remove(p)
            except OSError:
                pass


class Cancelled(Exception):
    """The video was cancelled (frames rendered so far are kept and reused by the next run)."""


def default_workers() -> int:
    """Frames rendered at the same time. Each kicad-cli call spends about 0.5 s starting and loading the scene
    before the (multi-threaded) ray tracer runs, so several at once keep every core busy; more than one per core
    gains nothing (measured on 8 cores: 1 worker 0.82 s/frame, 4: 0.49, 8: 0.42, 12: 0.43)."""
    return max(2, min(12, os.cpu_count() or 4))


def render_shots(shots: Sequence[Shot], rd: Renderer, workers: int = 0,
                 progress: Optional[Callable[[int, int], None]] = None, resume: bool = False,
                 cancel: Optional[Any] = None) -> Dict[str, Any]:
    """Render every frame of ``shots`` with kicad-cli, ``workers`` at a time. resume=True keeps frames already on
    disk (the caller has checked they belong to the same board and settings). ``cancel`` (anything with is_set())
    stops it: Cancelled is raised once the frames in progress are done."""
    jobs = [(s, j) for s in shots for j in s.jobs]
    total = len(jobs)
    workers = workers or default_workers()
    tmp = os.path.join(rd.scene_dir, "anim_tmp")
    os.makedirs(tmp, exist_ok=True)
    t0 = time.time()
    results = [False] * total
    todo = []
    for i, (shot, job) in enumerate(jobs):
        if resume and os.path.exists(job["png"]) and os.path.getsize(job["png"]) > 0:
            results[i] = True
        else:
            todo.append(i)
    kept = total - len(todo)
    if progress and kept:
        progress(kept, total)
    # Workers only run kicad-cli; progress is reported from this (the caller's) thread, so a GUI progress
    # dialog can be updated safely.
    stopped = False
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_render_job, rd, jobs[i][1], tmp, "f%05d" % i): i for i in todo}
        for k, fut in enumerate(as_completed(futs)):
            try:
                results[futs[fut]] = bool(fut.result())
            except Exception as exc:  # a failed frame is dropped, the shot still plays
                rd.log.append("animation: frame failed (%r)" % exc)
            if progress:
                progress(kept + k + 1, total)
            if cancel is not None and cancel.is_set() and not stopped:
                stopped = True
                for f in futs:
                    f.cancel()
    for (shot, job), ok in zip(jobs, results):
        if ok:
            shot.files.append(job["png"])
    try:
        os.rmdir(tmp)
    except OSError:
        pass
    if hasattr(rd, "note_batch"):                   # R3.1: this computer's speed
        rd.note_batch([jobs[i][1]["png"] for i in todo if results[i]], time.time() - t0)
    if stopped:
        raise Cancelled("cancelled after %d of %d frames" % (sum(results), total))
    return {"frames": total, "rendered": sum(results) - kept, "kept": kept, "seconds": round(time.time() - t0, 1),
            "workers": workers}


# --------------------------------------------------------------------------- #
# the stage: everything the shots share
# --------------------------------------------------------------------------- #
def later_parts(jig: Optional[Dict[str, Any]], key: Optional[str] = None) -> List[str]:
    """Hand-soldered parts of the passes after the one of jig ``key`` (default: the top-level jig's own pass):
    they are not on the board yet while that pass is shown."""
    passes = (jig or {}).get("passes") or []
    key = key or (jig or {}).get("key")
    mine = next((p["pass"] for p in passes if key and p.get("jig") == key), None)
    if mine is None:
        return []
    return [r for p in passes if p.get("process") == "hand" and p["pass"] > mine for r in (p.get("parts") or [])]


def later_jig_sets(jig: Optional[Dict[str, Any]]) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """(pass, jig) of every hand-solder pass after the first, in assembly order (boards with parts on both sides)."""
    out = []
    for p in (jig or {}).get("passes") or []:
        key = p.get("jig")
        if p.get("process") == "hand" and key and key != jig.get("key"):
            ej = (jig.get("extra") or {}).get(key)
            if ej:
                out.append((p, ej))
    return out


class Stage:
    """Everything the shots share. The jig shots see the board with the jig's side up: ``self.vb`` / ``self.vbb``
    are the board as the jig sees it (turned over for a bottom-side jig set), ``self.b`` / ``self.bb`` the real one
    (board and fixture shots, the exported DUT). ``tag`` is added to the shot's file names (a second jig set);
    ``later`` are parts fitted in later passes, left off the board in the jig shots."""

    def __init__(self, design, plan: Dict[str, Any], fixture: Optional[Dict[str, Any]], jig: Optional[Dict[str, Any]],
                 paths: Dict[str, str], rd: Renderer, out_dir: str, fps: float = 30.0, size: Tuple[int, int] = (1280, 720),
                 quality: str = "basic", tag: str = "", later: Optional[Sequence[str]] = None):
        self.design, self.plan, self.fixture, self.jig, self.paths, self.rd = design, plan, fixture, jig, paths, rd
        self.out = out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.fps, self.size, self.quality = float(fps), size, quality
        b = design.board
        self.b, self.bb, self.t = b, b.outline_bbox(), float(b.thickness)
        self.proj = os.path.dirname(os.path.abspath(b.path))
        with open(b.path, "r", encoding="utf-8") as fh:
            self.dut_text = fh.read().replace("${KIPRJMOD}", sexpr_path(self.proj))
        self.big = max(self.bb.w, self.bb.h)
        self.log: List[str] = []
        self.side = "bottom" if str((jig or {}).get("side") or "top") == "bottom" else "top"
        self.flipped = self.side == "bottom"
        self.vb = view(design, self.side).board
        self.vbb = self.vb.outline_bbox()
        self.tag = tag
        parts = (jig or {}).get("parts_to_place") or []
        vb = self.vb
        self.jig_parts = [r for r in parts if r in vb.by_ref and vb.by_ref[r].side == "top" and self._models(vb.by_ref[r])]
        self.later = [r for r in (later_parts(jig) if later is None else later) if r not in self.jig_parts]
        self._wrl: Dict[str, Optional[str]] = {}

    # -- helpers ---------------------------------------------------------------
    @staticmethod
    def _models(fp) -> list:
        return [m for m in fp.models if not m.hide]

    def cam(self, z: float, zoom: float = 0.9, tilt: float = ISO, side: str = "top", rise: float = 0.0) -> Dict[str, Any]:
        """Camera for one frame. ``rise`` (mm) moves the view up to follow something above the stage; kicad-cli's
        pan is in screen space and roughly centimetres, and a height h shows as about h * sin(tilt) on screen."""
        cam = {"side": side, "rotate": "%.3f,0,%.3f" % (tilt, z), "zoom": zoom, "perspective": True,
                "w": self.size[0] + 32, "h": self.size[1] + 32, "quality": self.quality}   # kicad-cli trims a few px
        if rise:
            cam["pan"] = "0,%.3f,0" % (-rise * math.sin(math.radians(abs(tilt))) / 10.0)
        return cam

    def n(self, seconds: float) -> int:
        return max(2, int(round(seconds * self.fps)))

    def png(self, shot: str, i: int) -> str:
        return os.path.join(self.out, "%s%s_%04d.png" % (shot, self.tag, i))

    def scene_file(self, name: str) -> str:
        """A file shared by the frames of this stage's shots (``tag`` keeps two jig sets apart)."""
        return os.path.join(self.rd.scene_dir, "%s%s.wrl" % (name, self.tag))

    def bare_wrl(self) -> Optional[str]:
        """The board as it comes to this jig: without the parts the jig holds and those of later passes."""
        return self.dut_wrl(list(self.jig_parts) + list(self.later))

    def done_wrl(self) -> Optional[str]:
        """The board once this pass is soldered (later passes' parts still missing)."""
        return self.dut_wrl(self.later) if self.later else self.dut_wrl()

    def dut_xf(self) -> "Xf":
        """D <- the exported DUT model (origin at mid-thickness, real top side up). For a bottom-side jig set D is
        the board turned over, so the model turns with it."""
        xf = Xf.T(0, 0, -self.t / 2)
        return xf * Xf.Rx(math.pi) if self.flipped else xf

    def dut_wrl(self, without: Sequence[str] = ()) -> Optional[str]:
        """The DUT exported as VRML (origin = board centre, z = 0 at mid-thickness), optionally without some parts."""
        key = ",".join(sorted(without))
        if key in self._wrl:
            return self._wrl[key]
        name = ("anim_dut_" + hashlib.sha1(key.encode()).hexdigest()[:10]) if without else "anim_dut"
        wrl = os.path.join(self.rd.scene_dir, name + ".wrl")
        done = os.path.join(self.rd.scene_dir, "dut.wrl")          # written by visuals.build_visuals
        if without or not os.path.exists(done):
            src = os.path.join(self.rd.scene_dir, name + ".kicad_pcb")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(hide_models(self.dut_text, without) if without else self.dut_text)
            done = os.path.join(self.rd.scene_dir, name + "_export.wrl")
            if not self.rd.export_vrml(src, done, (self.bb.cx, self.bb.cy)):
                self.log.append("animation: VRML export of the board failed")
                self._wrl[key] = None
                return None
        # KiCad exports the solder mask slightly transparent; the raytracer then follows every ray through it,
        # which makes a frame about 3x slower. An opaque mask renders fast and reads as a real green board.
        with open(done, "r", encoding="latin-1") as fh:
            text = _TRANSPARENCY.sub("transparency 0", fh.read())
        with open(wrl, "w", encoding="latin-1") as fh:
            fh.write(text)
        self._wrl[key] = wrl
        return wrl

    # -- the jig stage -------------------------------------------------------------
    def jig_stage(self):
        """(plate board text, jig origin on the plate, jig mesh). Jig point (X, Y, Z) -> plate (ox + X, oy - Y), height Z."""
        if getattr(self, "_jig_stage", None) is not None:
            return self._jig_stage
        jig = self.jig
        mesh = self._render_meshes()[0]
        x0, y0, _, _ = jig["board_bbox_in_jig_mm"]
        ox, oy = self.vbb.x0 - x0, self.vbb.y0 - y0
        jx0, jy0, jx1, jy1 = mesh.bbox
        # the plate sits just inside the jig footprint, so it frames the camera without being seen
        plate = [W.gr_rect(ox + jx0 + 1.0, oy - jy1 + 1.0, ox + jx1 - 1.0, oy - jy0 - 1.0)]
        text = W.board([], plate, thickness=0.2)
        end = text.rstrip().rfind(")")
        self._jig_wrl = self.scene_file("anim_jig")
        with open(self._jig_wrl, "w", encoding="ascii") as fh:
            fh.write(mesh.wrl())
        self._jig_stage = (text[:end], text[end:], ox, oy, mesh)
        return self._jig_stage

    def jig_scene(self, prefix: str, zcap: Optional[float] = None, nozzle: Optional[Tuple[float, float]] = None,
                  parts_lift: Optional[Dict[str, float]] = None, dut: Optional[Dict[str, Any]] = None):
        head, close, ox, oy, mesh = self.jig_stage()
        files: Dict[str, str] = {}
        if zcap is None and nozzle is None:
            wrl = self._jig_wrl                         # the finished jig: one file for every frame
        else:
            extra = hotend(nozzle[0], nozzle[1], zcap or 0.0) if nozzle is not None else ()
            wrl = prefix + "_jig.wrl"
            files[wrl] = mesh.wrl(zcap, extra)
        items = [model_footprint("JIG", ox, oy, wrl)]
        support = float(self.jig["support_height_mm"])
        if dut:
            rx = dut.get("rx", 180.0)                   # 180: the jig's side faces down
            if self.flipped:                            # the exported DUT is the real board: bottom side down = 0
                rx = (rx + 180.0) % 360.0
            items.append(model_footprint("DUT", self.vbb.cx + dut.get("dx", 0.0), 2 * oy - self.vbb.cy, dut["wrl"],
                                         offset=(0.0, 0.0, support + self.t / 2 + dut.get("lift", 0.0)),
                                         rotate=(rx, 0.0, 0.0)))
        body = ["\t" + dumps(it, 1).lstrip() + "\n" for it in items]
        for ref, lift in (parts_lift or {}).items():
            body += [t.replace(_ZMARK, "%.4f" % (z0 + support + lift)) for t, z0 in self.part_in_jig(ref, oy)]
        return head + "".join(body) + close, files

    def part_in_jig(self, ref: str, oy: float) -> List[Tuple[str, float]]:
        """The part's own 3D models, turned over with the PCB (180 deg about X) so they sit in the jig at height z.

        On the DUT a model point p goes to Rz(a) (o + R p) + (x, -y, 0). Turning the PCB over onto the jig maps
        that to Rz(-a) (Fo + F R p) + (x, y, 0): a footprint at (x, 2*oy - y), angle -a, model rotation F R and
        offset F o, where F = 180 deg about X.
        """
        cache = self.__dict__.setdefault("_part_txt", {})
        if ref in cache:
            return cache[ref]
        fp = self.vb.by_ref[ref]
        out = []
        for k, m in enumerate(self._models(fp)):
            rot = kicad_angles(_mul(FLIP_X, kicad_rotation(m.rotate)))
            it = model_footprint("P_%s_%d" % (ref, k), fp.x, 2 * oy - fp.y, m.path.replace("${KIPRJMOD}", self.proj),
                                 offset=(m.offset[0], -m.offset[1], _ZVAL), rotate=rot, angle=-fp.angle, scale=m.scale)
            txt = "\t" + dumps(it, 1).lstrip() + "\n"
            out.append((txt.replace(fmt_num(_ZVAL), _ZMARK), -m.offset[2]))
        cache[ref] = out
        return out

    # ------------------------------------------------------------------------------------------- #
    # shots
    # ------------------------------------------------------------------------------------------- #
    def shot_orbit(self, seconds: float = 3.5) -> Shot:
        s = Shot("orbit", self.fps, hold=0.2)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            s.add(self.png("orbit", i), self.cam(-5 + 60 * smooth(t), zoom=0.95, tilt=ISO - 6 * math.sin(math.pi * t)), scene=self.b.path)
        return s

    # -- the assembly phases this board needs (E9) ----------------------------------------------
    def _aplan(self) -> Dict[str, Any]:
        return getattr(self.design, "assembly_plan", None) or {"smd": True, "hand": True, "phases": []}

    def smd_house(self) -> bool:
        """The SMD parts are soldered here (not by the fab, not left out): the paste, place and reflow shots."""
        return bool(self._aplan().get("smd", True))

    def placer_top(self) -> Optional[Dict[str, Any]]:
        """The drop-in placer of the top side's SMD pass (E10), when one was made."""
        return next((p for p in getattr(self.design, "placers", None) or [] if p.get("kind") == "smd" and
                     p.get("side") == "top" and p.get("slid")), None)

    def shot_drop(self) -> Optional[Shot]:
        """The drop-in placer's release (E10): the tray hangs over the board with every slot loaded, the gate
        opens (step by step for a sequential gate) and every slid part falls onto its pads."""
        pl = self.placer_top()
        if not pl or not self.smd_house():
            return None
        # the placer itself (its own printed parts, pressed or pulled, lifted off) when its plan is at hand
        entry = next((e for e in getattr(self.design, "placer_plans", None) or [] if e["plan"]["kind"] == "smd" and
                      e["plan"]["side"] == "top" and e["plan"].get("parts")), None)
        if entry is not None and not self.flipped:
            try:
                from .placer_video import PlacerShots, rig_for
                rig = rig_for(self, entry)
                if rig is not None:
                    sh = PlacerShots(self, rig, self.out, "drop%s" % self.tag).press_shot()
                    sh.meta = {"parts": [p.ref for p in rig.parts], "steps": int((entry["plan"].get("gate") or {})
                                                                                   .get("steps") or 1),
                               "gate": "magazine" if entry["plan"].get("magazine") else
                               (entry["plan"].get("gate") or {}).get("kind", "pull")}
                    return sh
            except Exception as exc:  # noqa: BLE001 - fall back to the parts falling on their own
                self.log.append("animation: placer shot not made (%r)" % exc)
        slid = [x["ref"] for x in pl["slid"]]
        steps = {x["ref"]: int(x.get("step") or 1) for x in pl["slid"]}
        K = max(steps.values())
        others = [fp.ref for fp in self.machine_parts()]
        hidden = {r: (0.0, True) for r in list(self.jig_parts) + list(self.later) + others}
        tpl = Template(self.dut_text, slid + list(hidden))
        items = []
        tray = self.paths.get("placer_smd_top_tray")
        h = float(pl.get("height_mm") or 15.0) + 2.4
        gr = pl.get("grid") or {}
        if tray and os.path.exists(tray) and gr and int(pl.get("boards", 1)) == 1:
            wrl = os.path.join(self.rd.scene_dir, "anim_placer_tray.wrl")
            if not os.path.exists(wrl):
                with open(wrl, "w", encoding="utf-8") as fh:
                    fh.write(JigMesh(tray).wrl())
            items.append(model_footprint("TRAY", float(gr["ax0"]), float(gr["ay1"]), wrl, offset=(0.0, 0.0, h)))
        s = Shot("drop", self.fps, hold=0.8)
        s.meta = {"parts": slid, "steps": K, "gate": (pl.get("gate") or {}).get("kind", "pull")}
        n = self.n(min(5.0, 2.5 + 0.5 * K))
        t0 = 0.25 if items else 0.05                 # first the loaded tray (its labels), then it goes and they fall
        for i in range(n):
            t = i / float(n - 1)
            edits = dict(hidden)
            for r in slid:
                k = steps[r]
                p_ = phase(t, t0 + (0.95 - t0) * (k - 1) / K, t0 + (0.95 - t0) * k / K)
                edits[r] = (h * (1.0 - smooth(p_)), False)
            it = items if t < t0 else []
            s.add(self.png("drop", i), self.cam(10 + 14 * smooth(t), zoom=0.78 if t < t0 else 0.9),
                  make=lambda prefix, e=edits, it=it: (tpl.text(e, it), {}))
        return s

    def machine_parts(self) -> List[Any]:
        jp = set(self.jig_parts) | set(self.later)
        pl = self.placer_top()
        if pl:                                     # the placer drops these (shot "drop")
            jp |= {x["ref"] for x in pl["slid"]}
        smd_ok = self.smd_house()
        fps = [fp for fp in self.b.footprints if fp.ref and fp.side == "top" and fp.ref not in jp and self._models(fp)
               and (smd_ok or not fp.is_smd)]
        fps.sort(key=lambda fp: (round((fp.y - self.bb.y0) / max(8.0, self.bb.h / 6)), fp.x))
        return fps

    def _smd_top(self) -> List[Any]:
        return [fp for fp in self.b.footprints if fp.ref and fp.side == "top" and fp.is_smd and fp.pads]

    def _paste_pads(self) -> List[Tuple[float, float, float, float]]:
        """Every top-side paste aperture (x0, y0, x1, y1) in model coordinates of a footprint at the board centre
        (y up): the pad's outline, 90 % of it (the stencil's usual reduction)."""
        out = []
        for fp in self._smd_top():
            for pd in fp.pads:
                if pd.is_tht or not any(l.endswith("Paste") for l in pd.layers):
                    continue
                pts = pd.polygon()
                xs = [x - self.bb.cx for x, _y in pts]
                ys = [-(y - self.bb.cy) for _x, y in pts]
                mx, my = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
                hw, hh = 0.45 * (max(xs) - min(xs)), 0.45 * (max(ys) - min(ys))
                if hw > 0.02 and hh > 0.02:
                    out.append((mx - hw, my - hh, mx + hw, my + hh))
        return out

    def _paste_shapes(self, bright: bool = False, upto: Optional[float] = None) -> List[Tuple[list, list, tuple]]:
        """Paste deposits (or, after the reflow, bright joints) on every SMD pad of the top side, in model
        coordinates of a footprint at the board centre (y up, z 0 = the board's top face). ``upto``: only the
        apertures the squeegee has passed (their middle left of x = upto)."""
        out_v: List[Tuple[float, float, float]] = []
        out_f: List[Tuple[int, ...]] = []
        hgt = 0.12 if not bright else 0.09
        for x0, y0, x1, y1 in self._paste_pads():
            if upto is not None and (x0 + x1) / 2.0 > upto:
                continue
            b = len(out_v)
            v, f = _box(x0, y0, 0.0, x1, y1, hgt)
            out_v += v
            out_f += [tuple(i + b for i in face) for face in f]
        col = (0.86, 0.87, 0.9) if bright else (0.42, 0.43, 0.46)
        return [(out_v, out_f, col)] if out_f else []

    def _smd_models(self) -> Dict[str, str]:
        """The paste, the joints, the stencil (a steel sheet in its frame with an opening over every pad), the
        squeegee (an angled blade in its holder) and the bead of paste it pushes, as scene models (written once)."""
        if getattr(self, "_smd_m", None) is not None:
            return self._smd_m
        from .visuals import scene_model
        sd = self.rd.scene_dir
        w, h = self.bb.w / 2 + 14.0, self.bb.h / 2 + 14.0
        sheet = _sheet_with_holes(-w, -h, w, h, self._paste_pads(), 0.0, 0.12)
        frame = []
        for x0, y0, x1, y1 in ((-w, -h, w, -h + 4), (-w, h - 4, w, h), (-w, -h + 4, -w + 4, h - 4), (w - 4, -h + 4, w, h - 4)):
            frame.append(_box(x0, y0, 0.12, x1, y1, 3.2))
        L = self.bb.h / 2 + 8.0
        tilt = math.radians(30.0)                                  # the blade leans back, its edge leading

        def lean(pts):
            return [(u * math.cos(tilt) - v * math.sin(tilt), y, u * math.sin(tilt) + v * math.cos(tilt)) for u, y, v in pts]
        bv, bf = _box(0.0, -L, 0.0, 0.7, L, 14.0)
        hv, hf = _box(-2.0, -L - 1.0, 9.0, 2.7, L + 1.0, 15.0)
        bead_v, bead_f = _roll(1.75, -L + 0.5, L - 0.5, 1.3 + 0.0, 1.3, 18)
        self._smd_m = {"paste": scene_model(sd, "anim_paste", self._paste_shapes(False)) if self._paste_shapes() else "",
                       "joints": scene_model(sd, "anim_joints_bright", self._paste_shapes(True)) if self._paste_shapes() else "",
                       "stencil": scene_model(sd, "anim_stencil", [(sheet[0], sheet[1], (0.82, 0.84, 0.87))] +
                                              [(v, f, (0.62, 0.64, 0.68)) for v, f in frame], shininess=0.6),
                       "squeegee": scene_model(sd, "anim_squeegee", [(lean(bv), bf, (0.78, 0.8, 0.83)),
                                                                     (lean(hv), hf, (0.22, 0.36, 0.68))], shininess=0.5),
                       "bead": scene_model(sd, "anim_paste_bead", [(bead_v, bead_f, (0.5, 0.51, 0.53))], shininess=0.15)}
        return self._smd_m

    def shot_paste(self) -> Optional[Shot]:
        """The paste printed through the stencil (E9): the steel stencil comes down on the bare board, the squeegee
        lowers and pushes a rolling bead of paste across it, every opening it passes fills with paste, the
        squeegee lifts away and the stencil comes off, leaving a brick of paste on every pad."""
        if not self.smd_house() or not self._smd_top():
            return None
        m = self._smd_models()
        if not m["paste"]:
            return None
        from .visuals import scene_model
        hide = {fp.ref: (0.0, True) for fp in self.b.footprints if fp.ref}
        tpl = Template(self.dut_text, list(hide))
        s = Shot("paste", self.fps, hold=0.8)
        s.meta = {"pads": len(self._paste_pads())}
        n = self.n(5.0)
        cx, cy = self.bb.cx, self.bb.cy
        x_start, x_end = -(self.bb.w / 2 + 8.0), self.bb.w / 2 + 8.0
        filled: Dict[int, str] = {}
        for i in range(n):
            t = i / float(n - 1)
            sten = 15.0 * (1.0 - smooth(phase(t, 0.0, 0.14))) + 0.5 * smooth(phase(t, 0.78, 0.84)) + \
                120.0 * smooth(phase(t, 0.84, 0.94))                  # down; after the print a slow snap-off, then away
            items = [model_footprint("STENCIL", cx, cy, m["stencil"], offset=(0.0, 0.0, sten))]
            if 0.12 <= t <= 0.8:
                sx = x_start + (x_end - x_start) * smooth(phase(t, 0.2, 0.7))
                sz = 0.12 + 10.0 * (1.0 - smooth(phase(t, 0.12, 0.2))) + 30.0 * smooth(phase(t, 0.7, 0.8))
                items.append(model_footprint("SQUEEGEE", cx + sx, cy, m["squeegee"], offset=(0.0, 0.0, sz)))
                if t <= 0.72:
                    items.append(model_footprint("BEAD", cx + sx, cy, m["bead"], offset=(0.0, 0.0, sz)))
                if t >= 0.2:
                    k = int(round(sx * 4))                       # the deposits so far (every 0.25 mm of travel)
                    if k not in filled:
                        sh = self._paste_shapes(False, upto=sx)
                        filled[k] = scene_model(self.rd.scene_dir, "anim_paste_part", sh) if sh else ""
                    if filled[k]:
                        items.append(model_footprint("PASTE", cx, cy, filled[k]))
            if t > 0.8:
                items.append(model_footprint("PASTE", cx, cy, m["paste"]))
            if t > 0.94:
                items = items[1:]                                     # the stencil is out of view
            close = smooth(phase(t, 0.9, 1.0))
            s.add(self.png("paste", i), self.cam(20 + 14 * smooth(t), zoom=0.82 + 0.4 * close, tilt=-46.0 + 6.0 * close),
                  make=lambda prefix, it=items: (tpl.text(hide, it), {}))
        return s

    def shot_reflow(self) -> Optional[Shot]:
        """The reflow: the placed parts settle as the paste melts and the joints turn bright (E9)."""
        if not self.smd_house() or not self._smd_top():
            return None
        m = self._smd_models()
        if not m["paste"]:
            return None
        smd = [fp.ref for fp in self._smd_top()]
        hidden = {r: (0.0, True) for r in list(self.jig_parts) + list(self.later)}
        tpl = Template(self.dut_text, smd + list(hidden))
        s = Shot("reflow", self.fps, hold=0.8)
        s.meta = {"parts": smd}
        n = self.n(3.0)
        for i in range(n):
            t = i / float(n - 1)
            molten = t > 0.5
            settle = 0.0 if molten else 0.12 * (1.0 - smooth(phase(t, 0.3, 0.5)))
            edits = dict(hidden, **{r: (settle, False) for r in smd})
            items = [model_footprint("JOINTS", self.bb.cx, self.bb.cy, m["joints"] if molten else m["paste"])]
            s.add(self.png("reflow", i), self.cam(40 - 25 * smooth(t), zoom=0.95 + 0.35 * smooth(t)),
                  make=lambda prefix, e=edits, it=items: (tpl.text(e, it), {}))
        return s

    def shot_place(self) -> Optional[Shot]:
        parts = self.machine_parts()
        if not parts:
            return None
        tpl = Template(self.dut_text, [fp.ref for fp in parts] + self.jig_parts + self.later)
        s = Shot("place", self.fps, hold=0.8)
        s.meta = {"parts": [fp.ref for fp in parts], "smd": sum(1 for fp in parts if "smd" in fp.attrs)}
        n = self.n(min(5.0, 2.5 + 0.035 * len(parts)))
        hmax = max(15.0, min(60.0, 0.35 * self.big))
        span = min(0.45, max(0.12, 6.0 / max(1, len(parts))))
        hidden = {r: (0.0, True) for r in self.jig_parts + self.later}
        for i in range(n):
            t = i / float(n - 1)
            edits = dict(hidden)
            for k, fp in enumerate(parts):
                p = stagger(k, len(parts), phase(t, 0.0, 0.92), span)
                edits[fp.ref] = (hmax * drop(p), True) if p <= 0 else (hmax * drop(p), False)
            s.add(self.png("place", i), self.cam(15 + 14 * smooth(t), zoom=0.95),
                  make=lambda prefix, e=edits: (tpl.text(e), {}))
        return s

    def shot_print(self, seconds: float = 3.2) -> Optional[Shot]:
        if not self._jig_ok():
            return None
        _, _, _, _, mesh = self.jig_stage()
        jx0, jy0, jx1, jy1 = mesh.bbox
        s = Shot("print", self.fps, hold=0.6)
        n = self.n(seconds)
        rows = 7.0
        for i in range(n):
            t = i / float(n - 1)
            pt = phase(t, 0.0, 0.88)
            z = max(0.25, mesh.zmax * pt)
            u = (pt * rows) % 1.0
            row = int(pt * rows)
            fx = u if row % 2 == 0 else 1.0 - u                 # zig-zag over the bed, one pass per few layers
            fy = 0.5 + 0.42 * math.sin(2 * math.pi * pt * 3.0)
            nozzle = None if t > 0.94 else (jx0 + (jx1 - jx0) * (0.08 + 0.84 * fx), jy0 + (jy1 - jy0) * fy)
            if t > 0.88:                                       # the head moves away once the last layer is down
                k = phase(t, 0.88, 0.94)
                nozzle = (jx1 + 40 * k, jy1 + 30 * k) if t <= 0.94 else None
            zc = None if pt >= 1.0 else z
            s.add(self.png("print", i), self.cam(20 + 10 * smooth(t), zoom=0.82),
                  make=lambda prefix, zc=zc, nz=nozzle: self.jig_scene(prefix, zcap=zc, nozzle=nz))
        return s

    def _jig_ok(self) -> bool:
        return bool(self.jig and self.paths.get("jig_stl") and os.path.exists(self.paths["jig_stl"]))

    def shot_load(self) -> Optional[Shot]:
        if not self._jig_ok() or not self.jig_parts:
            return None
        s = Shot("load", self.fps, hold=0.6)
        parts = sorted(self.jig_parts, key=lambda r: (self.vb.by_ref[r].x, self.vb.by_ref[r].y))
        s.meta = {"parts": parts}
        n = self.n(min(4.5, 2.5 + 0.03 * len(parts)))
        hmax = max(20.0, min(50.0, 0.3 * self.big))
        span = min(0.45, max(0.1, 6.0 / len(parts)))
        for i in range(n):
            t = i / float(n - 1)
            lifts = {}
            for k, r in enumerate(parts):
                p = stagger(k, len(parts), phase(t, 0.0, 0.92), span)
                if p > 0:
                    lifts[r] = hmax * drop(p)
            s.add(self.png("load", i), self.cam(30 + 8 * smooth(t), zoom=0.82),
                  make=lambda prefix, l=lifts: self.jig_scene(prefix, parts_lift=l))
        return s

    def shot_slide(self, seconds: float = 3.6) -> Optional[Shot]:
        if not self._jig_ok():
            return None
        wrl = self.bare_wrl()
        if not wrl:
            return None
        s = Shot("slide", self.fps, hold=1.2)
        n = self.n(seconds)
        seated = {r: 0.0 for r in self.jig_parts}
        lift0 = max(14.0, 0.12 * self.big)
        dx0 = -(self.bb.w + 30.0)
        for i in range(n):
            t = i / float(n - 1)
            a, b = ease_out(phase(t, 0.0, 0.5)), smooth(phase(t, 0.55, 0.95))
            dut = {"wrl": wrl, "dx": dx0 * (1 - a), "lift": lift0 * (1 - b)}
            s.add(self.png("slide", i), self.cam(38 - 6 * smooth(t), zoom=0.8),
                  make=lambda prefix, d=dut: self.jig_scene(prefix, parts_lift=seated, dut=d))
        return s

    def shot_lift(self, seconds: float = 3.2) -> Optional[Shot]:
        if not self._jig_ok():
            return None
        wrl = self.done_wrl()
        if not wrl:
            return None
        s = Shot("lift", self.fps, hold=1.0)
        n = self.n(seconds)
        top = self.bb.h / 2 + 8.0                       # high enough to turn over clear of the parts' leads
        # KiCad frames the camera on the jig plate; a small board turning over rises high compared with its
        # jig, so zoom out by how far the board reaches above the plate relative to the jig's size.
        jx0, jy0, jx1, jy1 = self.jig_stage()[4].bbox
        reach = float(self.jig["support_height_mm"]) + top + self.bb.h / 2
        zoom = 0.72 * min(1.0, 0.7 * max(jx1 - jx0, jy1 - jy0) / max(1.0, reach))
        for i in range(n):
            t = i / float(n - 1)
            up, turn = smooth(phase(t, 0.0, 0.45)), smooth(phase(t, 0.35, 0.95))
            dut = {"wrl": wrl, "lift": top * up, "rx": 180.0 * (1 - turn)}
            follow = 0.5 * reach * smooth(phase(t, 0.05, 0.6))    # the camera tilts up with the rising board
            s.add(self.png("lift", i), self.cam(32 + 10 * smooth(t), zoom=zoom, rise=follow),
                  make=lambda prefix, d=dut: self.jig_scene(prefix, dut=d))
        return s

    # -- the two-jig workflow ---------------------------------------------------------
    # Frames: D = the PCB (origin at the centre of its top surface, x right, y up, z out of the top side).
    # World W = the holding jig's STL frame as it lies on the bench at the end (soldering). The placement jig
    # (A) holds the PCB top side up; the holding jig (B) closes over it upside down; the stack is turned over.
    def two_ok(self) -> bool:
        pj = (self.jig or {}).get("placement")
        return bool(pj and self._jig_ok() and self.paths.get("jig_place_stl") and os.path.exists(self.paths["jig_place_stl"]))

    def two(self) -> Dict[str, Any]:
        if getattr(self, "_two", None) is not None:
            return self._two
        jig, pj = self.jig, self.jig["placement"]
        bb, t = self.vbb, self.t
        cx, cy = bb.cx, bb.cy
        x0b, y0b = jig["board_bbox_in_jig_mm"][0], jig["board_bbox_in_jig_mm"][1]
        oxb, oyb = bb.x0 - x0b, bb.y0 - y0b                          # holding jig: X = bx - oxb, Y = by - oyb
        axa, aya = bb.x0 - pj["board_bbox_in_jig_mm"][0], bb.y1 + pj["board_bbox_in_jig_mm"][1]   # X = bx - axa, Y = aya - by
        support, rest = float(jig["support_height_mm"]), float(pj["pcb_rest_height_mm"])
        B_D = Xf.T(cx - oxb, cy - oyb, support) * Xf.Rx(math.pi)     # D -> holding jig frame (PCB top down)
        A_D = Xf.T(cx - axa, aya - cy, rest + t)                    # D -> placement jig frame (PCB top up)
        final = B_D                                                 # world == holding jig frame
        # PCB top up, placement jig on the bench. A batch turns over about its middle (c, in D of the first board),
        # so the placement jig before and the holding jig after lie on the same spot; c = 0 for a single board.
        offs = [o.t for o in self.boards()]
        c = (sum(o[0] for o in offs) / len(offs), sum(o[1] for o in offs) / len(offs), 0.0)
        fc = final.apply(c)
        up = Xf.T(fc[0] - c[0], fc[1] - c[1], rest + t)
        mesh_b, mesh_a = self._render_meshes()
        wa, wb = self.scene_file("anim_jig_place"), self.scene_file("anim_jig_hold")
        for path, m in ((wa, mesh_a), (wb, mesh_b)):
            with open(path, "w", encoding="ascii") as fh:
                fh.write(m.wrl(None, getattr(m, "extra", None) or ()))
        wl = None
        if getattr(self, "_leaf", None):                            # the door hinge's leaf (1.4.0)
            wl = self.scene_file("anim_jig_leaf")
            with open(wl, "w", encoding="ascii") as fh:
                fh.write("#VRML V2.0 utf8\n" + "".join(_shape_wrl(v, _faces_txt(f), col, 0.6) for v, f, col in self._leaf))
        # bench plate: hidden under whichever jig lies on it (the overlap of both footprints)
        a_w = (up * A_D.inv()).t
        bx0, by0, bx1, by1 = mesh_b.bbox
        ax0_, ay0_, ax1_, ay1_ = mesh_a.bbox
        px0, py0 = max(bx0, a_w[0] + ax0_) + 1.0, max(by0, a_w[1] + ay0_) + 1.0
        px1, py1 = min(bx1, a_w[0] + ax1_) - 1.0, min(by1, a_w[1] + ay1_) - 1.0
        plate = W.board([], [W.gr_rect(px0, -py1, px1, -py0)], thickness=0.2)
        end = plate.rstrip().rfind(")")
        # the same scene without the bench plate (both jigs gone): two specks at its corners keep the camera's frame
        bare = W.board([], [W.gr_rect(px0, -py1, px0 + 0.2, -py1 + 0.2), W.gr_rect(px1 - 0.2, -py0 - 0.2, px1, -py0)],
                       thickness=0.2)
        bend = bare.rstrip().rfind(")")
        # parts in D, solder joints, iron
        parts = []
        for ref in self.jig_parts:
            fp = self.vb.by_ref[ref]
            for k, m in enumerate(self._models(fp)):
                xf = Xf.T(fp.x - cx, -(fp.y - cy), 0.0) * Xf.Rz(math.radians(fp.angle)) * \
                    Xf.T(*m.offset) * Xf(kicad_rotation(m.rotate))
                parts.append(("P_%s_%d" % (ref, k), m.path.replace("${KIPRJMOD}", self.proj), xf, tuple(m.scale), ref))
        pads = []
        for ref in self.jig_parts:
            for pd in self.vb.by_ref[ref].pads:
                if pd.drill_w > 0 and pd.has_copper:
                    r = max(0.5, min(1.6, 0.85 * max(pd.w, pd.h) / 2.0))
                    pads.append((pd.x - cx, -(pd.y - cy), r))
        pads.sort(key=lambda p: (round(-p[1] / 6.0), p[0] if int(round(-p[1] / 6.0)) % 2 == 0 else -p[0]))
        iron = self.scene_file("anim_iron")
        with open(iron, "w", encoding="ascii") as fh:
            fh.write(iron_wrl())
        joints_all = self.scene_file("anim_joints")
        with open(joints_all, "w", encoding="ascii") as fh:
            fh.write(joints_wrl(pads, t))
        self._two = {"B_D": B_D, "A_D": A_D, "final": final, "up": up, "wa": wa, "wb": wb, "wl": wl, "mesh_a": mesh_a, "mesh_b": mesh_b,
                     "plate": (plate[:end], plate[end:]), "no_plate": (bare[:bend], bare[bend:]), "parts": parts, "pads": pads, "iron": iron, "joints": joints_all,
                     "support": support, "rest": rest, "stack": (max(by1 - by0, ay1_ - ay0_), support + rest + t)}
        return self._two

    def _render_meshes(self):
        """Both jigs of this stage's side as light render meshes, rebuilt from the same design at 0.5 mm (invisible
        at video size); falls back to the printed STLs."""
        from .jig import build_jigs
        jc = self.design.cfg["jig"]
        old = jc.get("resolution_mm")
        try:
            jc["resolution_mm"] = max(0.5, float(old or 0.25))
            grids: Dict[str, Dict[str, Any]] = {}
            build_jigs(self.design, grids=grids, check=False)   # the picture only: the printed jigs were checked
            g = grids.get(self.side) or grids                   # this jig set's side ("holding" = the first pass)
            self._rgrids = g
            hold = JigMesh.from_grid(g["holding"])
            place_ = JigMesh.from_grid(g["placement"]) if g.get("placement", {}).get("H") else None
        except Exception as exc:  # pragma: no cover - the STLs always work
            self.log.append("animation: render meshes failed (%r); using the STLs" % exc)
            hold, place_ = JigMesh(self.paths["jig_stl"]), None
        finally:
            jc["resolution_mm"] = old
        if place_ is None and self.paths.get("jig_place_stl") and os.path.exists(self.paths["jig_place_stl"]):
            place_ = JigMesh(self.paths["jig_place_stl"])
        hold.extra, extra_p = [], []
        self._leaf = []
        hp = (self.jig or {}).get("hinge") or {}
        if hp.get("hinge", "none") != "none" and place_ is not None:
            try:                                        # the knuckles and latch blocks show in the video too (E4)
                from .hinge import shells
                from .sides import view as _view
                sh = shells(hp, _view(self.design, self.side), g["holding"], g["placement"])
                hold.extra = [(v, list(f), JigMesh.COLOR) for v, f in (sh.get("holding") or []) + (sh.get("rail") or [])]
                extra_p = [(v, list(f), JigMesh.COLOR) for v, f in sh.get("placement") or []]
                # the door hinge's leaf turns on the pin and slides in the holding jig's rail: a piece of its own
                self._leaf = [(v, list(f), JigMesh.COLOR) for v, f in (sh.get("leaf") or []) + (sh.get("tongue") or [])]
            except Exception as exc:  # noqa: BLE001 - the picture works without them
                self.log.append("animation: hinge shapes left out (%r)" % exc)
        if place_ is not None:
            place_.extra = extra_p
        return hold, place_

    def scene2(self, items: List[list], plate=None) -> str:
        head, close = plate or self.two()["plate"]
        return head + "".join("\t" + dumps(it, 1).lstrip() + "\n" for it in items) + close

    def boards(self) -> List[Xf]:
        """D0 <- Dk for every board of a batch the jigs hold (board k is shifted by its jig offset; the jigs are
        tiled so that all of them close over every board). One identity for a single board."""
        j = self.jig or {}
        # the first pass's holding jig keeps the batch summary; the offsets are the same in its placement jig
        offs = (j.get("batch") or {}).get("board_offsets_mm") or \
            ((j.get("placement") or {}).get("batch") or {}).get("board_offsets_mm") or [[0.0, 0.0]]
        return [Xf.T(float(o[0]), -float(o[1]), 0.0) for o in offs]

    def ghost(self, wrl: str, transparency: float = 0.62, colour: Tuple[float, float, float] = (0.86, 0.87, 0.9)) -> str:
        """A see-through copy of a scene model in a neutral grey (every material made ``transparency`` clear),
        written once: the clay shots look through the holding jig at the clay it squeezes, and the clay's colours
        (blue to orange) must not be mistaken for the jig's orange."""
        cache = self.__dict__.setdefault("_ghosts", {})
        if wrl not in cache:
            with open(wrl, "r", encoding="latin-1") as fh:
                text = fh.read()
            text = re.sub(r"diffuseColor\s+%s\s+%s\s+%s" % (_NUM, _NUM, _NUM),
                          "diffuseColor %.3f %.3f %.3f" % colour, text)
            text = re.sub(r"(shininess\s+%s)(\s*})" % _NUM, r"\1 transparency %.2f\2" % transparency, text)
            out = os.path.splitext(wrl)[0] + "_ghost.wrl"
            with open(out, "w", encoding="latin-1") as fh:
                fh.write(text)
            cache[wrl] = out
        return cache[wrl]

    def stack_items(self, pose: Xf, a: Optional[Xf] = None, b: Optional[Xf] = None, parts_lift: Optional[Dict[str, float]] = None,
                    pcb_lift: float = 0.0, pcb: bool = True, parts: bool = True, seated: bool = False,
                    ghost_b: bool = False, leaf: Optional[Xf] = None) -> List[list]:
        """Everything that rides with the PCB(s) at pose (world <- D of the first board); a/b = extra world motion of
        each jig (None = jig not shown); leaf = the door hinge's leaf, with the holding jig unless given (it stays on
        the pin while the holding jig slides along it). seated=True: the parts sit on the PCB, so the whole assembled board is one
        exported model (one file for KiCad to load instead of the bare board plus every part model). Every board
        of a batch the jigs hold rides along."""
        tw = self.two()
        items = []
        if a is not None:
            items.append(place("JIG_A", tw["wa"], a * pose * tw["A_D"].inv()))
        if b is not None:
            items.append(place("JIG_B", self.ghost(tw["wb"]) if ghost_b else tw["wb"], b * pose * tw["B_D"].inv()))
        lm = leaf if leaf is not None else b
        if lm is not None and tw.get("wl"):
            items.append(place("JIG_L", self.ghost(tw["wl"]) if ghost_b else tw["wl"], lm * pose * tw["B_D"].inv()))
        for k, off in enumerate(self.boards()):
            sfx = "" if k == 0 else "_%d" % (k + 1)
            pk = pose * off
            if seated and self.done_wrl():
                items.append(place("DUT" + sfx, self.done_wrl() or "", pk * self.dut_xf()))
                continue
            if pcb:
                items.append(place("DUT" + sfx, self.bare_wrl() or "", Xf.T(0, 0, pcb_lift) * pk * self.dut_xf()))
            if parts:
                for name, path, xf, scale, ref in tw["parts"]:
                    lift = (parts_lift or {}).get(ref, 0.0)
                    if lift is None:
                        continue
                    items.append(place(name + sfx, path, Xf.T(0, 0, lift) * pk * xf, scale))
        return items

    def _print2_layout(self):
        """Both jigs side by side as printed: (pose of the placement jig, pose of the holding jig, bench plate)."""
        tw = self.two()
        ma, mb = tw["mesh_a"], tw["mesh_b"]
        gap = 14.0
        wa_w = ma.bbox[2] - ma.bbox[0]
        dy = ((ma.bbox[3] - ma.bbox[1]) - (mb.bbox[3] - mb.bbox[1])) / 2.0
        pos_a, pos_b = Xf.T(-ma.bbox[0], -ma.bbox[1], 0), Xf.T(wa_w + gap - mb.bbox[0], dy - mb.bbox[1], 0)
        rects = []
        for pos, m in ((pos_a, ma), (pos_b, mb)):
            x0, y0 = pos.apply((m.bbox[0], m.bbox[1], 0))[:2]
            x1, y1 = pos.apply((m.bbox[2], m.bbox[3], 0))[:2]
            rects.append(W.gr_rect(x0 + 1, -(y1 - 1), x1 - 1, -(y0 + 1)))
        plate = W.board([], rects, thickness=0.2)
        end = plate.rstrip().rfind(")")
        return pos_a, pos_b, (plate[:end], plate[end:])

    def step_stills(self) -> Optional[Shot]:
        """One still per step of the two-jig workflow for the production guide, from the same scenes as the video:
        jig2_print, jig2_fit, jig2_cover, jig2_unload and jig2_solder (PNG names in ``self.out``)."""
        if not self.two_ok() or not self.bare_wrl():
            return None
        tw = self.two()
        s = Shot("steps", self.fps)

        def png(name: str) -> str:
            return os.path.join(self.out, name + ".png")

        def still(name: str, cam: Dict[str, Any], items: List[list], plate=None) -> None:
            s.add(png(name), cam, make=lambda prefix: (self.scene2(items, plate), {}))

        # 1  both jigs, printed
        pos_a, pos_b, plate = self._print2_layout()
        still("jig2_print", self.cam(25, zoom=0.85), [place("JIG_A", tw["wa"], pos_a), place("JIG_B", tw["wb"], pos_b)], plate)
        # 2  the PCB top side up in the placement jig, the hand-soldered parts just above their holes
        h = max(25.0, min(60.0, 0.3 * self.big))
        still("jig2_fit", self.cam(30, zoom=0.62, rise=0.3 * h),
              self.stack_items(tw["up"], a=Xf(), parts_lift={r: 0.55 * h for r in self.jig_parts}))
        # 3  the holding jig comes down over the parts, pockets first (low camera: the gap shows)
        h0 = max(45.0, 0.4 * self.big)
        still("jig2_cover", self.cam(30, zoom=0.48, tilt=-58.0, rise=0.55 * h0),
              self.stack_items(tw["up"], a=Xf(), b=Xf.T(0, 0, h0), seated=True))
        # 4  the stack turned over, the placement jig lifted off and moved back: every lead points up
        back = 0.9 * (tw["mesh_a"].bbox[3] - tw["mesh_a"].bbox[1])
        still("jig2_unload", self.cam(32, zoom=0.5, tilt=-50.0, rise=18.5),
              self.stack_items(tw["final"], a=Xf.T(0.0, back, 25.0), b=Xf(), seated=True))
        # 5  soldering from above: half the joints done, the iron on the next one
        pads = tw["pads"]
        if pads:
            world = [tw["final"].apply((x, y, -self.t)) for x, y, _ in pads]
            k = len(pads) // 2
            tip = (world[k][0], world[k][1], world[k][2] + 1.1)

            def make(prefix, done=pads[:k], tip=tip):
                files = {}
                items = self.stack_items(tw["final"], b=Xf(), seated=True)
                if done:
                    path = prefix + "_joints.wrl"
                    files[path] = joints_wrl(done, self.t)
                    items.append(place("JOINTS", path, tw["final"]))
                items.append(place("IRON", tw["iron"], Xf.T(*tip)))
                return self.scene2(items), files
            s.add(png("jig2_solder"), self.cam(32, zoom=0.95), make=make)
        return s

    def shot_print2(self, seconds: float = 3.0) -> Optional[Shot]:
        if not self.two_ok():
            return None
        ma, mb = self.two()["mesh_a"], self.two()["mesh_b"]
        pos_a, pos_b, plate = self._print2_layout()
        s = Shot("print2", self.fps, hold=0.6)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            pt = phase(t, 0.0, 0.88)

            def make(prefix, pt=pt, t=t):
                files, items = {}, []
                for tag, pos, m in (("a", pos_a, ma), ("b", pos_b, mb)):
                    z = max(0.25, m.zmax * pt)
                    u = (pt * 7.0) % 1.0
                    fx = u if int(pt * 7.0) % 2 == 0 else 1.0 - u
                    fy = 0.5 + 0.42 * math.sin(2 * math.pi * pt * 3.0 + (1.3 if tag == "b" else 0.0))
                    x0, y0, x1, y1 = m.bbox
                    noz = None if t > 0.9 else (x0 + (x1 - x0) * (0.08 + 0.84 * fx), y0 + (y1 - y0) * fy)
                    path = "%s_%s.wrl" % (prefix, tag)
                    files[path] = m.wrl(None if pt >= 1.0 else z, hotend(noz[0], noz[1], z) if noz else ())
                    items.append(place("JIG_" + tag, path, pos))
                return self.scene2(items, plate), files
            s.add(self.png("print2", i), self.cam(20 + 10 * smooth(t), zoom=0.85), make=make)
        return s

    def shot_place2(self) -> Optional[Shot]:
        if not self.two_ok() or not self.bare_wrl():
            return None
        tw = self.two()
        parts = sorted(self.jig_parts, key=lambda r: (self.vb.by_ref[r].x, self.vb.by_ref[r].y))
        s = Shot("place2", self.fps, hold=0.6)
        s.meta = {"parts": parts}
        n = self.n(min(4.5, 3.0 + 0.025 * len(parts)))
        hmax = max(25.0, min(60.0, 0.3 * self.big))
        span = min(0.45, max(0.1, 6.0 / max(1, len(parts))))
        for i in range(n):
            t = i / float(n - 1)
            pcb_lift = hmax * drop(phase(t, 0.0, 0.3))
            lifts: Dict[str, Optional[float]] = {}
            for k, r in enumerate(parts):
                p = stagger(k, len(parts), phase(t, 0.32, 0.95), span)
                lifts[r] = None if p <= 0 else hmax * drop(p)
            s.add(self.png("place2", i), self.cam(24 + 10 * smooth(t), zoom=0.85),
                  make=lambda prefix, pl=pcb_lift, lf=lifts: (self.scene2(self.stack_items(tw["up"], a=Xf(), parts_lift=lf,
                                                                                          pcb_lift=pl)), {}))
        return s

    # -- the clay (E3): how snug every part sits ------------------------------------------
    def clay_on(self) -> bool:
        """video.clay: on | off | auto (on when a part sits loose or touches its jig)."""
        mode = str((self.design.cfg.get("video") or {}).get("clay", "auto")).lower()
        if mode in ("off", "false", "0"):
            return False
        if mode in ("on", "true", "1"):
            return True
        sn = ((self.jig or {}).get("fit") or {}).get("snug") or {}
        return bool(sn.get("loose")) or any(x.get("verdict") == "interference" for x in (sn.get("holding") or {}).values())

    def _clay_field(self, which: str):
        from . import fitmap as FM
        from .jig import Q as JQ, present_parts, select_parts, view_meshes
        from .sides import view as _view
        self.two()
        g = getattr(self, "_rgrids", None)
        if not g:
            return None
        v = _view(self.design, self.side)
        sel = select_parts(v)[0]
        meshes = view_meshes(v, present_parts(v, sel, None))
        if which == "hold":
            return FM.holding_field(v, g["holding"], meshes, [fp.ref for fp in sel], JQ), g["holding"], meshes
        if not g.get("placement", {}).get("H"):
            return None
        return FM.placement_field(v, g["placement"], meshes, JQ), g["placement"], meshes

    def clay_mm(self) -> float:
        """How thick the clay is laid on (``video.clay_mm``): thicker than the loosest fit band, so the jig
        reaches it wherever a part has a pocket."""
        from . import fitmap as FM
        try:
            mm = float((self.design.cfg.get("video") or {}).get("clay_mm", 0.0) or 0.0)
        except (TypeError, ValueError):
            mm = 0.0
        if mm <= 0:
            mm = 2.0 * FM.bands(self.design.cfg)[-1]
        return max(0.5, min(6.0, mm))

    def clay_look(self) -> Tuple[Tuple[float, float, float], float, float, float]:
        """The clay's own colour and how see-through it is (``video.clay_color``, ``video.clay_transparency``):
        (rgb, fresh clay's transparency, pressed over a part, pressed over the bare board). The pressed clay keeps the
        fit bands' colours; it is a little less see-through over a part and more over the bare board."""
        v = (getattr(self, "design", None) and self.design.cfg.get("video")) or {}
        rgb = _rgb01(v.get("clay_color"), CLAY_FRESH)
        try:
            tr = max(0.0, min(0.9, float(v.get("clay_transparency", CLAY_FRESH_T))))
        except (TypeError, ValueError):
            tr = CLAY_FRESH_T
        return rgb, tr, round(tr * CLAY_T / CLAY_FRESH_T, 2), round(min(0.9, tr + CLAY_BOARD_T - CLAY_FRESH_T), 2)

    @staticmethod
    def _coarse(cells: Dict[Tuple[int, int], Tuple[float, Optional[float]]], most: int = 4000):
        """The clay's cells in blocks of k x k when there are more than ``most`` (the block lies on its highest
        point and gets its least room): (cells, k)."""
        k = 1
        while len(cells) / float(k * k) > most:
            k += 1
        if k == 1:
            return cells, 1
        out: Dict[Tuple[int, int], Tuple[float, Optional[float]]] = {}
        for (i, j), (bot, gap) in cells.items():
            key = (i // k, j // k)
            cur = out.get(key)
            if cur is None:
                out[key] = (bot, gap)
            else:
                g2 = gap if cur[1] is None else (cur[1] if gap is None else min(cur[1], gap))
                out[key] = (max(cur[0], bot), g2)
        return out, k

    def _clay_body(self, prefix: str, cells, corner, thick: float, press: Optional[float], bands: Sequence[float],
                   cut: Optional[float] = None, drop: float = 0.0):
        """The clay as one see-through body in D (a shape per colour: KiCad's VRML reader keeps materials per
        shape). ``cells``: {(i, j): (z it lies on, room above it to what presses it or None)}; ``corner(i, j)``: a
        cell corner's (x, y) in D. ``press``: how far the pressing jig or board still is from its place (None: not
        come down yet). Where it reaches the clay the clay is squeezed down to the room left and takes that room's
        colour (dark blue snug .. orange to red loose; pink where the jig cuts into a part), elsewhere it stays
        a soft see-through lilac. Over a part the colour is strong, over the bare board faint. ``cut``: only the cells at y >= cut (D), the cut face showing the clay's section."""
        # neighbouring frames often ask for the same clay (before the jig reaches it, while the camera moves): the
        # last ones are kept by what they are made of (the same cells and corner objects, kept alive here)
        memo = self.__dict__.setdefault("_clay_memo", [])
        mk = (thick, press, tuple(bands), cut, drop, self.clay_look())
        for c_, k_, m_, text_ in memo:
            if c_ is cells and k_ is corner and m_ == mk:
                return prefix + "_clay.wrl", text_
        name, text = self._clay_body_made(prefix, cells, corner, thick, press, bands, cut, drop)
        memo.insert(0, (cells, corner, mk, text))
        del memo[16:]
        return name, text

    def _clay_body_made(self, prefix, cells, corner, thick, press, bands, cut, drop):
        from . import fitmap as FM
        cols = [FM._rgb(c) for c in FM.band_colors(bands)] + [FM._rgb(FM.INTERFERENCE)]
        body: Dict[Tuple[int, int], Tuple[float, float]] = {}
        band: Dict[Tuple[int, int], Optional[int]] = {}
        on_part: Dict[Tuple[int, int], bool] = {}
        for (i, j), (bot, room) in cells.items():
            if cut is not None and (corner(i, j)[1] + corner(i, j + 1)[1]) / 2.0 < cut:
                continue
            r = None if room is None or press is None else room + press
            if r is not None and r < thick:
                band[(i, j)] = FM.band_of(r, bands)
                th = max(0.04, r)
            else:
                band[(i, j)] = None
                th = thick
            body[(i, j)] = (bot + drop, bot + drop + th)
            on_part[(i, j)] = bot > 0.05
        # corners: the clay lies on the highest thing around a corner, its top is the mean of the cells around it
        # but never above a jig face that presses one of them, so the clay is one smooth body that keeps its imprint
        acc: Dict[Tuple[int, int], List[float]] = {}
        for (i, j), (lo, hi) in body.items():
            pressed = band[(i, j)] is not None
            for c in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                a = acc.setdefault(c, [-1e9, 0.0, 0, 1e9])
                a[0] = max(a[0], lo)
                a[1] += hi
                a[2] += 1
                if pressed:
                    a[3] = min(a[3], hi)
        zc = {c: (a[0], max(min(a[1] / a[2], a[3]), a[0] + 0.03)) for c, a in acc.items()}
        groups: Dict[Tuple[Optional[int], bool], Tuple[list, list, dict]] = {}

        def vid(gr, c, top):
            vs, _fs, idx = gr
            key = (c, top)
            if key not in idx:
                x, y = corner(*c)
                idx[key] = len(vs)
                vs.append((x, y, zc[c][1] if top else zc[c][0]))
            return idx[key]
        for (i, j) in body:
            gr = groups.setdefault((band[(i, j)], band[(i, j)] is not None and on_part[(i, j)]), ([], [], {}))
            cs = ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1))
            gr[1].append(tuple(vid(gr, c, True) for c in cs))
            gr[1].append(tuple(vid(gr, c, False) for c in reversed(cs)))
            for (di, dj), (c0, c1) in (((0, -1), (cs[0], cs[1])), ((1, 0), (cs[1], cs[2])), ((0, 1), (cs[2], cs[3])),
                                       ((-1, 0), (cs[3], cs[0]))):
                if (i + di, j + dj) not in body:                 # the clay's edge (and the cut face)
                    gr[1].append((vid(gr, c0, False), vid(gr, c1, False), vid(gr, c1, True), vid(gr, c0, True)))
        out = ["#VRML V2.0 utf8\n"]
        fresh, tr_fresh, tr_part, tr_board = self.clay_look()
        for key in sorted(groups, key=lambda v: (-9 if v[0] is None else v[0], v[1])):
            vs, fs, _idx = groups[key]
            b, part = key
            if b is None:
                rgb, tr = fresh, tr_fresh
            else:
                c = cols[b if b >= 0 else -1]
                rgb, tr = (c[0] / 255.0, c[1] / 255.0, c[2] / 255.0), tr_part if part else tr_board
            out.append(_shape_wrl(vs, _faces_txt(fs), rgb, 0.25).replace(
                "shininess 0.25 }", "shininess 0.25 transparency %.2f }" % tr))
        return prefix + "_clay.wrl", "".join(out)

    def _clay_hold_cells(self):
        """The clay over the board in the placement jig: {(i, j): (z it lies on in D, room up to the holding jig)}
        on the holding jig's grid, its corner function and the grid."""
        from . import parts3d as P3
        from .jig import Q as JQ
        got = self._clay_field("hold")
        if not got:
            return None
        _fld, g, meshes = got
        t = self.t
        H, nx, ny, res, ox, oy = g["H"], g["nx"], g["ny"], g["res"], g["ox"], g["oy"]
        base = t + g["support"]
        top: Dict[int, float] = {}
        for _ref, pm in meshes.items():
            tris = [tr for tr in pm.tris if max(tr[2], tr[5], tr[8]) > t + 0.05]
            for key, (_lo, hi) in P3.envelope(tris, ox, oy, res, nx, ny, 0.0).items():
                if hi > top.get(key, t):
                    top[key] = hi
        bb, cx, cy = self.vbb, self.vbb.cx, self.vbb.cy
        x0, x1, y0, y1 = cx - bb.w / 2 + 0.3, cx + bb.w / 2 - 0.3, cy - bb.h / 2 + 0.3, cy + bb.h / 2 - 0.3
        cells: Dict[Tuple[int, int], Tuple[float, Optional[float]]] = {}
        for j in range(ny):
            y = oy + (j + 0.5) * res
            if not y0 <= y <= y1:
                continue
            for i in range(nx):
                x = ox + (i + 0.5) * res
                if not x0 <= x <= x1:
                    continue
                bot = top.get(j * nx + i, t)
                hq = H[j][i]
                room = (base - hq / float(JQ)) - bot if hq > 0 else None
                if room is not None and room < 0 and bot <= t + 0.01:
                    continue                                 # a post of the jig through a mounting hole: no clay
                cells[(i, j)] = (bot - t, room)
        cells, k = self._coarse(cells)
        return cells, (lambda i, j: (ox + i * k * res - cx, -(oy + j * k * res - cy)))

    def _clay_place_cells(self):
        """The clay on the placement jig, under the board: {(i, j): (the jig's top in D, room up to the board or
        what hangs under it)} and its corner function."""
        got = self._clay_field("place")
        if not got:
            return None
        fld, g, _m = got
        cx, cy = self.vbb.cx, self.vbb.cy
        cells: Dict[Tuple[int, int], Tuple[float, Optional[float]]] = {}
        for key, (gap, _ref) in fld["cells"].items():
            if key in fld["intentional"]:
                continue
            j, i = divmod(key, g["nx"])
            cells[(i, j)] = (g["H"][j][i] / 100.0 - g["rest"] - self.t, gap)
        cells, k = self._coarse(cells)
        res = g["res"]
        return cells, (lambda i, j: (g["ax0"] + i * k * res - cx, -(g["ay1"] - j * k * res - cy)))

    def _cut_row(self, cells, corner, thick: float) -> Optional[float]:
        """Where to cut the squeezed clay open: the row (y in D) through the most clay the jig squeezed over parts."""
        rows: Dict[int, int] = {}
        for (i, j), (bot, room) in cells.items():
            if room is not None and room < thick and bot > 0.2:          # squeezed over a part
                rows[j] = rows.get(j, 0) + 1
        if not rows:
            return None
        js = sorted({j for _i, j in cells})
        lo, hi = js[0] + 0.3 * (js[-1] - js[0]), js[0] + 0.7 * (js[-1] - js[0])     # well inside: a half to look at
        mid = (js[0] + js[-1]) / 2.0
        inner = [r for r in sorted(rows) if lo <= r <= hi]
        if not inner:
            return corner(0, int(round(mid)))[1]
        j = max(inner, key=lambda r: (rows[r], -abs(r - mid)))
        return corner(0, j)[1] + (corner(0, j + 1)[1] - corner(0, j)[1]) / 2.0

    def shot_clay_hold(self, seconds: float = 12.0) -> Optional[Shot]:
        """See-through clay is laid over the board and its parts in the placement jig, the see-through holding jig
        comes down and squeezes it: wherever the jig reaches it the clay is pressed down to the room left above
        the part and takes that room's colour (dark blue snug, orange to red loose). Then both jigs go out of view,
        the formed clay is cut open to show its section (thin over a part that sits snug, thick over one that is
        loose), closes again, the board and its parts drop away and the camera turns to look down on the clay
        alone: an overview of the whole fit (E3)."""
        if not self.two_ok() or not self.clay_on():
            return None
        from . import fitmap as FM
        got = self._clay_hold_cells()
        if not got:
            return None
        cells, corner = got
        tw = self.two()
        bands = FM.bands(self.design.cfg)
        thick = self.clay_mm()
        cut_y = self._cut_row(cells, corner, thick)
        ys = [corner(i, j)[1] for (i, j) in cells] or [0.0]
        s = Shot("clay_hold", self.fps, hold=1.4)
        s.meta = {"cells": len(cells), "clay_mm": thick}
        n = self.n(seconds)
        h0 = max(35.0, 0.25 * self.big)
        for i in range(n):
            t = i / float(n - 1)
            drop = 12.0 * (1.0 - smooth(phase(t, 0.0, 0.08)))                       # the clay is laid on
            h = h0 * (1.0 - smooth(phase(t, 0.09, 0.28))) + 4.0 * h0 * smooth(phase(t, 0.33, 0.43))  # down, up, away
            press = None if t < 0.09 else (h if t < 0.33 else 0.0)
            gone = smooth(phase(t, 0.35, 0.45))                                      # the placement jig goes too
            jig_b = Xf.T(0, 0, h) if 0.09 <= t < 0.43 else None
            jig_a = Xf.T(0, 0, -3.0 * h0 * gone) if t < 0.45 else None
            cut = None
            if cut_y is not None and 0.48 < t < 0.72:                                # cut open, then closed again
                k = smooth(phase(t, 0.48, 0.58)) * (1.0 - smooth(phase(t, 0.64, 0.72)))
                cut = min(ys) - 1.0 + (cut_y - min(ys) + 1.0) * k
            sink = 3.0 * h0 * smooth(phase(t, 0.7, 0.8))                             # the board drops away
            board = t < 0.8
            look = smooth(phase(t, 0.36, 0.6))
            over = smooth(phase(t, 0.8, 0.97))                                       # to an overview from above
            z = 32 + 26 * look - 58 * over
            tilt = ISO + (ISO + 8.0) * -over
            s.add(self.png("clay_hold", i), self.cam(z, zoom=0.8 + 0.3 * look - 0.1 * over, tilt=tilt,
                                                     rise=0.3 * min(h, h0) + 6.0 * (1.0 - look)),
                  make=lambda prefix, d=drop, p=press, jb=jig_b, ja=jig_a, c=cut, pl=gone <= 0, sk=sink, bd=board:
                  self._clay_scene(prefix, self._clay_body(prefix, cells, corner, thick, p, bands, cut=c, drop=d),
                                   tw["up"], jig_a=ja, jig_b=jb, seated=True, ghost=True, plate=pl, pcb_lift=-sk,
                                   board=bd))
        return s

    def shot_clay_place(self, seconds: float = 8.0) -> Optional[Shot]:
        """See-through clay on the placement jig; the board with its parts comes down and squeezes it, lifts away
        and the jig goes out of view: the formed clay shows where the board rests and how much room is left
        under it, and the camera turns to look down on it (E3)."""
        if not self.two_ok() or not self.clay_on():
            return None
        from . import fitmap as FM
        got = self._clay_place_cells()
        if not got:
            return None
        cells, corner = got
        tw = self.two()
        bands = FM.bands(self.design.cfg)
        thick = self.clay_mm()
        s = Shot("clay_place", self.fps, hold=1.0)
        s.meta = {"cells": len(cells), "clay_mm": thick}
        n = self.n(seconds)
        h0 = max(25.0, 0.2 * self.big)
        for i in range(n):
            t = i / float(n - 1)
            h = h0 * (1.0 - smooth(phase(t, 0.06, 0.3))) + 4.0 * h0 * smooth(phase(t, 0.36, 0.5))
            press = h if t < 0.36 else 0.0
            gone = smooth(phase(t, 0.45, 0.56))
            jig_a = Xf.T(0, 0, -3.0 * h0 * gone) if t < 0.56 else None
            look = smooth(phase(t, 0.45, 0.65))
            over = smooth(phase(t, 0.7, 0.95))
            s.add(self.png("clay_place", i), self.cam(28 + 24 * look - 52 * over, zoom=0.8 + 0.3 * look - 0.1 * over,
                                                      tilt=ISO + (ISO + 8.0) * -over,
                                                      rise=0.3 * min(h, h0) + 4.0 * (1.0 - look)),
                  make=lambda prefix, p=press, h=h, ja=jig_a, show=t < 0.5, pl=gone <= 0: self._clay_scene(
                      prefix, self._clay_body(prefix, cells, corner, thick, p, bands), tw["up"], jig_a=ja, jig_b=None,
                      pcb_lift=h, board=show, plate=pl))
        return s

    def _clay_scene(self, prefix, clay, pose, jig_a=None, jig_b=None, seated: bool = False, pcb_lift: float = 0.0,
                    ghost: bool = False, board: bool = True, plate: bool = True):
        path, text = clay
        if board:
            items = self.stack_items(pose, a=jig_a, b=jig_b, seated=seated and pcb_lift == 0.0, pcb_lift=pcb_lift,
                                     parts_lift={r: pcb_lift for r in self.jig_parts} if pcb_lift else None,
                                     ghost_b=ghost)
        else:
            items = self.stack_items(pose, a=jig_a, b=jig_b, pcb=False, parts=False, ghost_b=ghost)
        items.append(place("CLAY", path, pose))
        return self.scene2(items, None if plate else self.two()["no_plate"]), {path: text}

    def shot_cover(self, seconds: float = 2.4) -> Optional[Shot]:
        if not self.two_ok():
            return None
        tw = self.two()
        s = Shot("cover", self.fps, hold=0.5)
        n = self.n(seconds)
        h0 = max(35.0, 0.25 * self.big)
        for i in range(n):
            t = i / float(n - 1)
            h = h0 * (1.0 - smooth(phase(t, 0.0, 0.85)))
            s.add(self.png("cover", i), self.cam(32 + 4 * smooth(t), zoom=0.78, rise=0.35 * h + 8.0),
                  make=lambda prefix, h=h: (self.scene2(self.stack_items(tw["up"], a=Xf(), b=Xf.T(0, 0, h), seated=True)), {}))
        return s

    # -- the hinged pair (E4) ------------------------------------------------------------
    def hinged(self) -> bool:
        return ((self.jig or {}).get("hinge") or {}).get("hinge", "none") != "none"

    def _hinge_turn(self, pose: Xf, angle: float, mover: str) -> Xf:
        """The extra world motion of one jig turned ``angle`` (0 = closed) about the hinge axis, the stack at
        ``pose``. ``mover`` "hold" folds the holding jig open, "place" swings the placement jig away (after the
        flip). The sign is chosen so the far side of the moving jig goes up."""
        hp = self.jig["hinge"]
        ax = hp["axis"]
        cx, cy = self.vbb.cx, self.vbb.cy
        if ax["along"] == "x":
            pd = (0.0, -(ax["at"] - cy), hp["z_axis"] - self.t)
        else:
            pd = (ax["at"] - cx, 0.0, hp["z_axis"] - self.t)
        P = pose.apply(pd)
        R = (lambda a: Xf.Rx(a)) if ax["along"] == "x" else (lambda a: Xf.Ry(a))
        far = pose.apply((0.0, 0.0, 0.0))                         # the board's middle: the jigs' far side lies there

        def turn(a):
            return Xf.T(*P) * R(a) * Xf.T(-P[0], -P[1], -P[2])
        up_pos = turn(0.3).apply(far)[2]
        sign = 1.0 if up_pos > turn(-0.3).apply(far)[2] else -1.0     # either jig: its far side goes up
        return turn(sign * angle)

    def fold_motion(self, t: float, leaf: bool = False) -> Xf:
        """The holding jig's extra world motion at time t (0..1) of the fold: the pin is the placement jig's, so the
        holding jig turns about it, slid out along its slot while it stands up, and comes straight down the slot at
        the end (1.3.3: it turned about a point above the pin before and went into the placement jig). leaf=True:
        the door hinge's leaf, which turns the same but stays on the pin (the jig slides along it)."""
        from .hinge import fold_slide
        slot = float(self.jig["hinge"].get("slot_mm") or 0.0)
        a = math.radians(175.0) * (1.0 - smooth(phase(t, 0.0, 0.7 if slot else 0.9)))
        out = fold_slide(math.degrees(a), slot) if t < 0.7 else slot * (1.0 - smooth(phase(t, 0.7, 0.95)))
        turn = self._hinge_turn(self.two()["up"], a, "hold")
        return turn if leaf else turn * Xf.T(0, 0, out)

    def swing_motion(self, t: float, leaf: bool = False) -> Xf:
        """The placement jig's extra world motion at time t (0..1) after the flip: up its slot (when it has one),
        then it swings up and away about the pin it carries (1.3.3: it swung down through the holding jig before).
        leaf=True: the door hinge's leaf, which lifts with the pin in the holding jig's rail and does not turn."""
        hp = self.jig["hinge"]
        lift = float((hp.get("swing") or {}).get("lift_mm") or 0.0) if hp.get("slot_mm") else 0.0
        up_ = lift * smooth(phase(t, 0.0, 0.3))
        if leaf:
            return Xf.T(0, 0, up_)
        a = math.radians(170.0) * smooth(phase(t, 0.3 if lift else 0.0, 1.0))
        return Xf.T(0, 0, up_) * self._hinge_turn(self.two()["final"], a, "place")

    def shot_fold(self, seconds: float = 2.6) -> Optional[Shot]:
        """The holding jig folds over on its hinge (and comes straight down its slot, if it has one)."""
        if not self.two_ok() or not self.hinged():
            return None
        tw = self.two()
        s = Shot("fold", self.fps, hold=0.5)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            b, lf = self.fold_motion(t), self.fold_motion(t, leaf=True)
            s.add(self.png("fold", i), self.cam(32 + 4 * smooth(t), zoom=0.62, rise=12.0),
                  make=lambda prefix, b=b, lf=lf: (self.scene2(self.stack_items(tw["up"], a=Xf(), b=b, seated=True,
                                                                                leaf=lf)), {}))
        return s

    def shot_latch(self, seconds: float = 1.4) -> Optional[Shot]:
        """A close look at the latch side of the closed pair."""
        if not self.two_ok() or not self.hinged() or ((self.jig.get("hinge") or {}).get("latch") in (None, "none")):
            return None
        tw = self.two()
        s = Shot("latch", self.fps, hold=0.6)
        n = self.n(seconds)
        turn = {"y1": 180.0, "y0": 0.0, "x1": 90.0, "x0": -90.0}.get(self.jig["hinge"].get("latch_edge"), 0.0)
        for i in range(n):
            t = i / float(n - 1)
            s.add(self.png("latch", i), self.cam(turn + 20 * (smooth(t) - 0.5), zoom=0.7 + 0.15 * smooth(t), tilt=-50),
                  make=lambda prefix: (self.scene2(self.stack_items(tw["up"], a=Xf(), b=Xf(), seated=True)), {}))
        return s

    def shot_swing(self, seconds: float = 2.4) -> Optional[Shot]:
        """After the flip: unlatched, the placement jig lifts up its slot (when it has one) and swings away."""
        if not self.two_ok() or not self.hinged():
            return None
        tw = self.two()
        s = Shot("swing", self.fps, hold=0.5)
        n = self.n(seconds)
        for i in range(n):
            mv, lf = self.swing_motion(i / float(n - 1)), self.swing_motion(i / float(n - 1), leaf=True)
            s.add(self.png("swing", i), self.cam(32, zoom=0.62, rise=14.0),
                  make=lambda prefix, mv=mv, lf=lf: (self.scene2(self.stack_items(tw["final"], a=mv, b=Xf(), seated=True,
                                                                                  leaf=lf)), {}))
        return s

    def shot_flip(self, seconds: float = 3.0) -> Optional[Shot]:
        if not self.two_ok():
            return None
        tw = self.two()
        u, f = tw["up"].t, tw["final"].t
        # bounding corners of the whole stack in D, to keep it off the bench while it turns
        ys = [o.t[1] for o in self.boards()]
        half = (tw["stack"][0] - (max(ys) - min(ys))) / 2.0 + 2.0
        zlo, zhi = -(tw["rest"] + self.t), tw["support"] + 2.0
        corners = [(0.0, y, z) for y in (min(ys) - half, max(ys) + half) for z in (zlo, zhi)]
        s = Shot("flip", self.fps, hold=0.4)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            a = smooth(phase(t, 0.05, 0.95))
            base = (u[0] + a * (f[0] - u[0]), u[1] + a * (f[1] - u[1]), u[2] + a * (f[2] - u[2]))
            rot = Xf.Rx(math.pi * a)
            low = min(rot.apply(c)[2] for c in corners) + base[2]
            lift = max(0.0, -low + 4.0 * math.sin(math.pi * a)) + 12.0 * math.sin(math.pi * a)
            G = Xf.T(base[0], base[1], base[2] + lift) * rot * Xf.T(-u[0], -u[1], -u[2])
            pose = G * tw["up"]
            s.add(self.png("flip", i), self.cam(32, zoom=0.6 - 0.12 * math.sin(math.pi * a), rise=lift + 10.0),
                  make=lambda prefix, pose=pose: (self.scene2(self.stack_items(pose, a=Xf(), b=Xf(), seated=True),
                                                              tw["no_plate"]), {}))
        return s                                # (no bench plate: the stack lifts off it, it would show)

    def shot_unload(self, seconds: float = 2.2) -> Optional[Shot]:
        if not self.two_ok():
            return None
        tw = self.two()
        s = Shot("unload", self.fps, hold=0.5)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            up_, away = smooth(phase(t, 0.0, 0.55)), smooth(phase(t, 0.45, 1.0))
            a = Xf.T(-away * (self.bb.w + 80.0), 0.0, 45.0 * up_ + 20.0 * away)
            s.add(self.png("unload", i), self.cam(32, zoom=0.72, rise=18.0 * (1 - away) + 6.0),
                  make=lambda prefix, a=a: (self.scene2(self.stack_items(tw["final"], a=a, b=Xf(), seated=True)), {}))
        return s

    def shot_solder(self, seconds: float = 4.4) -> Optional[Shot]:
        if not self.two_ok():
            return None
        tw = self.two()
        pads = tw["pads"]
        if not pads:
            return None
        world = [tw["final"].apply((x, y, -self.t)) for x, y, _ in pads]   # joints on the (now upward) bottom side
        s = Shot("solder", self.fps, hold=0.8)
        s.meta = {"joints": len(pads)}
        n = self.n(seconds)
        detail = min(6, len(pads))
        t_detail, t_rest = 0.5, 0.9                       # first joints at working pace, the rest sped up
        jz = 1.1                                          # iron tip height above the board at a joint
        for i in range(n):
            t = i / float(n - 1)
            if t < t_detail:
                q = t / t_detail * detail
                k = min(detail - 1, int(q))
                f = q - k
                done = k + (1 if f > 0.55 else 0)
                nxt = world[min(k + 1, len(world) - 1)]
                if f < 0.7:                                # dwell on joint k
                    tip = (world[k][0], world[k][1], world[k][2] + jz)
                else:                                      # hop to the next joint
                    g = (f - 0.7) / 0.3
                    tip = (world[k][0] + (nxt[0] - world[k][0]) * g, world[k][1] + (nxt[1] - world[k][1]) * g,
                           world[k][2] + jz + 4.0 * math.sin(math.pi * g))
            elif t < t_rest:
                g = (t - t_detail) / (t_rest - t_detail)
                done = detail + int(round(g * (len(pads) - detail)))
                k = min(len(world) - 1, max(0, done - 1))
                tip = (world[k][0], world[k][1], world[k][2] + jz + 1.5)
            else:
                done = len(pads)
                g = (t - t_rest) / (1 - t_rest)
                last = world[-1]
                tip = (last[0] + 30 * g, last[1] + 20 * g, last[2] + jz + 40 * g)
            sub = pads[:done]

            def make(prefix, sub=sub, tip=tip):
                files = {}
                items = self.stack_items(tw["final"], b=Xf(), seated=True)
                if sub:
                    path = prefix + "_joints.wrl"
                    files[path] = joints_wrl(sub, self.t)
                    for k, off in enumerate(self.boards()):
                        items.append(place("JOINTS" + ("" if k == 0 else "_%d" % (k + 1)), path, tw["final"] * off))
                items.append(place("IRON", tw["iron"], Xf.T(*tip)))
                return self.scene2(items), files
            s.add(self.png("solder", i), self.cam(30 + 6 * smooth(t), zoom=0.95), make=make)
        return s

    def shot_lift2(self, seconds: float = 3.2) -> Optional[Shot]:
        if not self.two_ok():
            return None
        wrl = self.done_wrl()
        if not wrl:
            return None
        tw = self.two()
        s = Shot("lift2", self.fps, hold=1.0)
        n = self.n(seconds)
        top = self.bb.h / 2 + 8.0
        mb = tw["mesh_b"].bbox
        reach = tw["support"] + top + self.bb.h / 2
        zoom = 0.72 * min(1.0, 0.7 * max(mb[2] - mb[0], mb[3] - mb[1]) / max(1.0, reach))
        mids = [(tw["final"] * off).apply((0.0, 0.0, -self.t / 2)) for off in self.boards()]
        for i in range(n):
            t = i / float(n - 1)
            up_, turn = smooth(phase(t, 0.0, 0.45)), smooth(phase(t, 0.35, 0.95))
            follow = 0.5 * reach * smooth(phase(t, 0.05, 0.6))
            items = [place("JIG_B", tw["wb"], Xf())]
            for k, m in enumerate(mids):
                sfx = "" if k == 0 else "_%d" % (k + 1)
                pose = Xf.T(m[0], m[1], m[2] + top * up_) * Xf.Rx(math.pi * (1 - turn)) * Xf.T(0, 0, self.t / 2)
                items += [place("DUT" + sfx, wrl, pose * self.dut_xf()), place("JOINTS" + sfx, tw["joints"], pose)]
            s.add(self.png("lift2", i), self.cam(32 + 10 * smooth(t), zoom=zoom, rise=follow),
                  make=lambda prefix, it=items: (self.scene2(it), {}))
        return s

    # -- the fixture stage ---------------------------------------------------------
    def _fixture_ok(self) -> bool:
        return bool(self.fixture and self.paths.get("fixture") and os.path.exists(self.paths["fixture"]))

    def fixture_template(self) -> Template:
        if getattr(self, "_fx_tpl", None) is None:
            path = self.paths["fixture"]
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read().replace("${KIPRJMOD}", sexpr_path(os.path.dirname(os.path.abspath(path))))
            spans = list(footprint_spans(text))
            pogo = [ref for s_, e_, ref in spans if re.search(r'\(model\s+"[^"]*pogo', text[s_:e_])]
            # every board's nest (lowered by its travel when clamped) and clamp (swapped for one turned per frame)
            self._fx_nest = [ref for s_, e_, ref in spans if re.search(r'\(model\s+"[^"]*pcbtestkit-models/nest_(?!post_)', text[s_:e_])]
            self._fx_clamp = [ref for s_, e_, ref in spans if re.search(r'\(model\s+"[^"]*pcbtestkit-models/clamp_', text[s_:e_])]
            self._fx_pogo = pogo
            self._fx_tpl = Template(text, pogo + self._fx_nest + self._fx_clamp)
        return self._fx_tpl

    def nest(self) -> Optional[Dict[str, Any]]:
        """The boards' nest geometry (pcbtestkit.nest), or None for a fixture without nests."""
        if not hasattr(self, "_nest"):
            n = (self.fixture or {}).get("nest") or {}
            if n.get("enabled") and not n.get("local"):        # the fixture's JSON keeps only a summary
                from .nest import plan_nest
                n = plan_nest(self.design, self.plan)
            self._nest = n if n.get("enabled") and n.get("local") else None
        return self._nest

    def clamp_wrl(self, deg: float, ghost: bool = False) -> str:
        """A clamp (with its press plate) ``deg`` up, cached per 2.5 degrees."""
        from .nest import clamp_shapes
        key = int(round(deg / 2.5))
        path = self.scene_file("anim_clamp_%03d%s" % (key, "_ghost" if ghost else ""))
        if not os.path.exists(path):
            write_wrl(path, clamp_shapes(self.nest(), key * 2.5, ghost=ghost))
        return path

    def nest_items(self, deg: float, ghost: bool = False) -> List[list]:
        """Every site's clamp at ``deg`` (the fixture's own clamp models are hidden by nest_edits)."""
        if not self.nest() or self.nest().get("clamp") != "toggle":
            return []
        wrl = self.clamp_wrl(deg, ghost)
        return [model_footprint("CLAMP%d" % st["site"], self.bb.cx + st["offset"][0], self.bb.cy + st["offset"][1], wrl)
                for st in self.fixture.get("sites") or [{"site": 1, "offset": [0.0, 0.0]}]]

    def nest_edits(self, down: float) -> Dict[str, Tuple[float, bool]]:
        """Template edits: every nest ``down`` (0..1 of its travel) and the clamps hidden (nest_items draws them)."""
        self.fixture_template()
        nest = self.nest()
        if not nest:
            return {}
        e = {r: (-nest["heights"]["travel"] * down, False) for r in self._fx_nest}
        e.update({r: (0.0, True) for r in self._fx_clamp})
        return e

    def fixture_duts(self, wrl: str, lift: float, dx: float = 0.0) -> List[list]:
        clear = float(self.plan["pogo"].get("probe_clearance_mm", 6.0))
        from .testplan import fixture_side
        rotate = (0.0, 180.0, 0.0) if fixture_side(self.plan) == "top" else (0.0, 0.0, 0.0)
        out = []
        for st in self.fixture.get("sites", []) or [{"site": 1, "offset": [0.0, 0.0]}]:
            ddx, ddy = st["offset"]
            out.append(model_footprint("DUT%d" % st["site"], self.bb.cx + ddx + dx, self.bb.cy + ddy, wrl,
                                       offset=(0.0, 0.0, clear + self.t / 2 + lift), rotate=rotate))
        return out

    def shot_pogo(self) -> Optional[Shot]:
        if not self._fixture_ok():
            return None
        tpl = self.fixture_template()
        pins = list(self._fx_pogo)
        if not pins:
            return None
        s = Shot("pogo", self.fps, hold=0.6)
        n = self.n(min(3.5, 2.0 + 0.04 * len(pins)))
        hmax = 30.0
        span = min(0.5, max(0.15, 5.0 / len(pins)))
        order = sorted(pins)
        for i in range(n):
            t = i / float(n - 1)
            edits = {}
            for k, r in enumerate(order):
                p = stagger(k, len(order), phase(t, 0.0, 0.9), span)
                edits[r] = (hmax * drop(p), p <= 0)
            s.add(self.png("pogo", i), self.cam(18 + 12 * smooth(t), zoom=1.45, tilt=ISO + 6),
                  make=lambda prefix, e=edits: (tpl.text(e), {}))
        return s

    def test_events(self) -> List[Dict[str, Any]]:
        """The runner's batch flow as a timeline: what is tested on which board, with the nets that light up. While
        the boards are programmed, the programming nets of every board glow underneath the checks of each board."""
        plan = self.plan
        sites = [int(st["site"]) for st in (self.fixture or {}).get("sites") or []] or [1]
        main_gnd = plan.get("main_ground")
        by: Dict[str, List[Dict[str, Any]]] = {}
        for st in plan.get("sequence") or []:
            by.setdefault(st.get("phase") or "powered", []).append(st)

        def nets_of(sts) -> List[str]:
            out: List[str] = []
            for st in sts:
                if st.get("type") == "power" and st.get("action") != "off":
                    out += [(plan.get("supply") or {}).get("net") or ""]
                elif st.get("type") == "program":
                    out += [p["net"] for h in (plan.get("program") or {}).get("headers") or [] for p in h.get("pins") or []
                            if p.get("net")]
                elif st.get("type") == "bus":
                    out += list((st.get("signals") or {}).values())
                for c in st.get("checks") or []:
                    if c.get("net"):
                        out.append(c["net"])
            grounds = set(self.design.nets_of_kind("ground"))      # the reference, not what is tested
            return sorted({n for n in out if n and n not in grounds})

        def ids(sts) -> List[str]:
            return [st["id"] for st in sts]
        ev: List[Dict[str, Any]] = []
        for k in sites:
            sts = [st for st in by.get("unpowered") or [] if st.get("type") == "resistance"]
            if sts:
                ev.append({"phase": "unpowered", "sites": [k], "steps": ids(sts), "nets": nets_of(sts), "seconds": 0.7,
                           "label": "Board %d: short check, unpowered" % k})
        for k in sites:
            if by.get("power"):
                ev.append({"phase": "power", "sites": [k], "steps": ids(by["power"]), "nets": nets_of(by["power"]),
                           "seconds": 0.6, "label": "Board %d: power up, supply voltage and current" % k})
        prog = by.get("program") or []
        under = {"phase": "program", "sites": sites, "nets": nets_of(prog)} if prog else None
        during = by.get("during_program") or []
        if prog and not during:
            ev.append({"phase": "program", "sites": sites, "steps": ids(prog), "nets": nets_of(prog), "seconds": 2.4,
                       "label": "Programming all %d boards at the same time" % len(sites)})
        for k in sites:
            if during:
                ev.append({"phase": "during_program", "sites": [k], "steps": ids(during), "nets": nets_of(during),
                           "seconds": max(0.8, 2.4 / len(sites)), "under": under,
                           "label": ("Board %d: checks that need no firmware, while all boards are programmed" % k) if prog
                           else "Board %d: rail and signal levels" % k})
        for k in sites:
            sts = (by.get("after_program") or []) + (by.get("powered") or [])
            if sts:
                ev.append({"phase": "after_program" if prog else "powered", "sites": [k], "steps": ids(sts),
                           "nets": nets_of(sts), "seconds": 0.9,
                           "label": "Board %d: checks with the firmware running" % k if prog else "Board %d: checks" % k})
        return ev

    def shot_test(self) -> Optional[Shot]:
        """The boards on the fixture while the runner tests the batch: the copper of what is measured lights up,
        board by board, the programming nets of every board while they are programmed (meta: the timeline)."""
        if not self._fixture_ok():
            return None
        wrl = self.dut_wrl()
        if not wrl:
            return None
        events = self.test_events()
        if not events:
            return None
        from .testplan import fixture_side
        side = "bottom" if fixture_side(self.plan) == "top" else "top"
        rotate = (0.0, 180.0, 0.0) if side == "bottom" else (0.0, 0.0, 0.0)
        clear = float(self.plan["pogo"].get("probe_clearance_mm", 6.0))
        offsets = {int(st["site"]): st["offset"] for st in self.fixture.get("sites") or [{"site": 1, "offset": [0.0, 0.0]}]}
        cache: Dict[str, str] = {}

        def glow(nets, phase, level) -> str:
            key = "%s|%s|%.1f" % (",".join(nets), phase, level)
            if key not in cache:
                path = self.scene_file("anim_glow_%s" % hashlib.sha1(key.encode()).hexdigest()[:10])
                with open(path, "w", encoding="ascii", errors="replace") as fh:
                    fh.write(glow_wrl(self.b, nets, GLOW.get(phase, (1, 1, 1)), self.t, side, level, outline=True))
                cache[key] = path
            return cache[key]

        def glows(k, nets, phase, level, tag) -> list:
            ddx, ddy = offsets.get(k, [0.0, 0.0])
            return [model_footprint("GLOW_%s_%d" % (tag, k), self.bb.cx + ddx, self.bb.cy + ddy, glow(nets, phase, level),
                                    offset=(0.0, 0.0, clear + self.t / 2), rotate=rotate)]
        tpl = self.fixture_template()
        seated = self.fixture_duts(wrl, 0.0) + self.nest_items(0.0, ghost=True)
        nest_down = self.nest_edits(1.0) or None
        # kicad-cli's pan is in centimetres; about 0.013 of the fixture's width moves it a seventh of the frame left
        pan_x = -0.013 * float(((self.fixture or {}).get("outline") or {}).get("width") or 4.0 * self.bb.w)
        s = Shot("test", self.fps, hold=1.2)
        total = sum(self.n(e["seconds"]) for e in events)
        f = 0
        meta = []
        for e in events:
            n = self.n(e["seconds"])
            meta.append({"label": e["label"], "phase": e["phase"], "sites": e["sites"], "steps": e.get("steps", []),
                         "f0": f, "f1": f + n - 1, "under": bool(e.get("under"))})
            for i in range(n):
                lvl = round(0.75 + 0.25 * math.sin(math.pi * i / max(1, n - 1)), 1)
                items = list(seated)
                if e.get("under"):
                    for k in e["under"]["sites"]:
                        items += glows(k, e["under"]["nets"], "program", round(0.5 + 0.3 * lvl, 1), "P")
                for k in e["sites"]:
                    items += glows(k, e["nets"], e["phase"], lvl, "E")
                g = (f + i) / float(max(1, total - 1))
                cam = self.cam(22 + 26 * smooth(g), zoom=0.95, tilt=ISO - 14)
                cam["pan"] = "%.3f,0,0" % pan_x          # the runner's output covers the right of the frame
                s.add(self.png("test", f + i), cam, make=lambda prefix, it=items: (tpl.text(nest_down, it), {}))
            f += n
        s.meta = {"events": meta, "sites": len(offsets)}
        return s

    def shot_press(self, seconds: float = 3.6) -> Optional[Shot]:
        if not self._fixture_ok():
            return None
        wrl = self.dut_wrl()
        if not wrl:
            return None
        tpl = self.fixture_template()
        if self.nest():
            return self.shot_press_nest(tpl, wrl)
        s = Shot("press", self.fps, hold=1.0)
        n = self.n(seconds)
        lift0 = max(18.0, 0.15 * self.big)
        dx0 = -(self.bb.w + 40.0)
        for i in range(n):
            t = i / float(n - 1)
            a, b = ease_out(phase(t, 0.0, 0.5)), smooth(phase(t, 0.55, 0.95))
            items = self.fixture_duts(wrl, lift0 * (1 - b), dx0 * (1 - a))
            s.add(self.png("press", i), self.cam(30 - 8 * smooth(t), zoom=0.8),
                  make=lambda prefix, it=items: (tpl.text(None, it), {}))
        return s


    def shot_press_nest(self, tpl: Template, wrl: str, seconds: float = 6.0) -> Shot:
        """Every board into its nest: lowered onto the rails' lead-in, slid back to the stop (or dropped straight
        in), then its clamp closes and pushes board and nest down onto the pogo pins."""
        nest = self.nest()
        H, L = nest["heights"], nest["local"]
        (sx, sy) = nest["frame"]["s"]
        slide = nest.get("style") == "slide"
        lead = float(L["lead"]) if slide else 0.0
        travel = float(H["travel"])
        clear = float(self.plan["pogo"].get("probe_clearance_mm", 6.0))
        from .testplan import fixture_side
        rotate = (0.0, 180.0, 0.0) if fixture_side(self.plan) == "top" else (0.0, 0.0, 0.0)
        sites = self.fixture.get("sites") or [{"site": 1, "offset": [0.0, 0.0]}]
        high = max(25.0, min(60.0, 0.25 * self.big))
        s = Shot("press", self.fps, hold=1.2)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            items = []
            for k, st in enumerate(sites):              # the boards one after the other, a little apart
                d = 0.12 * k / max(1, len(sites) - 1) if len(sites) > 1 else 0.0
                a = smooth(phase(t, 0.0 + d, 0.24 + d))           # down onto the lead-in
                b = smooth(phase(t, 0.26 + d, 0.46 + d))          # slide back to the stop
                back = lead * (1.0 - b)
                ddx, ddy = st["offset"]
                items.append(model_footprint("DUT%d" % st["site"], self.bb.cx + ddx - back * sx, self.bb.cy + ddy - back * sy,
                                             wrl, offset=(0.0, 0.0, clear + self.t / 2 + travel + high * (1.0 - a)),
                                             rotate=rotate))
            c = smooth(phase(t, 0.62, 0.9))                        # the clamps close...
            down = smooth(phase(t, 0.82, 0.9))                     # ...and push board and nest down
            if down > 0:                                           # the boards follow the nest down
                items = []
                for st in sites:
                    ddx, ddy = st["offset"]
                    items.append(model_footprint("DUT%d" % st["site"], self.bb.cx + ddx, self.bb.cy + ddy, wrl,
                                                 offset=(0.0, 0.0, clear + self.t / 2 + travel * (1.0 - down)), rotate=rotate))
            items += self.nest_items(95.0 * (1.0 - c))
            edits = self.nest_edits(down)
            s.add(self.png("press", i), self.cam(30 - 10 * smooth(t), zoom=0.6, rise=22.0 * (1.0 - 0.6 * c)),
                  make=lambda prefix, it=items, e=edits: (tpl.text(e, it), {}))
        s.meta = {"nest": nest.get("style"), "entry": nest.get("entry"), "clamp": nest.get("clamp"), "sites": len(sites)}
        return s


ANIM_REV = 9               # bumped when the shots change: frames kept from an older run are rendered again
SHOTS = ("orbit", "paste", "drop", "place", "reflow", "print", "load", "slide", "lift", "pogo", "press", "test")      # single jig
SHOTS_TWO_JIG = ("orbit", "paste", "drop", "place", "reflow", "print2", "place2", "cover", "flip", "unload", "solder", "lift2",
                 "pogo", "press", "test")
JIG_SHOTS = ("print", "load", "slide", "lift")                    # a later jig set (named <shot>_<side>)
JIG_SHOTS_TWO_JIG = ("print2", "place2", "cover", "flip", "unload", "solder", "lift2")


def build_shots(design, plan, fixture, jig, paths, visuals_dir: str, fps: float = 30.0, size=(1280, 720),
                quality: str = "standard", workers: int = 0, only: Optional[Sequence[str]] = None,
                progress: Optional[Callable[[int, int], None]] = None, resume: bool = False,
                cancel: Optional[Any] = None) -> Dict[str, Any]:
    """Render every shot that applies to this board into <visuals_dir>/scenes/anim.

    The first hand-solder pass's jig set gets the plain shot names; every later pass (hand-soldered parts on the
    other side) gets the jig shots again as <shot>_<side>, e.g. "place2_bottom".
    Returns {"shots": {name: {"images", "fps", "hold", "meta"}}, "stats", "log"}.
    """
    rc = render_choice(getattr(design, "cfg", None))
    rd = Renderer(visuals_dir, size[0], size[1], quality=quality, renderer=rc["renderer"])
    res: Dict[str, Any] = {"shots": {}, "log": rd.log, "stats": {}}
    if not rd.available:
        rd.log.append("animation: kicad-cli not found")
        return res
    anim_dir = os.path.join(rd.scene_dir, "anim")
    st = Stage(design, plan, fixture, jig, paths, rd, anim_dir, fps, size, quality)
    two = str((jig or {}).get("workflow", "")) == "two_jig" and st.two_ok()
    names = list(only or (SHOTS_TWO_JIG if two else SHOTS))
    if two and only is None and st.hinged():           # E4: fold and latch instead of cover, swing instead of unload
        names = [{"cover": "fold", "unload": "swing"}.get(n, n) for n in names]
        names.insert(names.index("fold") + 1, "latch")
    if only is None and st.clay_on():                  # E3: the clay after the jigs close, before the flip
        anchor = "latch" if "latch" in names else ("fold" if "fold" in names else ("cover" if "cover" in names else None))
        if anchor:
            names.insert(names.index(anchor) + 1, "clay_hold")
        if "place2" in names:
            names.insert(names.index("place2") + 1, "clay_place")
    todo = [(st, name, name) for name in names]
    stages = [st]
    for p, ej in later_jig_sets(jig):
        key = p["jig"]
        ep = dict(paths, jig_stl=paths.get("jig_%s_stl" % key), jig_place_stl=paths.get("jig_%s_place_stl" % key))
        est = Stage(design, plan, fixture, ej, ep, rd, anim_dir, fps, size, quality, tag="_" + p["side"],
                    later=later_parts(jig, key))
        stages.append(est)
        etwo = str(ej.get("workflow", "")) == "two_jig" and est.two_ok()
        for name in (JIG_SHOTS_TWO_JIG if etwo else JIG_SHOTS):
            if only is None or name + est.tag in only:
                todo.append((est, name, name + est.tag))
    shots: List[Shot] = []
    for stage, name, key in todo:
        try:
            sh = getattr(stage, "shot_" + name)()
        except Exception as exc:  # one broken shot must not cost the whole video
            stage.log.append("animation: shot %s skipped (%r)" % (key, exc))
            sh = None
        if sh is not None and sh.jobs:
            sh.name = key
            shots.append(sh)
    try:
        res["stats"] = render_shots(shots, rd, workers, progress, resume=resume, cancel=cancel)
    finally:
        rd.close()
    bpath = getattr(getattr(design, "board", None), "path", None)
    if bpath and only is None and res["stats"].get("frames"):
        from . import rendertime
        rendertime.remember_frames(bpath, "explainer", int(res["stats"]["frames"]), fps)
    for sh in shots:
        if sh.files:
            res["shots"][sh.name] = {"images": sh.files, "fps": sh.fps, "hold": sh.hold, "meta": sh.meta}
    res["log"] = rd.log + [line for stage in stages for line in stage.log]
    return res
