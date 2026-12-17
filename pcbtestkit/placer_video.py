"""How the drop-in placer works, rendered from its own printed parts (E10, the seventh request).

``<board>-placer.mp4`` explains every top-side placer of a board (the magazine placer of the SMD pass, the slot tray
of a through-hole pass). The placer is built from the same plan its STL files are written from, so the video shows
exactly what is printed, and animated in four scenes per placer:

1. **Its parts**: the slide block comes down onto the board (magazine) or the nest (tray), then the shuttle or the
   gate slides in, the magazine plate or tray goes on, and the parts are loaded.
2. **Cut-aways**, close up, the cut faces drawn lighter so chutes, pockets and channels show as openings. Magazine:
   through one magazine and its chute (press: the bottom part rides in its pocket along its rail and falls down its
   chute onto its pads), through the spring channel (the shuttle's tongue squeezes the spring, which pushes it
   back), and the refill (the next part drops into the empty pocket). Tray: the gate slides, the part falls
   through it and down its chute.
3. **The whole placer**: one press (or pull; one step at a time for a sequential gate), then it is lifted off and
   every part is on its pads. (Opaque: a see-through block hides the chutes behind the shuttle and renders about ten
   times slower; the cut-aways show the inside.)
4. **The next board** (magazine, a batch): the placer goes onto the next board and is pressed again.

Frames are rendered with kicad-cli like the explainer's (``visuals/scenes/placer``; kept and reused while the board,
the placers and the video settings are unchanged); the captions are drawn by ``video_frames`` and the clips joined
with ffmpeg (:func:`pcbtestkit.video.finish_video`). Without ffmpeg or wxPython the frames are kept and the folder
says how to finish the video, as for the explainer.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import kicad_writer as W
from .animate import ISO, Shot, Stage, clamp, ease_out, phase, render_shots, smooth, stagger
from .kicad_cli import sexpr_path
from .layered import Layered
from .sexpr import dumps
from .visuals import Renderer, model_footprint, scene_model

Q = 100
PLACER_REV = 5            # bumped when the shots change: kept frames are rendered again
BLOCK = (0.95, 0.55, 0.12)
SHUTTLE = (0.16, 0.50, 0.88)
PLATE = (0.80, 0.82, 0.86)
TRAY = (0.80, 0.82, 0.86)
GATE = (0.16, 0.50, 0.88)
NEST = (0.32, 0.33, 0.36)
SPRING = (0.78, 0.78, 0.80)
ARROW = (0.86, 0.16, 0.12)
PASTE = (0.40, 0.41, 0.44)     # matte grey: darker than the silver pads
STENCIL = (0.45, 0.66, 0.86)
CARD = (0.20, 0.21, 0.24)
STRIP = (0.95, 0.80, 0.10)
GHOST = 0.62              # transparency of the see-through block and plate
CUT_TINT = 0.55           # cut faces are this much lighter: chutes and pockets show as openings in them
K_ZOOM = 1.23             # kicad-cli shows about K_ZOOM * plate / zoom millimetres across (measured)
STACK_SHOWN = 8           # parts drawn per magazine (the tube is as tall as the whole batch's stack)


def _q(mm: float) -> int:
    return int(math.ceil(mm * Q - 1e-9))


def _mesh(L: Layered) -> Tuple[list, list]:
    idx: Dict[Tuple[float, float, float], int] = {}
    vs: List[Tuple[float, float, float]] = []
    fs = []
    for tri in L.mesh(0):
        f = []
        for q in tri:
            k = (round(q[0], 4), round(q[1], 4), round(q[2], 4))
            if k not in idx:
                idx[k] = len(vs)
                vs.append(k)
            f.append(idx[k])
        fs.append(tuple(f))
    return vs, fs


def _tint(col: Tuple[float, ...]) -> Tuple[float, ...]:
    return tuple(c + (1.0 - c) * CUT_TINT for c in col[:3]) + tuple(col[3:])


def _shapes(L: Layered, col: Tuple[float, ...], j_cut: Optional[int] = None, dj: int = 0) -> List[Tuple]:
    """The body's mesh as shapes: the faces lying in the cut plane (grid y = j_cut - dj) in a lighter colour."""
    vs, fs = _mesh(L)
    if j_cut is None:
        return [(vs, fs, col)]
    y = round((j_cut - dj) * L.res, 4)
    cut = [f for f in fs if all(vs[i][1] == y for i in f)]
    if not cut:
        return [(vs, fs, col)]
    rest = [f for f in fs if not all(vs[i][1] == y for i in f)]
    return [(vs, rest, col), (vs, cut, _tint(col))]


def _cut(L: Layered, j_cut: Optional[int], dj: int = 0) -> Layered:
    """A copy without the rows in front of the cut (grid rows j + dj < j_cut: the camera's side)."""
    if j_cut is None:
        return L
    C = Layered(L.nx, L.ny, L.res, L.materials)
    C.cols = [([[] for _ in range(L.nx)] if j + dj < j_cut else row) for j, row in enumerate(L.cols)]
    return C


def _hm_shapes(H: List[List[int]], res: float, z0: int, col: Tuple[float, ...], j_cut: Optional[int] = None,
               dj: int = 0) -> List[Tuple]:
    """A heightmap body (a gate, a tray, a nest: material from z0 up by H) with the light render mesh, cut in front
    of grid row j_cut - dj; the faces in the cut plane in a lighter colour."""
    from .jig import render_mesh
    if j_cut is not None:
        k = max(0, j_cut - dj)
        H = [([0] * len(row) if j < k else row) for j, row in enumerate(H)]
    ny, nx = len(H), len(H[0]) if H else 0
    vs, fs = render_mesh(H, nx, ny, res)
    fs = [f for f in fs if any(vs[i][2] > 1e-9 for i in f)]   # no floor where a cell is empty: holes stay open
    dz = z0 / float(Q)
    vs = [(x, y, z + dz) for x, y, z in vs]
    if j_cut is None:
        return [(vs, fs, col)]
    y = round((j_cut - dj) * res, 4)
    cut = [f for f in fs if all(round(vs[i][1], 4) == y for i in f)]
    rest = [f for f in fs if not all(round(vs[i][1], 4) == y for i in f)]
    return [(vs, rest, col)] + ([(vs, cut, _tint(col))] if cut else [])


def _helix(x0: float, x1: float, y: float, z: float, r: float, turns: int = 9, wire: float = 0.35,
           seg: int = 14, sides: int = 6) -> Tuple[list, list]:
    """A compression spring along X from x0 to x1 (axis at y, z; mesh coordinates in mm)."""
    pts = []
    n = turns * seg
    for k in range(n + 1):
        a = 2 * math.pi * k / seg
        pts.append((x0 + (x1 - x0) * k / float(n), y + r * math.cos(a), z + r * math.sin(a)))
    vs: List[Tuple[float, float, float]] = []
    fs = []
    for k, (px, py, pz) in enumerate(pts):
        a = 2 * math.pi * k / seg
        # the wire's cross-section in the plane of the axis and the radius
        nx_, ny_, nz_ = 0.0, math.cos(a), math.sin(a)
        for s in range(sides):
            b = 2 * math.pi * s / sides
            cx, cy = math.cos(b) * wire, math.sin(b) * wire
            vs.append((px + cy, py + ny_ * cx, pz + nz_ * cx))
    for k in range(n):
        for s in range(sides):
            a0, a1 = k * sides + s, k * sides + (s + 1) % sides
            fs.append((a0, a1, a1 + sides, a0 + sides))
    return vs, fs


def _bar(a: Tuple[float, float, float], b: Tuple[float, float, float], w: float, t: float) -> Tuple[list, list]:
    """A bar of cross-section w x t from point a to point b (the clearing strip, segment by segment)."""
    d = [b[k] - a[k] for k in range(3)]
    n = math.sqrt(sum(x * x for x in d)) or 1e-9
    d = [x / n for x in d]
    ref = (0.0, 1.0, 0.0) if abs(d[1]) < 0.9 else (1.0, 0.0, 0.0)
    u = [d[1] * ref[2] - d[2] * ref[1], d[2] * ref[0] - d[0] * ref[2], d[0] * ref[1] - d[1] * ref[0]]
    un = math.sqrt(sum(x * x for x in u)) or 1e-9
    u = [x / un for x in u]
    v = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0]]
    vs = []
    for P in (a, b):
        for su, sv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            vs.append(tuple(P[k] + su * u[k] * w / 2.0 + sv * v[k] * t / 2.0 for k in range(3)))
    fs = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return vs, fs


def _boxes(boxes: Sequence[Tuple[float, ...]]) -> Tuple[list, list]:
    """Axis-aligned boxes (x0, y0, z0, x1, y1, z1) as one mesh."""
    vs: List[Tuple[float, float, float]] = []
    fs: List[Tuple[int, ...]] = []
    for x0, y0, z0, x1, y1, z1 in boxes:
        b = len(vs)
        vs += [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1),
               (x0, y1, z1)]
        fs += [tuple(i + b for i in f) for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6),
                                                 (3, 0, 4, 7))]
    return vs, fs


def _arrow(axis: str = "x", L: float = 26.0, r: float = 1.6, R: float = 4.2, hl: float = 8.0,
           n: int = 18) -> Tuple[list, list]:
    """A red arrow with its tip at the origin, pointing along +X (or +Y): the hand that presses or pulls."""
    ang = [2 * math.pi * k / n for k in range(n)]

    def ring(x: float, rad: float) -> List[Tuple[float, float, float]]:
        return [(x, rad * math.cos(a), rad * math.sin(a)) for a in ang]
    vs = ring(-L, r) + ring(-hl, r) + ring(-hl, R) + [(0.0, 0.0, 0.0), (-L, 0.0, 0.0)]
    tip, back = 3 * n, 3 * n + 1
    fs: List[Tuple[int, ...]] = []
    for k in range(n):
        k1 = (k + 1) % n
        fs.append((k, k1, n + k1, n + k))                    # the shaft
        fs.append((n + k, n + k1, 2 * n + k1, 2 * n + k))    # the step out to the head
        fs.append((2 * n + k, 2 * n + k1, tip))              # the head
        fs.append((back, k1, k))                             # the back
    if axis == "y":
        vs = [(b, a, c) for a, b, c in vs]
    return vs, fs


class Rig:
    """One placer's printed parts as meshes, and where everything is at any moment of its motion.

    Physical frame: board coordinates in X/Y (KiCad, y down), z above the board's face. The plan's grid is y_up
    (row j at board y = ay1 - j * res), so a mesh made from it, placed as a footprint at board (ax0, ay1), lands
    where the plan put it."""

    def __init__(self, stage: Stage, plan: Dict[str, Any], info: Dict[str, Any]):
        self.st, self.plan, self.info = stage, plan, info
        g = plan["grid"]
        self.res, self.ax0, self.ay1 = float(g["res"]), float(g["ax0"]), float(g["ay1"])
        self.nx, self.ny = int(g["nx"]), int(g["ny"])
        self.zt = float(plan["zt_mm"])
        self.zmin = float(g.get("zmin_q") or 0) / Q
        self.parts = list(plan["parts"])
        self.by = {p.ref: p for p in self.parts}
        self.mag = bool(plan.get("magazine"))
        self.kind, self.side = plan["kind"], plan["side"]
        self.scene_dir = os.path.join(stage.rd.scene_dir, "placer")
        os.makedirs(self.scene_dir, exist_ok=True)
        self._wrl: Dict[str, str] = {}
        self._lock = threading.Lock()       # frames are made by several render threads at once
        self._fp = {fp.ref: fp for fp in stage.b.footprints if fp.ref}
        self.offsets = [tuple(o) for o in (info.get("boards") or [(0.0, 0.0)])]
        self.name = "%s_%s" % (self.kind, self.side)

    # -- geometry ----------------------------------------------------------------------------------------------
    def body(self, key: str, make: Callable[[], List[Tuple]]) -> str:
        """A body's VRML (mesh coordinates in mm; ``make`` returns its shapes), written once per content."""
        with self._lock:
            if key not in self._wrl:
                self._wrl[key] = scene_model(self.scene_dir, "%s_%s" % (self.name, key), make())
            return self._wrl[key]

    def block_wrl(self, j_cut: Optional[int], ghost: bool) -> str:
        """The slide block: cut, every chute and funnel; whole and opaque, only its outside (its top surface and
        walls: a fraction of the faces, so a frame loads and renders many times faster)."""
        col = BLOCK + ((GHOST,) if ghost else ())
        L = self.plan["layered"]
        if j_cut is None and not ghost:
            return self.body("block_outside", lambda: _hm_shapes(L.heightmap(), self.res, 0, col))
        return self.body("block_%s_%s" % (j_cut, ghost), lambda: _shapes(_cut(L, j_cut), col, j_cut))

    def item(self, name: str, wrl: str, x_mm: float, y_mm: float, z_phys: float, zc: float) -> list:
        """A body whose mesh origin goes to plan grid (x_mm, y_mm) (y_up) with mesh z 0 at physical height z_phys."""
        return model_footprint(name, self.ax0 + x_mm, self.ay1 - y_mm, wrl, offset=(0.0, 0.0, z_phys - zc))

    def arrow_item(self, axis: str, x_mm: float, y_mm: float, z_phys: float, zc: float) -> list:
        """The arrow with its tip at plan grid (x_mm, y_mm) (y_up), height z_phys, pointing along +X or +Y."""
        wrl = self.body("arrow_%s" % axis, lambda: [_arrow(axis) + (ARROW,)])
        k = max(1.0, max(self.nx, self.ny) * self.res / 120.0)     # as big next to a big placer
        return model_footprint("ARROW", self.ax0 + x_mm, self.ay1 - y_mm, wrl, offset=(0.0, 0.0, z_phys - zc),
                               scale=(k, k, k))

    def block_items(self, zc: float, j_cut: Optional[int] = None, ghost: bool = False, lift: float = 0.0,
                    dx: float = 0.0, dy: float = 0.0) -> List[list]:
        return [self.item("BLOCK", self.block_wrl(j_cut, ghost), dx, -dy, self.zmin - self.zt + lift, zc)]

    def part_items(self, ref: str, dx: float, dy: float, dz: float, zc: float, tag: str) -> List[list]:
        """The part's own 3D models, as on the board, moved by (dx, dy) board mm and lifted dz."""
        fp = self._fp.get(ref)
        if fp is None:
            return []
        out = []
        for k, m in enumerate(fp.models):
            if m.hide:
                continue
            path = m.path.replace("${KIPRJMOD}", sexpr_path(self.st.proj))
            out.append(model_footprint("P%s_%s_%d" % (tag, ref, k), fp.x + dx, fp.y + dy, path,
                                       offset=(m.offset[0], m.offset[1], m.offset[2] + dz - zc), rotate=m.rotate,
                                       angle=fp.angle, scale=m.scale))
        return out

    def without(self) -> List[str]:
        """The parts not on the board while this placer is used: the slid ones and those of later passes; with the
        paste printed here, the pass's hand-placed parts too (they go on after the paste, by hand)."""
        out = set(self.info.get("without") or [])
        if self.info.get("paste"):
            out |= set(self.info.get("pass_parts") or [])
        return sorted(out)

    def dut_items(self, zc: float, boards: Sequence[int] = (0,), paste: float = 1.0) -> List[list]:
        """The boards (without this pass's parts), the paste on their pads (``paste`` 0..1: the share printed so
        far, from the near edge back) and the nest they lie in."""
        out = self.ground_items(zc)
        wrl = self.st.dut_wrl(self.without())
        bb = self.st.bb
        boards = [b for b in boards if b < len(self.offsets)]
        if wrl:
            out += [model_footprint("DUT%d" % b, bb.cx + self.offsets[b][0], bb.cy + self.offsets[b][1], wrl,
                                    offset=(0.0, 0.0, -self.st.t / 2 - zc)) for b in boards]
        if self.info.get("paste") and paste > 0:
            pw = self.paste_wrl(paste)
            if pw:
                out += [model_footprint("PASTE%d" % b, bb.cx + self.offsets[b][0], bb.cy + self.offsets[b][1], pw,
                                        offset=(0.0, 0.0, -zc)) for b in boards]
        return out

    def ground_items(self, zc: float) -> List[list]:
        """The nest the boards lie in (it stays): the paste-print nest under a magazine placer."""
        ng = self.info.get("nest")
        if not ng or not ng.get("H") or len(ng["H"]) < 2:
            return []
        wrl = self.body("nest_ground", lambda: _hm_shapes(ng["H"], float(ng["res"]), 0, NEST))
        return [model_footprint("NEST", float(ng["ax0"]), float(ng["ay1"]), wrl,
                                offset=(0.0, 0.0, -(float(ng.get("rest") or 0.0) + self.st.t) - zc))]

    def openings(self) -> List[Dict[str, Any]]:
        """The paste openings of this pass on board 0, near edge (largest y) first."""
        if "_open" not in self.__dict__:
            from . import stencil as STN
            from .sides import view
            ops = STN.openings(view(self.st.design, self.side), self.info.get("pass_parts") or None)
            self._open = sorted(ops, key=lambda o: -o["y"])
        return self._open

    def paste_wrl(self, share: float) -> Optional[str]:
        """The paste deposits (the stencil's thickness, the opening's shape) on the first ``share`` of the pads."""
        ops = self.openings()
        k = int(math.ceil(len(ops) * min(1.0, share)))
        if not k:
            return None
        bb = self.st.bb
        hgt = float((self.st.design.cfg.get("assembly") or {}).get("stencil_print_mm", 0.2) or 0.2) * 0.75

        def make():
            vs: List[Tuple[float, float, float]] = []
            fs: List[Tuple[int, ...]] = []
            for o in ops[:k]:
                a = math.radians(float(o["angle"] or 0.0))
                cs, sn = math.cos(a), math.sin(a)
                corners = []
                for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    du, dv = u * o["w"] / 2.0, v * o["h"] / 2.0
                    x, y = o["x"] + du * cs - dv * sn, o["y"] + du * sn + dv * cs
                    corners.append((x - bb.cx, -(y - bb.cy)))
                b = len(vs)
                vs += [(x, y, 0.0) for x, y in corners] + [(x, y, hgt) for x, y in corners]
                fs += [tuple(i + b for i in f) for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
                                                         (2, 3, 7, 6), (3, 0, 4, 7))]
            return [(vs, fs, PASTE)]
        return self.body("paste_%d" % k, make)

    # -- framing -----------------------------------------------------------------------------------------------
    def scene(self, target: Tuple[float, float], plate: float, items: Sequence[list]) -> str:
        """The scene board: a small plate at ``target`` (hidden by the caller) that kicad-cli centres the view on."""
        key = (round(target[0], 3), round(target[1], 3), round(plate, 3))
        cache = self.__dict__.setdefault("_heads", {})
        with self._lock:
            if key not in cache:
                x, y = target
                text = W.board([], [W.gr_rect(x - plate / 2, y - plate / 2, x + plate / 2, y + plate / 2)],
                               thickness=0.2)
                end = text.rstrip().rfind(")")
                cache[key] = (text[:end], text[end:])
            head, close = cache[key]
        return head + "".join("\t" + dumps(it, 1).lstrip() + "\n" for it in items) + close

    def whole_view(self) -> Tuple[Tuple[float, float], float, float]:
        """(target, plate, zc) for a view of the whole board: the plate under the board, hidden by it."""
        bb = self.st.bb
        s = max(1.0, min(bb.w, bb.h) - 2.0)
        return (bb.cx, bb.cy), s, -(self.st.t + 0.3)

    def end_width(self) -> float:
        """How wide the view is once the placer has left: the board."""
        return self.st.bb.w * 1.5

    def zoom_for(self, plate: float, width_mm: float) -> float:
        return K_ZOOM * plate / max(1.0, width_mm)

    def hidden_spot(self, i0: float, j_lo: int, z_phys: float, size_c: int = 4,
                    span: Tuple[float, float] = (-0.3, 0.4)) -> Optional[Tuple[float, float]]:
        """A spot in the slide block's solid, behind the cut (rows >= j_lo), near column i0, solid from z_phys +
        span[0] to z_phys + span[1]: the close-up's plate goes there (board coordinates of its centre)."""
        L = self.plan["layered"]
        zq = int(round((z_phys + self.zt - self.zmin) * Q))
        lo, hi = zq + int(round(min(-0.3, span[0]) * Q)), zq + int(round(max(0.4, span[1]) * Q))
        reach = int(25 / self.res)
        cands = sorted(((j - j_lo) + abs(i - i0), i, j) for j in range(j_lo + 2, min(self.ny - size_c, j_lo + reach))
                       for i in range(max(0, int(i0) - reach), min(self.nx - size_c, int(i0) + reach)))

        def solid(i: int, j: int) -> bool:
            return all(any(a <= lo and b >= hi for a, b, _m in L.cols[jj][ii])
                       for jj in range(j, j + size_c) for ii in range(i, i + size_c))
        for _d, i, j in cands:
            if solid(i, j):
                return self.ax0 + (i + size_c / 2.0) * self.res, self.ay1 - (j + size_c / 2.0) * self.res
        return None

    # -- the falling part ---------------------------------------------------------------------------------------
    def fall(self, p, z0: float, w: float) -> Tuple[float, float, float]:
        """Where part p is (dx, dy board mm from its spot, dz) after a fraction w of its fall from its slot (or
        tube) at height z0: straight down, or down to its ray, along it to the funnel and down."""
        sx, sy = p.slot_di * self.res, -p.slot_dj * self.res
        zf = float(p.zf) - self.zt
        if p.layout == "vertical" or (abs(sx) < 1e-9 and abs(sy) < 1e-9):
            pts = [(sx, sy, z0), (0.0, 0.0, 0.0)]
        else:
            z_end = min(z0, float(self.plan["ztop_mm"]) - p.h - 1.0)
            pts = [(sx, sy, z0), (sx, sy, z_end), (0.0, 0.0, zf), (0.0, 0.0, 0.0)]
        segs = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
        total = sum(segs) or 1.0
        s = total * clamp(w) ** 1.6                     # it speeds up as it goes
        for (a, b), L in zip(zip(pts, pts[1:]), segs):
            if s <= L or L == segs[-1]:
                f = min(1.0, s / L) if L > 0 else 1.0
                return tuple(a[k] + (b[k] - a[k]) * f for k in range(3))
            s -= L
        return pts[-1]

    def path(self, p, z0: float) -> List[Tuple[float, float, float]]:
        """The part's way down (dx, dy board mm from its spot, z): from its mouth to its pads."""
        sx, sy = p.slot_di * self.res, -p.slot_dj * self.res
        if p.layout == "vertical" or (abs(sx) < 1e-9 and abs(sy) < 1e-9):
            return [(sx, sy, z0), (0.0, 0.0, 0.0)]
        z_end = min(z0, float(self.plan["ztop_mm"]) - p.h - 1.0)
        return [(sx, sy, z0), (sx, sy, z_end), (0.0, 0.0, float(p.zf) - self.zt), (0.0, 0.0, 0.0)]

    @staticmethod
    def along(pts: Sequence[Tuple[float, float, float]], f: float) -> Tuple[Tuple[float, float, float], int]:
        """The point a share f of the way along a polyline, and the segment it is on."""
        segs = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
        s_ = sum(segs) * clamp(f)
        for k, L in enumerate(segs):
            if s_ <= L or k == len(segs) - 1:
                g = min(1.0, s_ / L) if L > 0 else 1.0
                a, b = pts[k], pts[k + 1]
                return tuple(a[q] + (b[q] - a[q]) * g for q in range(3)), k
            s_ -= L
        return pts[-1], len(segs) - 1

    def strip_items(self, p, z0: float, up: float, zc: float, prefix: str, files: Dict[str, str], lift: float = 0.0,
                    out_mm: float = 22.0) -> List[list]:
        """The clearing strip pushed up part p's chute from its funnel's exit: ``up`` 0..1 the share of the way up
        to its mouth; below 0, still ``-up`` x out_mm under the exit. The placer is lifted by ``lift``."""
        co = self.plan.get("clean_out") or {}
        w, t = (co.get("rod_mm") or [1.6, 0.8])[:2]
        rp = [(x, y, z + lift) for x, y, z in reversed(self.path(p, z0))]
        ex = rp[0]
        if up <= 0:
            tip = (ex[0], ex[1], ex[2] + up * out_mm)
            chain = [tip, (ex[0], ex[1], tip[2] - out_mm)]
        else:
            q, k = self.along(rp, up)
            chain = [q] + list(reversed(rp[:k + 1])) + [(ex[0], ex[1], ex[2] - out_mm)]
        vs: List[Tuple[float, float, float]] = []
        fs: List[Tuple[int, ...]] = []
        for a_, b_ in zip(chain, chain[1:]):
            av, bv = (a_[0], -a_[1], a_[2]), (b_[0], -b_[1], b_[2])     # board mm -> model (y up)
            if math.dist(av, bv) < 1e-6:
                continue
            v_, f_ = _bar(av, bv, float(w), float(t))
            base = len(vs)
            vs += v_
            fs += [tuple(i + base for i in f) for f in f_]
        bot = chain[-1]
        pv, pf = _boxes([(bot[0] - 6.0, -bot[1] - 1.5, bot[2] - 14.0, bot[0] + 6.0, -bot[1] + 1.5, bot[2])])
        base = len(vs)
        vs += pv
        fs += [tuple(i + base for i in f) for f in pf]
        from .visuals import wrl_text
        path = "%s_strip.wrl" % prefix
        files[path] = wrl_text([(vs, fs, STRIP)])
        return [model_footprint("STRIP", p.cx, p.cy, path, offset=(0.0, 0.0, -zc))]

    def pick(self) -> Any:
        """The part the cut-away shows: one whose path runs along X in one row (the cut plane holds all of it),
        the biggest such."""
        rows = [p for p in self.parts if p.slot_dj == 0] or self.parts
        return max(rows, key=lambda p: (p.layout == "vertical", p.size))


class MagazineRig(Rig):
    """The magazine placer: block on the board, shuttle (pressed by ``s`` mm), magazine plate with stacks."""

    def __init__(self, stage: Stage, plan: Dict[str, Any], info: Dict[str, Any]):
        super().__init__(stage, plan, info)
        sh = plan["shuttle"]
        self.x0c, self.top_q = int(sh["x0_cells"]), int(sh["top_q"])
        self.d = int(plan["travel_cells"])
        self.travel = self.d * self.res
        self.depth = {m["ref"]: int(m["depth"]) for m in plan["magazine"]["magazines"]}
        self.spring = plan.get("spring_box") or {}

    def push_item(self, s: float, gap: float, zc: float, lift: float = 0.0, dx: float = 0.0, dy: float = 0.0) -> list:
        """The arrow pressing the shuttle's button (its left end), ``gap`` mm short of it."""
        sh = self.plan["shuttle"]
        z = (self.top_q - _q(3.0) / 2.0) / float(Q) - self.zt + lift
        return self.arrow_item("x", self.x0c * self.res + s - gap + dx, len(sh["H"]) * self.res / 2.0 - dy, z, zc)

    def rail(self, p) -> float:
        """The height (above the board's face) the part rests at in its pocket."""
        return (self.top_q - _q(p.t_pocket)) / float(Q) - self.zt

    def shuttle_wrl(self, j_cut: Optional[int], ghost: bool) -> str:
        def make():
            H = self.plan["shuttle"]["H"][::-1]       # back from the print orientation (mirrored in Y)
            L = Layered(len(H[0]), len(H), self.res, ["x"])
            for j, row in enumerate(H):
                if j_cut is not None and j < j_cut:
                    continue
                for i, th in enumerate(row):
                    if th > 0:
                        L.cols[j][i] = [(self.top_q - th, self.top_q, 0)]
            return _shapes(L, SHUTTLE + ((0.3,) if ghost else ()), j_cut)
        return self.body("shuttle_%s_%s" % (j_cut, ghost), make)

    def plate_wrl(self, j_cut: Optional[int], ghost: bool) -> str:
        pl = self.plan["plate"]
        col = PLATE + ((GHOST,) if ghost else ())
        if j_cut is None and not ghost and pl.get("H"):
            return self.body("plate_outside", lambda: _hm_shapes(pl["H"], self.res, 0, col))
        return self.body("plate_%s_%s" % (j_cut, ghost), lambda: _shapes(_cut(pl["layered"], j_cut), col, j_cut))

    def spring_item(self, s: float, zc: float, j_cut: Optional[int], lift: float, dx: float, dy: float,
                    prefix: str, files: Dict[str, str]) -> List[list]:
        sb = self.spring
        if not sb or (j_cut is not None and sb["j1"] <= j_cut):
            return []
        sw = len(self.plan["shuttle"]["H"][0])
        x0 = (self.x0c + sw) * self.res + s                   # the tongue's face
        x1 = sb["i1"] * self.res                              # the channel's end in the stop wall
        y = (sb["j0"] + sb["j1"]) / 2.0 * self.res
        r = (sb["j1"] - sb["j0"]) * self.res / 2.0 - 0.45
        z = sb["z0_q"] / float(Q) + r + 0.4                   # block frame (mm)
        vs, fs = _helix(x0, x1, y, z, r)
        path = "%s_spring.wrl" % prefix
        from .visuals import wrl_text
        files[path] = wrl_text([(vs, fs, SPRING)])
        return [self.item("SPRING", path, dx, -dy, -self.zt + lift, zc)]

    def rig_items(self, zc: float, s: float, j_cut: Optional[int] = None, ghost: bool = False, lift: float = 0.0,
                  dx: float = 0.0, dy: float = 0.0, shuttle_in: float = 0.0, plate_lift: float = 0.0,
                  block_lift: float = 0.0, prefix: str = "", files: Optional[Dict[str, str]] = None,
                  show_plate: bool = True, show_shuttle: bool = True, shuttle_lift: float = 0.0) -> List[list]:
        """The block, the shuttle pressed by ``s`` mm (``shuttle_in`` mm still to slide in from the left, lifted by
        ``shuttle_lift``), the plate lifted by ``plate_lift``; everything lifted by ``lift`` and moved by (dx, dy)
        board mm."""
        out = self.block_items(zc, j_cut, ghost, lift + block_lift, dx, dy)
        if show_shuttle:
            out.append(self.item("SHUTTLE", self.shuttle_wrl(j_cut, ghost), self.x0c * self.res + s - shuttle_in + dx,
                                 -dy, -self.zt + lift + block_lift + shuttle_lift, zc))
        if show_plate:
            out.append(self.item("PLATE", self.plate_wrl(j_cut, ghost), dx, -dy,
                                 self.plan["plate"]["z0_q"] / float(Q) - self.zt + lift + plate_lift + block_lift, zc))
        if files is not None and show_shuttle and not shuttle_in:
            out += self.spring_item(s, zc, j_cut, lift + block_lift + shuttle_lift, dx, dy, prefix, files)
        return out

    def stack_items(self, p, zc: float, s: float, phase_: str, n_left: int, lift: float = 0.0, dx: float = 0.0,
                    dy: float = 0.0, fall_w: float = -1.0, board: int = 0, fill: float = 1.0) -> List[list]:
        """Magazine p's stack while the shuttle is at ``s`` mm: ``phase_`` "press" (the bottom part rides with the
        pocket, then falls with ``fall_w`` 0..1) or "return" (the bottom one has gone, the rest drop into the
        pocket as it comes back). ``n_left`` parts in the stack at the start of this press; ``fill`` 0..1 shows the
        stack being loaded (the parts drop into the tube one after another)."""
        h, pt = float(p.h), float(p.t_pocket)
        z_rail = self.rail(p)
        mx, my = (p.slot_di - self.d) * self.res, -p.slot_dj * self.res
        wx = max(0.5, p.dims[0])
        out = []
        o = self.offsets[board]
        if phase_ == "press" and n_left > 0:
            if fall_w >= 0:
                fx, fy, fz = self.fall(p, z_rail, fall_w)
                out += self.part_items(p.ref, fx + o[0], fy + o[1], fz, zc, "b%d" % board)
            else:
                out += self.part_items(p.ref, mx + s + dx, my + dy, z_rail + lift, zc, "s0")
            gone = smooth(phase(s, 0.3 * wx, 0.7 * wx))
            base = z_rail + h - (h - pt) * gone
            rest = n_left - 1
        else:
            back = smooth(1.0 - phase(s, 0.0, 0.3 * wx)) if phase_ == "return" else 1.0
            base = z_rail + pt * (1.0 - back) if phase_ == "return" else z_rail
            rest = n_left
            if phase_ == "load":
                base = z_rail
        shown = min(rest, STACK_SHOWN)
        tube_top = self.plan["plate"]["z0_q"] / float(Q) - self.zt + max(
            m["height_mm"] for m in self.plan["magazine"]["magazines"] if m["ref"] == p.ref)
        for k in range(shown):
            z = base + k * h
            if fill < 1.0:                              # loading: part k drops into the tube from above it
                f = stagger(k, max(1, shown), fill, 0.6)
                if f <= 0:
                    continue
                z = z + (tube_top + 14.0 - z) * (1.0 - f * f)
            out += self.part_items(p.ref, mx + dx, my + dy, z + lift, zc, "s%d" % (k + 1))
        return out


class TrayRig(Rig):
    """The tray placer: block on the nest, gate (opened to ``g`` mm), tray with a part in every slot."""

    def __init__(self, stage: Stage, plan: Dict[str, Any], info: Dict[str, Any]):
        super().__init__(stage, plan, info)
        from . import slides as SL
        self.gt = plan["gate"]
        self.along_y = self.gt.get("along") == "y"
        self.e = int(plan["grid"].get("e") or 0)
        self.z_gate = int(plan["ztop_q"])
        self.z_slot = (self.z_gate + _q(SL.GATE_T)) / float(Q) - self.zt
        self.z_tray = int(plan["rail_top_q"])
        self.shifts = list(plan.get("shifts") or [(0, 0)])
        self.offsets = [tuple(o) for o in (plan.get("board_offsets") or [(0.0, 0.0)])]
        det = [0.0] + [float(x) for x in (self.gt.get("detents_mm") or [])]
        self.detents = det
        self.steps = int(self.gt.get("steps") or 1)
        self.per_board = bool(plan.get("per_board"))
        kp = max([p.step for p in self.parts] + [1])
        self.step_of = lambda p, b: (b * kp + p.step) if self.per_board else p.step

    def pull_item(self, g: float, zc: float) -> Optional[list]:
        """The arrow pulling the gate by its handle, in the direction it opens."""
        H = self.gt.get("H")
        if not H:
            return None
        from . import slides as SL
        z = (self.z_gate + _q(SL.GATE_T) / 2.0) / float(Q) - self.zt
        x0 = float(self.gt.get("x0_cells") or 0) * self.res + g
        if self.along_y:
            return self.arrow_item("y", len(H[0]) * self.res / 2.0, x0 + len(H) * self.res + 27.0, z, zc)
        return self.arrow_item("x", x0 + len(H[0]) * self.res + 27.0, len(H) * self.res / 2.0, z, zc)

    def whole_view(self) -> Tuple[Tuple[float, float], float, float]:
        """The batch's centre: the plate inside the nest's solid, below the boards' undersides."""
        return ((self.ax0 + self.nx * self.res / 2.0, self.ay1 - self.ny * self.res / 2.0), 1.0,
                -(self.st.t + 0.4))

    def end_width(self) -> float:
        xs = [o[0] for o in self.offsets]
        return (max(xs) - min(xs) + self.st.bb.w) * 1.35

    def ground_items(self, zc: float) -> List[list]:
        return []                                         # the nest is the plan's base: see nest_items

    def nest_items(self, zc: float, j_cut: Optional[int] = None) -> List[list]:
        """The nest (or placement jig) the boards lie in: it stays where it is."""
        base = self.plan.get("base") or {}
        if not (base.get("H") and len(base["H"]) > 1):
            return []
        return [self.item("NEST", self.nest_wrl(j_cut), self.e * self.res, self.e * self.res, -self.zt, zc)]

    def nest_wrl(self, j_cut: Optional[int]) -> str:
        base = self.plan.get("base") or {}
        return self.body("nest_%s" % j_cut, lambda: _hm_shapes(base["H"], self.res, 0, NEST, j_cut, self.e))

    def gate_wrl(self, j_cut: Optional[int], ghost: bool, g: float = 0.0) -> str:
        """The gate, cut where the block is cut: its rows are the block's (moving along X), or moving along Y with
        the gate, so then the cut row follows the gate's position ``g`` (and only the strip behind the cut that a
        close-up can see is meshed: a gate is a flat plate, and this mesh is made again for every frame)."""
        H = self.gt["H"]
        col = GATE + ((0.3,) if ghost else ())
        if not (self.along_y and j_cut is not None):
            return self.body("gate_%s_%s" % (j_cut, ghost), lambda: _hm_shapes(H, self.res, self.z_gate, col, j_cut))
        k = j_cut - int(round((float(self.gt.get("x0_cells") or 0) * self.res + g) / self.res))
        k = max(0, min(len(H), k))
        n = int(60.0 / self.res)

        def make():
            shapes = _hm_shapes(H[k:k + n], self.res, self.z_gate, col, 0)
            dy = k * self.res
            return [([(x, y + dy, z) for x, y, z in vs], fs, c) for vs, fs, c in shapes]
        return self.body("gate_%d_%s" % (k, ghost), make)

    def tray_wrl(self, j_cut: Optional[int], ghost: bool) -> str:
        H = self.plan["tray"]["H"]
        col = TRAY + ((GHOST,) if ghost else ())
        return self.body("tray_%s_%s" % (j_cut, ghost), lambda: _hm_shapes(H, self.res, self.z_tray, col, j_cut))

    def rig_items(self, zc: float, g: float, j_cut: Optional[int] = None, ghost: bool = False, lift: float = 0.0,
                  gate_in: float = 0.0, tray_lift: float = 0.0, block_lift: float = 0.0, show_tray: bool = True,
                  show_gate: bool = True, dx: float = 0.0, dy: float = 0.0) -> List[list]:
        """The nest (it stays), the block, the gate opened to ``g`` mm and the tray; all but the nest lifted by
        ``lift`` and moved by (dx, dy) board mm."""
        out = self.nest_items(zc, j_cut)
        out += self.block_items(zc, j_cut, ghost, lift + block_lift, dx, dy)
        if show_gate and self.gt.get("H"):
            x0 = float(self.gt.get("x0_cells") or 0) * self.res + g - gate_in
            gx, gy = (0.0, x0) if self.along_y else (x0, 0.0)
            out.append(self.item("GATE", self.gate_wrl(j_cut, ghost, g - gate_in), gx + dx, gy - dy,
                                 -self.zt + lift + block_lift, zc))
        if show_tray:
            out.append(self.item("TRAY", self.tray_wrl(j_cut, ghost), dx, -dy,
                                 -self.zt + lift + block_lift + tray_lift, zc))
        return out

    def slot_items(self, p, b: int, zc: float, fall_w: float = -1.0, lift: float = 0.0, fill: float = 1.0,
                   k: int = 0, n: int = 1) -> List[list]:
        di, dj = self.shifts[b]
        o = self.offsets[b]
        if fall_w >= 0:
            fx, fy, fz = self.fall(p, self.z_slot, fall_w)
            return self.part_items(p.ref, fx + o[0], fy + o[1], fz, zc, "b%d" % b)
        sx, sy = (p.slot_di) * self.res + o[0], -(p.slot_dj) * self.res + o[1]
        z = self.z_slot + lift
        if fill < 1.0:
            f = stagger(k, max(1, n), fill, 0.4)
            if f <= 0:
                return []
            z += 25.0 * (1.0 - ease_out(f))
        return self.part_items(p.ref, sx, sy, z, zc, "b%d" % b)


# --------------------------------------------------------------------------------------------------------------- #
# the shots
# --------------------------------------------------------------------------------------------------------------- #
class PlacerShots:
    """The shots of one placer; ``out`` the frames folder, ``tag`` keeps two placers' frames apart."""

    def __init__(self, stage: Stage, rig: Rig, out: str, tag: str):
        self.st, self.rig, self.out, self.tag = stage, rig, out, tag
        self.fps = stage.fps
        stage.dut_wrl(rig.info.get("without") or [])  # exported once, before the render threads need it

    def png(self, name: str, i: int) -> str:
        return os.path.join(self.out, "%s_%s_%04d.png" % (self.tag, name, i))

    def cam(self, z: float, zoom: float, up: float = 0.0, tilt: float = ISO,
            look: Tuple[float, float] = (0.0, 0.0)) -> Dict[str, Any]:
        """The camera turned ``z`` degrees, looking at the scene plate's centre moved by ``look`` (board mm) and
        raised by ``up`` mm (kicad-cli's pivot, in cm, Y up: its pan is in units of the board's size, too small to
        move a close-up)."""
        cam = self.st.cam(z, zoom=zoom, tilt=tilt)
        if up or look[0] or look[1]:
            cam["pivot"] = "%.3f,%.3f,%.3f" % (look[0] / 10.0, -look[1] / 10.0, up / 10.0)
        return cam

    def n(self, seconds: float) -> int:
        return self.st.n(seconds)

    def _whole(self, rise_extra: float = 0.0):
        rig = self.rig
        target, plate, zc = rig.whole_view()
        bb = self.st.bb
        width = max(rig.nx * rig.res, rig.ny * rig.res * 0.9, bb.w + 20.0) * 1.45
        h = float(rig.plan["ztop_mm"]) + 10.0
        return target, plate, zc, self.rig.zoom_for(plate, width), (h * 0.4 + rise_extra - zc)

    # -- magazine ----------------------------------------------------------------------------------------------
    def mag_parts(self, seconds: float = 7.0) -> Shot:
        """The bare board; the slide block comes down onto it, the shuttle slides in, the magazine plate goes on;
        then the camera moves in on the magazines while every stack is loaded."""
        rig: MagazineRig = self.rig  # type: ignore[assignment]
        target, plate, zc, zoom, rise = self._whole()
        mags = [(p.cx + (p.slot_di - rig.d) * rig.res, p.cy - p.slot_dj * rig.res) for p in rig.parts]
        mx, my = sum(m[0] for m in mags) / len(mags), sum(m[1] for m in mags) / len(mags)
        spread = max([abs(m[0] - mx) for m in mags] + [abs(m[1] - my) for m in mags] + [5.0])
        zoom_in = max(zoom, rig.zoom_for(plate, 2 * spread + 30.0))
        tubes = rig.plan["plate"]["z0_q"] / float(Q) - rig.zt + 0.5 * max(
            m["height_mm"] for m in rig.plan["magazine"]["magazines"])
        s = Shot("parts", self.fps, hold=0.6)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            bl = 70.0 * (1.0 - ease_out(phase(t, 0.1, 0.3)))
            sin = (rig.travel + 70.0) * (1.0 - smooth(phase(t, 0.3, 0.45)))
            pl_ = 40.0 * (1.0 - ease_out(phase(t, 0.45, 0.58)))
            fill = phase(t, 0.68, 0.98)
            f = smooth(phase(t, 0.58, 0.7))
            look = ((mx - target[0]) * f, (my - target[1]) * f)

            def make(prefix, bl=bl, sin=sin, pl_=pl_, fill=fill, t=t):
                files: Dict[str, str] = {}
                items = rig.dut_items(zc)
                if t >= 0.1:
                    items += rig.rig_items(zc, 0.0, block_lift=bl, shuttle_in=sin, plate_lift=pl_, prefix=prefix,
                                           files=files, show_shuttle=t >= 0.3, show_plate=t >= 0.45)
                if fill > 0:
                    for p in rig.parts:
                        items += rig.stack_items(p, zc, 0.0, "load", rig.depth[p.ref], fill=fill)
                return rig.scene(target, plate, items), files
            s.add(self.png("parts", i), self.cam(18 + 22 * smooth(t), zoom=zoom + (zoom_in - zoom) * f,
                                                 up=rise + (tubes - zc - rise) * f, look=look), make=make)
        s.meta = {"magazines": len(rig.parts), "boards": max(rig.depth.values() or [1])}
        return s

    def _section_frame(self):
        """The cut-away's framing: the plate in a column of the block's solid just behind the cut, at mid height;
        the camera pans up to the shuttle (``rise_top``) and down to the board (``rise_low``)."""
        rig: MagazineRig = self.rig  # type: ignore[assignment]
        p = rig.pick()
        j_cut = int(math.floor(p.cj + p.slot_dj))
        i_mid = p.ci + p.slot_di - rig.d / 2.0
        ztop = float(rig.plan["ztop_mm"])
        zb = float(rig.plan["zb_mm"])
        zc = 0.5 * (zb + ztop)
        spot = rig.hidden_spot(i_mid, j_cut, zc, span=(zb + 1.0 - zc, ztop - 1.0 - zc))
        width = max(rig.d * rig.res + 2 * p.size + 10.0, 24.0)
        plate = 0.8
        if spot is None:                                  # no solid spot: look at the board, raised by the pan
            spot, plate, zc0 = (p.cx, p.cy), 0.6, -(self.st.t + 0.3)
            return p, j_cut, spot, plate, zc0, rig.zoom_for(plate, width), (zc - zc0, rig.rail(p) + p.h - zc0,
                                                                             2.0 - zc0)
        return p, j_cut, spot, plate, zc, rig.zoom_for(plate, width), (0.0, rig.rail(p) + p.h - zc, 2.5 - zc)

    def mag_section(self, seconds: float = 7.0) -> List[Shot]:
        """The cut-away: press (the part rides in its pocket, falls down its chute), then let go (the spring pushes
        the shuttle back, the next part drops into the pocket). Two shots, one caption each."""
        rig: MagazineRig = self.rig  # type: ignore[assignment]
        p, j_cut, spot, plate, zc, zoom, (r0, r_top, r_low) = self._section_frame()
        depth = rig.depth[p.ref]
        shots = []
        for name, secs in (("press", seconds * 0.6), ("release", seconds * 0.4)):
            sh = Shot("section_" + name, self.fps, hold=0.5)
            n = self.n(secs)
            for i in range(n):
                t = i / float(n - 1)
                if name == "press":
                    sv = rig.travel * smooth(phase(t, 0.08, 0.5))
                    fw = phase(t, 0.52, 0.86) if t >= 0.52 else -1.0
                    ph = "press"
                    rise = r_top + (r_low - r_top) * smooth(phase(t, 0.5, 0.88))
                else:
                    sv = rig.travel * (1.0 - smooth(phase(t, 0.25, 0.75)))
                    fw = 1.0
                    ph = "return"
                    rise = r_low + (r_top - r_low) * smooth(phase(t, 0.0, 0.3))

                def make(prefix, sv=sv, fw=fw, ph=ph):
                    files: Dict[str, str] = {}
                    items = rig.dut_items(zc)
                    items += rig.rig_items(zc, sv, j_cut=j_cut, prefix=prefix, files=files)
                    if ph == "press":
                        items += rig.stack_items(p, zc, sv, "press", depth, fall_w=fw)
                    else:
                        items += rig.part_items(p.ref, 0.0, 0.0, 0.0, zc, "b0")
                        items += rig.stack_items(p, zc, sv, "return", depth - 1)
                    return rig.scene(spot, plate, items), files
                sh.add(self.png("section_" + name, i), self.cam(8 + 6 * t, zoom=zoom, tilt=-68.0, up=r0 + rise),
                       make=make)
            sh.meta = {"part": p.ref, "value": p.fp.value, "pocket_mm": p.t_pocket, "part_mm": round(p.h, 2),
                       "travel_mm": round(rig.travel, 1)}
            shots.append(sh)
        return shots

    def closer(self, zoom: float, rise: float, plate: float, t: float) -> Tuple[float, float]:
        """(zoom, up) moving from the placer's framing to the board's as the placer leaves (t 0..1)."""
        f = smooth(t)
        z1 = self.rig.zoom_for(plate, self.rig.end_width())
        return zoom + (z1 - zoom) * f, rise + (self.st.t + 0.3 - rise) * f

    def away(self, t: float) -> Tuple[float, float]:
        """(lift, back) of the placer taken off the board: straight up, then back (away from the camera) so the
        board shows."""
        back = self.rig.ny * self.rig.res + 80.0
        return 35.0 * smooth(phase(t, 0.0, 0.45)), back * smooth(phase(t, 0.35, 1.0))

    def mag_spring(self, seconds: float = 3.4) -> Optional[Shot]:
        """A cut through the spring channel: the shuttle's tongue squeezes the spring as it is pressed; let go and
        the spring pushes it back to the stop."""
        rig: MagazineRig = self.rig  # type: ignore[assignment]
        sb = rig.spring
        if not sb:
            return None
        j_cut = (sb["j0"] + sb["j1"]) // 2
        sw = len(rig.plan["shuttle"]["H"][0])
        i_mid = (rig.x0c + sw + sb["i1"]) / 2.0
        ztop = float(rig.plan["ztop_mm"])
        zc = ztop - 7.0
        spot = rig.hidden_spot(i_mid, j_cut, zc, span=(-1.0, 1.0))
        width = max((sb["i1"] - rig.x0c - sw + rig.d) * rig.res + 16.0, 26.0)
        plate, up = 0.8, ztop - 1.5 - zc
        if spot is None:
            return None
        zoom = rig.zoom_for(plate, width)
        s = Shot("section_spring", self.fps, hold=0.4)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            sv = rig.travel * (smooth(phase(t, 0.05, 0.4)) - smooth(phase(t, 0.55, 0.9)))

            def make(prefix, sv=sv):
                files: Dict[str, str] = {}
                items = rig.dut_items(zc)
                items += rig.rig_items(zc, sv, j_cut=j_cut, prefix=prefix, files=files, show_plate=False)
                return rig.scene(spot, plate, items), files
            s.add(self.png("section_spring", i), self.cam(-6 + 6 * t, zoom=zoom, tilt=-70.0, up=up), make=make)
        s.meta = {"travel_mm": round(rig.travel, 1)}
        return s

    def mag_press(self, seconds: float = 5.5) -> Shot:
        """The whole placer: one press, let go; then it is lifted off and every part of the board is on its pads."""
        rig: MagazineRig = self.rig  # type: ignore[assignment]
        target, plate, zc, zoom, rise = self._whole()
        s = Shot("press", self.fps, hold=0.8)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            sv = rig.travel * (smooth(phase(t, 0.05, 0.25)) - smooth(phase(t, 0.42, 0.56)))
            fw = phase(t, 0.25, 0.42) if t >= 0.25 else -1.0
            lift, back = self.away(phase(t, 0.6, 1.0))
            ret = t >= 0.42
            zm, up = self.closer(zoom, rise, plate, phase(t, 0.7, 1.0))
            gap = 0.3 + 18.0 * (1.0 - smooth(phase(t, 0.0, 0.05))) + 40.0 * smooth(phase(t, 0.42, 0.52))

            def make(prefix, sv=sv, fw=fw, lift=lift, back=back, ret=ret, gap=gap, t=t):
                files: Dict[str, str] = {}
                items = rig.dut_items(zc)
                items += rig.rig_items(zc, sv, lift=lift, dy=-back, prefix=prefix, files=files)
                if t < 0.52:
                    items.append(rig.push_item(sv, gap, zc))
                for p in rig.parts:
                    if ret:
                        items += rig.part_items(p.ref, 0.0, 0.0, 0.0, zc, "b0")
                        items += rig.stack_items(p, zc, sv, "return", rig.depth[p.ref] - 1, lift=lift, dy=-back)
                    else:
                        items += rig.stack_items(p, zc, sv, "press", rig.depth[p.ref], fall_w=fw)
                return rig.scene(target, plate, items), files
            s.add(self.png("press", i), self.cam(24 + 10 * smooth(t), zoom=zm, up=up), make=make)
        s.meta = {"parts": [p.ref for p in rig.parts]}
        return s

    def mag_next(self, seconds: float = 6.0) -> Optional[Shot]:
        """A batch: the placer goes onto the next board, is pressed again and lifted off."""
        rig: MagazineRig = self.rig  # type: ignore[assignment]
        if len(rig.offsets) < 2:
            return None
        o = rig.offsets[1]
        target, plate, zc, zoom, rise = self._whole()
        span = math.hypot(o[0], o[1])
        zoom = rig.zoom_for(plate, (max(rig.nx * rig.res, self.st.bb.w + 20.0) + span) * 1.25)
        look = (o[0] / 2.0, o[1] / 2.0)                # between the two boards (the plate stays under the first)
        s = Shot("next", self.fps, hold=0.8)
        n = self.n(seconds)
        boards = list(range(min(len(rig.offsets), 4)))
        for i in range(n):
            t = i / float(n - 1)
            mv = smooth(phase(t, 0.06, 0.32))
            off, back = self.away(phase(t, 0.84, 1.0))
            lift = 40.0 * (smooth(phase(t, 0.0, 0.1)) - smooth(phase(t, 0.3, 0.4))) + off
            sv = rig.travel * (smooth(phase(t, 0.44, 0.56)) - smooth(phase(t, 0.72, 0.8)))
            fw = phase(t, 0.56, 0.7) if 0.56 <= t < 0.72 else -1.0
            ret = t >= 0.72
            gap = 0.3 + 18.0 * (1.0 - smooth(phase(t, 0.4, 0.44))) + 40.0 * smooth(phase(t, 0.72, 0.8))

            def make(prefix, mv=mv, lift=lift, back=back, sv=sv, fw=fw, ret=ret, gap=gap, t=t):
                files: Dict[str, str] = {}
                items = rig.dut_items(zc, boards)
                dx, dy = o[0] * mv, o[1] * mv - back
                items += rig.rig_items(zc, sv, lift=lift, dx=dx, dy=dy, prefix=prefix, files=files)
                if 0.4 <= t < 0.8:
                    items.append(rig.push_item(sv, gap, zc, dx=dx, dy=dy))
                for p in rig.parts:
                    items += rig.part_items(p.ref, rig.offsets[0][0], rig.offsets[0][1], 0.0, zc, "b0")
                    if ret:
                        items += rig.part_items(p.ref, o[0], o[1], 0.0, zc, "b1")
                        items += rig.stack_items(p, zc, sv, "return", rig.depth[p.ref] - 2, lift=lift, dx=dx, dy=dy)
                    elif fw >= 0:
                        items += rig.stack_items(p, zc, sv, "press", rig.depth[p.ref] - 1, fall_w=fw, board=1,
                                                 dx=dx, dy=dy)
                    else:
                        items += rig.stack_items(p, zc, sv, "press", rig.depth[p.ref] - 1, lift=lift, dx=dx, dy=dy)
                return rig.scene(target, plate, items), files
            s.add(self.png("next", i), self.cam(20 + 12 * smooth(t), zoom=zoom, up=rise, look=look), make=make)
        s.meta = {"boards": len(rig.offsets)}
        return s

    # -- tray --------------------------------------------------------------------------------------------------
    def tray_parts(self, seconds: float = 5.5) -> Shot:
        rig: TrayRig = self.rig  # type: ignore[assignment]
        target, plate, zc, zoom, rise = self._whole()
        s = Shot("parts", self.fps, hold=0.6)
        n = self.n(seconds)
        slots = [(p, b) for b in range(len(rig.shifts)) for p in rig.parts]
        travel = float(rig.gt.get("travel_mm") or 0.0) + 30.0
        for i in range(n):
            t = i / float(n - 1)
            bl = 80.0 * (1.0 - ease_out(phase(t, 0.1, 0.3)))
            gin = travel * (1.0 - smooth(phase(t, 0.3, 0.45)))
            tl = 40.0 * (1.0 - ease_out(phase(t, 0.45, 0.6)))
            fill = phase(t, 0.62, 0.98)

            def make(prefix, bl=bl, gin=gin, tl=tl, fill=fill, t=t):
                items = rig.dut_items(zc, range(len(rig.offsets)))
                if t < 0.1:                               # the nest with the boards, before the placer goes on
                    items += rig.nest_items(zc)
                    return rig.scene(target, plate, items), {}
                items += rig.rig_items(zc, 0.0, block_lift=bl, gate_in=gin, tray_lift=tl, show_gate=t >= 0.3,
                                       show_tray=t >= 0.45)
                if fill > 0:
                    for k, (p, b) in enumerate(slots):
                        items += rig.slot_items(p, b, zc, fill=fill, k=k, n=len(slots))
                return rig.scene(target, plate, items), {}
            s.add(self.png("parts", i), self.cam(18 + 22 * smooth(t), zoom=zoom, up=rise), make=make)
        s.meta = {"slots": len(slots)}
        return s

    def _tray_frame(self):
        rig: TrayRig = self.rig  # type: ignore[assignment]
        p = rig.pick()
        j_cut = int(math.floor(p.cj + p.slot_dj))
        zc = max(2.0, 0.5 * rig.z_slot)
        spot = rig.hidden_spot(p.ci + p.slot_di, j_cut, zc)
        width = max(2 * p.size + 24.0, (rig.z_slot + 6.0) * 16.0 / 9.0) * 1.1
        plate, rise = 0.8, 0.0
        if spot is None:
            spot, plate, zc0 = (p.cx, p.cy), 0.6, -(self.st.t + 0.3)
            rise, zc = zc - zc0, zc0
        return p, j_cut, spot, plate, zc, rig.zoom_for(plate, width), rise

    def tray_section(self, seconds: float = 4.5) -> Shot:
        rig: TrayRig = self.rig  # type: ignore[assignment]
        p, j_cut, spot, plate, zc, zoom, rise = self._tray_frame()
        g_open = rig.detents[min(len(rig.detents) - 1, rig.step_of(p, 0))]
        s = Shot("section_press", self.fps, hold=0.6)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            g = g_open * smooth(phase(t, 0.08, 0.45))
            fw = phase(t, 0.45, 0.85) if t >= 0.45 else -1.0

            def make(prefix, g=g, fw=fw):
                items = rig.dut_items(zc, range(len(rig.offsets)))
                items += rig.rig_items(zc, g, j_cut=j_cut)
                items += rig.slot_items(p, 0, zc, fall_w=fw)
                return rig.scene(spot, plate, items), {}
            s.add(self.png("section_press", i), self.cam(8 + 6 * t, zoom=zoom, tilt=-68.0, up=rise), make=make)
        s.meta = {"part": p.ref, "value": p.fp.value}
        return s

    def tray_press(self, seconds: float = 5.0) -> Shot:
        rig: TrayRig = self.rig  # type: ignore[assignment]
        target, plate, zc, zoom, rise = self._whole()
        K = max(1, rig.steps)
        s = Shot("press", self.fps, hold=0.8)
        n = self.n(min(9.0, seconds + 0.6 * (K - 1)))
        slots = [(p, b) for b in range(len(rig.shifts)) for p in rig.parts]
        for i in range(n):
            t = i / float(n - 1)
            u = phase(t, 0.05, 0.8) * K                   # step k opens during u in [k - 1, k)
            k_now = min(K, int(u) + 1)
            f = smooth(clamp((u - (k_now - 1)) / 0.4))
            g = rig.detents[k_now - 1] + (rig.detents[min(k_now, len(rig.detents) - 1)] - rig.detents[k_now - 1]) * f
            lift, back = self.away(phase(t, 0.82, 1.0))
            zm, up = self.closer(zoom, rise, plate, phase(t, 0.86, 1.0))

            def make(prefix, u=u, g=g, lift=lift, back=back, t=t):
                items = rig.dut_items(zc, range(len(rig.offsets)))
                items += rig.rig_items(zc, g, lift=lift, dy=-back)
                arrow = rig.pull_item(g, zc) if t < 0.82 else None
                if arrow is not None:
                    items.append(arrow)
                for p, b in slots:
                    k = rig.step_of(p, b)
                    fw = clamp((u - (k - 1) - 0.4) / 0.6) if u >= k - 1 + 0.4 else -1.0
                    items += rig.slot_items(p, b, zc, fall_w=fw)
                return rig.scene(target, plate, items), {}
            s.add(self.png("press", i), self.cam(24 + 10 * smooth(t), zoom=zm, up=up), make=make)
        s.meta = {"parts": [p.ref for p in rig.parts], "steps": K, "gate": rig.gt.get("kind")}
        return s

    def paste_shot(self, seconds: float = 6.0) -> Optional[Shot]:
        """The paste first (E9 with the printed stencil): the boards in their nest, the stencil goes down over the
        nest's two pins, a card pulls the paste across, the stencil lifts: paste on every pad."""
        rig = self.rig
        ng = rig.info.get("nest")
        if not rig.info.get("paste") or not ng or not rig.openings():
            return None
        from . import stencil as STN
        from .sides import view
        v = view(self.st.design, rig.side)
        bb = v.board.outline_bbox()
        m = 10.0
        res = float(ng["res"])
        crop = {"nx": int(math.ceil((bb.w + 2 * m) / res)), "ny": int(math.ceil((bb.h + 2 * m) / res)), "res": res,
                "ax0": bb.x0 - m, "ay1": bb.y1 + m, "boards": [(0.0, 0.0)],
                "stencil_pins": [p_ for p_ in ng.get("stencil_pins") or []]}

        def make_stencil():
            st = STN.build(v, crop, rig.info.get("pass_parts") or None, self.st.design.cfg)
            k = max(1, int(round(0.1 / st["res"])))           # 0.1 mm is plenty for a picture
            H = [row[::k] for row in st["H"][::k]]
            return _hm_shapes(H, st["res"] * k, 0, STENCIL)
        swrl = rig.body("stencil_board0", make_stencil)
        cw = rig.body("card", lambda: [_boxes([(-bb.w / 2 - 6, -0.75, 0.25, bb.w / 2 + 6, 0.75, 24.0)]) + (CARD,)])
        bead = rig.body("bead", lambda: [_boxes([(-bb.w / 2 - 4, -1.2, 0.25, bb.w / 2 + 4, 1.2, 2.2)]) + (PASTE,)])
        target, plate, zc = Rig.whole_view(rig)            # board 0, the plate hidden under it
        zoom = rig.zoom_for(plate, bb.w * 1.7)
        ops = rig.openings()
        nest = rig.nest_items(zc) if isinstance(rig, TrayRig) else []    # a tray placer's nest is its base
        s_ = Shot("paste", self.fps, hold=0.6)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            down = 30.0 * (1.0 - ease_out(phase(t, 0.1, 0.28)))
            sw = phase(t, 0.32, 0.7)
            y = bb.y1 + 7.0 - (bb.h + 14.0) * smooth(sw)        # the card, from the near edge back
            share = sum(1 for o in ops if o["y"] >= y) / float(len(ops)) if sw > 0 else 0.0
            up = 30.0 * smooth(phase(t, 0.74, 0.9))

            def make(prefix, t=t, down=down, y=y, share=share, up=up):
                items = list(nest) + rig.dut_items(zc, range(len(rig.offsets)), paste=share)
                if 0.1 <= t < 0.92:
                    items.append(model_footprint("STENCIL", crop["ax0"], crop["ay1"], swrl,
                                                 offset=(0.0, 0.0, down + up - zc)))
                if 0.3 <= t < 0.74:
                    items.append(model_footprint("CARD", bb.cx, y, cw, offset=(0.0, 0.0, 0.2 - zc)))
                    items.append(model_footprint("BEAD", bb.cx, y - 2.2, bead, offset=(0.0, 0.0, 0.2 - zc)))
                return rig.scene(target, plate, items), {}
            s_.add(self.png("paste", i), self.cam(12 + 16 * smooth(t), zoom=zoom, up=self.st.t + 2.0), make=make)
        s_.meta = {"pads": len(ops), "boards": len(rig.offsets),
                   "thickness_mm": float((self.st.design.cfg.get("assembly") or {}).get("stencil_print_mm", 0.2))}
        return s_

    def clear_shot(self, seconds: float = 6.0) -> Shot:
        """If a part sticks (A10): a part caught half-way down its chute (cut-away); the placer is lifted off the
        board as one, the clearing strip goes up the chute from the funnel's exit, the part drops out, the placer
        goes back."""
        rig = self.rig
        mag = isinstance(rig, MagazineRig)
        if mag:
            p, j_cut, spot, plate, zc, zoom, (r0, r_top, r_low) = self._section_frame()
            z0 = rig.rail(p)  # type: ignore[attr-defined]
        else:
            p, j_cut, spot, plate, zc, zoom, r0 = self._tray_frame()
            z0 = rig.z_slot  # type: ignore[attr-defined]
            r_top = r_low = 0.0
        stuck = 0.45
        pts = rig.path(p, z0)
        s_ = Shot("clear", self.fps, hold=0.6)
        n = self.n(seconds)
        for i in range(n):
            t = i / float(n - 1)
            lift = 46.0 * (smooth(phase(t, 0.1, 0.28)) - smooth(phase(t, 0.88, 1.0)))
            up = -1.0 + smooth(phase(t, 0.3, 0.42))
            if t >= 0.42:
                up = (1.0 - stuck + 0.04) * smooth(phase(t, 0.42, 0.58))
            if t >= 0.6:
                up = (1.0 - stuck + 0.04) * (1.0 - smooth(phase(t, 0.6, 0.7))) - smooth(phase(t, 0.7, 0.74))
            frac = stuck - 0.04 * smooth(phase(t, 0.52, 0.58)) if t < 0.72 else \
                stuck - 0.04 + (1.0 - stuck + 0.04) * phase(t, 0.72, 0.82) ** 1.6
            drop = 30.0 * phase(t, 0.82, 0.88) ** 2         # out of the exit, into your hand
            look = r_low + (r_top - r_low) * 0.35 + lift * 0.85

            def make(prefix, lift=lift, up=up, frac=frac, drop=drop, t=t):
                files: Dict[str, str] = {}
                items = rig.dut_items(zc)
                if mag:
                    items += rig.rig_items(zc, 0.0, j_cut=j_cut, lift=lift, prefix=prefix, files=files)
                    items += rig.stack_items(p, zc, 0.0, "load", rig.depth[p.ref] - 1, lift=lift)  # type: ignore
                else:
                    items += rig.rig_items(zc, 0.0, j_cut=j_cut, lift=lift)
                if t < 0.88:
                    q, _k = rig.along(pts, min(1.0, frac))
                    items += rig.part_items(p.ref, q[0], q[1], q[2] + lift - drop, zc, "b0")
                items += rig.strip_items(p, z0, up, zc, prefix, files, lift=lift, out_mm=16.0)
                return rig.scene(spot, plate, items), files
            s_.add(self.png("clear", i), self.cam(10 + 6 * t, zoom=zoom * 0.85, tilt=-62.0, up=r0 + look), make=make)
        s_.meta = {"part": p.ref, "strip_mm": (rig.plan.get("clean_out") or {}).get("rod_mm")}
        return s_

    def press_shot(self) -> Shot:
        """The whole placer pressed (or its gate pulled) and lifted off: the explainer's "Load and drop" scene."""
        return self.mag_press() if isinstance(self.rig, MagazineRig) else self.tray_press()

    def all(self) -> List[Shot]:
        out: List[Shot] = []
        paste = self.paste_shot()
        if paste is not None:
            out.append(paste)
        if isinstance(self.rig, MagazineRig):
            out.append(self.mag_parts())
            sec = self.mag_section()
            out.append(sec[0])
            sp = self.mag_spring()
            if sp is not None:
                out.append(sp)
            out += sec[1:]
            out.append(self.mag_press())
            nx = self.mag_next()
            if nx is not None:
                out.append(nx)
        else:
            out.append(self.tray_parts())
            out.append(self.tray_section())
            out.append(self.tray_press())
        out.append(self.clear_shot())
        for sh in out:
            sh.name = "%s_%s" % (self.tag, sh.name)
        return out


def rig_for(stage: Stage, entry: Dict[str, Any]) -> Optional[Rig]:
    plan = entry.get("plan") or {}
    if not plan.get("parts") or plan.get("side") != "top" or "zt_mm" not in plan:
        return None
    return MagazineRig(stage, plan, entry) if plan.get("magazine") else TrayRig(stage, plan, entry)


# --------------------------------------------------------------------------------------------------------------- #
# the video
# --------------------------------------------------------------------------------------------------------------- #
def entries(design) -> List[Dict[str, Any]]:
    """The placers the video can show (top side, with parts that slide), SMD pass first."""
    out = [e for e in getattr(design, "placer_plans", None) or [] if (e.get("plan") or {}).get("parts") and
           (e.get("plan") or {}).get("side") == "top"]
    return sorted(out, key=lambda e: (e["plan"]["kind"] != "smd",))


def captions(entry: Dict[str, Any], shots: Dict[str, Dict[str, Any]], tag: str) -> List[Dict[str, Any]]:
    """The storyboard scenes of one placer (``shots``: name -> {"images", "fps", "hold", "meta"}); every caption and
    sub-line short enough for one line."""
    from .video import _anim
    plan = entry["plan"]
    kind = "SMD" if plan["kind"] == "smd" else "through-hole"
    n = len(plan["parts"])
    out = []
    get = shots.get

    def add(name: str, title: str, caption: str, sub: str) -> None:
        if get(tag + "_" + name):
            out.append(_anim(get(tag + "_" + name), step="", title=title, caption=caption, sub=sub))
    pm = (get(tag + "_paste") or {}).get("meta") or {}
    add("paste", "First the paste", "The printed stencil drops over the nest's two pins: one pull of the card",
        "Paste on all %d pads of every board, %.2f mm thick, from KiCad's paste layer." % (
            int(pm.get("pads") or 0), float(pm.get("thickness_mm") or 0.2)))
    if plan.get("magazine"):
        mg = plan["magazine"]
        nb = int(mg.get("boards") or 1)
        m = (get(tag + "_section_press") or {}).get("meta") or {}
        add("parts", "The magazine placer (%s parts)" % kind,
            "A slide block, a shuttle in its rails, a magazine per part",
            "It sits on two pins in the board's mounting holes; %d part%s per magazine." % (nb, "" if nb == 1 else "s"))
        add("section_press", "Press: one part rides to its chute",
            "Cut through %s: pocket %.2f mm, part %.2f mm" % (m.get("part", ""), float(m.get("pocket_mm") or 0),
                                                              float(m.get("part_mm") or 0)),
            "Only the bottom part moves; it falls down its chute onto its pads.")
        add("section_spring", "The spring under the shuttle",
            "The shuttle's tongue squeezes the spring against the stop",
            "Let go and the spring pushes the shuttle back." if mg.get("actuator") == "button" else
            "Let go and the spring pushes the shuttle back (or pull the slider).")
        add("section_release", "Let go: the next part drops in",
            "The empty pocket is under the stack again",
            "Shuttle travel %.1f mm, with a stop at both ends." % float(mg.get("travel_mm") or 0))
        add("press", "One press places the whole board",
            "All %d parts fall at once, each down its own chute" % n,
            "Lift the placer off: the parts stay on their paste.")
        add("next", "Then the next board", "Put it on the next board and press: %d presses per batch" % nb,
            "The slit along each magazine shows how many are left.")
    else:
        g = plan.get("gate") or {}
        K = int(g.get("steps") or 1)
        m = (get(tag + "_section_press") or {}).get("meta") or {}
        add("parts", "The drop-in placer (%s parts)" % kind,
            "A slide block on the %s, a gate in its rails, a slotted tray" % (
                "nest" if plan["kind"] == "smd" else "jig"),
            "Load every slot: the loading map shows which part goes where.")
        add("section_press", "Pull the gate: the part falls",
            "Cut through %s: its slot opens over its chute" % m.get("part", ""),
            "It slides down, settles in the funnel and lands on its %s." % (
                "pads" if plan["kind"] == "smd" else "holes"))
        if K == 1:
            cap = "All %d parts of every board fall together" % n
        elif plan.get("per_board"):
            cap = "%d steps: each detent releases one board's parts" % K
        else:
            cap = "%d steps: each detent releases the next part of every board" % K
        add("press", "Every part at once" if K == 1 else "One step at a time", cap,
            "Lift the placer off: every part is in place.")
    cm = (get(tag + "_clear") or {}).get("meta") or {}
    rod = cm.get("strip_mm") or [1.6, 0.8]
    add("clear", "If a part gets stuck", "Lift the placer off; push the clearing strip up from below",
        "The part drops out into your hand (strip %.1f x %.1f mm, printed with the placer)." % (
            float(rod[0]), float(rod[1])))
    return out


def fingerprint(design, rigs: Sequence[Rig], size, fps: float, quality: str) -> str:
    h = hashlib.sha1()
    h.update(("%s|%s|%s|%s" % (PLACER_REV, list(size), fps, quality)).encode())
    with open(design.board.path, "rb") as fh:
        h.update(fh.read())
    for r in rigs:
        h.update(json.dumps((r.plan.get("checks"), [(p.ref, p.slot_di, p.slot_dj, p.step) for p in r.parts],
                             r.plan.get("gate", {}).get("travel_mm"), r.offsets), sort_keys=True,
                            default=str).encode())
    return h.hexdigest()[:16]


def build_shots(design, paths: Dict[str, str], visuals_dir: str, fps: float = 24.0, size=(1280, 720),
                quality: str = "standard", workers: int = 0, progress=None, render: bool = True,
                cancel=None) -> Dict[str, Any]:
    """Render every placer shot into <visuals_dir>/scenes/placer/frames. Returns {"shots", "entries", "stats",
    "log"}; ``render=False`` only builds the shots (their frames are not rendered: tests, dry runs)."""
    from .visuals import render_choice
    rc = render_choice(getattr(design, "cfg", None))
    rd = Renderer(visuals_dir, size[0], size[1], quality=quality, renderer=rc["renderer"], blender=rc["blender"])
    res: Dict[str, Any] = {"shots": {}, "entries": [], "stats": {}, "log": rd.log}
    es = entries(design)
    if not es:
        res["log"].append("placer video: no top-side placer with parts that slide")
        return res
    if render and not rd.available:
        res["log"].append("placer video: kicad-cli not found")
        return res
    out = os.path.join(rd.scene_dir, "placer", "frames")
    os.makedirs(out, exist_ok=True)
    stage = Stage(design, {}, None, None, paths, rd, out, fps, size, quality)
    shots: List[Shot] = []
    rigs = []
    for k, e in enumerate(es):
        rig = rig_for(stage, e)
        if rig is None:
            continue
        rigs.append(rig)
        tag = "p%d" % k
        try:
            got = PlacerShots(stage, rig, out, tag).all()
        except Exception as exc:  # noqa: BLE001 - one broken placer must not cost the other's video
            res["log"].append("placer video: %s %s placer skipped (%r)" % (rig.kind, rig.side, exc))
            continue
        shots += [s for s in got if s.jobs]
        res["entries"].append((e, tag))
    res["built"] = shots
    if not render:
        return res
    fp = fingerprint(design, rigs, size, fps, quality)
    marker = os.path.join(out, "fingerprint.txt")
    try:
        with open(marker, encoding="utf-8") as fh:
            resume = fh.read().strip() == fp
    except OSError:
        resume = False
    if not resume:
        for f in os.listdir(out):
            if f.endswith(".png"):
                os.remove(os.path.join(out, f))
    with open(marker, "w", encoding="utf-8") as fh:
        fh.write(fp)
    try:
        res["stats"] = render_shots(shots, rd, workers, progress, resume=True, cancel=cancel)
    finally:
        rd.close()
    bpath = getattr(getattr(design, "board", None), "path", None)
    if bpath and res["stats"].get("frames"):
        from . import rendertime
        rendertime.remember_frames(bpath, "placer", int(res["stats"]["frames"]), fps)
    for sh in shots:
        if sh.files:
            res["shots"][sh.name] = {"images": sh.files, "fps": sh.fps, "hold": sh.hold, "meta": sh.meta}
    res["log"] += stage.log
    return res


def build_placer_video(design, paths: Dict[str, str], out_dir: str, visuals_dir: Optional[str] = None,
                       progress=None, cancel=None) -> Dict[str, Any]:
    """Make ``<board>-placer.mp4`` in ``out_dir``. Returns {"ok", "path" | "reason", ...} like build_video."""
    from .video import (RECIPE_JSON, RECIPE_MD, _rel, draw_captions, find_ffmpeg, find_wx_python, finish_video,
                        video_settings, write_build_notes)
    vs = video_settings(design.cfg)
    size, fps = tuple(vs["size"]), vs["fps"]
    vdir = visuals_dir or os.path.join(out_dir, "visuals")
    # flat light: shadows of the plate and tubes fall across the cut faces and hide the chutes
    quality = str(((design.cfg.get("video") or {}).get("placer_quality")) or "basic")
    r = build_shots(design, paths, vdir, fps=fps, size=size, quality=quality, workers=vs["workers"],
                    progress=progress, cancel=cancel)
    if not r["shots"]:
        return {"ok": False, "reason": "; ".join(r["log"][-3:]) or "no placer to show", "log": r["log"]}
    scenes: List[Dict[str, Any]] = []
    for e, tag in r["entries"]:
        scenes += captions(e, r["shots"], tag)
    work = os.path.join(vdir, "scenes", "placer", "video")
    os.makedirs(work, exist_ok=True)
    out_path = os.path.join(out_dir, "%s-placer.mp4" % design.board.name)
    job = {"size": list(size), "fps": fps, "fade": 0.5, "output": _rel(out_path, work), "frames_dir": ".",
           "scenes": [dict(sc, images=[_rel(f, work) for f in sc["images"]]) for sc in scenes]}
    text = json.dumps(job, sort_keys=True)
    jp = os.path.join(work, "storyboard.json")
    try:
        with open(jp, encoding="utf-8") as fh:
            same = fh.read() == text
    except OSError:
        same = False
    if not same:
        with open(jp, "w", encoding="utf-8") as fh:
            fh.write(text)
        if os.path.exists(os.path.join(work, "frames.json")):
            os.remove(os.path.join(work, "frames.json"))
    for name in (RECIPE_MD, RECIPE_JSON):
        if os.path.exists(os.path.join(work, name)):
            os.remove(os.path.join(work, name))
    ff, py = find_ffmpeg(), find_wx_python()
    missing = ([] if ff else ["ffmpeg not found (install it or set FFMPEG)"]) + (
        [] if py else ["no Python with wxPython found (KiCad's bundled Python provides it)"])
    if missing:
        res = {"ok": False, "reason": "; ".join(missing)}
        if py:
            draw_captions(work, py)
    else:
        res = finish_video(work, py=py, ff=ff)
    res["frames"] = r["stats"]
    res["scenes"] = len(scenes)
    if not res.get("ok"):
        res["build_notes"] = write_build_notes(work, res["reason"])
    res["log"] = r["log"]
    return res
