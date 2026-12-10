"""The drop-in placer (E10): load a whole batch of parts into a printed tray, then release them; each slides down its
own chute, settles in a funnel and lands on its pads (or with its leads in their holes), on every board at once.

Which parts can slide is data (``packages.json`` here, with test vectors; ``pcbtestkit data validate``). The placer
is printed in three parts that register on each other and on the base the board lies in (the paste-print nest of
an SMD pass, the placement jig of a through-hole pass, or a base adapter made for it):

- the **slide block**: from the board's face up to the tray; every slid part has a chute (straight down where its
  slot fits above its own spot, else along the ray from its slot to its spot, never flatter than the part's minimum
  slide angle) that ends in a vertical settling funnel narrowing to the exit clearance, ``slide.landing_gap_mm``
  above the paste; its underside clears every other part; rails on top carry the gate; two pins locate the tray.
- the **gate**: a plate that slides in the rails. Closed it carries every part; one pull (``pull``, ``lever``)
  opens every slot of every board, or with ``sequential`` each detent step opens the next part of every board (or
  of one board with ``slide.tray: per_board``) in the release order.
- the **tray**: one slot per part per board, the part's own outline plus ``slide.load_clearance_mm``.

Everything is checked before it is written (F10.5): chutes never meet each other, every slide is at least its
minimum angle, every exit is centred on its spot within the part's allowance, the underside clears the board and
the parts, the gate opens exactly the slots of each step, every printed part fits the bed. Parts a gravity slide
cannot place are listed with the reason and placed as before. Off by default (``slide.enabled``).
"""
from __future__ import annotations

import fnmatch
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .. import datalib as DL

Q = 100
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS: Dict[str, Any] = {
    "enabled": False, "parts": "auto", "exclude": [], "layout": "auto", "decks": "auto", "gate": "pull",
    "tray": "batch", "indexer": "slider", "order": "auto", "tray_scale": "auto", "min_angle_deg": "auto",
    "load_clearance_mm": 0.6, "exit_clearance_mm": "auto", "settle_mm": "auto", "landing_gap_mm": 0.3,
    "max_height_mm": 120.0, "allow_small": False, "max_mass_g": 10.0, "print_tolerance_mm": 0.05,
    "actuator": "button", "layer_mm": 0.1, "kinds": "both",
}
KINDS = ("both", "smd", "tht")
GATES = ("pull", "lever", "sequential", "none")
SCHEMA: DL.Schema = {
    "id": ("str", True, None), "name": ("str", True, None), "rank": ("num", True, (0, 10000)),
    "match": ("list", True, None), "slides": ("bool", True, None), "reason": ("str", False, None),
    "small": ("bool", False, None), "travel": ("str", False, ("lying", "upright", "trough")),
    "keying": ("str", False, ("none", "leads", "shape", "mark")), "body": ("str", False, ("plastic", "ceramic", "metal")),
    "min_angle_deg": ("num", False, (20, 89)), "exit_clearance_mm": ("num", False, (0.02, 2)),
    "min_pitch_mm": ("num", False, (0.1, 10)), "prep": ("str", False, None), "notes": ("str", False, None),
    "stacks": ("bool", False, None),
}
WALL_MM = 1.2
GATE_T = 2.0
TRAY_T = 3.0
RAIL_W = 4.0


def settings(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """slide.* over the defaults; a printer's calibrated slide angle and exit clearance (A1 coupons) where they are
    left at auto."""
    st = dict(DEFAULTS)
    st.update((cfg or {}).get("slide") or {})
    jc = (cfg or {}).get("jig") or {}
    for k in ("min_angle_deg", "exit_clearance_mm"):
        if st.get(k) in (None, "auto") and jc.get("slide_" + k):
            st[k] = float(jc["slide_" + k])
    return st


def _extra(rec: Dict[str, Any]) -> List[str]:
    errs = []
    if rec.get("slides") and not rec.get("travel"):
        errs.append("a package that slides needs 'travel' (lying, upright or trough)")
    if not rec.get("slides") and not rec.get("reason"):
        errs.append("a package that does not slide needs the 'reason'")
    return errs


def packages(project_dir: str = "") -> List[Dict[str, Any]]:
    recs, _w = DL.load("slides", project_dir)
    return sorted(recs.values(), key=lambda r: float(r.get("rank", 0)))


def package_of(key: str, project_dir: str = "") -> Optional[Dict[str, Any]]:
    """The first package record (by rank) whose patterns match ``key`` ("lib:name", lower case)."""
    k = key.lower()
    for r in packages(project_dir):
        if any(fnmatch.fnmatchcase(k, p.lower()) for p in r.get("match") or []):
            return r
    return None


def _run_test(vec: Dict[str, Any], recs: Dict[str, Dict[str, Any]]) -> str:
    k = str(vec.get("part", "")).lower()
    got = None
    for r in sorted(recs.values(), key=lambda r: float(r.get("rank", 0))):
        if any(fnmatch.fnmatchcase(k, p.lower()) for p in r.get("match") or []):
            got = r
            break
    gid = got["id"] if got else None
    if gid != vec.get("expect"):
        return "matched %r, expected %r" % (gid, vec.get("expect"))
    if "slides" in vec and bool(got and got.get("slides")) != bool(vec["slides"]):
        return "slides %r, expected %r" % (bool(got and got.get("slides")), vec["slides"])
    return ""


def validate(paths: Optional[List[str]] = None, project_dir: str = "") -> Dict[str, Any]:
    return DL.validate_kind("slides", SCHEMA, _run_test, paths, project_dir, _extra)


# --------------------------------------------------------------------------------------------------------------- #
# eligibility
# --------------------------------------------------------------------------------------------------------------- #
def _key(fp) -> str:
    lib = (fp.lib_id or "").lower()
    return lib if ":" in lib else "%s:%s" % (lib, (fp.name or "").lower())


def _pitch(fp) -> float:
    from ..assembly import _pitch as P
    return P(fp)


def eligible(fp, st: Dict[str, Any], pm=None, t: float = 1.6, project_dir: str = "") -> Tuple[bool, str, Optional[Dict]]:
    """(slides, why not, package record) for one part."""
    pkg = package_of(_key(fp), project_dir)
    if pkg is None:
        return False, "no slide data for this package (%s): placed by hand" % (fp.name or fp.lib_id), None
    if not pkg.get("slides"):
        return False, pkg.get("reason") or "does not slide", pkg
    if pkg.get("small") and not st.get("allow_small"):
        return False, "%s: only with slide.allow_small (light parts stick by static)" % pkg["name"], pkg
    if pkg.get("min_pitch_mm") and _pitch(fp) < float(pkg["min_pitch_mm"]) - 1e-6:
        return False, "pitch %.2f mm is below %.2f mm" % (_pitch(fp), float(pkg["min_pitch_mm"])), pkg
    if pm is not None and pm.bbox:
        x0, y0, _z0, x1, y1, z1 = pm.bbox
        h = max(0.0, z1 - t)
        w = max(1e-3, min(x1 - x0, y1 - y0))
        mass = (x1 - x0) * (y1 - y0) * h / 1000.0 * 1.6                 # g, a rough body density
        if pkg.get("travel") == "lying" and h / w > 3.0:
            return False, "taller than three times its width: it topples in a slide", pkg
        if mass > float(st.get("max_mass_g", 10.0)):
            return False, "about %.0f g, above slide.max_mass_g" % mass, pkg
    return True, "", pkg


# --------------------------------------------------------------------------------------------------------------- #
# geometry helpers (grid frame "y_up": cell (i, j) covers x0 + [i, i+1] res, y1 - [j+1, j] res)
# --------------------------------------------------------------------------------------------------------------- #
def _qup(v: float) -> int:
    return int(math.ceil(v * Q - 1e-6))


def _dilate(cells: Set[Tuple[int, int]], r: int) -> Set[Tuple[int, int]]:
    out = set(cells)
    for (i, j) in cells:
        for dj in range(-r, r + 1):
            for di in range(-r, r + 1):
                out.add((i + di, j + dj))
    return out


def _shift(cells, di: int, dj: int) -> Set[Tuple[int, int]]:
    return {(i + di, j + dj) for i, j in cells}


class Part:
    """One slid part of board 0: where it lands, its outline cells (exit and load clearance), its height."""

    def __init__(self, fp, pkg, pm, st, res, X0, Y1, NX, NY, t):
        from .. import parts3d as P3
        self.fp, self.pkg, self.ref = fp, pkg, fp.ref
        tris = [tr for tr in pm.tris if max(tr[2], tr[5], tr[8]) > t + 0.01]
        x0, y0, _z0, x1, y1, z1 = pm.bbox
        self.h = max(0.2, z1 - t)                                # height above the board's face
        self.cx, self.cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0     # board coordinates
        ex = float(st["exit_clearance_mm"]) if st.get("exit_clearance_mm") not in (None, "auto") else \
            float(pkg.get("exit_clearance_mm", 0.15))
        self.exit_mm = ex
        self.angle = float(st["min_angle_deg"]) if st.get("min_angle_deg") not in (None, "auto") else \
            float(pkg.get("min_angle_deg", 55.0))
        env_e = P3.envelope(tris, X0, 0.0, res, NX, NY, ex, frame="y_up", ay1=Y1, exact=False)
        env_l = P3.envelope(tris, X0, 0.0, res, NX, NY, float(st["load_clearance_mm"]), frame="y_up", ay1=Y1,
                            exact=False)
        self.exit = {divmod(k, NX)[::-1] for k in env_e}
        self.load = {divmod(k, NX)[::-1] for k in env_l}
        self.ci = (self.cx - X0) / res
        self.cj = (Y1 - self.cy) / res
        dims = (x1 - x0, y1 - y0)
        self.size = max(dims)
        self.dims = dims
        self.travel = pkg.get("travel", "lying")
        se = st.get("settle_mm", "auto")
        self.settle = float(se) if se not in (None, "auto") else max(1.5 * self.size, self.h + 1.0 if
                                                                    self.travel == "upright" else 0.0)
        self.layout = "vertical"
        self.slot_di = self.slot_dj = 0                          # slot offset from its own spot, cells
        self.step = 1
        self.keyed = not fits_in(self.exit, self.load, self.ci, self.cj, 180)
        self.exact = bool(getattr(pm, "exact", False))           # a real 3D shape (not a box stand-in)


def _rot(cells, ci: float, cj: float, deg: int) -> Set[Tuple[int, int]]:
    """Cells turned by 0, 90, 180 or 270 degrees about (ci, cj) (cell units, centre of the part)."""
    out = set()
    for i, j in cells:
        x, y = i + 0.5 - ci, j + 0.5 - cj
        if deg == 90:
            x, y = -y, x
        elif deg == 180:
            x, y = -x, -y
        elif deg == 270:
            x, y = y, -x
        out.add((int(math.floor(x + ci)), int(math.floor(y + cj))))
    return out


def fits_in(part: Set[Tuple[int, int]], slot: Set[Tuple[int, int]], ci: float, cj: float, deg: int = 0,
            di: int = 0, dj: int = 0) -> bool:
    """Whether a part's outline (cells), turned by ``deg`` about its centre and moved by (di, dj), lies inside a
    slot's cells: it would go in. Tried at every offset within the slot's clearance (one cell either way)."""
    r = _rot(part, ci, cj, deg)
    for sj in (-1, 0, 1):
        for si in (-1, 0, 1):
            if all((i + di + si, j + dj + sj) in slot for i, j in r):
                return True
    return False


def _allowance(fp, pkg) -> Tuple[float, str]:
    """How far off its spot a part may land: a quarter of the pad width for chips, a quarter of the pitch for
    leaded parts, a quarter of the hole for through-hole leads (their tips find the hole's edge)."""
    if any(p.drill_w > 0 for p in fp.pads):
        d = min(p.drill_w for p in fp.pads if p.drill_w > 0)
        return d / 4.0, "a quarter of the %.2f mm hole" % d
    if pkg.get("id") in ("chip", "chip-0603", "smd-can"):
        w = min(min(p.w, p.h) for p in fp.pads) if fp.pads else 0.5
        return w / 4.0, "a quarter of the %.2f mm pad" % w
    pt = _pitch(fp)
    pt = pt if pt < 50 else 1.27
    return pt / 4.0, "a quarter of the %.2f mm pitch" % pt


# --------------------------------------------------------------------------------------------------------------- #
# the placer for one pass
# --------------------------------------------------------------------------------------------------------------- #
def plan_pass(view, side: str, kind: str, refs: Sequence[str], base: Dict[str, Any], st: Dict[str, Any],
              mounted: Optional[set] = None, paste_mm: float = 0.0, log: Optional[List[str]] = None) -> Dict[str, Any]:
    """The placer of one pass: ``kind`` "smd" or "tht", ``refs`` the parts of the pass, ``base`` the grid of the
    nest or jig the board lies in (y_up, possibly tiled for a batch). Returns the plan with its layered slide block,
    tray and gate grids, every check, the parts slid and the parts left out with the reason."""
    from ..jig import present_parts, view_meshes
    from ..layered import Layered
    t = float(view.board.thickness)
    res = float(base["res"])
    e = int(math.ceil((WALL_MM * 2 + 0.3) / res))            # the skirt hugs the base's outer wall
    nx0, ny0 = base["nx"], base["ny"]
    NX, NY = nx0 + 2 * e, ny0 + 2 * e
    X0, Y1 = float(base["ax0"]) - e * res, float(base["ay1"]) + e * res
    zt = float(base["rest"]) + t                              # the board's face, base frame (mm)
    by = {fp.ref: fp for fp in view.components()}
    want = [by[r] for r in refs if r in by]
    if isinstance(st.get("parts"), list):
        want = [fp for fp in want if fp.ref in set(st["parts"])]
    excl = set(st.get("exclude") or [])
    present = [fp for fp in present_parts(view, want, mounted) if fp.side == "top"]
    meshes = view_meshes(view, present + [fp for fp in want if fp not in present], log)
    parts: List[Part] = []
    left: List[Dict[str, Any]] = []
    for fp in want:
        if fp.ref in excl:
            left.append({"ref": fp.ref, "value": fp.value, "why": "left out (slide.exclude)"})
            continue
        pm = meshes.get(fp.ref)
        if pm is None or not pm.bbox:
            left.append({"ref": fp.ref, "value": fp.value, "why": "no 3D shape"})
            continue
        ok, why, pkg = eligible(fp, st, pm, t, getattr(view, "project_dir", "") or "")
        if not ok:
            left.append({"ref": fp.ref, "value": fp.value, "why": why})
            continue
        allow, awhy = _allowance(fp, pkg)
        pred = None
        p = Part(fp, pkg, pm, st, res, X0, Y1, NX, NY, t)
        # through-hole parts are held by their funnel until the leads are in: no drop
        drop = 0.25 * float(st["landing_gap_mm"]) if p.travel == "lying" else 0.0
        pred = p.exit_mm + float(st.get("print_tolerance_mm", 0.05)) + drop
        p.allow, p.allow_why, p.pred = allow, awhy, pred
        if pred > allow + 1e-9:
            left.append({"ref": fp.ref, "value": fp.value, "why": "predicted offset %.2f mm is more than %s (%.2f mm)"
                         % (pred, awhy, allow)})
            continue
        parts.append(p)
    gap = float(st["landing_gap_mm"])
    zb = zt + paste_mm + gap                                  # the block's underside over the board
    wall_c = max(1, int(math.ceil(WALL_MM / res)))
    # ---- layout: straight down where the slot fits above its spot, else along a ray (radial) ---------------------
    lay = str(st.get("layout", "auto"))

    def slot_cells(p: Part) -> Set[Tuple[int, int]]:
        return _shift(p.load, p.slot_di, p.slot_dj)

    def clashes(ps: Sequence[Part]) -> List[Tuple[Part, Part]]:
        foot = [(p, _dilate(slot_cells(p), wall_c)) for p in ps]
        out = []
        for a in range(len(foot)):
            for b in range(a + 1, len(foot)):
                if foot[a][1] & slot_cells(foot[b][0]):
                    out.append((foot[a][0], foot[b][0]))
        return out
    cx0 = sum(p.ci for p in parts) / len(parts) if parts else 0.0
    cy0 = sum(p.cj for p in parts) / len(parts) if parts else 0.0
    radial = []
    if lay in ("auto", "radial"):
        cl = clashes(parts)
        radial = sorted({id(p) for ab in cl for p in ab if p.travel != "upright"}) if lay == "auto" else \
            [id(p) for p in parts if p.travel != "upright"]
    scale = 1.0
    if radial:
        ts = st.get("tray_scale", "auto")
        tries = [float(ts)] if ts not in (None, "auto") else [1.0 + 0.1 * k for k in range(1, 21)]
        best = None
        for s in tries:
            for p in parts:
                if id(p) in radial:
                    p.layout = "radial"
                    p.slot_di = int(round((s - 1.0) * (p.ci - cx0)))
                    p.slot_dj = int(round((s - 1.0) * (p.cj - cy0)))
            if not clashes(parts):
                best = s
                break
        scale = best if best is not None else tries[-1]
    for a, b in clashes(parts):                               # what still clashes is placed by hand
        for p in (b, a):
            if p in parts:
                parts.remove(p)
                left.append({"ref": p.ref, "value": p.fp.value, "why": "no room for its slot in the tray"})
                break
    # ---- heights: the funnel, then the slide up to the tray -------------------------------------------------------
    for p in parts:
        p.zf = zb + p.settle                                  # the funnel's top
        d = math.hypot(p.slot_di, p.slot_dj) * res
        p.run = d
        p.zslot = p.zf + d * math.tan(math.radians(p.angle))  # where the slide meets the slot's bottom
    ztop = max([p.zslot + p.h + 1.0 for p in parts] + [zb + 5.0])
    cap = zt + float(st.get("max_height_mm", 120.0))
    while parts and ztop > cap:
        far = max(parts, key=lambda p: p.zslot)
        parts.remove(far)
        left.append({"ref": far.ref, "value": far.fp.value, "why": "its slide would be taller than "
                     "slide.max_height_mm"})
        ztop = max([p.zslot + p.h + 1.0 for p in parts] + [zb + 5.0])
    for p in parts:
        if p.run > 1e-6:
            p.slope = math.degrees(math.atan2(ztop - p.h - 1.0 - p.zf, p.run))
        else:
            p.slope = 90.0
    # ---- voids of board 0, and the chutes checked against each other ---------------------------------------------
    voids: Dict[str, Dict[Tuple[int, int], List[Tuple[int, int]]]] = {}
    for p in parts:
        voids[p.ref] = _voids(p, res, zt, zb, ztop)
    bad = _void_clashes(parts, voids, wall_c, _qup(WALL_MM))
    for ref in bad:
        p = next((x for x in parts if x.ref == ref), None)
        if p is not None:
            parts.remove(p)
            voids.pop(ref, None)
            left.append({"ref": ref, "value": p.fp.value, "why": "its chute meets another one (no second deck yet "
                                                                 "for it)"})
    # ---- release order and steps ---------------------------------------------------------------------------------
    gate = str(st.get("gate", "pull"))
    order = _order(parts, st)
    for k, p in enumerate(order, 1):
        p.step = k if gate == "sequential" else 1
    # ---- the slide block (every board of the batch) --------------------------------------------------------------
    offs = base.get("boards") or [(0.0, 0.0)]
    shifts = [(int(round(dx / res)), -int(round(dy / res))) for dx, dy in offs]
    Hb = base["H"]
    edge = [Hb[j][i] for j in range(ny0) for i in (0, nx0 - 1)] + [Hb[j][i] for i in range(nx0) for j in (0, ny0 - 1)]
    hb_edge_max, hb_edge_min = max(edge), min(edge)
    from ..jig import _inside_grid, outline_segments
    segs = outline_segments(view)
    board_cells: Set[Tuple[int, int]] = set()
    clr_c = max(1, int(math.ceil(0.5 / res)))
    gsegs = [((a_ - X0), (Y1 - b_), (c_ - X0), (Y1 - d_)) for a_, b_, c_, d_ in segs]
    ins = _inside_grid(gsegs, NX, NY, res)
    b0 = {(i, j) for j in range(NY) for i in range(NX) if ins[j][i]}
    b0 = _dilate(b0, clr_c)
    for di, dj in shifts:
        board_cells |= _shift(b0, di, dj)
    # obstacles: every present part not slid now (landed earlier or soldered): the underside clears it
    from .. import parts3d as P3
    slid = {p.ref for p in parts}
    relief: Dict[Tuple[int, int], int] = {}
    for fp in present:
        if fp.ref in slid or fp.ref not in meshes or fp.side != "top":
            continue
        tris = [tr for tr in meshes[fp.ref].tris if max(tr[2], tr[5], tr[8]) > t + 0.01]
        if not tris:
            continue
        env = P3.envelope(tris, X0, 0.0, res, NX, NY, 0.5, frame="y_up", ay1=Y1, exact=False)
        for k, (_lo, hi) in env.items():
            j, i = divmod(k, NX)
            for di, dj in shifts:
                c = (i + di, j + dj)
                relief[c] = max(relief.get(c, 0), _qup(hi - t + zt + gap))
    zt_q, zb_q, ztop_q = _qup(zt), _qup(zb), _qup(ztop)
    rail_c = max(2, int(math.ceil(RAIL_W / res)))
    per_board = str(st.get("tray", "batch")) == "per_board"
    gt = _gate(parts, shifts, NX, NY, rail_c, res, gate, per_board)
    along_y = gt.get("along") == "y"
    rail_top_q = ztop_q + _qup(GATE_T + 0.2)
    skirt_q = max(0, hb_edge_min - _qup(3.0))
    cols: List[List[List[Tuple[int, int, int]]]] = [[[] for _ in range(NX)] for _ in range(NY)]
    for j in range(NY):
        for i in range(NX):
            bi, bj = i - e, j - e
            if 0 <= bi < nx0 and 0 <= bj < ny0:
                lo = zb_q if (i, j) in board_cells else Hb[bj][bi] + 15
            else:
                ring = max(-bi if bi < 0 else bi - nx0 + 1, -bj if bj < 0 else bj - ny0 + 1)
                lo = hb_edge_max + 15 if ring <= int(math.ceil(0.3 / res)) else skirt_q
            lo = max(lo, relief.get((i, j), 0))
            on_rail = (i < rail_c or i >= NX - rail_c) if along_y else (j < rail_c or j >= NY - rail_c)
            top = rail_top_q if on_rail else ztop_q
            if lo < top:
                cols[j][i] = [(lo, top, 0)]
    # tray locating pins on the rails (two, at the far ends of one rail)
    pin_c = max(2, int(math.ceil(1.5 / res)))
    pins = [(rail_c // 2, rail_c // 2 + e), (rail_c // 2, NY - e - rail_c // 2 - 1)] if along_y else \
        [(rail_c // 2 + e, rail_c // 2), (NX - e - rail_c // 2 - 1, rail_c // 2)]
    for pi_, pj_ in pins:
        for dj in range(-pin_c, pin_c + 1):
            for di in range(-pin_c, pin_c + 1):
                if di * di + dj * dj <= pin_c * pin_c and 0 <= pi_ + di < NX and 0 <= pj_ + dj < NY:
                    c = cols[pj_ + dj][pi_ + di]
                    if c:
                        cols[pj_ + dj][pi_ + di] = [(c[0][0], rail_top_q + _qup(2.0), 0)]
    L = Layered(NX, NY, res, ["placer"])
    L.cols = cols
    for di, dj in shifts:
        for ref, vv in voids.items():
            for (i, j), ivs in vv.items():
                ii, jj = i + di, j + dj
                if 0 <= ii < NX and 0 <= jj < NY:
                    for a_, b_ in ivs:
                        L.set_range(ii, jj, a_, b_, None)
    # A10: how every chute is cleared (rod holes for the angled ones)
    clear = clean_out(parts, voids, L, res, ztop_q, wall_c, _qup(WALL_MM), rod_size(parts, res), shifts)
    zmin = min([c[0][0] for row in L.cols for c in row if c] + [0])
    if zmin:
        L.cols = [[[(a_ - zmin, b_ - zmin, m_) for a_, b_, m_ in c] for c in row] for row in L.cols]
    # ---- the tray ------------------------------------------------------------------------------------------------
    tray = _tray(parts, shifts, NX, NY, res, pins, pin_c, per_board)
    # ---- checks -------------------------------------------------------------------------------------------------
    checks = _checks(parts, voids, bad, gt, L, st, res, zt, zb, paste_mm, gap, base, NX, NY)
    checks["clean_out"] = {"ok": clear["ok"], "parts": clear["parts"]}
    checks["ok"] = checks["ok"] and clear["ok"]
    plan = {"kind": kind, "side": side, "grid": {"nx": NX, "ny": NY, "res": res, "ax0": X0, "ay1": Y1, "e": e,
                                                 "zmin_q": zmin},
            "layered": L, "tray": tray, "gate": gt, "parts": parts, "left": left, "scale": round(scale, 2),
            "ztop_mm": round(ztop - zt, 2), "zb_mm": round(zb - zt, 3), "zt_mm": zt, "checks": checks, "shifts": shifts,
            "board_offsets": offs, "per_board": per_board, "gate_kind": gate, "base": base,
            "rail_top_q": rail_top_q, "ztop_q": ztop_q, "clean_out": clear}
    return plan


def _voids(p: Part, res: float, zt: float, zb: float, ztop: float) -> Dict[Tuple[int, int], List[Tuple[int, int]]]:
    """The empty space of one part's path (board 0): the funnel (exit outline, from the board up to its top), a
    stepped taper to the load outline, the chute (straight down, or along the ray to the slot), the slot."""
    out: Dict[Tuple[int, int], List[Tuple[int, int]]] = {}

    def add(c, a, b):
        if b > a:
            out.setdefault(c, []).append((a, b))
    zf_q = _qup(p.zf)
    for c in p.exit:
        add(c, 0, zf_q)
    taper = _qup(0.5)
    ring = p.load - p.exit
    for c in ring:
        add(c, zf_q, zf_q + taper)
    if p.layout == "vertical":
        for c in p.load:
            add(c, zf_q if c in p.exit else zf_q + taper, _qup(ztop) + 1)
    else:
        # along the ray: every cell within the chute's half-width of the line from the spot to the slot
        di, dj = p.slot_di, p.slot_dj
        L = math.hypot(di, dj)
        ux, uy = di / L, dj / L
        hw_c = max(math.hypot(p.dims[0], p.dims[1]) / 2.0 / res, 1.0) + float(1)
        ht = _qup(p.h + 1.0)
        z_end = ztop - p.h - 1.0
        tanv = (z_end - p.zf) / max(1e-6, L * res)
        base = p.load
        bi = [c[0] for c in base]
        bj = [c[1] for c in base]
        i0, i1 = min(bi) - 2 + min(0, di), max(bi) + 2 + max(0, di)
        j0, j1 = min(bj) - 2 + min(0, dj), max(bj) + 2 + max(0, dj)
        for j in range(j0, j1 + 1):
            for i in range(i0, i1 + 1):
                vx, vy = i + 0.5 - p.ci, j + 0.5 - p.cj
                tt = vx * ux + vy * uy
                dd = abs(-vx * uy + vy * ux)
                if dd > hw_c or tt < -hw_c or tt > L + hw_c:
                    continue
                ts = max(0.0, min(L, tt))
                floor = _qup(p.zf + ts * res * tanv)
                add((i, j), max(zf_q, floor - _qup(0.2)), floor + ht)
        for c in _shift(p.load, di, dj):
            add(c, _qup(z_end) - _qup(0.2), _qup(ztop) + 1)
    return {c: _union(v) for c, v in out.items()}


def _union(ivs: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    for a, b in sorted(ivs):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _void_clashes(parts, voids, wall_c: int, wall_q: int) -> List[str]:
    """Parts whose chute comes within a wall of another part's chute (the later part of each pair)."""
    owner: Dict[Tuple[int, int], List[Tuple[int, int, str]]] = {}
    for p in parts:
        for c, ivs in voids[p.ref].items():
            for a, b in ivs:
                owner.setdefault(c, []).append((a, b, p.ref))
    bad: List[str] = []
    for p in parts:
        if p.ref in bad:
            continue
        hit = False
        for (i, j), ivs in voids[p.ref].items():
            for dj in range(-wall_c, wall_c + 1):
                for di in range(-wall_c, wall_c + 1):
                    for a2, b2, r2 in owner.get((i + di, j + dj), ()):
                        if r2 == p.ref or r2 in bad:
                            continue
                        if any(a2 < b + wall_q and b2 > a - wall_q for a, b in ivs):
                            hit = r2
                            break
                    if hit:
                        break
                if hit:
                    break
            if hit:
                break
        if hit:
            bad.append(max(p.ref, hit))
    return sorted(set(bad))


# --------------------------------------------------------------------------------------------------------------- #
# clearing a jam (A10)
# --------------------------------------------------------------------------------------------------------------- #
STRIP_T = 0.8               # the clearing strip's thickness: stiff enough to push, flexible enough to follow a slide
STRIP_BEND = 50.0           # the largest bend (deg) it follows: where a slide leaves the vertical drop and the funnel


def rod_size(parts: Sequence[Part], res: float) -> float:
    """The clearing strip's width (mm): through the narrowest funnel exit with room to spare, 1.0 to 2.2 mm."""
    dims = []
    for p in parts:
        ii = [i for i, _j in p.exit]
        jj = [j for _i, j in p.exit]
        if ii:
            dims.append(min(max(ii) - min(ii) + 1, max(jj) - min(jj) + 1) * res)
    return round(max(1.0, min(2.2, min(dims + [2.6]) - 0.4)), 2)


def clean_out(parts: Sequence[Part], voids: Dict[str, Dict[Tuple[int, int], List[Tuple[int, int]]]], L, res: float,
              ztop_q: int, wall_c: int, wall_q: int, rod_w: float, shifts: Sequence[Tuple[int, int]] = ((0, 0),)
              ) -> Dict[str, Any]:
    """How a part that sticks in its chute is got out (A10), chute by chute. Lift the placer straight off the
    board: it comes off as one (the magazines, the shuttle or gate and the tray stay in it, nothing spills) and
    every funnel's exit is open underneath. Push the printed clearing strip (``STRIP_T`` thick: stiff enough to
    push, flexible enough to follow a bend of up to ``STRIP_BEND`` degrees) up the chute from its exit: straight up
    a vertical chute; up the funnel and, bending, up an angled slide. The part comes free and drops out of the exit
    into your hand. Nothing is cut into the block for it (a hole beside a chute is a place a part could catch).
    ``L``, ``voids``, ``wall_*`` and ``shifts`` are kept for the checks of a later deck."""
    out = []
    paths = []
    for p in parts:
        if p.layout == "vertical" or (p.slot_di == 0 and p.slot_dj == 0):
            out.append({"ref": p.ref, "access": "straight", "ok": True, "bend_deg": 0.0,
                        "how": "the strip straight up from the funnel's exit"})
            paths.append(ztop_q / float(Q))
            continue
        Lc = math.hypot(p.slot_di, p.slot_dj)
        z_end = ztop_q / float(Q) - p.h - 1.0
        bend = round(90.0 - float(getattr(p, "slope", 90.0)), 1)
        paths.append(p.zf + math.hypot(Lc * res, z_end - p.zf))
        ok = bend <= STRIP_BEND
        out.append({"ref": p.ref, "access": "bend" if ok else "none", "ok": ok, "bend_deg": bend,
                    "how": ("the strip up the funnel from its exit, bending %.0f degrees up the slide" % bend) if ok
                    else "its slide bends %.0f degrees from the funnel: more than the strip follows (%.0f)" % (
                        bend, STRIP_BEND)})
    longest = max(paths + [10.0])
    return {"ok": all(x["ok"] for x in out), "parts": out, "rod_mm": [rod_w, STRIP_T, round(longest + 25.0, 0)],
            "how": "lift the placer straight off the board, push the clearing strip up the chute from below, and the "
                   "part drops out into your hand"}


def rod_heightmap(rod: Sequence[float], res: float = 0.1) -> Dict[str, Any]:
    """The clearing strip (A10), printed flat: a strip ``rod`` = [width, thickness, length] mm with a paddle to
    hold."""
    w, h, length = float(rod[0]), float(rod[1]), float(rod[2])
    pw, pl, ph = 12.0, 22.0, 3.0
    nx = int(math.ceil(length / res))
    ny = int(math.ceil(pw / res))
    H = [[0] * nx for _ in range(ny)]
    j0, j1 = int((pw - w) / 2.0 / res), int(math.ceil((pw + w) / 2.0 / res))
    for j in range(ny):
        for i in range(nx):
            x = (i + 0.5) * res
            if x <= pl:
                H[j][i] = _qup(ph)
            elif j0 <= j < j1:
                H[j][i] = _qup(h)
    return {"H": H, "nx": nx, "ny": ny, "res": res}


def _order(parts: Sequence[Part], st: Dict[str, Any]) -> List[Part]:
    """The release order: the order you set, else low and small parts first, and parts that land close together
    apart in the order."""
    od = st.get("order", "auto")
    if isinstance(od, list):
        pos = {r: k for k, r in enumerate(od)}
        return sorted(parts, key=lambda p: (pos.get(p.ref, len(pos)), p.ref))
    rest = sorted(parts, key=lambda p: (round(p.h, 1), p.size, p.ref))
    out: List[Part] = []
    while rest:
        pick = next((p for p in rest if not out or math.hypot(p.ci - out[-1].ci, p.cj - out[-1].cj) > 12), rest[0])
        rest.remove(pick)
        out.append(pick)
    return out


def _gate(parts, shifts, NX, NY, rail_c, res, kind: str, per_board: bool) -> Dict[str, Any]:
    """The gate along X; when that cannot work or is long, the gate along Y is tried and the shorter kept (the
    block's rails are then on the other two edges)."""
    gx = _gate_x(parts, shifts, NX, NY, rail_c, res, kind, per_board, False)
    if kind == "none" or not parts:
        return gx
    gy = _gate_x(parts, shifts, NY, NX, rail_c, res, kind, per_board, True)
    if gy.get("ok") and (not gx.get("ok") or gy["travel_mm"] < gx["travel_mm"] - 1e-6):
        return gy
    return gx


def _gate_x(parts, shifts, NX, NY, rail_c, res, kind: str, per_board: bool, along_y: bool) -> Dict[str, Any]:
    """The gate: a plate between the rails with a hole under every slot, moved along X. ``pull``: closed at 0, every
    hole lines up at one pitch. ``sequential``: hole of a part of step k lines up at k pitches. Returns the gate grid
    (in the block's grid, extended to the left by the travel) and the result of its check."""
    if kind == "none" or not parts:
        return {"kind": "none", "ok": True, "steps": 0}
    slots = []
    kp = max(p.step for p in parts)
    for b, (di, dj) in enumerate(shifts):
        for p in parts:
            # per board: board b's parts open at their own steps after the boards before it
            cells = _shift(p.load, p.slot_di + di, p.slot_dj + dj)
            if along_y:
                cells = {(j, i) for i, j in cells}          # the same search with X and Y swapped
            slots.append({"board": b, "ref": p.ref, "step": (b * kp + p.step) if per_board else p.step,
                          "cells": cells})
    allc = set()
    for s in slots:
        allc |= s["cells"]
    K = max(s["step"] for s in slots)
    # detent positions g_1 < ... < g_K (g_0 = 0: closed): at g_k exactly the slots of step k are open, and every
    # other hole lies where no slot is. A shift d is safe for step k' when no hole of a step-k' slot, moved by d,
    # meets any slot.
    rows: Dict[int, List[int]] = {}
    for (i, j) in allc:
        rows.setdefault(j, []).append(i)
    dmax = 3 * NX
    unsafe: Dict[int, Set[int]] = {}
    for s in slots:
        u = unsafe.setdefault(s["step"], set())
        for (i, j) in s["cells"]:
            for i2 in rows.get(j, ()):
                u.add(i2 - i)
    g = [0]
    found = True
    for k in range(1, K + 1):
        cand = g[-1] + 1
        while cand <= dmax:
            ok = all((g[k2] - cand) not in unsafe.get(k, ()) for k2 in range(0, k)) and \
                all((cand - g[k2]) not in unsafe.get(k2, ()) for k2 in range(1, k)) and \
                all((0 - cand) not in unsafe.get(k, ()) for _ in (0,))
            if ok:
                break
            cand += 1
        if cand > dmax:
            found = False
            break
        g.append(cand)
    if not found:
        return {"kind": kind, "ok": False, "why": "no gate positions open one step at a time", "steps": K}
    for s in slots:
        s["hole"] = _shift(s["cells"], -g[s["step"]], 0)
    # verify: at every detent exactly that step's slots are open, fully; at none is another slot partly open
    for k in range(0, K + 1):
        for s in slots:
            at = _shift(s["hole"], g[k], 0)
            if k == s["step"]:
                if at != s["cells"]:
                    return {"kind": kind, "ok": False, "why": "a slot does not open fully", "steps": K}
            elif at & allc:
                return {"kind": kind, "ok": False, "why": "a hole opens another slot", "steps": K}
    travel = g[-1]
    gx0 = -travel                                             # the gate reaches this far left when closed
    gw = NX - gx0 + int(math.ceil(15.0 / res))                # and a handle on the right
    H = [[0] * gw for _ in range(NY)]
    t_q = _qup(GATE_T)
    for j in range(rail_c + 1, NY - rail_c - 1):
        for i in range(gw):
            H[j][i] = t_q
    for s in slots:
        for (i, j) in s["hole"]:
            ii = i - gx0
            if 0 <= ii < gw and 0 <= j < NY:
                H[j][ii] = 0
    if along_y:                                           # back to the block's frame: the gate moves along Y
        H = [[H[j][i] for j in range(NY)] for i in range(gw)]
        gw, NY = NY, gw
    steps = []
    for k in range(1, K + 1):
        steps.append({"step": k, "travel_mm": round(g[k] * res, 2),
                      "opens": sorted("%s%s" % (s["ref"], "" if len(shifts) == 1 else "/b%d" % (s["board"] + 1))
                                      for s in slots if s["step"] == k)})
    return {"kind": kind, "ok": True, "H": H, "nx": gw, "ny": NY, "x0_cells": gx0, "along": "y" if along_y else "x", "detents_mm": [round(x * res, 2) for x in g[1:]],
            "travel_mm": round(travel * res, 2), "steps": K, "release": steps, "slots": len(slots),
            "per_board": per_board}


def _tray(parts, shifts, NX, NY, res, pins, pin_c, per_board: bool = False) -> Dict[str, Any]:
    """The loading tray: a plate with a slot per part per board (its reference engraved beside it where there is
    room), and the holes for the block's locating pins."""
    from .. import engrave as EG
    t_q = _qup(TRAY_T)
    H = [[t_q] * NX for _ in range(NY)]
    slots = []
    kp = max([p.step for p in parts] + [1])
    allslots = set()
    for di, dj in shifts:
        for p in parts:
            allslots |= _dilate(_shift(p.load, p.slot_di + di, p.slot_dj + dj), max(1, int(round(0.8 / res))))
    for b, (di, dj) in enumerate(shifts):
        for p in parts:
            cells = _shift(p.load, p.slot_di + di, p.slot_dj + dj)
            for (i, j) in cells:
                if 0 <= i < NX and 0 <= j < NY:
                    H[j][i] = 0
            ci = sum(c[0] for c in cells) / float(len(cells))
            cj = sum(c[1] for c in cells) / float(len(cells))
            slots.append({"ref": p.ref, "value": p.fp.value, "board": b + 1,
                          "step": (b * kp + p.step) if per_board else p.step, "at_cells": [ci, cj],
                          "cells": sorted(cells), "polarised": p.pkg.get("keying") in ("mark",) or
                          _polar(p.fp), "keyed": bool(p.keyed)})
    # the reference beside every slot (a 2 mm label in the flat plate, never into a slot)
    for sl in slots:
        ci, cj = sl["at_cells"]
        win = (max(0, int(ci) - 40), max(0, int(cj) - 40), min(NX, int(ci) + 40), min(NY, int(cj) + 40))
        snap = [row[win[0]:win[2]] for row in H[win[1]:win[3]]]
        lab = EG.stamp(H, NX, NY, res, sl["ref"], 2.0, _qup(0.4), [t_q], None, win)
        if lab:
            bad = any(H[j][i] != snap[j - win[1]][i - win[0]] and (i, j) in allslots
                      for j in range(win[1], win[3]) for i in range(win[0], win[2]))
            if bad:                                       # a label must not eat into a slot's wall
                for j in range(win[1], win[3]):
                    H[j][win[0]:win[2]] = snap[j - win[1]]
            else:
                sl["label"] = True
    r = pin_c + max(1, int(math.ceil(0.2 / res)))
    for pi_, pj_ in pins:
        for dj in range(-r, r + 1):
            for di in range(-r, r + 1):
                if di * di + dj * dj <= r * r and 0 <= pi_ + di < NX and 0 <= pj_ + dj < NY:
                    H[pj_ + dj][pi_ + di] = 0
    return {"H": H, "nx": NX, "ny": NY, "slots": slots}


def _polar(fp) -> bool:
    from .. import classify as C
    try:
        return bool(C.is_polarized(fp))
    except Exception:  # noqa: BLE001
        return False


def _checks(parts, voids, bad, gt, L, st, res, zt, zb, paste_mm, gap, base, NX, NY) -> Dict[str, Any]:
    from .. import printer as PR
    out: Dict[str, Any] = {}
    out["sweep"] = {"ok": not bad, "excluded": bad, "how": "every chute keeps a %.1f mm wall to every other one; the "
                                                         "underside clears every other part" % WALL_MM}
    angles = [(p.ref, round(p.slope, 1), p.angle) for p in parts]
    out["angle"] = {"ok": all(a >= m - 0.05 for _r, a, m in angles),
                    "flattest": min(angles, key=lambda x: x[1] - x[2]) if angles else None}
    land = []
    for p in parts:
        ex = p.exit
        ci = sum(c[0] for c in ex) / float(len(ex)) + 0.5
        cj = sum(c[1] for c in ex) / float(len(ex)) + 0.5
        off = math.hypot(ci - p.ci, cj - p.cj) * res
        land.append({"ref": p.ref, "exit_offset_mm": round(off, 3), "predicted_mm": round(p.pred, 3),
                     "allowance_mm": round(p.allow, 3), "ok": off <= res + 1e-6 and p.pred <= p.allow + 1e-9})
    out["landing"] = {"ok": all(x["ok"] for x in land), "parts": land}
    out["clearance"] = {"ok": zb - zt - paste_mm >= gap - 1e-6, "gap_mm": round(zb - zt - paste_mm, 3)}
    out["gate"] = {"ok": bool(gt.get("ok")), "steps": gt.get("steps", 0), "why": gt.get("why", "")}
    prof_bed = st.get("_bed_mm") or (PR.resolve({}).get("bed_mm") or [220, 220])
    bx, by_ = sorted(float(v) for v in prof_bed[:2])

    def fit(a, b):
        a, b = sorted((a, b))
        return a <= bx + 1e-6 and b <= by_ + 1e-6
    w, h = NX * res, NY * res
    gw, gh = gt.get("nx", 0) * res, gt.get("ny", 0) * res
    fits = fit(w, h) and (not gt.get("H") or fit(gw, gh))
    out["bed"] = {"ok": fits, "size_mm": [round(w, 1), round(h, 1)], "gate_mm": [round(gw, 1), round(gh, 1)],
                  "bed_mm": [bx, by_]}
    out["ok"] = all(v["ok"] for v in out.values() if isinstance(v, dict) and "ok" in v)
    return out


# --------------------------------------------------------------------------------------------------------------- #
# writing it
# --------------------------------------------------------------------------------------------------------------- #
def write(plan: Dict[str, Any], stem: str, title: str) -> Dict[str, Any]:
    """The STLs of one placer (``<stem>-slides.stl``, ``-tray.stl``, ``-gate.stl``) and their summary."""
    from ..jig import heightmap_mesh, mesh_check, write_stl
    files = {}
    meshes = {}
    tris = plan["layered"].mesh(0)
    write_stl(stem + "-slides.stl", tris, "PCB TestKit drop-in placer slides %s" % title)
    files["slides"] = os.path.basename(stem + "-slides.stl")
    meshes["slides"] = mesh_check(tris)
    vol = {"slides": sum(b - a for row in plan["layered"].cols for c in row for a, b, _m in c) / float(Q) *
           plan["grid"]["res"] ** 2}
    for key in ("tray", "gate"):
        g = plan[key]
        if not g.get("H"):
            continue
        tr = heightmap_mesh(g["H"], g["nx"], g["ny"], plan["grid"]["res"])
        write_stl("%s-%s.stl" % (stem, key), tr, "PCB TestKit drop-in placer %s %s" % (key, title))
        files[key] = os.path.basename("%s-%s.stl" % (stem, key))
        meshes[key] = mesh_check(tr)
        vol[key] = sum(sum(r) for r in g["H"]) / float(Q) * plan["grid"]["res"] ** 2
    write_rod(plan, stem, title, files, meshes, vol)
    return {"files": files, "mesh": meshes, "volume_mm3": {k: round(v, 0) for k, v in vol.items()}}


def write_rod(plan: Dict[str, Any], stem: str, title: str, files: Dict[str, str], meshes: Dict[str, Any],
              vol: Dict[str, float]) -> None:
    """The clearing strip (A10): ``<stem>-rod.stl``."""
    from ..jig import heightmap_mesh, mesh_check, write_stl
    co = plan.get("clean_out") or {}
    if not co.get("rod_mm"):
        return
    g = rod_heightmap(co["rod_mm"])
    tr = heightmap_mesh(g["H"], g["nx"], g["ny"], g["res"])
    write_stl(stem + "-rod.stl", tr, "PCB TestKit drop-in placer clearing strip %s" % title)
    files["rod"] = os.path.basename(stem + "-rod.stl")
    meshes["rod"] = mesh_check(tr)
    vol["rod"] = sum(sum(r) for r in g["H"]) / float(Q) * g["res"] ** 2


def summary(plan: Dict[str, Any], written: Optional[Dict[str, Any]] = None, density: float = 1.24,
            price_kg: float = 20.0) -> Dict[str, Any]:
    """What goes into the jig JSON, the guide and the timing: parts slid, left out, steps, checks, files, grams."""
    parts = plan["parts"]
    vol = sum((written or {}).get("volume_mm3", {}).values()) if written else 0.0
    grams = vol / 1000.0 * density
    return {"kind": plan["kind"], "side": plan["side"], "slid": [
        {"ref": p.ref, "value": p.fp.value, "package": p.pkg["id"], "travel": p.travel, "layout": p.layout,
         "keyed_by_shape": p.keyed,
         "step": p.step, "slope_deg": round(p.slope, 1), "predicted_mm": round(p.pred, 3),
         "allowance_mm": round(p.allow, 3), "prep": p.pkg.get("prep", "")} for p in parts],
        "left": plan["left"], "height_mm": plan["ztop_mm"], "tray_scale": plan["scale"], "gate": {
            k: v for k, v in plan["gate"].items() if k not in ("H",)}, "checks": plan["checks"],
        "tray_slots": [{k: v for k, v in s.items() if k != "cells"} for s in plan["tray"]["slots"]],
        "boards": len(plan["shifts"]), "per_board": plan["per_board"],
        "clean_out": {k: (plan.get("clean_out") or {}).get(k) for k in ("ok", "rod_mm", "parts", "how")},
        "files": (written or {}).get("files", {}), "mesh": (written or {}).get("mesh", {}),
        "grams": round(grams, 0), "cost": round(grams / 1000.0 * price_kg, 2),
        "grid": {k: plan["grid"][k] for k in ("ax0", "ay1", "nx", "ny", "res")}}


def loading_map_svg(plan: Dict[str, Any], esc) -> str:
    """A static top view of the tray: every slot with its reference, value, step and polarity mark, coloured per
    value (one reel or bag fills a colour)."""
    from ..layered import _rects
    g = plan["grid"]
    res = g["res"]
    W_, H_ = g["nx"] * res, g["ny"] * res
    vals = sorted({s["value"] for s in plan["tray"]["slots"]})
    pal = ["#2563eb", "#d97706", "#059669", "#dc2626", "#7c3aed", "#0891b2", "#be185d", "#4d7c0f", "#92400e",
           "#475569"]
    col = {v: pal[k % len(pal)] for k, v in enumerate(vals)}
    out = ["<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 %.1f %.1f' width='100%%' style='max-width:640px' "
           "role='img' aria-label='loading map'><rect x='0' y='0' width='%.1f' height='%.1f' fill='none' "
           "stroke='currentColor' stroke-opacity='.4'/>" % (W_, H_, W_, H_)]
    for s in plan["tray"]["slots"]:
        cells = {(i, j) for i, j in s["cells"]}
        for a, b, c, d in _rects(cells):
            out.append("<rect x='%.2f' y='%.2f' width='%.2f' height='%.2f' fill='%s' fill-opacity='.55'/>" % (
                a * res, b * res, (c - a) * res, (d - b) * res, col[s["value"]]))
        ci, cj = s["at_cells"]
        lab = s["ref"] + ((" #%d" % s["step"]) if plan["gate_kind"] == "sequential" else
                          (" x%d" % s["depth"]) if plan["gate_kind"] == "magazine" and s.get("depth") else "")
        out.append("<text x='%.2f' y='%.2f' font-size='%.1f' text-anchor='middle' fill='currentColor'>%s%s</text>" % (
            (ci + 0.5) * res, (cj + 0.5) * res - 0.6, max(1.2, min(3.0, 2.0)), esc(lab),
            " &#9650;" if s["polarised"] and not s["keyed"] else ""))
    out.append("</svg>")
    legend = " ".join("<span style='color:%s'>&#9632;</span> %s" % (col[v], esc(v)) for v in vals)
    return "".join(out) + "<p class='small'>%s</p>" % legend


def slide_coupon(path: str, angles=(45, 50, 55, 60, 65)) -> Dict[str, Any]:
    """The slide-and-funnel coupon (A1): one chute per angle, each ending in a funnel over a marked pad, for an
    0805 chip, a SOT-23 and an SOIC-8 dropped down each in turn."""
    from ..jig import heightmap_mesh, mesh_check, write_stl
    from ..layered import Layered
    res = 0.25
    nx, ny = int(round((len(angles) * 14.0 + 4.0) / res)), int(round(60.0 / res))
    L = Layered(nx, ny, res, ["coupon"])
    top = _qup(40.0)
    for j in range(ny):
        for i in range(nx):
            L.cols[j][i] = [(0, top, 0)]
    for k, a in enumerate(angles):
        x0 = 2.0 + 14.0 * k
        w = 7.0                                           # an SOIC-8 is the widest (6 mm) + clearance
        run = (40.0 - 8.0) / math.tan(math.radians(a))
        for j in range(ny):
            y = (j + 0.5) * res
            for i in range(nx):
                x = (i + 0.5) * res
                if not (x0 + 3.0 <= x <= x0 + 3.0 + w):
                    continue
                if y <= 8.0:                               # the funnel: straight down onto the pad
                    if x0 + 4.0 <= x <= x0 + 9.0:
                        L.set_range(i, j, 0, _qup(8.0), None)
                elif y <= 8.0 + run:
                    fl = 8.0 + (y - 8.0) * math.tan(math.radians(a))
                    L.set_range(i, j, _qup(max(8.0, fl - 0.2)), _qup(min(40.0, fl + 4.0)), None)
    tris = L.mesh(0)
    write_stl(path, tris, "PCB TestKit slide coupon")
    return {"angles": list(angles), "mesh": mesh_check(tris)}


# --------------------------------------------------------------------------------------------------------------- #
# every pass of a board
# --------------------------------------------------------------------------------------------------------------- #
def build_placers(design, aplan: Dict[str, Any], grids: Dict[str, Any], file_for, smd_info: Sequence[Dict[str, Any]] = (),
                  log: Optional[List[str]] = None, plans: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """A placer for every pass that has parts to slide (``slide.enabled``): the SMD passes soldered in house (on
    the paste-print nest, or on a base adapter made for the first side) and the hand passes (on the placement
    jig). Returns one summary per placer (``jig["placers"]``); files through ``file_for(tag, ext)``. ``plans``, when
    given, gets every placer's full plan for the placer video: {"plan", "summary", "boards" (the board offsets of
    the batch, mm), "without" (parts not on the board while it is used, the slid ones included)}."""
    from ..jig import build_placement_jig
    from ..sides import view
    from .. import material as M
    from .. import printer as PR
    st = settings(design.cfg)
    if not st.get("enabled"):
        return []
    prof = PR.resolve(design.cfg, getattr(design, "project_dir", "") or "", getattr(design, "user_config", None))
    st["_bed_mm"] = prof.get("bed_mm")
    rigid = M.get(str(((design.cfg.get("jig") or {}).get("materials") or {}).get("rigid") or
                      (prof.get("inventory") or ["petg"])[0])) or M.get("petg") or {}
    out: List[Dict[str, Any]] = []
    done: Set[str] = set()
    mag = str(st.get("tray", "batch")) == "magazine"
    from ..batch import layout as batch_layout
    bbx = design.board.outline_bbox()
    n_boards = int(batch_layout(design.cfg, bbx.w, bbx.h)["count"])
    kinds = str(st.get("kinds", "both")).lower()
    kinds = {"smd", "tht"} if kinds not in ("smd", "tht") else {kinds}
    for ph in aplan.get("phases") or []:
        side = ph["side"]
        if {"smd": "smd", "hand": "tht"}.get(ph["kind"]) not in kinds:
            done |= set(ph.get("parts") or [])          # not chosen (slide.kinds): placed as before
            continue
        v = view(design, side)
        base_file = None
        if ph["kind"] == "smd" and ph.get("by") == "house":
            kind = "smd"
            base = grids.get("nest_%s" % side)
            if mag:
                base = {"H": [[0]]}                   # the magazine placer sits on the board itself
            if not base or not base.get("H"):
                g: Dict[str, Any] = {}
                path = file_for("placer-smd-%s-base" % side, "stl")
                build_placement_jig(v, [], path, None, grid_out=g, mounted=set(done), nest=True, log=log)
                base, base_file = g, path
            info = next((x for x in smd_info if x.get("side") == side), None) or {}
            paste = float((info.get("stencil") or {}).get("thickness_mm", 0.12))
        elif ph["kind"] == "hand":
            kind = "tht"
            base = (grids.get(side) or {}).get("placement")
            paste = 0.0
            if not base or not base.get("H"):
                out.append({"kind": kind, "side": side, "slid": [], "left": [], "note": "no placement jig (the single-jig "
                                                                                       "workflow): no placer"})
                done |= set(ph["parts"])
                continue
        else:
            done |= set(ph.get("parts") or [])
            continue
        try:
            if mag and kind == "tht":
                # through-hole parts stand on their leads and do not stack: a slot per part per board instead,
                # released one board at a time
                pl = plan_pass(v, side, kind, ph["parts"], base, dict(st, tray="per_board"), mounted=set(done),
                               paste_mm=paste, log=log)
            elif mag:
                from .magazine import plan_magazine
                # the nest's stencil pins of this board and its neighbours: the placer's underside pockets over them
                ng = grids.get("nest_%s" % side) or {}
                bo = ng.get("boards") or [(0.0, 0.0)]
                st["_avoid"] = [(px + bx - ax, py + by_ - ay) for px, py in (ng.get("stencil_pins") or [])
                                for ax, ay in bo for bx, by_ in bo]
                pl = plan_magazine(v, side, kind, ph["parts"], st, n_boards, mounted=set(done), paste_mm=paste, log=log)
            else:
                pl = plan_pass(v, side, kind, ph["parts"], base, st, mounted=set(done), paste_mm=paste, log=log)
        except Exception as e:  # noqa: BLE001 - a placer never costs the run
            out.append({"kind": kind, "side": side, "slid": [], "left": [], "note": "placer not made: %r" % e})
            done |= set(ph["parts"])
            continue
        tag = "placer-%s-%s" % (kind, side)
        written = None
        if base_file and not pl["parts"]:                 # nothing slides on this side: no base adapter either
            try:
                os.remove(base_file)
            except OSError:
                pass
            base_file = None
        if pl["parts"]:
            stem = file_for(tag, "stl")[:-4]
            if pl.get("magazine"):
                from .magazine import write as mag_write
                written = mag_write(pl, stem, "%s %s side" % (design.board.name, side))
            else:
                written = write(pl, stem, "%s %s side" % (design.board.name, side))
        sm = summary(pl, written, float(rigid.get("density_g_cm3") or 1.24), float(rigid.get("price_per_kg") or 20))
        if pl.get("magazine"):
            sm["magazine"] = {k: ([{a: b for a, b in m.items() if a != "cells"} for m in x] if k == "magazines" else x)
                              for k, x in pl["magazine"].items()}
        if base_file:
            sm["files"]["base"] = os.path.basename(base_file)
        if pl["parts"]:
            from ..htmlkit import esc
            svg = loading_map_svg(pl, esc)
            mp = file_for(tag + "-map", "svg")
            with open(mp, "w", encoding="utf-8") as fh:
                fh.write(svg.split("<p class='small'>")[0])
            sm["files"]["map"] = os.path.basename(mp)
            sm["map_html"] = svg
        sm["material"] = rigid.get("name", "PETG")
        out.append(sm)
        if plans is not None and pl["parts"]:
            on = set(done) | set(ph["parts"])
            slid = {p.ref for p in pl["parts"]}
            bo = pl.get("board_offsets") or [(0.0, 0.0)]
            if pl.get("magazine"):
                bo = (grids.get("nest_%s" % side) or {}).get("boards") or bo
            from ..stencil import wanted as _stencil
            nest_g = grids.get("nest_%s" % side) if kind == "smd" else None
            plans.append({"plan": pl, "summary": sm, "boards": [list(map(float, b)) for b in bo],
                          "without": sorted(fp.ref for fp in design.board.footprints if fp.ref and
                                            (fp.ref not in on or fp.ref in slid)),
                          "pass_parts": sorted(ph["parts"]), "nest": nest_g if nest_g and nest_g.get("H") else None,
                          "paste": kind == "smd" and _stencil(design.cfg) and bool((nest_g or {}).get("stencil_pins"))})
        done |= set(ph["parts"])
    return out


def timing(placers: Sequence[Dict[str, Any]], n: int, place_part_s: float = 6.0, load_part_s: float = 2.5,
           setup_s: float = 15.0, step_s: float = 3.0) -> Dict[str, Any]:
    """Loading and dropping a batch of ``n`` against placing the same parts by hand (seconds): every slot loaded,
    the placer put on and lifted off once, a few seconds per gate step."""
    slid = sum(len(p.get("slid") or []) for p in placers)
    steps = sum(max(1, int((p.get("gate") or {}).get("steps") or 1)) for p in placers if p.get("slid"))
    used = sum(1 for p in placers if p.get("slid"))
    by_hand = n * slid * place_part_s
    placer = n * slid * load_part_s + used * setup_s + steps * step_s
    mags = [p for p in placers if p.get("slid") and (p.get("gate") or {}).get("kind") == "magazine"]
    if mags:                                     # a magazine placer: put on every board in turn, one press each
        placer = n * slid * load_part_s + len(mags) * n * (5.0 + step_s)
    return {"parts_per_board": slid, "boards": n, "by_hand_s": round(by_hand, 1), "with_placer_s": round(placer, 1),
            "saved_s": round(by_hand - placer, 1)}


def suggest(design, n_boards: int) -> Optional[Dict[str, Any]]:
    """The open decision (F10.7): a placer is worth it with a batch of 4 or more and 10 or more parts that slide."""
    from ..assembly import phase_plan
    from ..jig import view_meshes
    from ..sides import view
    if settings(design.cfg).get("enabled") or n_boards < 4:
        return None
    st = settings(design.cfg)
    count = 0
    for ph in phase_plan(design).get("phases") or []:
        if ph["kind"] not in ("smd", "hand"):
            continue
        v = view(design, ph["side"])
        by = {fp.ref: fp for fp in v.components()}
        fps = [by[r] for r in ph["parts"] if r in by]
        ms = view_meshes(v, fps)
        t = float(v.board.thickness)
        count += sum(1 for fp in fps if eligible(fp, st, ms.get(fp.ref), t)[0])
    if count < 10:
        return None
    return {"parts": count, "boards": n_boards}
