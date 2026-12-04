"""The hinged jig pair with a briefcase latch (E4): the two jigs of the matched pair (E2) become one folding piece.

A hinge along one edge (``jig.hinge``: ``none`` | ``pin`` | ``print_in_place`` | ``lift_off`` | ``slotted`` |
``living``), a latch on the opposite edge (``jig.latch``: ``briefcase`` | ``snap`` | ``magnet`` | ``screw`` | ``none``).
Folding the holding jig over is the cover step, latching makes the stack rigid for the flip, unlatching and swinging the
placement jig away is the unload.

The hinge axis lies along the chosen edge just outside the frame, at the height where both jigs lie face up side by
side when unfolded (exactly as they are printed): half-way between the bench and the closed stack's top, so the fold
is a half turn about it. The knuckles alternate between the jigs along the edge (each at least 8 mm long,
``jig.hinge_clearance_mm`` between them) and have a hole for the pin (a 3 mm steel rod, a piece of 1.75 mm filament
or a printed pin). They are closed meshes of their own written into each jig's STL (a heightmap cannot hold a
horizontal hole); slicers join touching shells.

Motion checks: the holding jig's solid is turned about the axis in steps (2 degrees where it is near the board) from
closed to open and checked against every part's real shape and the PCB; a collision near the hinge makes the toolkit
try a slotted hinge (the last part of the closing motion straight down) and then the other edges. The swing of the
placement jig after the flip is checked against the soldered leads that now point up: when they stand out further
than a slot allows, the hinge becomes ``lift_off`` (the placement jig lifts straight off its hooks).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .geometry import BBox

Q = 100
Mesh = Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]
HINGES = ("none", "pin", "print_in_place", "lift_off", "slotted", "living")
LATCHES = ("briefcase", "snap", "magnet", "screw", "none")
EDGES = ("y1", "y0", "x1", "x0")         # board coordinates: y1 = the edge at the larger y (south in KiCad's view)
EDGE_WORD = {"y1": "south", "y0": "north", "x1": "east", "x0": "west"}
WORD_EDGE = {v: k for k, v in EDGE_WORD.items()}


def settings(jc: Dict[str, Any]) -> Dict[str, Any]:
    return {"hinge": str(jc.get("hinge", "none")).lower(), "latch": str(jc.get("latch", "auto")).lower(),
            "edge": str(jc.get("hinge_edge", "auto")).lower(), "clr": float(jc.get("hinge_clearance_mm", 0.35)),
            "pin_d": float(jc.get("hinge_pin_mm", 3.0)), "knuckle_r": float(jc.get("hinge_knuckle_mm", 4.5)),
            "latch_every": float(jc.get("latch_every_mm", 120.0)), "latch_force": float(jc.get("latch_force_n", 15.0)),
            "magnet": str(jc.get("magnet", "6x3")), "step_deg": float(jc.get("hinge_step_deg", 2.0)),
            "max_slot": float(jc.get("hinge_max_slot_mm", 6.0))}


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
    r_k = max(st["knuckle_r"], st["pin_d"] / 2.0 + 2.0)
    env = _part_env(view, gh, meshes)
    order = [WORD_EDGE.get(st["edge"], st["edge"])] if st["edge"] != "auto" else _edge_order(view, E, gh, env)
    chosen = None
    tried = []
    for edge in order:
        if edge not in EDGES:
            continue
        r = _try_edge(view, E, gh, gp, env, edge, z_ax, r_k, st)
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
    kind = st["hinge"]
    if chosen["slot"] > 0 and kind in ("pin", "print_in_place"):
        kind = "slotted"
        out["notes"].append("slotted hinge: a plain hinge would sweep %s on the %s edge; the pin runs in a %.1f mm slot, "
                            "so the holding jig comes straight down for the last %.1f mm" % (
                                ", ".join(chosen["fold_parts"][:3]), EDGE_WORD[chosen["edge"]], chosen["slot"],
                                chosen["slot"]))
    lead = _lead_stickout(view, jc)
    if lead > st["max_slot"] and kind != "lift_off":
        out["notes"].append("after the flip the soldered leads stand %.1f mm into the placement jig, more than a slot "
                            "takes: the hinge has open hooks (lift_off), so the placement jig lifts straight off "
                            "before it swings away (or trim the leads to %.1f mm)" % (lead, st["max_slot"]))
        kind = "lift_off"
    elif lead > 0.5 and kind in ("pin", "slotted"):
        chosen["slot"] = max(chosen["slot"], round(lead + 0.5, 1))
        kind = "slotted"
    if st["hinge"] == "print_in_place":
        bed = (view.cfg.get("batch") or {}).get("bed_mm") or [220.0, 220.0]
        along = E.w if chosen["edge"] in ("y0", "y1") else E.h
        across = 2 * (E.h if chosen["edge"] in ("y0", "y1") else E.w) + 2 * r_k
        fits = (along <= bed[0] and across <= bed[1]) or (along <= bed[1] and across <= bed[0])
        if not fits:
            out["notes"].append("print_in_place refused: the unfolded pair (%.0f x %.0f mm) does not fit the %.0f x %.0f "
                                "mm printer bed; the jigs are printed apart and joined by a pin" % (
                                    along, across, bed[0], bed[1]))
            kind = "pin" if kind != "slotted" else "slotted"
        elif kind == "print_in_place":
            out["print_in_place"] = True
    if st["hinge"] == "living":
        mm = jc.get("multi_material") or {}
        if not mm.get("allow"):
            out["notes"].append("living hinge refused: it needs a flexible material printed with the jig "
                                "(jig.multi_material.allow and a flexible material on hand); a pin hinge instead")
            kind = "pin"
    out.update(hinge=kind, edge=chosen["edge"], edge_word=EDGE_WORD[chosen["edge"]], axis=chosen["axis"],
               z_axis=round(z_ax, 3), knuckle_r=r_k, pin_d=st["pin_d"], slot_mm=chosen["slot"],
               knuckles=chosen["knuckles"], fold={"ok": chosen["fold_ok"], "hits": chosen["fold_hits"],
                                                   "parts": chosen["fold_parts"], "step_deg": st["step_deg"]},
               swing={"lead_mm": round(lead, 2), "lift_mm": round(lead + 0.5, 2) if lead > 0 else 0.0},
               tried=[{"edge": EDGE_WORD[r["edge"]], "ok": r["fold_ok"], "slot": r["slot"], "hits": r["fold_hits"]}
                      for r in tried])
    out.update(_latch(view, E, chosen, z_ax, jc, st, env))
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


def _try_edge(view, E: BBox, gh, gp, env, edge: str, z_ax: float, r_k: float, st) -> Dict[str, Any]:
    clr = st["clr"]
    if edge in ("y0", "y1"):
        a0, a1 = E.x0, E.x1
        c = (E.y1 + r_k + clr) if edge == "y1" else (E.y0 - r_k - clr)
    else:
        a0, a1 = E.y0, E.y1
        c = (E.x1 + r_k + clr) if edge == "x1" else (E.x0 - r_k - clr)
    knuckles = [{"from": round(s, 3), "to": round(e, 3), "jig": "holding" if o else "placement"}
                for s, e, o in _segments(a0, a1, 8.0, clr)]
    axis = {"edge": edge, "along": "x" if edge in ("y0", "y1") else "y", "at": round(c, 3), "z": round(z_ax, 3)}
    pts = _jig_points(view, gh)
    hits, parts = _fold_sweep(view, gh, gp, env, axis, 0.0, st["step_deg"], pts)
    slot = 0.0
    if hits:
        # the smallest slot that clears: the holding jig comes straight down that far after turning (bisected to
        # 0.5 mm; at most the deepest pocket plus 3 mm)
        deep = (gh["support"] * Q - min(min(r) for r in gh["H"] if r)) / float(Q)
        hi = max(2.0, deep + 3.0)
        if not _fold_sweep(view, gh, gp, env, axis, hi, st["step_deg"], pts)[0]:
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


def _fold_sweep(view, gh, gp, env, axis, slot: float, step: float,
                pts: Optional[List[Tuple[float, float, float]]] = None) -> Tuple[int, List[str]]:
    """Turn the holding jig about the axis (raised by ``slot``: the last part of the motion is then straight down)
    from closed to standing up (100 degrees: past that it is far from the board), and count where its solid meets a
    part or the PCB."""
    res, nx, ny = env[-1]
    t = float(view.board.thickness)
    zc = axis["z"] + slot
    along_x = axis["along"] == "x"
    c = axis["at"]
    # the far side of the jig goes up first: turning the "1" edges' way is negative in (u = across, v = up)
    side = -1.0 if axis["edge"] in ("y1", "x1") else 1.0
    pts = [(x, y, z + slot) for x, y, z in (pts if pts is not None else _jig_points(view, gh))]
    bb = view.board.outline_bbox()
    hits = 0
    parts: List[str] = []
    angles = [a for a in _frange(step, 40.0, step)] + [a for a in _frange(40.0 + 3 * step, 100.0, 3 * step)]
    for deg in angles:
        a = math.radians(deg) * side
        ca, sa = math.cos(a), math.sin(a)
        n_here = 0
        for x, y, z in pts:
            u = (y if along_x else x) - c
            v = z - zc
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


def _latch(view, E: BBox, chosen, z_ax: float, jc, st, env) -> Dict[str, Any]:
    """The latch(es) on the edge opposite the hinge, clear of every part."""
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


# ----------------------------------------------------------------------------------------------------------- #
# Geometry for the files
# ----------------------------------------------------------------------------------------------------------- #
def shells(hp: Dict[str, Any], view: Any, gh: Dict[str, Any], gp: Dict[str, Any]) -> Dict[str, List[Mesh]]:
    """{"holding": [meshes], "placement": [meshes], "lever": [meshes], "pin": [meshes]} in each part's print frame."""
    if hp.get("hinge", "none") == "none":
        return {}
    fr = Frames(gh, gp, float(view.board.thickness))
    t = float(view.board.thickness)
    ax = hp["axis"]
    r_k, z_ax, slot = hp["knuckle_r"], hp["z_axis"], hp.get("slot_mm", 0.0)
    pin_r = hp["pin_d"] / 2.0 + 0.15
    c = ax["at"]
    top = t + gh["support"]
    bottom = -gp["rest"]
    out: Dict[str, List[Mesh]] = {"holding": [], "placement": [], "lever": [], "pin": []}
    hook = hp["hinge"] == "lift_off"
    for kn in hp["knuckles"]:
        a0, a1 = kn["from"], kn["to"]
        if kn["jig"] == "placement":
            v0, v1 = bottom, z_ax + r_k
            hole_v = z_ax
            if hook:                 # an open hook: the slot runs up and out, so the pin lifts out of it
                v1 = z_ax + 0.2
        else:
            v0, v1 = z_ax - r_k - slot, top
            hole_v = z_ax
        u0, u1 = c - r_k, c + r_k
        # a slotted hinge: the holding jig's knuckles have a slot, the pin runs down it as the jig comes straight down
        m = holed_prism(a0, a1, (u0, v0, u1, v1), (c, hole_v, pin_r), ax["along"],
                        slot=slot if kn["jig"] == "holding" else 0.0)
        conv = fr.hold if kn["jig"] == "holding" else fr.place
        out["holding" if kn["jig"] == "holding" else "placement"].append(to_frame(m, conv))
    a0, a1 = hp["knuckles"][0]["from"] - 2.0, hp["knuckles"][-1]["to"] + 2.0
    out["pin"].append(cylinder(0.0, a1 - a0, 0.0, 0.0, hp["pin_d"] / 2.0 - 0.1, "x"))
    # latches: a keeper block on the placement jig and a bracket on the holding jig; the briefcase lever is a part
    for lt in hp.get("latches") or []:
        e = hp["latch_edge"]
        a = lt["along"]
        out_c = {"y1": 1, "y0": -1, "x1": 1, "x0": -1}[e]
        E_edge = {"y1": gh["oy"] + gh["ny"] * gh["res"], "y0": gh["oy"], "x1": gh["ox"] + gh["nx"] * gh["res"],
                  "x0": gh["ox"]}[e]
        u_in, u_out = sorted((E_edge, E_edge + out_c * 6.0))
        if hp["latch"] in ("briefcase", "snap"):
            if e in ("y0", "y1"):
                keeper = box(a - 7.0, u_in, bottom, a + 7.0, u_out, z_ax - 1.0)
                bracket = holed_prism(a - 7.0, a + 7.0, (u_in, z_ax + 1.0, u_out, top), ((u_in + u_out) / 2.0,
                                                                                      (z_ax + top) / 2.0, 1.65), "x")
            else:
                keeper = box(u_in, a - 7.0, bottom, u_out, a + 7.0, z_ax - 1.0)
                bracket = holed_prism(a - 7.0, a + 7.0, (u_in, z_ax + 1.0, u_out, top), ((u_in + u_out) / 2.0,
                                                                                      (z_ax + top) / 2.0, 1.65), "y")
            out["placement"].append(to_frame(keeper, fr.place))
            out["holding"].append(to_frame(bracket, fr.hold))
            if hp["latch"] == "briefcase":
                lv = top - bottom
                out["lever"].append(holed_prism(0.0, 12.0, (0.0, 0.0, 8.0, 8.0), (4.0, 4.0, 1.65), "x"))
                out["lever"].append(box(0.0, 1.0, 8.0, 12.0, 7.0, 8.0 + lv * 0.8))
                out["lever"].append(box(0.0, 1.0, 8.0 + lv * 0.8, 12.0, 11.0, 10.0 + lv * 0.8))
    return {k: v for k, v in out.items() if v}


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
