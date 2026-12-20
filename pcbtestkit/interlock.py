"""Interlocks between two materials of a multi-material jig (E5 F5.7, F5.14): woodpile beams built into the bodies.

Where two materials meet, the material within ``depth`` of the interface is re-divided into beams one beam wide that
alternate between the two materials. The beams of one layer group run along X, those of the next along Y (or along
the two diagonals), so each material passes over and under the other like a woodpile and is held mechanically, not
by adhesion alone. This is the interlocking structure of the common slicers, built into the jig's own bodies (on the
layered heightmap, :mod:`pcbtestkit.layered`) so it works in every slicer, shows in the 3MF and is checked on every
build. The parameters carry the slicers' names.

How wide each material's beams are, how many layers make a group and how deep the weave goes are chosen per
interface by :mod:`pcbtestkit.interlock_opt` (the weave that holds best for the pair, from a finite-element model) and
tried here best first until one fits the geometry. A weave around a zone that must stay whole (a heat zone, an ESD
skin) is one-sided: only the zone's material reaches out, as beams into the body around it.

Only voxels (a cell by one layer group) wholly of one of the two materials are swapped, so the bodies together keep
their volume exactly and can never overlap. Every interface is verified before it is kept: volume unchanged, no
overlap, each material reaches across the interface (``min_reach_ratio``), no body falls apart (flood fill), no beam
is narrower than one beam width and the printer can print every piece of it (:func:`limits`): each material's beams
are at least two lines of the nozzle that prints it wide, nothing the weave leaves in a layer is narrower than one
line in any direction, and the layer groups are whole layers of the printer's layer height. A failed interface is
retried with the beams turned 45 degrees, then 1.5 times as wide, and otherwise keeps the plain contact (the caller
adds mechanical anchors and says so).

Keep the weave to open beams (straight or diagonal bars, with dovetail shoulders at most). No interlocking structure
here may close on itself as a ring or chain link: closed-loop interlocking between two printed materials is claimed
by granted US patents (US 11,186,033 and US 12,049,037, with EP 4,237,230 pending), and lattices of body- or
face-centred cubic cells filled by extrusion by US 12,558,855. The ideas taken from published papers (ITIL,
Kuipers et al. 2022, and the others cited in :mod:`pcbtestkit.interlock_opt`) are used, not their code.
"""
from __future__ import annotations

import bisect
import math
from typing import Any, Dict, List, Optional, Set, Tuple

from .layered import Q, Layered, connected

DEFAULTS: Dict[str, Any] = {
    "beam_width_mm": "auto",            # auto: chosen per interface, 2 x nozzle and up (interlocking_beam_width)
    "beam_layers": "auto",              # layers per beam group, auto: 1 to 4 (interlocking_beam_layer_count)
    "layer_mm": "auto",                 # the layer height; auto: the printer's (accuracy.layer_mm)
    "depth_cells": "auto",              # how far into each body the beams reach, auto: 1 to 3 (interlocking_depth)
    "boundary_avoidance_cells": 2,      # keeps beam ends off outer surfaces (interlocking_boundary_avoidance)
    "verify": False,                    # also load each chosen weave to failure (interlock_nl; minutes a wall)
    "orientation_deg": "auto",          # beam direction of the first group (interlocking_orientation); auto:
                                        # diagonal or straight, whichever the model scores higher per interface
    "min_reach_ratio": 0.3,             # each material fills at least this share of the band on the other side
}
AIR = -2
MIXED = -1
KEEP = -3                                    # a voxel of b in a protected zone: b, but never swapped


def limits(nozzle_mm: float, res: float, calibrated_beam_mm: Optional[float] = None) -> Dict[str, Any]:
    """What a tool with this nozzle prints, on a grid of ``res`` mm: a line is about as wide as the nozzle (the
    slicers' default line width), a beam two lines (its two walls: the slicers' default interlocking beam width, or
    the calibrated beam where the coupons measured one). {"nozzle_mm", "w" (the narrowest beam, cells), "beam_mm",
    "f" (the narrowest piece, cells: one line), "feature_mm"}."""
    noz = float(nozzle_mm or 0.4)
    beam = max(2.0 * noz, float(calibrated_beam_mm or 0.0))
    w = max(1, int(math.ceil(beam / res - 1e-6)))
    f = max(1, int(math.ceil(noz / res - 1e-6)))
    return {"nozzle_mm": noz, "w": w, "beam_mm": round(w * res, 3), "f": f, "feature_mm": round(f * res, 3)}


def settings(params: Optional[Dict[str, Any]], nozzle_mm: float, res: float,
             calibrated_beam_mm: Optional[float] = None, layer_mm: Optional[float] = None) -> Dict[str, Any]:
    """The interlock parameters with every "auto" worked out: beam width in cells (``w``), layer-group height in
    1/Q mm (``hz``), reach and avoidance in voxels. ``layer_mm``: the printer's layer height (for "auto")."""
    p = dict(DEFAULTS)
    p.update({k: v for k, v in (params or {}).items() if k in DEFAULTS})
    pins: Dict[str, int] = {}
    bw = p["beam_width_mm"]
    if bw in (None, "auto"):
        bw = float(calibrated_beam_mm) if calibrated_beam_mm else 2.0 * float(nozzle_mm)
    else:
        pins["w"] = 1
    bw = max(float(bw), 2.0 * float(nozzle_mm))
    w = max(1, int(math.ceil(bw / res - 1e-6)))
    if pins:
        pins["w"] = w
    if p["beam_layers"] not in (None, "auto"):
        pins["layers"] = max(1, int(p["beam_layers"]))
    if p["depth_cells"] not in (None, "auto"):
        pins["depth"] = max(1, int(p["depth_cells"]))
    layer = p["layer_mm"]
    layer = float(layer_mm or 0.2) if layer in (None, "auto") else float(layer)
    layer_q = max(1, int(round(layer * Q)))
    hz = layer_q * pins.get("layers", 2)
    auto_ori = p["orientation_deg"] in (None, "auto")
    ori = 0.0 if auto_ori else float(p["orientation_deg"]) % 90.0
    return {"auto_orientation": auto_ori, "verify": bool(p.get("verify")), "w": w, "beam_mm": round(w * res, 3),
            "hz": hz, "group_mm": hz / float(Q), "layer_mm": layer_q / float(Q),
            "depth": pins.get("depth", 2), "avoid": float(p["boundary_avoidance_cells"]), "pins": pins,
            "diagonal": 22.5 < ori < 67.5, "orientation_deg": ori, "min_reach": float(p["min_reach_ratio"]),
            "nozzle_mm": float(nozzle_mm), "calibrated_beam_mm": float(calibrated_beam_mm) if calibrated_beam_mm
            else None}


def _voxel(col, z0: int, z1: int) -> int:
    """The material that fills [z0, z1) of a column wholly, AIR if nothing is there, MIXED otherwise."""
    touched = False
    for a, b, m in col:
        if b <= z0 or a >= z1:
            continue
        touched = True
        if a <= z0 and b >= z1:
            return m
    return MIXED if touched else AIR


def _voxels(col, z0: int, hz: int, n: int) -> List[int]:
    """``_voxel`` of the n layer groups [z0 + k hz, z0 + (k + 1) hz) of a column, in one pass over its spans."""
    full: List[Optional[int]] = [None] * n
    touched = [False] * n
    for a, b, m in col:
        lo = max(0, (a - z0) // hz)
        hi = min(n - 1, -(-(b - z0) // hz) - 1)
        for k in range(lo, hi + 1):
            touched[k] = True
            if full[k] is None and a <= z0 + k * hz and b >= z0 + (k + 1) * hz:
                full[k] = m
    return [f if f is not None else (MIXED if t else AIR) for f, t in zip(full, touched)]


def _dilate(S: Set[Tuple[int, int, int]], rh: int, rz: int) -> Set[Tuple[int, int, int]]:
    """Chebyshev dilation of a voxel set, rh cells sideways and rz layer groups up and down (separable: along each
    axis in turn, every line's runs grown by r and merged)."""
    out = S
    for axis, r in ((0, rh), (1, rh), (2, rz)):
        if r <= 0:
            continue
        lines: Dict[Tuple[int, int], List[int]] = {}
        if axis == 0:
            for i, j, k in out:
                lines.setdefault((j, k), []).append(i)
        elif axis == 1:
            for i, j, k in out:
                lines.setdefault((i, k), []).append(j)
        else:
            for i, j, k in out:
                lines.setdefault((i, j), []).append(k)
        nxt: Set[Tuple[int, int, int]] = set()
        for (p, q), ts in lines.items():
            ts.sort()
            spans = []
            lo, hi = ts[0] - r, ts[0] + r
            for t in ts:
                if t - r > hi + 1:
                    spans.append((lo, hi))
                    lo = t - r
                hi = t + r
            spans.append((lo, hi))
            for lo, hi in spans:
                if axis == 0:
                    nxt.update([(t, p, q) for t in range(lo, hi + 1)])
                elif axis == 1:
                    nxt.update([(p, t, q) for t in range(lo, hi + 1)])
                else:
                    nxt.update([(p, q, t) for t in range(lo, hi + 1)])
        out = nxt
    return out


def _pattern(i: int, j: int, k: int, pa: int, pb: int, diagonal: bool, a: int, b: int, s: int = 0,
             side: Optional[int] = None) -> int:
    """The material of voxel (i, j, k) in the weave: beams ``pa`` cells of a, ``pb`` of b (measured along the
    coordinate that crosses the beams: j or i, or i + j and i - j on the diagonals). ``s``: the shoulder of a
    dovetail: a beam that crosses the interface is its width on its own side (``side``, the material the voxel was)
    and its width plus 2 s on the other, so its head cannot pass its neck; a beam beside the interface (``side``
    None) is its width plus s, centred where the dovetails are."""
    if diagonal:
        c = (i + j) if k % 2 == 0 else (i - j)
    else:
        c = j if k % 2 == 0 else i
    if not s:
        return a if c % (pa + pb) < pa else b
    r = c % (pa + pb + 2 * s)
    if side == a:
        return a if s <= r < s + pa else b
    if side == b:
        return a if r < pa + 2 * s else b
    lo = s // 2
    return a if lo <= r < lo + pa + s else b


def _beam_dir(k: int, diagonal: bool) -> Tuple[int, int]:
    """The direction (in cells) the beams of layer group k run along."""
    if diagonal:
        return (1, -1) if k % 2 == 0 else (1, 1)
    return (1, 0) if k % 2 == 0 else (0, 1)


def _widths(wa: int, wb: int, diagonal: bool) -> Tuple[int, int]:
    """The pattern widths of beams wa and wb cells wide: on a diagonal one step of i + j is 1/sqrt(2) of a cell
    across the beam, so it takes sqrt(2) times as many."""
    if diagonal:
        return int(math.ceil(wa * math.sqrt(2.0) - 1e-9)), int(math.ceil(wb * math.sqrt(2.0) - 1e-9))
    return wa, wb


def _crossing(band: Set[Tuple[int, int, int]], V, a: int, b: int, reach: int, diagonal: bool
              ) -> Set[Tuple[int, int, int]]:
    """The band voxels whose beam crosses the interface: along the beam's own direction the other material (as the
    bodies were) is within ``reach`` cells. Those beams get the dovetail; the others run beside the interface (a
    floor's beams, a wall's bars)."""
    rows: Dict[Tuple[int, int, int], List[Tuple[int, int, int]]] = {}
    for v in band:
        i, j, k = v
        dx, dy = _beam_dir(k, diagonal)
        # a line along (dx, dy): its key and the position along it
        key = (k, j if dy == 0 else i if dx == 0 else (i + j if dy == -1 else i - j), 0)
        rows.setdefault(key, []).append(v)
    out: Set[Tuple[int, int, int]] = set()
    r_steps = reach if not diagonal else max(1, int(math.ceil(reach / math.sqrt(2.0))))
    for key, vs in rows.items():
        k = key[0]
        dx, dy = _beam_dir(k, diagonal)
        ts = [v[0] if dx else v[1] for v in vs]
        lo, hi = min(ts) - r_steps, max(ts) + r_steps
        v0 = vs[0]
        t0 = v0[0] if dx else v0[1]
        # the original material along the whole line, once
        line = {}
        for t in range(lo, hi + 1):
            d = t - t0
            q = (v0[0] + d * dx, v0[1] + d * dy, k) if dx else (v0[0], v0[1] + d * dy, k)
            m = V(*q)
            line[t] = b if m == KEEP else m
        at = sorted(t for t, m in line.items() if m == a)
        bt = sorted(t for t, m in line.items() if m == b)
        for v, t in zip(vs, ts):
            own = line[t]
            other = bt if own == a else at
            n = bisect.bisect_left(other, t - r_steps)
            if n < len(other) and other[n] <= t + r_steps:
                out.add(v)
    return out


def _anchors(band: Set[Tuple[int, int, int]], cross: Set[Tuple[int, int, int]], V, a: int, b: int, reach: int,
             offset: int) -> Dict[Tuple[int, int, int], int]:
    """Where the bars beside a wall sit (straight beams): for each band voxel whose beam runs along a wall (not in
    ``cross``), its place in the bars' pattern counted from the wall, so the bar next to each body is the other
    material's (ITIL's interlocked order, Kuipers et al. 2022: each material's bar lies behind one of the other's and
    the band holds by its shape however the wall falls on the grid). Across its beam (in its layer group) the
    voxel finds the nearest voxel of the other body within ``reach``: ``d`` cells away; its place is ``offset - d``
    on a's side and ``offset + d - 1`` on b's. Voxels with no wall within reach (a floor's) are left out."""
    rows: Dict[Tuple[int, int], List[Tuple[int, int, int]]] = {}
    for v in band:
        if v in cross:
            continue
        i, j, k = v
        # straight beams: group k runs along X when k is even (see _beam_dir), so across it is Y
        rows.setdefault((k, i) if k % 2 == 0 else (k, -1 - j), []).append(v)
    out: Dict[Tuple[int, int, int], int] = {}
    for (k, key), vs in rows.items():
        along_y = key >= 0
        ts = [v[1] if along_y else v[0] for v in vs]
        lo, hi = min(ts) - reach, max(ts) + reach
        line = {}
        for t in range(lo, hi + 1):
            m = V(key, t, k) if along_y else V(t, -1 - key, k)
            line[t] = b if m == KEEP else m
        at = sorted(t for t, m in line.items() if m == a)
        bt = sorted(t for t, m in line.items() if m == b)
        for v, t in zip(vs, ts):
            own = line[t]
            other = bt if own == a else at
            n = bisect.bisect_left(other, t)
            d = min([abs(other[q] - t) for q in (n - 1, n) if 0 <= q < len(other)] or [reach + 1])
            if d > reach:
                continue
            out[v] = offset - d if own == a else offset + d - 1
    return out


def weave(L: Layered, a: int, b: int, st: Dict[str, Any], region: Optional[Set[Tuple[int, int]]] = None,
          designs: Optional[List[Dict[str, Any]]] = None, protect: Optional[Set[Tuple[int, int]]] = None
          ) -> Dict[str, Any]:
    """Woodpile beams across every interface between materials ``a`` (the body) and ``b`` within ``region``
    (cells; None: wherever ``b`` is). ``designs``: the weaves to try, best first ({"wa", "wb"} beam widths in cells,
    "hz" group height in 1/Q mm, "depth"; None: the settings' one). ``protect``: cells whose ``b`` must stay
    whole (a one-sided weave: only b reaches out). Changes ``L`` only when the result passes every check; returns
    the report: {"ok", "design" (index tried), "beams" (voxels swapped), "interface" (voxel faces), "reach",
    "beam_mm" [a, b], "group_mm", "depth", "orientation", "avoidance", "attempts", "note"}."""
    cells = region
    if cells is None:
        cells = {(i, j) for j in range(L.ny) for i in range(L.nx) if any(m == b for _x, _y, m in L.cols[j][i])}
    if not cells:
        return {"ok": False, "beams": 0, "interface": 0, "note": "no interface"}
    if not designs:
        designs = [{"wa": st["w"], "wb": st["w"], "hz": st["hz"], "depth": st["depth"]}]
    attempts: List[Dict[str, Any]] = []
    ladder = []
    for n, d in enumerate(designs):
        diag = bool(d.get("diagonal", st["diagonal"]))     # the design's own orientation first
        ladder += [(n, d, diag), (n, dict(d, s=0), not diag)]
    d0 = designs[0]
    ladder.append((0, dict(d0, wa=int(math.ceil(d0["wa"] * 1.5)), wb=int(math.ceil(d0["wb"] * 1.5))),
                   bool(d0.get("diagonal", st["diagonal"]))))
    for n, d, diag in ladder:
        for avoid in _avoid_steps(st["avoid"]):
            rep = _try(L, a, b, cells, dict(st, diagonal=diag), avoid, d, protect)
            attempts.append({"design": n, "beam_mm": [round(d["wa"] * L.res, 3), round(d["wb"] * L.res, 3)],
                             "group_mm": d["hz"] / float(Q), "depth": d["depth"],
                             "orientation": "diagonal" if diag else "x/y", "avoidance": avoid, "ok": rep["ok"],
                             "why": rep.get("why", "")})
            if rep["ok"]:
                rep["attempts"] = attempts
                rep["design"] = n
                if len(attempts) > 1:
                    rep["note"] = "beams %s / %s mm %s, boundary avoidance %g (first try failed: %s)" % (
                        rep["beam_mm"][0], rep["beam_mm"][1], rep["orientation"], avoid, attempts[0]["why"])
                return rep
            if rep.get("why") != "no band left":
                break                         # a smaller avoidance only helps when the band was empty
    return {"ok": False, "beams": 0, "interface": 0, "attempts": attempts,
            "note": "no woodpile beams fit (%s): plain contact" % (attempts[-1]["why"] if attempts else "?")}


def room(L: Layered, a: int, b: int, cells: Set[Tuple[int, int]], protect: Optional[Set[Tuple[int, int]]] = None,
         cap_mm: float = 10.0) -> Dict[str, float]:
    """How deep a weave between ``a`` and ``b`` can reach on each side of their interface within ``cells``: the
    thickness (mm) of material behind the interface, at the floors (vertically) and at the walls (sideways), the
    lower quartile over the interface, of the thinner side (one-sided, ``protect``: half of the outer side's, as the
    outer side then holds the whole band); and "strip", how wide the floors are across (mm: at each floor cell the
    shorter of its runs along X and Y; the lower quartile; 0 where there is no floor)."""
    vert: Dict[int, List[int]] = {a: [], b: []}
    floors: Set[Tuple[int, int, int]] = set()
    hor: Dict[int, List[float]] = {a: [], b: []}
    cap = int(math.ceil(cap_mm / L.res))

    def at(i: int, j: int, z: int) -> Optional[int]:
        if not (0 <= i < L.nx and 0 <= j < L.ny):
            return None
        for z0, z1, m in L.cols[j][i]:
            if z0 <= z < z1:
                return m
        return None
    near = {(i + di, j + dj) for i, j in cells for di, dj in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))}
    for (i, j) in near:                      # the region and the cells beside it: both sides of its walls
        if not (0 <= i < L.nx and 0 <= j < L.ny):
            continue
        col = L.cols[j][i]
        for n in range(len(col) - 1):
            z0, z1, m = col[n]
            z2, z3, m2 = col[n + 1]
            if z1 == z2 and m != m2 and {m, m2} == {a, b}:
                vert[m].append(z1 - z0)
                vert[m2].append(z3 - z2)
                if (i, j) in cells:
                    floors.add((i, j, z1))
        for z0, z1, m in col:
            if m not in (a, b):
                continue
            o = b if m == a else a
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ni, nj = i + di, j + dj
                if not (0 <= ni < L.nx and 0 <= nj < L.ny):
                    continue
                # where the two face each other across this wall: at the middle of each stretch of it (a tall
                # column's own middle can lie beside more of itself)
                for n0, n1, mo in L.cols[nj][ni]:
                    lo, hi = max(z0, n0), min(z1, n1)
                    if mo != o or hi <= lo:
                        continue
                    zm = (lo + hi) // 2
                    run, ci, cj = 0, i, j
                    while run < cap and at(ci, cj, zm) == m:
                        run += 1
                        ci, cj = ci - di, cj - dj
                    hor[m].append(run * L.res)

    def q25(xs):
        xs = sorted(xs)
        return xs[len(xs) // 4] if xs else None
    out = {}
    for key, data, unit in (("floor", vert, 1.0 / Q), ("wall", hor, 1.0)):
        va, vb = q25(data[a]), q25(data[b])
        if protect:
            v = None if va is None else 0.5 * va * unit
        else:
            v = None if va is None or vb is None else min(va, vb) * unit
        out[key] = round(v, 3) if v is not None else 0.0
    widths = []
    for (i, j, z) in floors:
        runs = []
        for di, dj in ((1, 0), (0, 1)):
            n = 1
            for sgn in (1, -1):
                q = (i + sgn * di, j + sgn * dj, z)
                while q in floors and n <= cap:
                    n += 1
                    q = (q[0] + sgn * di, q[1] + sgn * dj, z)
            runs.append(n)
        widths.append(min(runs) * L.res)
    out["strip"] = round(q25(widths), 3) if widths else 0.0
    return out


def _avoid_steps(avoid: float) -> List[float]:
    out = []
    for v in (avoid, 1.0, 0.5, 0.0):
        if v <= avoid and v not in out:
            out.append(v)
    return out


def _try(L: Layered, a: int, b: int, cells: Set[Tuple[int, int]], st: Dict[str, Any], avoid: float,
         design: Optional[Dict[str, Any]] = None, protect: Optional[Set[Tuple[int, int]]] = None) -> Dict[str, Any]:
    design = design or {"wa": st["w"], "wb": st["w"], "hz": st["hz"], "depth": st["depth"]}
    nx, ny, hz = L.nx, L.ny, int(design["hz"])
    wa, wb = int(design["wa"]), int(design["wb"])
    pa, pb = _widths(wa, wb, st["diagonal"])
    sh = 0 if protect else int(design.get("s") or 0)   # a one-sided weave has no neck on the zone's side
    ps = _widths(sh, sh, st["diagonal"])[0] if sh else 0
    w = int(math.ceil((wa + wb) / 2.0)) + sh           # half the period: band depth and avoidance count in it
    one = 2 if protect else 1                          # one-sided: the outer side holds the whole band
    rh = one * design["depth"] * w
    rz = one * design["depth"]
    z0 = _z_offset(L, a, b, cells, hz)
    pad = rh + int(math.ceil(avoid * w)) + 2
    i0 = max(0, min(i for i, _j in cells) - pad)
    i1 = min(nx - 1, max(i for i, _j in cells) + pad)
    j0 = max(0, min(j for _i, j in cells) - pad)
    j1 = min(ny - 1, max(j for _i, j in cells) + pad)
    kmax = 0
    for j in range(j0, j1 + 1):
        for i in range(i0, i1 + 1):
            c = L.cols[j][i]
            if c:
                kmax = max(kmax, int(math.ceil((c[-1][1] - z0) / float(hz))))
    # the bodies as they were, a column at a time (cols0 keeps the columns the swaps changed while they are tried)
    cols0: Dict[Tuple[int, int], list] = {}
    colv: List[List[Optional[List[int]]]] = [[None] * (i1 - i0 + 1) for _ in range(j1 - j0 + 1)]

    def column(i, j):
        c = _voxels(cols0.get((i, j)) or L.cols[j][i], z0, hz, kmax + 1)
        if protect and (i, j) in protect:
            c = [KEEP if m == b else m for m in c]
        colv[j - j0][i - i0] = c
        return c

    def V(i, j, k):
        if not (i0 <= i <= i1 and j0 <= j <= j1) or k < 0:
            return AIR if k >= 0 else MIXED            # outside the box: air sideways, the bed below
        if k > kmax:
            return AIR
        c = colv[j - j0][i - i0]
        if c is None:
            c = column(i, j)
        return c[k]
    # the interface: voxels of a or b next to the other one, within the region (and its reach)
    iface: Set[Tuple[int, int, int]] = set()
    faces = 0
    near = {(i + di, j + dj) for i, j in cells for di in (-1, 0, 1) for dj in (-1, 0, 1)}
    for i, j in near:
        if not (i0 <= i <= i1 and j0 <= j <= j1):
            continue
        for k in range(kmax + 1):
            v = V(i, j, k)
            v = b if v == KEEP else v
            if v not in (a, b):
                continue
            o = b if v == a else a
            for di, dj, dk in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                n = V(i + di, j + dj, k + dk)
                if n == MIXED and dk:                    # an interface inside a layer group: look one further
                    n = V(i, j, k + 2 * dk)
                n = b if n == KEEP else n
                if n == o:
                    iface.add((i, j, k))
                    if v == a:
                        faces += 1
    if not iface:
        return {"ok": False, "why": "no interface", "beams": 0}
    band = {v for v in _dilate(iface, rh, rz) if i0 <= v[0] <= i1 and j0 <= v[1] <= j1 and 0 <= v[2] <= kmax
            and V(*v) in (a, b)}
    if avoid > 0:
        ah, az = int(math.ceil(avoid * w)), int(math.ceil(avoid))
        air = set()
        for (i, j, k) in band:
            for di, dj, dk in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                v2 = (i + di, j + dj, k + dk)
                if V(*v2) not in (a, b, KEEP):
                    air.add(v2)
        # the surfaces near the band (air or anything else but a protected zone): no beam ends within the
        # avoidance distance
        near_air = _dilate(air, ah, az)
        band = {v for v in band if v not in near_air}
    if not band:
        return {"ok": False, "why": "no band left", "beams": 0}
    new: Dict[Tuple[int, int, int], int] = {}
    straight = not st["diagonal"]
    cross = _crossing(band, V, a, b, rh, st["diagonal"]) if (ps or straight) else set()
    # straight beams: the bars beside a wall in ITIL's interlocked order, counted from the wall
    anchor = _anchors(band, cross, V, a, b, rh, one * design["depth"] * w) if straight else {}
    per_bar = pa + pb + 2 * ps
    raw = {v: V(*v) for v in band}                    # as the bodies were (KEEP in a protected zone)
    base = {v: (b if m == KEEP else m) for v, m in raw.items()}
    for (i, j, k) in band:
        v = (i, j, k)
        t = anchor.get(v)
        if t is not None:
            m = b if t % per_bar < pb + ps else a
        else:
            m = _pattern(i, j, k, pa, pb, st["diagonal"], a, b, ps, base[v] if v in cross else None)
        if m != raw[v]:
            new[v] = m

    def mat(v):
        m = new.get(v)
        if m is None:
            m = base.get(v)
            if m is None:
                m = V(*v)
                m = b if m == KEEP else m
        return m
    # no beam narrower than its width: a swapped voxel's run across its beam must be that long
    # (the run of a swapped voxel's material through it, along i or j in its layer group: a line's runs are
    # measured once, over each cluster of its swaps and a beam width either side)
    big = max(pa, pb)

    def narrow() -> None:
        for _pass in range(2):
            lines: Dict[Tuple[int, int, int], List[int]] = {}
            for (i, j, k) in new:
                if st["diagonal"] or k % 2 == 1:
                    lines.setdefault((0, j, k), []).append(i)
                else:
                    lines.setdefault((1, i, k), []).append(j)
            drop = []
            for (ax, p, k), ts in lines.items():
                ts.sort()
                c0 = 0
                while c0 < len(ts):
                    c1 = c0
                    while c1 + 1 < len(ts) and ts[c1 + 1] - ts[c1] <= 2 * big + 1:
                        c1 += 1
                    lo, hi = ts[c0] - big, ts[c1] + big
                    ms = [mat((t, p, k)) for t in range(lo, hi + 1)] if ax == 0 else \
                        [mat((p, t, k)) for t in range(lo, hi + 1)]
                    run = [0] * len(ms)
                    x = 0
                    while x < len(ms):
                        y = x
                        while y + 1 < len(ms) and ms[y + 1] == ms[x]:
                            y += 1
                        for z in range(x, y + 1):
                            run[z] = y - x + 1
                        x = y + 1
                    for t in ts[c0:c1 + 1]:
                        m = ms[t - lo]
                        if run[t - lo] < (pa if m == a else pb):
                            drop.append((t, p, k) if ax == 0 else (p, t, k))
                    c0 = c1 + 1
            for v in drop:
                new.pop(v, None)
            if not drop:
                break
    # nothing may hang free: flood each material from the bodies around the band; a swapped voxel that is not
    # reached goes back, and so do the swaps around an original voxel that the beams cut off
    D6 = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))

    edge: Dict[Tuple[int, int, int], Set[int]] = {}   # band voxels beside the bodies: the bodies' materials there
    for v in band:
        i, j, k = v
        for d in D6:
            q = (i + d[0], j + d[1], k + d[2])
            if q not in band:
                m = V(*q)
                edge.setdefault(v, set()).add(b if m == KEEP else m)

    def hanging() -> None:
        for _pass in range(8):
            iso = []
            cur = dict(base)
            cur.update(new)
            for m in (a, b):
                seen: Set[Tuple[int, int, int]] = set()
                stack = []
                for v in band:
                    if cur[v] == m and m in edge.get(v, ()):
                        seen.add(v)
                        stack.append(v)
                while stack:
                    i, j, k = stack.pop()
                    for d in D6:
                        q = (i + d[0], j + d[1], k + d[2])
                        if cur.get(q) == m and q not in seen:
                            seen.add(q)
                            stack.append(q)
                iso += [v for v in band if cur[v] == m and v not in seen]
            if not iso:
                break
            for v in iso:
                if v in new:
                    del new[v]
                else:
                    i, j, k = v
                    for d in D6:
                        new.pop((i + d[0], j + d[1], k + d[2]), None)
    # the printer must print every piece: in each layer group, nothing of a or b in or beside the band may be
    # narrower than one line of the nozzle that prints it, unless the jig's own shape was already that thin there.
    # Undoing a swap for one check can fail another, so they repeat together until none undoes anything
    fa, fb = st.get("f") or (limits(st.get("nozzle_mm", 0.4), L.res)["f"],) * 2
    undone = [0]

    if st["diagonal"]:
        _trim_tips(new, mat, a, b, fa, fb)

    def settle() -> None:
        while new:
            n0 = len(new)
            if not st["diagonal"]:                    # (a diagonal beam's width is not a run along i: the
                narrow()                              # nozzle-line squares below check it at any angle)
            undone[0] += _printable(new, band, V, mat, a, b, fa, fb)
            hanging()
            if len(new) == n0:
                break
    settle()
    if not new:
        return {"ok": False, "why": "every beam was narrower than one beam width or than the printer prints",
                "beams": 0}
    # apply on the touched columns; keep it only if every check passes. A piece that the beams cut off (seen on
    # the bodies themselves, not the voxels) gets its swaps undone, up to a few rounds
    n_a, n_b = len(pieces(L, a)), len(pieces(L, b))
    why = ""
    for _round in range(8):
        for (i, j), c in cols0.items():
            L.cols[j][i] = c
        touched = {(i, j) for (i, j, _k) in new}
        for c in touched:
            if c not in cols0:
                cols0[c] = list(L.cols[c[1]][c[0]])
        vol0 = _union(L, touched)
        for (i, j, k), m in new.items():
            L.set_range(i, j, z0 + k * hz, z0 + (k + 1) * hz, m)
        why = ""
        if abs(_union(L, touched) - vol0) > 0:
            why = "the volume changed"
            break
        if L.overlaps():
            why = "bodies overlap"
            break
        loose = []
        for m, p0 in ((a, n_a), (b, n_b)):
            pcs = pieces(L, m)
            if len(pcs) > p0:
                loose += [(m, pc) for pc in pcs[p0:]]
                why = "the %s body fell apart (%d pieces)" % (L.materials[m], len(pcs))
        if not loose:
            why = ""
            break
        for _m, pc in loose:
            for (i, j, za, zb) in pc:
                for k in range((za - z0) // hz, max((za - z0) // hz, (zb - 1 - z0) // hz) + 1):
                    new.pop((i, j, k), None)
                    for d in D6:
                        new.pop((i + d[0], j + d[1], k + d[2]), None)
        settle()                                      # what that undid may leave something thin or loose
        if not new:
            break
    if why or not new:
        for (i, j), c in cols0.items():
            L.cols[j][i] = c
        return {"ok": False, "why": why or "every beam was cut off", "beams": 0}
    na = sum(1 for v in band if raw[v] == a)
    nb = sum(1 for v in band if raw[v] == b)
    ra = sum(1 for v, m in new.items() if raw[v] == a) / float(max(1, na))      # a's band now b
    rb = sum(1 for v, m in new.items() if raw[v] == b) / float(max(1, nb))
    if protect:
        rb = ra                                       # one-sided: only b reaches out
    if min(ra, rb) < st["min_reach"] * 0.999:
        for (i, j), c in cols0.items():
            L.cols[j][i] = c
        return {"ok": False, "why": "the beams reach %.0f %% / %.0f %% across (< %.0f %%)" % (
            100 * ra, 100 * rb, 100 * st["min_reach"]), "beams": 0}
    anchored = sum(1 for v in iface if v in band) / float(max(1, len(iface)))
    return {"ok": True, "beams": len(new), "interface": faces, "band": len(band), "reach": [round(ra, 3), round(rb, 3)],
            "beam_mm": [round(wa * L.res, 3), round(wb * L.res, 3)], "group_mm": hz / float(Q),
            "shoulder_mm": round(sh * L.res, 3), "dovetails": len(cross),
            "depth": design["depth"], "one_sided": bool(protect), "z_offset_mm": z0 / float(Q),
            "orientation": "diagonal" if st["diagonal"] else "x/y", "avoidance": avoid, "cells": sorted(touched),
            "anchored_share": round(anchored, 3), "thin_dropped": undone[0]}


def _trim_tips(new: Dict[Tuple[int, int, int], int], mat, a: int, b: int, fa: int, fb: int) -> None:
    """Trim the slanted ends of diagonal beams before the print check: where a band edge cuts a beam at 45 degrees
    its end narrows to a point (and so does what is left of the body beside it). Undoing a swap there, as
    :func:`_printable` does with the swaps around it, would unravel the beam layer by layer. Here, a layer at a
    time until nothing changes: a swapped voxel in no f x f square of its own material goes back, and so do the
    swaps right beside a voxel the swaps left that thin (a square end of the beam is left)."""
    f_of = {a: fa, b: fb}

    def thin(i, j, k, m):
        f = f_of[m]
        return f > 1 and not any(all(mat((i - di + p, j - dj + q, k)) == m for p in range(f) for q in range(f))
                                 for di in range(f) for dj in range(f))
    for _pass in range(8):
        drop = set()
        for (i, j, k), m in new.items():
            if thin(i, j, k, m):
                drop.add((i, j, k))
        near = {(i + di, j + dj, k) for (i, j, k) in new for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1))}
        for (i, j, k) in near - set(new):
            m = mat((i, j, k))
            if m in (a, b) and thin(i, j, k, m):
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    q = (i + di, j + dj, k)
                    if new.get(q, m) != m:
                        drop.add(q)
        for v in drop:
            new.pop(v, None)
        if not drop:
            break


def _printable(new: Dict[Tuple[int, int, int], int], band: Set[Tuple[int, int, int]], V, mat, a: int, b: int,
               fa: int, fb: int) -> int:
    """Undo the swaps that leave a piece the printer cannot print: in each layer group, every voxel of ``a`` (``b``)
    near the swaps must lie in some fa x fa (fb x fb) square of its own material (one line of its nozzle: narrower,
    a slicer drops it or prints it badly), unless it did not before the swaps (the jig's own shape). Only a voxel
    within a line of a swap can have changed. Changes ``new``; returns how many swaps it undid."""
    f_of = {a: fa, b: fb}
    if max(fa, fb) <= 1 or not new:
        return 0
    r = max(fa, fb) - 1

    def orig(i, j, k):
        m = V(i, j, k)
        return b if m == KEEP else m

    def covered(look, cells, m, f):
        """The cells of ``cells`` (2D, one layer) of material m that lie in an f x f square of m (``look``)."""
        out = set()
        full: Dict[Tuple[int, int], bool] = {}
        for (i, j) in cells:
            for di in range(f):
                for dj in range(f):
                    x, y = i - di, j - dj
                    ok = full.get((x, y))
                    if ok is None:
                        ok = full[(x, y)] = all(look(x + p, y + q) == m for p in range(f) for q in range(f))
                    if ok:
                        out.add((i, j))
                        break
                else:
                    continue
                break
        return out
    undone = 0
    dirty = {k for (_i, _j, k) in new}
    while new and dirty:                              # each round undoes something, or it stops
        swapped: Dict[int, Set[Tuple[int, int]]] = {}
        for (i, j, k) in new:
            if k in dirty:
                swapped.setdefault(k, set()).add((i, j))
        drop: Set[Tuple[int, int, int]] = set()
        for k, sw in swapped.items():
            near = {(i + di, j + dj) for i, j in sw for di in range(-r, r + 1) for dj in range(-r, r + 1)}
            for m in (a, b):
                f = f_of[m]
                if f <= 1:
                    continue
                now = {(i, j) for i, j in near if mat((i, j, k)) == m}
                bad = now - covered(lambda i, j: mat((i, j, k)), now, m, f)
                if not bad:
                    continue
                before = {(i, j) for i, j in bad if (i, j, k) not in new and orig(i, j, k) == m}
                ok_before = covered(lambda i, j: orig(i, j, k), before, m, f) if before else set()
                for (i, j) in bad:
                    if (i, j, k) in new:
                        drop.add((i, j, k))
                    elif (i, j) in ok_before:          # thinned by the swaps around it: undo those
                        for di in range(-f + 1, f):
                            for dj in range(-f + 1, f):
                                if (i + di, j + dj, k) in new:
                                    drop.add((i + di, j + dj, k))
        if not drop:
            break
        dirty = set()
        for v in drop:
            if new.pop(v, None) is not None:
                undone += 1
                dirty.add(v[2])
    return undone


def _z_offset(L: Layered, a: int, b: int, cells: Set[Tuple[int, int]], hz: int) -> int:
    """Where the layer groups start (0 .. hz): on the commonest height of a floor between a and b, so the groups
    line up with it and its voxels are whole."""
    count: Dict[int, int] = {}
    for (i, j) in cells:
        if not (0 <= i < L.nx and 0 <= j < L.ny):
            continue
        col = L.cols[j][i]
        for n in range(len(col) - 1):
            if col[n][1] == col[n + 1][0] and {col[n][2], col[n + 1][2]} == {a, b}:
                z = col[n][1] % hz
                count[z] = count.get(z, 0) + 1
    return max(count, key=lambda z: (count[z], -z)) if count else 0


def pieces(L: Layered, m: int) -> List[List[Tuple[int, int, int, int]]]:
    """The separate pieces of material ``m`` (as (i, j, z0, z1) intervals), largest first."""
    seen: Set[Tuple[int, int, int]] = set()
    out = []
    for j in range(L.ny):
        for i in range(L.nx):
            for k, (a, b, mm) in enumerate(L.cols[j][i]):
                if mm != m or (i, j, k) in seen:
                    continue
                seen.add((i, j, k))
                stack = [(i, j, k)]
                pc = []
                while stack:
                    ci, cj, ck = stack.pop()
                    a0, b0, _m = L.cols[cj][ci][ck]
                    pc.append((ci, cj, a0, b0))
                    for ni, nj in ((ci, cj), (ci + 1, cj), (ci - 1, cj), (ci, cj + 1), (ci, cj - 1)):
                        if not (0 <= ni < L.nx and 0 <= nj < L.ny):
                            continue
                        for nk, (a1, b1, m1) in enumerate(L.cols[nj][ni]):
                            if m1 != m or (ni, nj, nk) in seen:
                                continue
                            if ((a1 < b0 and b1 > a0) if (ni, nj) != (ci, cj) else (a1 == b0 or b1 == a0)):
                                seen.add((ni, nj, nk))
                                stack.append((ni, nj, nk))
                out.append(pc)
    out.sort(key=len, reverse=True)
    return out


def _union(L: Layered, cells) -> int:
    return sum(b - a for (i, j) in cells for a, b, _m in L.cols[j][i])


# --------------------------------------------------------------------------------------------------------------- #
def pull_coupon(f_rigid: str, f_flex: str, beams=(0.8, 1.2, 1.6), res: float = 0.2) -> Dict[str, Any]:
    """The interlock pull-test coupon (A1, F5.12): three bars, each a rigid half and a flexible half joined by
    woodpile beams of one width, written as one STL per material (print them together)."""
    from .jig import mesh_check, write_stl
    nx, ny = int(round(44.0 / res)), int(round((len(beams) * 10.0 + 2.0) / res))
    L = Layered(nx, ny, res, ["rigid", "flexible"])
    top = int(round(4.0 * Q))
    bars = []
    for k, bw in enumerate(beams):
        jy0 = int(round((2.0 + 10.0 * k) / res))
        jy1 = jy0 + int(round(8.0 / res))
        for j in range(jy0, jy1):
            for i in range(int(round(2.0 / res)), nx - int(round(2.0 / res))):
                L.cols[j][i] = [(0, top, 0 if i * res < 22.0 else 1)]
        bars.append({(i, j) for j in range(jy0, jy1) for i in range(nx)})
    out = []
    for k, bw in enumerate(beams):
        st = settings({"beam_width_mm": bw, "boundary_avoidance_cells": 1, "orientation_deg": 0}, 0.4, res)
        rep = weave(L, 0, 1, st, {c for c in bars[k] if L.cols[c[1]][c[0]] and L.cols[c[1]][c[0]][0][2] == 1})
        out.append({"beam_mm": bw, "ok": rep["ok"], "beams": rep.get("beams", 0)})
    meshes = {}
    for m, path in ((0, f_rigid), (1, f_flex)):
        tris = L.mesh(m)
        write_stl(path, tris, "PCB TestKit interlock coupon (%s)" % L.materials[m])
        meshes[L.materials[m]] = mesh_check(tris)
    return {"beams": list(beams), "bars": out, "mesh": meshes}
