"""The hinged jig pair with a briefcase latch (E4): the two jigs of the matched pair (E2) become one folding piece.

A hinge along one edge (``jig.hinge``: ``print_in_place`` (the default) | ``pin`` | ``slotted`` | ``living`` |
``none``), a latch on the opposite edge (``jig.latch``: ``briefcase`` | ``snap`` | ``magnet`` | ``screw`` | ``none``).
Folding the holding jig over is the cover step, latching makes the stack rigid for the flip, unlatching and swinging the
placement jig away is the unload.

The hinge axis lies along the chosen edge outside the frame, at the height where both jigs lie face up side by side
when unfolded (exactly as they are printed): half-way between the bench and the closed stack's top, so the fold is a
half turn about it. The knuckles alternate between the jigs along the edge (each at least 8 mm long), the outer two
on the placement jig. Every knuckle is a round barrel about the axis with a 45-degree underside (no supports) and a
web that joins it to its own jig; its hole has a 45-degree roof. The axis lies far enough out that no knuckle ever
reaches the other jig's body while the pair folds.

``print_in_place`` (1.3.2, a door hinge since 1.3.3): both jigs and the hinge are one STL, printed unfolded. The
knuckles are equal round barrels on one axis; the pin is printed with the placement jig's knuckles and runs through the
hinge leaf's knuckles with ``jig.hinge_gap_mm`` (0.3 mm) around it and between them, so the hinge comes off the
printer working and cannot come apart. The leaf joins the holding jig through a dovetail slide, closed at both ends:
the holding jig comes straight down the last part of the fold (over tall parts) and the placement jig lifts straight
off the soldered leads, while the hinge itself stays snug and no part of it is taller than the holding jig. When the unfolded pair does not fit the printer bed on any edge,
the jigs are printed apart and joined by a pin (``pin``: a 3 mm steel rod, a piece of filament or the printed pin).

Motion checks: the holding jig's solid is turned about the axis in steps (2 degrees where it is near the board) from
closed to open and checked against every part's real shape and the PCB; a collision near the hinge makes the toolkit
try a slotted hinge (the last part of the closing motion straight down) and then the other edges. The swing of the
placement jig after the flip is checked against the soldered leads that now point up: the slot is made long enough to
lift the placement jig straight off them, and stays closed, so the hinge never comes apart (``lift_off``, open hooks,
is gone since 1.3.2 and means a slotted hinge).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .geometry import BBox

Q = 100
Mesh = Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]
HINGES = ("none", "pin", "print_in_place", "lift_off", "slotted", "living")
SQ2 = math.sqrt(2.0)
LATCHES = ("briefcase", "snap", "magnet", "screw", "none")
EDGES = ("y1", "y0", "x1", "x0")         # board coordinates: y1 = the edge at the larger y (south in KiCad's view)
EDGE_WORD = {"y1": "south", "y0": "north", "x1": "east", "x0": "west"}
WORD_EDGE = {v: k for k, v in EDGE_WORD.items()}


def settings(jc: Dict[str, Any]) -> Dict[str, Any]:
    return {"hinge": str(jc.get("hinge", "print_in_place")).lower(), "latch": str(jc.get("latch", "auto")).lower(),
            "edge": str(jc.get("hinge_edge", "auto")).lower(), "clr": float(jc.get("hinge_clearance_mm", 0.35)),
            "pin_d": float(jc.get("hinge_pin_mm", 3.0)), "knuckle_r": float(jc.get("hinge_knuckle_mm", 4.5)),
            "latch_every": float(jc.get("latch_every_mm", 120.0)), "latch_force": float(jc.get("latch_force_n", 15.0)),
            "magnet": str(jc.get("magnet", "6x3")), "step_deg": float(jc.get("hinge_step_deg", 2.0)),
            "max_slot": float(jc.get("hinge_max_slot_mm", 16.0)), "gap": float(jc.get("hinge_gap_mm", 0.3)),
            "printed_pin": float(jc.get("hinge_printed_pin_mm", 4.0))}


# the slide between the one-piece hinge's leaf and the holding jig (mm): a dovetail tongue on the leaf in a closed
# dovetail groove of a rail block on the holding jig, both printed standing (no overhang), the tongue at the groove's
# lower end; the groove is ``travel`` longer than the tongue
SLIDE = {"neck": 1.5, "wide": 2.5, "depth": 3.0, "tongue": 7.0, "v0": 1.5, "cap": 1.2, "back": 1.6, "wall": 1.5}


def dims(st: Dict[str, Any], one_piece: bool) -> Dict[str, float]:
    """The hinge's sizes: the pin's radius, the holes' radius, the knuckles' radius (a 1.6 mm wall above the hole's
    45-degree roof), the clearance between knuckles, and how far out the axis lies (``off``: no knuckle, its
    45-degree underside included, reaches the other jig's body at any angle; one piece: room for the slide too)."""
    if one_piece:
        pin_r = st["printed_pin"] / 2.0
        hole_r = pin_r + st["gap"]
        clr = st["gap"]
    else:
        pin_r = st["pin_d"] / 2.0
        hole_r = pin_r + 0.15
        clr = st["clr"]
    r_k = max(st["knuckle_r"], hole_r * SQ2 + 1.6)
    off = r_k * SQ2 + clr
    out = {"pin_r": pin_r, "hole_r": hole_r, "clr": clr, "r_k": r_k, "off": off}
    if one_piece:
        g = st["gap"]
        rail = SLIDE["depth"] + g + SLIDE["back"]               # the rail block, from its mouth to the holding jig
        mouth = r_k + 0.6                                         # the leaf barrel turns clear of the rail block
        out.update(off=max(off, mouth + rail), mouth=mouth, rail=rail,
                   min_knuckle=max(10.0, 2 * (SLIDE["wide"] + g + SLIDE["wall"]) + 0.5),
                   slide_fixed=SLIDE["v0"] + SLIDE["tongue"] + g + SLIDE["cap"])
    return out


def unfolded_size(E: BBox, edge: str, d: Dict[str, float]) -> Tuple[float, float]:
    """(along the hinge, across it) of the pair lying unfolded, as it is printed in one piece."""
    along = E.w if edge in ("y0", "y1") else E.h
    across = 2 * (E.h if edge in ("y0", "y1") else E.w) + 2 * d["off"]
    return along, across


def fits_bed(size: Tuple[float, float], bed: Sequence[float]) -> bool:
    a, b = size
    return (a <= bed[0] and b <= bed[1]) or (a <= bed[1] and b <= bed[0])


# ----------------------------------------------------------------------------------------------------------- #
# Meshes (closed, outward-facing)
# ----------------------------------------------------------------------------------------------------------- #
def box(x0, y0, z0, x1, y1, z1) -> Mesh:
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6),
         (3, 0, 4), (3, 4, 7)]
    return v, f


def holed_prism(a0: float, a1: float, rect: Tuple[float, float, float, float], hole: Tuple[float, float, float],
                axis: str = "x", n: int = 24, slot: float = 0.0) -> Mesh:
    """A block from a0 to a1 along ``axis`` whose cross-section is the rectangle (u0, v0, u1, v1) with a round hole
    (cu, cv, r) through it: a knuckle. Cross-section u, v = (y, z) for an x axis, (x, z) for a y axis. ``slot``: the
    hole is a slot reaching that far below its centre (a slotted hinge: the pin runs down in it)."""
    u0, v0, u1, v1 = rect
    cu, cv0, r = hole
    cv = cv0 - slot / 2.0                              # the slot's middle: rays from here reach every point of it
    angs = [2 * math.pi * k / n for k in range(n)]
    corners = [math.atan2(v - cv, u - cu) % (2 * math.pi) for u, v in ((u1, v1), (u0, v1), (u0, v0), (u1, v0))]
    angs = sorted(set([round(a, 9) for a in angs + corners]))

    def outer(a):
        dx, dy = math.cos(a), math.sin(a)
        ts = []
        if abs(dx) > 1e-12:
            ts += [(u1 - cu) / dx, (u0 - cu) / dx]
        if abs(dy) > 1e-12:
            ts += [(v1 - cv) / dy, (v0 - cv) / dy]
        t = min(t for t in ts if t > 0)
        return cu + dx * t, cv + dy * t
    def inner(a):
        if slot <= 0:
            return cu + r * math.cos(a), cv + r * math.sin(a)
        dx, dy = math.cos(a), math.sin(a)
        lo_, hi_ = 0.0, r + slot
        for _ in range(40):                            # the stadium is convex: bisect along the ray
            m_ = (lo_ + hi_) / 2.0
            px, py = cu + dx * m_, cv + dy * m_
            qy = min(max(py, cv0 - slot), cv0)
            if math.hypot(px - cu, py - qy) <= r:
                lo_ = m_
            else:
                hi_ = m_
        return cu + dx * lo_, cv + dy * lo_
    ring = [(outer(a), inner(a)) for a in angs]
    m = len(ring)

    def P(a, uv):
        return (a, uv[0], uv[1]) if axis == "x" else (uv[0], a, uv[1])
    verts: List[Tuple[float, float, float]] = []
    for a in (a0, a1):
        for o, i in ring:
            verts.append(P(a, o))
            verts.append(P(a, i))
    faces: List[Tuple[int, int, int]] = []

    def o_(side, k):
        return side * 2 * m + 2 * (k % m)

    def i_(side, k):
        return side * 2 * m + 2 * (k % m) + 1
    for k in range(m):
        # the end faces (ring between outer and inner), the outer wall and the hole's wall
        faces += [(o_(0, k), i_(0, k), i_(0, k + 1)), (o_(0, k), i_(0, k + 1), o_(0, k + 1))]
        faces += [(o_(1, k), o_(1, k + 1), i_(1, k + 1)), (o_(1, k), i_(1, k + 1), i_(1, k))]
        faces += [(o_(0, k), o_(0, k + 1), o_(1, k + 1)), (o_(0, k), o_(1, k + 1), o_(1, k))]
        faces += [(i_(0, k), i_(1, k), i_(1, k + 1)), (i_(0, k), i_(1, k + 1), i_(0, k + 1))]
    return orient(verts, faces)


def cylinder(a0: float, a1: float, cu: float, cv: float, r: float, axis: str = "x", n: int = 16) -> Mesh:
    verts = []
    for a in (a0, a1):
        verts.append((a, cu, cv) if axis == "x" else (cu, a, cv))
        for k in range(n):
            t = 2 * math.pi * k / n
            u, v = cu + r * math.cos(t), cv + r * math.sin(t)
            verts.append((a, u, v) if axis == "x" else (u, a, v))
    faces = []
    for k in range(n):
        a, b = 1 + k, 1 + (k + 1) % n
        faces.append((0, b, a))
        faces.append((n + 1, n + 1 + a, n + 1 + b))
        faces += [(a, b, n + 1 + b), (a, n + 1 + b, n + 1 + a)]
    return orient(verts, faces)


def orient(verts, faces) -> Mesh:
    vol = 0.0
    for a, b, c in faces:
        A, B, C = verts[a], verts[b], verts[c]
        vol += A[0] * (B[1] * C[2] - B[2] * C[1]) - A[1] * (B[0] * C[2] - B[2] * C[0]) + A[2] * (B[0] * C[1] - B[1] * C[0])
    return (verts, [(a, c, b) for a, b, c in faces] if vol < 0 else list(faces))


def tris(mesh: Mesh) -> List[Tuple]:
    v, f = mesh
    return [(v[a], v[b], v[c]) for a, b, c in f]


# ----------------------------------------------------------------------------------------------------------- #
# Frames: board coordinates <-> each jig's print frame
# ----------------------------------------------------------------------------------------------------------- #
class Frames:
    """Board (x, y, z: 0 = the board's underside) to each jig's print frame. Holding jig: X = x - ox, Y = y - oy,
    Z = t + support - z (turned over). Placement jig: X = x - ax0, Y = ay1 - y, Z = z + rest."""

    def __init__(self, gh: Dict[str, Any], gp: Dict[str, Any], t: float):
        self.ox, self.oy, self.sup = gh["ox"], gh["oy"], gh["support"]
        self.ax0, self.ay1, self.rest = gp["ax0"], gp["ay1"], gp["rest"]
        self.t = t

    def hold(self, x, y, z):
        return (x - self.ox, y - self.oy, self.t + self.sup - z)

    def place(self, x, y, z):
        return (x - self.ax0, self.ay1 - y, z + self.rest)


def to_frame(mesh: Mesh, fn) -> Mesh:
    v, f = mesh
    out = [fn(*p) for p in v]
    return orient(out, f)


# ----------------------------------------------------------------------------------------------------------- #
# The plan
# ----------------------------------------------------------------------------------------------------------- #
def _segments(a0: float, a1: float, n_min_len: float, clr: float) -> List[Tuple[float, float, int]]:
    """Knuckles along a0..a1: (start, end, owner 0 = placement, 1 = holding), alternating, odd count."""
    L = a1 - a0
    n = max(3, int(L // max(n_min_len + clr, 1.0)))
    n = min(n, 9)
    if n % 2 == 0:
        n -= 1
    w = (L - (n - 1) * clr) / n
    return [(a0 + k * (w + clr), a0 + k * (w + clr) + w, k % 2) for k in range(n)]


def plan(view: Any, E: BBox, grids: Dict[str, Any], meshes: Dict[str, Any], jc: Dict[str, Any],
         stops: Sequence[Dict[str, float]] = ()) -> Dict[str, Any]:
    """The hinge and latch for the matched pair of one view: the edge, the axis, the knuckles, the latch, the motion
    checks, and the notes. ``meshes``: the parts' 3D shapes in the view."""
    st = settings(jc)
    out: Dict[str, Any] = {"hinge": st["hinge"], "latch": "none", "notes": []}
    if st["hinge"] not in HINGES or st["hinge"] == "none":
        return out
    t = float(view.board.thickness)
    gh, gp = grids["holding"], grids["placement"]
    sup, rest = gh["support"], gp["rest"]
    z_ax = (t + sup - rest) / 2.0                       # unfolded, both jigs lie flat on the bench (board z)
    kind = st["hinge"]
    if kind == "lift_off":
        out["notes"].append("lift_off (open hooks the jigs could come apart on) is gone since 1.3.2: a captive slotted "
                            "hinge lifts the placement jig straight off the leads instead")
        kind = "slotted"
    one = kind == "print_in_place"
    bed = [float(x) for x in ((view.cfg.get("batch") or {}).get("bed_mm") or [220.0, 220.0])]
    env = _part_env(view, gh, meshes)
    order = [WORD_EDGE.get(st["edge"], st["edge"])] if st["edge"] != "auto" else _edge_order(view, E, gh, env)
    order = [e for e in order if e in EDGES]
    if one:
        d1 = dims(st, True)
        fit = [e for e in order if fits_bed(unfolded_size(E, e, d1), bed)]
        if not fit:
            sz = unfolded_size(E, order[0], d1)
            out["notes"].append("one piece refused: the unfolded pair (%.0f x %.0f mm) does not fit the %.0f x %.0f mm "
                                "printer bed (batch.bed_mm) on any edge; the jigs are printed apart and joined by a pin"
                                % (sz[0], sz[1], bed[0], bed[1]))
            one, kind = False, "pin"
        else:
            order = fit
    d = dims(st, one)
    # the longest slot / slide: two pieces, what the closed stack holds (the knuckles stay above the bench); one
    # piece, what the holding jig's height at the hinge holds (the rail block is never taller than the jig)
    s_max = round(max(0.0, min(st["max_slot"], z_ax + rest - d["r_k"] - 0.5)), 1)

    def s_edge(edge: str) -> float:
        if not one:
            return s_max
        sg_ = 1.0 if edge in ("y1", "x1") else -1.0
        along_x_ = edge in ("y0", "y1")
        lo_, hi_ = (E.x0, E.x1) if along_x_ else (E.y0, E.y1)
        h_ = _edge_height(gh, "hold", sg_, along_x_, lo_, hi_, 1.0)
        return round(max(0.0, min(st["max_slot"], h_ - d["slide_fixed"])), 1)
    chosen = None
    tried = []
    for edge in order:
        r = _try_edge(view, E, gh, gp, env, edge, z_ax, d, st, s_edge(edge))
        tried.append(r)
        if r["fold_ok"]:
            chosen = r
            break
    if chosen is None:
        chosen = min(tried, key=lambda r: (r["fold_hits"], EDGES.index(r["edge"])))
        out["notes"].append("no edge lets the holding jig fold over without touching a part (%s): the hinge is on the "
                            "%s edge; fold it slowly past %s" % (
                                ", ".join("%s %d" % (EDGE_WORD[r["edge"]], r["fold_hits"]) for r in tried),
                                EDGE_WORD[chosen["edge"]], ", ".join(chosen["fold_parts"][:4]) or "the parts"))
    # the slot (two pieces) or slide (one piece): as long as the fold needs, and as the soldered leads stand into the
    # placement jig after the flip (it lifts straight off them before it swings); never longer than there is room
    # for, and always closed
    s_max = s_edge(chosen["edge"])
    slot = chosen["slot"]
    how = ("the holding jig rides on a %.1f mm slide in its hinge leaf" if one else "the pin runs in a %.1f mm slot")
    if slot > 0:
        out["notes"].append("%s: a plain hinge would sweep %s on the %s edge; %s, so the holding jig comes straight "
                            "down for the last %.1f mm" % (
                                "sliding hinge" if one else "slotted hinge", ", ".join(chosen["fold_parts"][:3]),
                                EDGE_WORD[chosen["edge"]], how % min(slot, s_max), min(slot, s_max)))
    lead = _lead_stickout(view, jc)
    need = round(lead + 0.5, 1) if lead > 0.5 else 0.0
    if need > 0 and kind != "living":
        slot = max(slot, need)
        out["notes"].append("%s: after the flip the leads stand %.1f mm into the placement jig; %s, so the placement "
                            "jig lifts straight off them before it swings away" % (
                                "sliding hinge" if one else "slotted hinge", lead, how % min(slot, s_max)))
    if slot > s_max:
        if need > s_max:
            out["notes"].append("the hinge has room for %.1f mm of travel, less than the %.1f mm the leads stand out: "
                                "trim them to %.1f mm before you swing the placement jig away (jig.lead_trim_mm)" % (
                                    s_max, lead, max(0.0, s_max - 0.5)))
        slot = round(s_max, 1)
    if kind in ("pin", "slotted"):
        kind = "slotted" if slot > 0 else "pin"
    if kind == "living":
        mm = jc.get("multi_material") or {}
        if not mm.get("allow"):
            out["notes"].append("living hinge refused: it needs a flexible material printed with the jig "
                                "(jig.multi_material.allow and a flexible material on hand); a pin hinge instead")
            kind = "slotted" if slot > 0 else "pin"
    out.update(hinge=kind, one_piece=one, edge=chosen["edge"], edge_word=EDGE_WORD[chosen["edge"]], axis=chosen["axis"],
               z_axis=round(z_ax, 3), knuckle_r=round(d["r_k"], 3), pin_d=round(2 * d["pin_r"], 2),
               hole_d=round(2 * d["hole_r"], 2), clearance_mm=d["clr"], slot_mm=round(slot, 1),
               knuckles=chosen["knuckles"], fold={"ok": chosen["fold_ok"], "hits": chosen["fold_hits"],
                                                   "parts": chosen["fold_parts"], "step_deg": st["step_deg"]},
               swing={"lead_mm": round(lead, 2), "lift_mm": round(min(lead + 0.5, slot), 2) if lead > 0 else 0.0},
               tried=[{"edge": EDGE_WORD[r["edge"]], "ok": r["fold_ok"], "slot": r["slot"], "hits": r["fold_hits"]}
                      for r in tried])
    if one:
        out["print_in_place"] = True
        out["slide"] = {"mouth": round(d["mouth"], 3), "rail": round(d["rail"], 3), "travel_mm": round(slot, 1)}
        sz = unfolded_size(E, chosen["edge"], d)
        out["unfolded_mm"] = [round(sz[0], 1), round(sz[1], 1)]
    lt = _latch(view, E, chosen, z_ax, jc, st, env, grids, bed if one else None, d)
    out["notes"] += lt.pop("notes", [])
    out.update(lt)
    return out


def _part_env(view: Any, gh: Dict[str, Any], meshes: Dict[str, Any]) -> Dict[int, Tuple[float, float, str]]:
    """{holding-grid cell: (lowest, highest, ref)} of every part (board z), on a 1 mm grid."""
    from . import parts3d as P3
    k = 4
    res = gh["res"] * k
    nx, ny = int(math.ceil(gh["nx"] / k)), int(math.ceil(gh["ny"] / k))
    out: Dict[int, Tuple[float, float, str]] = {}
    for ref, pm in meshes.items():
        for key, (lo, hi) in P3.envelope(pm.tris, gh["ox"], gh["oy"], res, nx, ny, 0.3, exact=False).items():
            cur = out.get(key)
            if cur is None or hi > cur[1]:
                out[key] = (min(lo, cur[0]) if cur else lo, hi, ref)
    out[-1] = (res, nx, ny)            # the grid itself
    return out


def _edge_order(view: Any, E: BBox, gh: Dict[str, Any], env) -> List[str]:
    """Edges by preference: the longer ones first, and among those the one with the fewest tall parts near it (no
    finger notch: those are on the left and right of the board)."""
    res, nx, ny = env[-1]
    bb = view.board.outline_bbox()

    def tall_near(edge):
        n = 0
        for key, (lo, hi, _r) in env.items():
            if key < 0 or hi < view.board.thickness + 8.0:
                continue
            j, i = divmod(key, nx)
            x, y = gh["ox"] + (i + 0.5) * res, gh["oy"] + (j + 0.5) * res
            d = {"y1": E.y1 - y, "y0": y - E.y0, "x1": E.x1 - x, "x0": x - E.x0}[edge]
            if d < 15.0:
                n += 1
        return n
    long_y = E.w >= E.h
    pref = ["y1", "y0", "x1", "x0"] if long_y else ["x1", "x0", "y1", "y0"]
    return sorted(pref, key=lambda e: (pref.index(e) // 2, tall_near(e), pref.index(e)))


def _try_edge(view, E: BBox, gh, gp, env, edge: str, z_ax: float, d: Dict[str, float], st,
              s_max: float = 1e9) -> Dict[str, Any]:
    clr, off = d["clr"], d["off"]
    if edge in ("y0", "y1"):
        a0, a1 = E.x0, E.x1
        c = (E.y1 + off) if edge == "y1" else (E.y0 - off)
    else:
        a0, a1 = E.y0, E.y1
        c = (E.x1 + off) if edge == "x1" else (E.x0 - off)
    knuckles = [{"from": round(s, 3), "to": round(e, 3), "jig": "holding" if o else "placement"}
                for s, e, o in _segments(a0, a1, d.get("min_knuckle", 8.0), clr)]
    axis = {"edge": edge, "along": "x" if edge in ("y0", "y1") else "y", "at": round(c, 3), "z": round(z_ax, 3)}
    pts = _jig_points(view, gh)
    hits, parts = _fold_sweep(view, gh, gp, env, axis, 0.0, st["step_deg"], pts)
    slot = 0.0
    if hits:
        # the smallest slot that clears: the holding jig comes straight down that far after turning (bisected to
        # 0.5 mm; at most the deepest pocket plus 3 mm)
        deep = (gh["support"] * Q - min(min(r) for r in gh["H"] if r)) / float(Q)
        hi = min(max(2.0, deep + 3.0), s_max)
        if hi > 0 and not _fold_sweep(view, gh, gp, env, axis, hi, st["step_deg"], pts)[0]:
            lo = 0.0
            while hi - lo > 0.5:
                mid = round((lo + hi) / 2.0, 2)
                if _fold_sweep(view, gh, gp, env, axis, mid, st["step_deg"], pts)[0]:
                    lo = mid
                else:
                    hi = mid
            slot, hits = round(hi, 1), 0
    return {"edge": edge, "axis": axis, "knuckles": knuckles, "fold_ok": hits == 0, "fold_hits": hits,
            "fold_parts": sorted(set(parts)), "slot": slot}


def _jig_points(view, gh, k: int = 6) -> List[Tuple[float, float, float]]:
    """Sample points of the holding jig's solid, closed on the board (board coordinates): every k-th cell's pocket
    surface, a point above it and the middle of its column."""
    t = float(view.board.thickness)
    top = t + gh["support"]
    pts = []
    for j in range(0, gh["ny"], k):
        row = gh["H"][j]
        for i in range(0, gh["nx"], k):
            h = row[i]
            if h <= 0:
                continue
            x, y = gh["ox"] + (i + 0.5) * gh["res"], gh["oy"] + (j + 0.5) * gh["res"]
            low = top - h / float(Q)
            for z in (low, low + 1.5, (low + top) / 2.0):
                pts.append((x, y, z))
    return pts


def fold_slide(deg: float, slot: float) -> float:
    """How far the holding jig is slid out along its slot (its own up, closed) at ``deg`` from closed while it
    folds: none lying open as printed, all of it once it is past standing up (slid while it stands between 90 and 60
    degrees), so it turns down onto the board with the pin at the slot's far end and then comes straight down."""
    if slot <= 0 or deg >= 90.0:
        return 0.0
    return slot if deg <= 60.0 else slot * (90.0 - deg) / 30.0


def _fold_sweep(view, gh, gp, env, axis, slot: float, step: float,
                pts: Optional[List[Tuple[float, float, float]]] = None) -> Tuple[int, List[str]]:
    """Turn the holding jig about the pin (slid out along its slot by :func:`fold_slide`: the last part of the motion
    is then straight down) from closed to standing up (100 degrees: past that it is far from the board), and count
    where its solid meets a part or the PCB. The pin stays where it is (it is the placement jig's): the slot turns
    with the holding jig."""
    res, nx, ny = env[-1]
    t = float(view.board.thickness)
    zc = axis["z"]
    along_x = axis["along"] == "x"
    c = axis["at"]
    # the far side of the jig goes up first: turning the "1" edges' way is negative in (u = across, v = up)
    side = -1.0 if axis["edge"] in ("y1", "x1") else 1.0
    pts = list(pts if pts is not None else _jig_points(view, gh))
    bb = view.board.outline_bbox()
    hits = 0
    parts: List[str] = []
    angles = [a for a in _frange(step, 40.0, step)] + [a for a in _frange(40.0 + 3 * step, 100.0, 3 * step)]
    for deg in angles:
        a = math.radians(deg) * side
        ca, sa = math.cos(a), math.sin(a)
        lift = fold_slide(deg, slot)
        n_here = 0
        for x, y, z in pts:
            u = (y if along_x else x) - c
            v = z + lift - zc
            u2, v2 = u * ca - v * sa, u * sa + v * ca
            z2 = zc + v2
            if z2 < -0.5:
                continue                     # below the placement jig's frame: the open jig lies on the bench there
            p2 = c + u2
            X, Y = (x, p2) if along_x else (p2, y)
            key_i, key_j = int((X - gh["ox"]) / res), int((Y - gh["oy"]) / res)
            if 0 <= key_i < nx and 0 <= key_j < ny:
                e = env.get(key_j * nx + key_i)
                if e and e[0] - 0.2 <= z2 <= e[1] + 0.2:
                    n_here += 1
                    parts.append(e[2])
                    continue
            if bb.x0 <= X <= bb.x1 and bb.y0 <= Y <= bb.y1 and -0.2 <= z2 <= t + 0.2:
                n_here += 1
                parts.append("PCB")
        hits += n_here
    return hits, parts


def _frange(a: float, b: float, s: float) -> List[float]:
    out = []
    x = a
    while x <= b + 1e-9:
        out.append(round(x, 6))
        x += s
    return out


def _lead_stickout(view: Any, jc: Dict[str, Any]) -> float:
    """How far the leads of the held parts stand out of the board's underside into the placement jig when it swings
    away (before they are soldered and clipped): the placement jig's lead room less half a millimetre, or
    ``jig.lead_trim_mm`` when you trim them shorter first."""
    from .jig import select_parts
    sel = select_parts(view)[0]
    if not any(p.is_tht for fp in sel for p in fp.pads):
        return 0.0
    trim = jc.get("lead_trim_mm")
    room = float(jc.get("placement_clearance_mm", 10.0)) - 0.5
    return max(0.0, min(room, float(trim)) if trim not in (None, "auto") else room)


def _latch(view, E: BBox, chosen, z_ax: float, jc, st, env, grids: Optional[Dict[str, Any]] = None,
           bed: Optional[Sequence[float]] = None, d: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """The latch(es) on the edge opposite the hinge, clear of every part. A briefcase latch that does not fit (the
    walls too low at the latch, the edge too short, the unfolded pair too long for the bed: ``bed`` and the hinge's
    ``d``) becomes a snap latch, with a note saying why."""
    from . import material as M
    kind = st["latch"]
    if kind == "auto":
        kind = "snap" if max(E.w, E.h) < 60.0 else "briefcase"
    if kind not in LATCHES or kind == "none":
        return {"latch": "none", "latches": []}
    opp = {"y1": "y0", "y0": "y1", "x1": "x0", "x0": "x1"}[chosen["edge"]]
    along = (E.x0, E.x1) if opp in ("y0", "y1") else (E.y0, E.y1)
    L = along[1] - along[0]
    n = 2 if L > st["latch_every"] else 1
    at = [along[0] + L * (k + 1) / (n + 1) for k in range(n)]
    pos = [{"edge": EDGE_WORD[opp], "along": round(a, 2)} for a in at]
    out: Dict[str, Any] = {"latch": kind, "latch_edge": opp, "latches": pos}
    if kind == "briefcase":
        why = "the plan has no jig grids" if grids is None else ""
        if grids is not None:
            got = _draw_latch(view, opp, at, along, grids, jc, st)
            if isinstance(got, str):
                why = got
            else:
                ext = got["extent"]
                if bed is not None and d is not None:
                    sz = unfolded_size(E, chosen["edge"], d)
                    sz = (sz[0], sz[1] + ext["base_mm"] + ext["catch_mm"])
                    if not fits_bed(sz, bed):
                        why = ("with the latch the unfolded pair is %.0f x %.0f mm, more than the %.0f x %.0f mm bed"
                               % (sz[0], sz[1], bed[0], bed[1]))
                if not why:
                    for p_, g_ in zip(pos, got["latches"]):
                        p_.update(g_)
                    out["briefcase"] = dict(got["summary"], above_mm=ext["above_mm"])
                    out["notes"] = [got["note"]]
                    if bed is not None and d is not None:
                        out["unfolded_mm"] = [round(sz[0], 1), round(sz[1], 1)]
                    return out
        kind = out["latch"] = "snap"
        out["notes"] = ["briefcase latch made a snap latch: " + why]
    if kind == "snap":
        rid = str(((jc.get("materials") or {}).get("rigid")) or "petg")
        mat = M.get(rid) or M.get("petg") or {"modulus_mpa": 2100}
        E_mpa = float(mat.get("modulus_mpa", 2100))
        F, b, th, delta = st["latch_force"], 8.0, 2.0, 1.0
        I = b * th ** 3 / 12.0
        beam = (3.0 * E_mpa * I * delta / max(0.1, F)) ** (1.0 / 3.0)
        out["snap"] = {"beam_mm": round(beam, 1), "thickness_mm": th, "width_mm": b, "hook_mm": delta,
                       "force_n": F, "material": mat.get("name", rid)}
    if kind == "magnet":
        d, h = (float(x) for x in st["magnet"].lower().split("x"))
        out["magnet"] = {"d_mm": d, "h_mm": h, "pockets": len(pos) * 2, "glue_gap_mm": 0.1}
        out["warning"] = "keep magnets 5 mm from parts with ferrous leads; the guide lists them"
    return out


def _draw_latch(view, opp: str, at: Sequence[float], along: Tuple[float, float], grids: Dict[str, Any], jc, st):
    """The briefcase draw latch (:mod:`pcbtestkit.drawlatch`) at each position ``at`` on edge ``opp``: the lever on
    the jig whose wall is taller there (it needs about 21 mm), the catch at the other's far face. Returns
    {"latches": [per position: base, wall heights, width], "summary", "note", "extent"} or why it does not fit."""
    from . import drawlatch as DL
    from . import material as M
    gh, gp = grids["holding"], grids["placement"]
    t = float(view.board.thickness)
    pdir = getattr(view, "project_dir", "") or ""
    rid = str(((jc.get("materials") or {}).get("rigid")) or "petg")
    full = M.get(rid, view.cfg, pdir) or M.get("petg") or {"name": rid, "modulus_mpa": 2100, "tensile_mpa": 50}
    mat = {k: full.get(k) for k in DL.MAT_FIELDS}
    nozzle = 0.4
    try:
        from . import printer as PR
        nozzle = float(PR.for_design(view).get("nozzle_mm", 0.4) or 0.4)
    except Exception:  # noqa: BLE001 - no printer profile: a 0.4 mm nozzle
        pass
    line, layer = 1.125 * nozzle, 0.2
    stack = t + gh["support"] + gp["rest"]                  # bed to bed, closed
    along_x = opp in ("y0", "y1")
    sg = 1.0 if opp in ("y1", "x1") else -1.0
    reach = DL.SPAN_MAX / 2.0 + 1.0
    rows, best = [], None
    for a in at:
        lo, hi = max(along[0], a - reach), min(along[1], a + reach)
        hh = _edge_height(gh, "hold", sg, along_x, lo, hi, 1.0)
        hpl = _edge_height(gp, "place", sg, along_x, lo, hi, 1.0)
        tried = []
        for base, hb, hc in sorted((("holding", hh, hpl), ("placement", hpl, hh)), key=lambda r: -r[1]):
            dd = DL.design_cached(hb, hc, stack - hb - hc, mat, st["latch_force"], st["gap"], line, layer)
            if dd["ok"]:
                break
            tried.append("on the %s jig: %s" % (base, dd["why"]))
        else:
            return "; ".join(tried)
        half = dd["width_mm"] / 2.0 + 2.0
        if a - half < along[0] or a + half > along[1]:
            return "the %.0f mm latch does not fit the %.0f mm edge" % (dd["width_mm"], along[1] - along[0])
        rows.append({"base": base, "h_base_mm": hb, "h_catch_mm": hc, "gap_mm": stack - hb - hc,
                     "width_mm": dd["width_mm"]})
        if best is None or dd["force_band"][0] < best[1]["force_band"][0]:
            best = (base, dd)
    base, dd = best
    sm = DL.summary(dd)
    sm.update(base=base, material=dd["material"], mat=mat, force_n=st["latch_force"], gap_mm=st["gap"],
              line_mm=line, layer_mm=layer)
    ext = DL.extent(dd)
    other = "placement" if base == "holding" else "holding"
    note = ("briefcase latch%s: a draw latch printed in place, its lever on the %s jig and its catch at the %s jig's "
            "far face; it clamps %.0f N (%.0f-%.0f N within the 0.25 mm print tolerance), %.1f N at the lever's lip "
            "opens it. The %s bail is its spring: a %.0f x %.2f x %.1f mm crossbar, %.2f %% strain held (%.2f %% "
            "allowed). As printed its bail stands %.1f mm above the jig (it reaches over the other jig when closed). "
            "First fold: open the lever and tip the bail out; then hook the bail in the notch and press the "
            "lever flat." % ("es" if len(at) > 1 else "", base, other, sm["clamp_n"], sm["clamp_band_n"][0],
                             sm["clamp_band_n"][1], sm["open_lip_n"], dd["material"], sm["crossbar_mm"][0],
                             sm["crossbar_mm"][1], sm["crossbar_mm"][2], sm["strain_pct"], sm["strain_allowed_pct"],
                             ext["above_mm"]))
    return {"latches": rows, "summary": sm, "note": note, "extent": ext}


# ----------------------------------------------------------------------------------------------------------- #
# Geometry for the files
# ----------------------------------------------------------------------------------------------------------- #
def _ccw(poly: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    ar = 0.0
    for k in range(len(poly)):
        (x0, y0), (x1, y1) = poly[k], poly[(k + 1) % len(poly)]
        ar += x0 * y1 - x1 * y0
    return list(poly) if ar >= 0 else list(poly[::-1])


def _dedupe(pts: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    out: List[Tuple[float, float]] = []
    for p in pts:
        if not out or math.hypot(p[0] - out[-1][0], p[1] - out[-1][1]) > 1e-7:
            out.append(p)
    while len(out) > 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-7:
        out.pop()
    return out


def _clip_v(poly: List[Tuple[float, float]], lo: float, hi: float) -> List[Tuple[float, float]]:
    """A convex polygon cut to lo <= v <= hi."""
    def cut(pts, keep, level):
        out = []
        for k in range(len(pts)):
            p, q = pts[k], pts[(k + 1) % len(pts)]
            kp, kq = keep(p), keep(q)
            if kp:
                out.append(p)
            if kp != kq:
                out.append((p[0] + (q[0] - p[0]) * (level - p[1]) / (q[1] - p[1]), level))
        return out
    pts = cut(poly, lambda p: p[1] >= lo - 1e-9, lo)
    return _dedupe(cut(pts, lambda p: p[1] <= hi + 1e-9, hi)) if len(pts) >= 3 else []


def _circle(cu: float, cv: float, r: float, n: int = 48) -> List[Tuple[float, float]]:
    return [(cu + r * math.cos(2 * math.pi * k / n), cv + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def _stadium(cu: float, v1: float, v2: float, r: float, roof: bool = False, n: int = 48) -> List[Tuple[float, float]]:
    """The disks of radius r about (cu, v1) and (cu, v2) (v1 <= v2) and what lies between, counter-clockwise; ``roof``:
    a 45-degree roof above the upper disk (a hole that prints without sagging)."""
    m = n // 2                                    # a multiple of 4: 45 and 135 degrees are samples
    r = r / math.cos(math.pi / (2 * m))           # drawn round the circle: its flat sides never come inside r
    pts = []
    for k in range(m + 1):
        if roof and m // 4 < k < 3 * m // 4:
            if k == m // 4 + 1:
                pts.append((cu, v2 + r * SQ2))
            continue
        a = math.pi * k / m
        pts.append((cu + r * math.cos(a), v2 + r * math.sin(a)))
    for k in range(m + 1):
        a = math.pi + math.pi * k / m
        pts.append((cu + r * math.cos(a), v1 + r * math.sin(a)))
    return _dedupe(pts)


def _rect(u0: float, v0: float, u1: float, v1: float) -> List[Tuple[float, float]]:
    u0, u1 = min(u0, u1), max(u0, u1)
    return [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]


def _exit(poly: List[Tuple[float, float]], o: Tuple[float, float], d: Tuple[float, float]) -> float:
    """How far a ray from o (inside the convex, counter-clockwise polygon, or on its edge) runs before it leaves it."""
    best = None
    for k in range(len(poly)):
        p, q = poly[k], poly[(k + 1) % len(poly)]
        ex, ey = q[0] - p[0], q[1] - p[1]
        L = math.hypot(ex, ey)
        if L < 1e-12:
            continue
        nx_, ny_ = ey / L, -ex / L
        dn = d[0] * nx_ + d[1] * ny_
        if dn <= 1e-12:
            continue
        tt = ((p[0] - o[0]) * nx_ + (p[1] - o[1]) * ny_) / dn
        if best is None or tt < best:
            best = tt
    return max(0.0, best if best is not None else 0.0)


def star_prism(a0: float, a1: float, o: Tuple[float, float], pieces: List[List[Tuple[float, float]]],
               hole: Optional[List[Tuple[float, float]]] = None, axis: str = "x") -> Tuple[Mesh, Optional[float]]:
    """A prism from a0 to a1 along ``axis`` whose cross-section is the union of convex pieces that all hold the point
    o (u, v), less an optional convex hole around o. Cross-section u, v = (y, z) for an x axis, (x, z) for a y axis.
    Returns the closed mesh and the thinnest wall around the hole (mm)."""
    pieces = [p for p in pieces if len(p) >= 3]
    angs = {round(2 * math.pi * k / 96, 7) for k in range(96)}
    for poly in pieces + ([hole] if hole else []):
        for u, v in poly:
            if math.hypot(u - o[0], v - o[1]) > 1e-6:
                angs.add(round(math.atan2(v - o[1], u - o[0]) % (2 * math.pi), 7))
    A: List[float] = []
    for an in sorted(angs):
        if not A or an - A[-1] > 1e-5:
            A.append(an)
    if len(A) > 3 and 2 * math.pi - A[-1] + A[0] < 1e-5:
        A.pop()

    def ring(an, polys):
        d = (math.cos(an), math.sin(an))
        r = max(_exit(p_, o, d) for p_ in polys)
        return (o[0] + d[0] * r, o[1] + d[1] * r), r
    outer = [ring(an, pieces) for an in A]
    inner = [ring(an, [hole]) for an in A] if hole else None
    wall = min(ro - ri for (_, ro), (_, ri) in zip(outer, inner)) if inner else None

    def P(a, uv):
        return (a, uv[0], uv[1]) if axis == "x" else (uv[0], a, uv[1])
    m = len(A)
    verts: List[Tuple[float, float, float]] = []
    faces: List[Tuple[int, int, int]] = []
    if inner:
        for a in (a0, a1):
            for k in range(m):
                verts.append(P(a, outer[k][0]))
                verts.append(P(a, inner[k][0]))

        def o_(side, k):
            return side * 2 * m + 2 * (k % m)

        def i_(side, k):
            return side * 2 * m + 2 * (k % m) + 1
        for k in range(m):
            faces += [(o_(0, k), i_(0, k), i_(0, k + 1)), (o_(0, k), i_(0, k + 1), o_(0, k + 1))]
            faces += [(o_(1, k), o_(1, k + 1), i_(1, k + 1)), (o_(1, k), i_(1, k + 1), i_(1, k))]
            faces += [(o_(0, k), o_(0, k + 1), o_(1, k + 1)), (o_(0, k), o_(1, k + 1), o_(1, k))]
            faces += [(i_(0, k), i_(1, k), i_(1, k + 1)), (i_(0, k), i_(1, k + 1), i_(0, k + 1))]
    else:
        verts = [P(a0, o)] + [P(a0, outer[k][0]) for k in range(m)] + [P(a1, o)] + [P(a1, outer[k][0]) for k in range(m)]
        c1 = m + 1
        for k in range(m):
            k1 = (k + 1) % m
            faces += [(0, 1 + k1, 1 + k), (c1, c1 + 1 + k, c1 + 1 + k1),
                      (1 + k, 1 + k1, c1 + 1 + k1), (1 + k, c1 + 1 + k1, c1 + 1 + k)]
    return orient(verts, faces), wall


def _edge_height(g: Dict[str, Any], kind: str, sg: float, along_x: bool, a0: float, a1: float, ov: float) -> float:
    """The lowest column (mm, from the jig's print bed) of a jig's cells within ``ov`` of its hinge-side face, between
    a0 and a1 along the hinge: how high a knuckle's web may reach into the jig and still be inside it."""
    res, nx, ny, H = g["res"], g["nx"], g["ny"], g["H"]
    k = max(1, int(math.ceil(ov / res)))
    if along_x:
        x0g = g["ox"] if kind == "hold" else g["ax0"]
        i0, i1 = (a0 - x0g) / res, (a1 - x0g) / res
        cols = range(max(0, int(i0)), min(nx, int(math.ceil(i1))))
        hi_y = sg > 0                              # the face is the jig's larger-y side (board)
        if kind == "hold":
            rows = range(ny - k, ny) if hi_y else range(0, k)
        else:                                      # the placement jig's grid runs the other way in y
            rows = range(0, k) if hi_y else range(ny - k, ny)
    else:
        cols = range(nx - k, nx) if sg > 0 else range(0, k)
        if kind == "hold":
            j0, j1 = (a0 - g["oy"]) / res, (a1 - g["oy"]) / res
        else:
            j0, j1 = (g["ay1"] - a1) / res, (g["ay1"] - a0) / res
        rows = range(max(0, int(j0)), min(ny, int(math.ceil(j1))))
    vals = [H[j][i] for j in rows for i in cols]
    return min(vals) / float(Q) if vals else 0.0


def _turn(hp: Dict[str, Any]):
    """The half turn about the hinge axis (board coordinates): closed <-> unfolded for the holding jig."""
    c, z_ax = hp["axis"]["at"], hp["z_axis"]
    if hp["axis"]["along"] == "x":
        return lambda x, y, z: (x, 2 * c - y, 2 * z_ax - z)
    return lambda x, y, z: (2 * c - x, y, 2 * z_ax - z)


def _prism_au(poly: List[Tuple[float, float]], lo, hi, along_x: bool) -> Mesh:
    """A prism standing along v over a convex polygon in (a, u) (a along the hinge, u across it); ``lo`` / ``hi``: its
    bottom and top, a number or a function of (a, u) (a slanted end, e.g. a 45-degree underside)."""
    poly = _ccw(poly)
    f_lo = lo if callable(lo) else (lambda a, u, z=lo: z)
    f_hi = hi if callable(hi) else (lambda a, u, z=hi: z)

    def P(a, u, v):
        return (a, u, v) if along_x else (u, a, v)
    n = len(poly)
    verts = [P(a, u, f_lo(a, u)) for a, u in poly] + [P(a, u, f_hi(a, u)) for a, u in poly]
    faces: List[Tuple[int, int, int]] = []
    for k in range(1, n - 1):
        faces.append((0, k + 1, k))
        faces.append((n, n + k, n + k + 1))
    for k in range(n):
        k1 = (k + 1) % n
        faces += [(k, k1, n + k1), (k, n + k1, n + k)]
    return orient(verts, faces)


FOOT = 0.6        # mm: the first layers, where gaps between parts on the bed are 0.4 mm wider (elephant's foot)


def _box_au(a0: float, a1: float, u0: float, u1: float, v0: float, v1: float, along_x: bool) -> Mesh:
    """A box from a0 to a1 along the hinge, u0 to u1 across it (either order), v0 to v1 up."""
    ua, ub = min(u0, u1), max(u0, u1)
    return box(a0, ua, v0, a1, ub, v1) if along_x else box(ua, a0, v0, ub, a1, v1)


def _one_piece_shells(hp: Dict[str, Any], view: Any, gh: Dict[str, Any], gp: Dict[str, Any]) -> Dict[str, List[Mesh]]:
    """The one-piece door hinge, drawn as the pair lies unfolded (as printed), in each part's print frame (the
    leaf's, tongue's and rail block's in the holding jig's).

    Placement jig: knuckles with a web to the jig, the pin printed through all of them. Hinge leaf (``leaf``): its
    knuckles around the pin with ``jig.hinge_gap_mm`` all round and between the knuckles, a plate down to the bed and a
    dovetail tongue (``tongue``) standing in the groove of a rail block on the holding jig (``rail``): the groove is closed at
    both ends and ``slot_mm`` longer than the tongue, so the holding jig slides straight along the leaf that far and
    never off it. Everything stands on the bed or on a 45-degree slope."""
    t = float(view.board.thickness)
    fr = Frames(gh, gp, t)
    ax = hp["axis"]
    c, z_ax, r_k = ax["at"], hp["z_axis"], hp["knuckle_r"]
    travel = float(hp.get("slot_mm") or 0.0)
    g = float(hp.get("clearance_mm") or 0.3)
    pin_r, hole_r = hp["pin_d"] / 2.0, hp["hole_d"] / 2.0
    top, bottom = t + gh["support"], -gp["rest"]
    sg = 1.0 if ax["edge"] in ("y1", "x1") else -1.0
    along_x = ax["along"] == "x"
    if along_x:
        u_p = gp["ay1"] if sg > 0 else gp["ay1"] - gp["ny"] * gp["res"]
        u_hc = gh["oy"] + gh["ny"] * gh["res"] if sg > 0 else gh["oy"]
    else:
        u_p = gp["ax0"] + gp["nx"] * gp["res"] if sg > 0 else gp["ax0"]
        u_hc = gh["ox"] + gh["nx"] * gh["res"] if sg > 0 else gh["ox"]
    u_h = 2 * c - u_hc                                   # the holding jig's hinge-side face, unfolded
    u_m = c + sg * hp["slide"]["mouth"]                  # the rail block's mouth
    S = SLIDE
    v0 = bottom + S["v0"]                                # the tongue's lower end (at the mouth)
    v1 = v0 + S["tongue"]
    turn = _turn(hp)
    out: Dict[str, List[Mesh]] = {"holding": [], "placement": [], "leaf": [], "tongue": [], "rail": [],
                                  "pin": []}
    walls: List[float] = []
    webs: List[float] = []
    e = 0.2                                              # a little more room under the printed pin

    def U(du: float) -> float:                           # a distance from the axis towards the holding jig
        return c + sg * du

    def au(a: float, du: float) -> Tuple[float, float]:
        return (a, U(du))
    for kn in hp["knuckles"]:
        a0, a1 = kn["from"], kn["to"]
        if kn["jig"] == "placement":
            o = (c, z_ax)
            pieces = [_circle(c, z_ax, r_k), _rect(u_p, bottom, c, z_ax),
                      [(c, z_ax), (c + sg * r_k / SQ2, z_ax - r_k / SQ2), (c, z_ax - r_k * SQ2)]]
            pieces = [_ccw(_clip_v(_ccw(pc), bottom + FOOT, top)) for pc in pieces]
            m, _w = star_prism(a0, a1, o, [pc for pc in pieces if len(pc) >= 3], None, ax["along"])
            # the first FOOT mm stand back 0.2 mm at both ends: the squashed first layer never reaches a neighbour
            ms = [m, _box_au(a0 + 0.2, a1 - 0.2, u_p - sg * 1.0, c, bottom, bottom + FOOT, along_x)]
            hmin = _edge_height(gp, "place", sg, along_x, a0, a1, 1.0)
            vt = min(z_ax, bottom + hmin - 0.05)
            webs.append(round(max(0.0, vt - bottom), 1))
            if vt > bottom + FOOT + 0.2:
                ms.append(_box_au(a0, a1, u_p + sg * 0.3, u_p - sg * 1.0, bottom + FOOT, vt, along_x))
            out["placement"] += [to_frame(mm, fr.place) for mm in ms]
            continue
        # the hinge leaf: a snug knuckle round the pin, a plate to the bed, the dovetail tongue
        o = (c, z_ax)
        leaf_top = max(z_ax, v1)
        pieces = [_circle(c, z_ax, r_k), _rect(c, bottom, u_m - sg * g, leaf_top),
                  [(c, z_ax), (c - sg * r_k / SQ2, z_ax - r_k / SQ2), (c, z_ax - r_k * SQ2)]]
        pieces = [_ccw(_clip_v(_ccw(pc), bottom + FOOT, top)) for pc in pieces]
        hole = _stadium(c, z_ax - e, z_ax, hole_r, roof=True)
        m, wall = star_prism(a0, a1, o, [pc for pc in pieces if len(pc) >= 3], hole, ax["along"])
        if wall is not None:
            walls.append(wall)
        # its foot on the bed: 0.2 mm back at both ends and 0.4 mm back from the rail block's mouth
        foot = _box_au(a0 + 0.2, a1 - 0.2, c, u_m - sg * (g + 0.4), bottom, bottom + FOOT, along_x)
        am = (a0 + a1) / 2.0
        dm, dd = hp["slide"]["mouth"], hp["slide"]["mouth"] + S["depth"]
        neck = [au(am - S["neck"], dm - g - 0.5), au(am + S["neck"], dm - g - 0.5), au(am + S["neck"], dm),
                au(am - S["neck"], dm)]
        dove = [au(am - S["neck"], dm), au(am + S["neck"], dm), au(am + S["wide"], dd), au(am - S["wide"], dd)]
        slope = (lambda a, u: v0 + abs(u - u_m))          # the tongue's 45-degree underside
        out["leaf"] += [to_frame(to_frame(mm, turn), fr.hold) for mm in (m, foot)]
        out["tongue"] += [to_frame(to_frame(mm, turn), fr.hold) for mm in (_prism_au(neck, v0, v1, along_x),
                                                                            _prism_au(dove, slope, v1, along_x))]
        # the rail block on the holding jig: two side walls, a back wall, a floor and a cap round the groove
        gr = g * 1.1
        rb_top = v1 + travel + g + S["cap"]
        ba, bb_ = a0, a1
        dback = hp["slide"]["mouth"] + hp["slide"]["rail"]
        gdeep = dd + g
        left = [au(ba, dm), au(am - S["neck"] - gr, dm), au(am - S["wide"] - gr, gdeep), au(ba, gdeep)]
        right = [au(am + S["neck"] + gr, dm), au(bb_, dm), au(bb_, gdeep), au(am + S["wide"] + gr, gdeep)]
        groove = [au(am - S["neck"] - gr, dm), au(am + S["neck"] + gr, dm), au(am + S["wide"] + gr, gdeep),
                  au(am - S["wide"] - gr, gdeep)]
        back = [au(ba, gdeep), au(bb_, gdeep), au(bb_, dback), au(ba, dback)]
        floor_top = (lambda a, u: v0 - 1.5 * g + abs(u - u_m))
        rail = [_prism_au(left, bottom, rb_top, along_x), _prism_au(right, bottom, rb_top, along_x),
                _prism_au(back, bottom, rb_top, along_x), _prism_au(groove, bottom, floor_top, along_x),
                _prism_au(groove, v1 + travel + g, rb_top, along_x)]
        # joined to the holding jig 1 mm into it, as high as it is solid there
        hmin = _edge_height(gh, "hold", sg, along_x, a0, a1, 1.0)
        vt = min(rb_top, bottom + hmin - 0.05)
        webs.append(round(max(0.0, vt - bottom), 1))
        if vt > bottom + 0.5:
            u0_, u1_ = u_h - sg * 0.3, u_h + sg * 1.0
            rail.append(box(a0, min(u0_, u1_), bottom, a1, max(u0_, u1_), vt) if along_x else
                        box(min(u0_, u1_), a0, bottom, max(u0_, u1_), a1, vt))
        out["rail"] += [to_frame(to_frame(mm, turn), fr.hold) for mm in rail]
    hp["wall_mm"] = round(min(walls), 2) if walls else None
    hp["web_mm"] = webs
    a0, a1 = hp["knuckles"][0]["from"], hp["knuckles"][-1]["to"]
    pin = cylinder(a0 + 0.6, a1 - 0.6, c, z_ax, pin_r, ax["along"], n=32)
    out["placement"].append(to_frame(pin, fr.place))
    return out


def shells(hp: Dict[str, Any], view: Any, gh: Dict[str, Any], gp: Dict[str, Any]) -> Dict[str, List[Mesh]]:
    """{"holding": [meshes], "placement": [meshes], "pin": [meshes]} in each part's print frame.

    The knuckles are drawn as the pair lies unfolded (as printed): a round barrel about the axis, a web down to the
    bench that joins it to its own jig (and 1 mm into it where the jig is solid), a 45-degree underside on the other
    side, and a hole with a 45-degree roof. One piece: the placement jig's knuckles are solid and carry the pin."""
    if hp.get("hinge", "none") == "none":
        return {}
    if hp.get("one_piece"):
        out1 = _one_piece_shells(hp, view, gh, gp)
        _latches(hp, gh, gp, float(view.board.thickness), out1)
        return {k: v for k, v in out1.items() if v}
    t = float(view.board.thickness)
    fr = Frames(gh, gp, t)
    ax = hp["axis"]
    c, z_ax, r_k = ax["at"], hp["z_axis"], hp["knuckle_r"]
    slot = float(hp.get("slot_mm") or 0.0)
    one = False
    pin_r, hole_r = hp["pin_d"] / 2.0, hp.get("hole_d", hp["pin_d"] + 0.3) / 2.0
    top, bottom = t + gh["support"], -gp["rest"]
    sg = 1.0 if ax["edge"] in ("y1", "x1") else -1.0
    along_x = ax["along"] == "x"
    if along_x:
        u_p = gp["ay1"] if sg > 0 else gp["ay1"] - gp["ny"] * gp["res"]
        u_hc = gh["oy"] + gh["ny"] * gh["res"] if sg > 0 else gh["oy"]
    else:
        u_p = gp["ax0"] + gp["nx"] * gp["res"] if sg > 0 else gp["ax0"]
        u_hc = gh["ox"] + gh["nx"] * gh["res"] if sg > 0 else gh["ox"]
    u_h = 2 * c - u_hc                                   # the holding jig's hinge-side face, unfolded
    e = 0.3 if one else 0.0                              # one piece: more room below the printed pin
    turn = _turn(hp)
    ov = 1.0
    out: Dict[str, List[Mesh]] = {"holding": [], "placement": [], "pin": []}
    walls: List[float] = []
    webs: List[float] = []
    for kn in hp["knuckles"]:
        a0, a1 = kn["from"], kn["to"]
        if kn["jig"] == "placement":
            o = (c, z_ax)
            pieces = [_circle(c, z_ax, r_k), _rect(u_p, bottom, c, z_ax),
                      [(c, z_ax), (c + sg * r_k / SQ2, z_ax - r_k / SQ2), (c, z_ax - r_k * SQ2)]]
            hole = None if one else _stadium(c, z_ax, z_ax, hole_r, roof=True)
            face, inward, web_top, g, kind = u_p, -sg, z_ax, gp, "place"
        else:
            v1, v2 = z_ax - e, z_ax + slot
            o = (c, (v1 + v2) / 2.0)
            pieces = [_stadium(c, v1, v2, r_k), _rect(c, bottom, u_h, o[1]),
                      [o, (c - sg * r_k / SQ2, v1 - r_k / SQ2), (c, v1 - r_k * SQ2)]]
            hole = _stadium(c, v1, v2, hole_r, roof=True)
            face, inward, web_top, g, kind = u_h, sg, o[1], gh, "hold"
        pieces = [_ccw(_clip_v(_ccw(pc), bottom, top)) for pc in pieces]
        m, wall = star_prism(a0, a1, o, [pc for pc in pieces if len(pc) >= 3], hole, ax["along"])
        if wall is not None:
            walls.append(wall)
        ms = [m]
        # the web reaches 1 mm into the jig, as high as the jig is solid there (the slicer joins them)
        hmin = _edge_height(g, kind, sg, along_x, a0, a1, ov)
        vt = min(web_top, bottom + hmin - 0.05)
        webs.append(round(max(0.0, vt - bottom), 1))
        if vt > bottom + 0.5:
            u0, u1 = face - inward * 0.3, face + inward * ov
            ms.append(box(a0, min(u0, u1), bottom, a1, max(u0, u1), vt) if along_x else
                      box(min(u0, u1), a0, bottom, max(u0, u1), a1, vt))
        for mm in ms:
            if kn["jig"] == "placement":
                out["placement"].append(to_frame(mm, fr.place))
            else:
                out["holding"].append(to_frame(to_frame(mm, turn), fr.hold))
    hp["wall_mm"] = round(min(walls), 2) if walls else None
    hp["web_mm"] = webs                                  # how high each knuckle's web reaches into its jig
    loose = [k for k, w in enumerate(webs) if w <= 0.5]
    if loose and not any("not joined" in n for n in hp.get("notes") or []):
        hp.setdefault("notes", []).append("knuckle%s %s only touch%s the jig's face (it is low there): glue or "
                                          "check the joint" % ("s" if len(loose) > 1 else "",
                                                               ", ".join(str(k + 1) for k in loose),
                                                               "" if len(loose) > 1 else "es"))
    a0, a1 = hp["knuckles"][0]["from"], hp["knuckles"][-1]["to"]
    if one:
        # the pin, printed with the placement jig's knuckles: it ends inside the two outer ones
        pin = cylinder(a0 + 0.6, a1 - 0.6, c, z_ax, pin_r, ax["along"], n=32)
        out["placement"].append(to_frame(pin, fr.place))
    else:
        out["pin"].append(cylinder(0.0, a1 - a0 + 4.0, 0.0, 0.0, pin_r - 0.1, "x"))
    _latches(hp, gh, gp, t, out)
    return {k: v for k, v in out.items() if v}


def _latches(hp: Dict[str, Any], gh: Dict[str, Any], gp: Dict[str, Any], t: float, out: Dict[str, List[Mesh]]) -> None:
    """The latches. Briefcase: the draw latch printed in place, its knuckle, lever and bail on one jig and its catch
    on the other. Snap: a keeper block on the placement jig and a bracket on the holding jig."""
    fr = Frames(gh, gp, t)
    z_ax = hp["z_axis"]
    top, bottom = t + gh["support"], -gp["rest"]
    if hp.get("latch") == "briefcase" and hp.get("briefcase"):
        _draw_latch_meshes(hp, gh, gp, t, out)
        return
    for lt in hp.get("latches") or []:
        e_ = hp["latch_edge"]
        a = lt["along"]
        out_c = {"y1": 1, "y0": -1, "x1": 1, "x0": -1}[e_]
        E_edge = {"y1": gh["oy"] + gh["ny"] * gh["res"], "y0": gh["oy"], "x1": gh["ox"] + gh["nx"] * gh["res"],
                  "x0": gh["ox"]}[e_]
        u_in, u_out = sorted((E_edge, E_edge + out_c * 6.0))
        if hp["latch"] in ("briefcase", "snap"):
            if e_ in ("y0", "y1"):
                keeper = box(a - 7.0, u_in, bottom, a + 7.0, u_out, z_ax - 1.0)
                bracket = holed_prism(a - 7.0, a + 7.0, (u_in, z_ax + 1.0, u_out, top), ((u_in + u_out) / 2.0,
                                                                                      (z_ax + top) / 2.0, 1.65), "x")
            else:
                keeper = box(u_in, a - 7.0, bottom, u_out, a + 7.0, z_ax - 1.0)
                bracket = holed_prism(a - 7.0, a + 7.0, (u_in, z_ax + 1.0, u_out, top), ((u_in + u_out) / 2.0,
                                                                                      (z_ax + top) / 2.0, 1.65), "y")
            out.setdefault("placement", []).append(to_frame(keeper, fr.place))
            out.setdefault("holding", []).append(to_frame(bracket, fr.hold))


def _draw_latch_meshes(hp: Dict[str, Any], gh: Dict[str, Any], gp: Dict[str, Any], t: float,
                       out: Dict[str, List[Mesh]]) -> None:
    """The draw latches' meshes, each designed again from its plan (the same numbers, from the cache), moved from the
    latch's own frame (a along the edge, u out of it, Z up from the lever jig's bed) to the board and then into each
    jig's print frame (the one-piece unfold comes after, with the rest of the holding jig)."""
    from . import drawlatch as DL
    fr = Frames(gh, gp, t)
    sm = hp["briefcase"]
    e_ = hp["latch_edge"]
    out_c = {"y1": 1, "y0": -1, "x1": 1, "x0": -1}[e_]
    E_edge = {"y1": gh["oy"] + gh["ny"] * gh["res"], "y0": gh["oy"], "x1": gh["ox"] + gh["nx"] * gh["res"],
              "x0": gh["ox"]}[e_]
    along_x = e_ in ("y0", "y1")
    for lt in hp.get("latches") or []:
        dd = DL.design_cached(lt["h_base_mm"], lt["h_catch_mm"], lt["gap_mm"], sm["mat"], sm["force_n"],
                              sm["gap_mm"], sm["line_mm"], sm["layer_mm"])
        if not dd.get("ok"):
            continue
        base = lt["base"]
        a0 = lt["along"]

        def to_board(p, a0=a0, base=base):
            a, u, Z = p
            w = E_edge + out_c * u
            z = (t + gh["support"] - Z) if base == "holding" else (Z - gp["rest"])
            return (a0 + a, w, z) if along_x else (w, a0 + a, z)
        f_base = fr.hold if base == "holding" else fr.place
        f_catch = fr.place if base == "holding" else fr.hold
        k_base = "holding" if base == "holding" else "placement"
        k_catch = "placement" if base == "holding" else "holding"
        ms = DL.meshes(dd)
        for key in ("knuckle", "lever", "bail"):
            for m in ms[key]:
                out.setdefault(k_base, []).append(to_frame(to_frame(m, lambda *p: to_board(p)), f_base))
        for m in ms["catch"]:
            out.setdefault(k_catch, []).append(to_frame(to_frame(m, lambda *p: to_board(p)), f_catch))


def unfold_holding(hp: Dict[str, Any], view: Any, gh: Dict[str, Any], gp: Dict[str, Any], tris: List[Tuple]
                   ) -> List[Tuple]:
    """The holding jig's triangles (its print frame) where they lie in the one-piece print: turned half about the
    hinge axis, in the placement jig's print frame. A rigid motion: the triangles keep their orientation."""
    fr = Frames(gh, gp, float(view.board.thickness))
    turn = _turn(hp)
    t, ox, oy, sup = fr.t, fr.ox, fr.oy, fr.sup
    cache: Dict[Tuple[float, float, float], Tuple[float, float, float]] = {}

    def mp(p):
        q = cache.get(p)
        if q is None:
            q = fr.place(*turn(p[0] + ox, p[1] + oy, t + sup - p[2]))
            cache[p] = q
        return q
    return [(mp(a), mp(b), mp(c)) for a, b, c in tris]


def one_piece(hp: Dict[str, Any], view: Any, gh: Dict[str, Any], gp: Dict[str, Any], hold_tris: List[Tuple],
              place_tris: List[Tuple]) -> List[Tuple]:
    """Both jigs and their hinge as one print, unfolded, moved so the print starts at (0, 0, 0)."""
    return one_piece_bodies(hp, view, gh, gp, hold_tris, place_tris)[0]


def one_piece_bodies(hp: Dict[str, Any], view: Any, gh: Dict[str, Any], gp: Dict[str, Any], hold_tris: List[Tuple],
                     place_tris: List[Tuple], hold_extra: Optional[List[Tuple[str, List[Tuple]]]] = None,
                     place_extra: Optional[List[Tuple[str, List[Tuple]]]] = None
                     ) -> Tuple[List[Tuple], List[Tuple[str, List[Tuple]]]]:
    """:func:`one_piece` with the other material bodies of a multi-material pair (a heat zone, a liner) moved the
    same way: (the rigid print, [(material id, triangles)]). They print together on a printer with a tool for
    every material."""
    tris = list(place_tris) + unfold_holding(hp, view, gh, gp, hold_tris)
    x0 = min(v[0] for tr in tris for v in tr)
    y0 = min(v[1] for tr in tris for v in tr)
    z0 = min(v[2] for tr in tris for v in tr)

    def mv(ts: List[Tuple]) -> List[Tuple]:
        return [tuple((v[0] - x0, v[1] - y0, v[2] - z0) for v in tr) for tr in ts]
    others: Dict[str, List[Tuple]] = {}
    for mid, ts in place_extra or []:
        others.setdefault(mid, []).extend(mv(ts))
    for mid, ts in hold_extra or []:
        others.setdefault(mid, []).extend(mv(unfold_holding(hp, view, gh, gp, ts)))
    return mv(tris), sorted(others.items())


def magnet_and_screw_cells(hp: Dict[str, Any], g: Dict[str, Any], frame: str) -> List[Tuple[int, int, str]]:
    """Cells (i, j, what) to cut for magnet pockets or screw holes in one jig's grid."""
    if hp.get("latch") not in ("magnet", "screw"):
        return []
    out = []
    res = g["res"]
    e = hp["latch_edge"]
    d = float((hp.get("magnet") or {}).get("d_mm", 6.0)) + 0.3 if hp["latch"] == "magnet" else 4.3
    for lt in hp["latches"]:
        a = lt["along"]
        if frame == "y_down":
            x0, y0 = g["ox"], g["oy"]
            W_, L_ = g["nx"] * res, g["ny"] * res
            if e in ("y0", "y1"):
                cx, cy = a, (y0 + 4.5) if e == "y0" else (y0 + L_ - 4.5)
            else:
                cx, cy = (x0 + 4.5) if e == "x0" else (x0 + W_ - 4.5), a
            gx, gy = cx - x0, cy - y0
        else:
            x0, ay1 = g["ax0"], g["ay1"]
            W_, L_ = g["nx"] * res, g["ny"] * res
            if e in ("y0", "y1"):
                cx, cy = a, (ay1 - L_ + 4.5) if e == "y0" else (ay1 - 4.5)
            else:
                cx, cy = (x0 + 4.5) if e == "x0" else (x0 + W_ - 4.5), a
            gx, gy = cx - x0, ay1 - cy
        r = d / 2.0
        for j in range(max(0, int((gy - r) / res) - 1), min(g["ny"], int((gy + r) / res) + 2)):
            for i in range(max(0, int((gx - r) / res) - 1), min(g["nx"], int((gx + r) / res) + 2)):
                if math.hypot((i + 0.5) * res - gx, (j + 0.5) * res - gy) <= r:
                    out.append((i, j, hp["latch"]))
    return out
