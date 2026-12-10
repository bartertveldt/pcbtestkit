"""Interlocks between two materials of a multi-material jig (E5 F5.7, F5.14): woodpile beams built into the bodies.

Where two materials meet, the material within ``depth`` of the interface is re-divided into beams one beam wide that
alternate between the two materials. The beams of one layer group run along X, those of the next along Y (or along
the two diagonals), so each material passes over and under the other like a woodpile and is held mechanically, not
by adhesion alone. This is the interlocking structure of the common slicers, built into the jig's own bodies (on the
layered heightmap, :mod:`pcbtestkit.layered`) so it works in every slicer, shows in the 3MF and is checked on every
build. The parameters carry the slicers' names.

Only voxels (a cell by one layer group) wholly of one of the two materials are swapped, so the bodies together keep
their volume exactly and can never overlap. Every interface is verified before it is kept: volume unchanged, no
overlap, each material reaches across the interface (``min_reach_ratio``), no body falls apart (flood fill) and no
beam is narrower than one beam width. A failed interface is retried with the beams turned 45 degrees, then 1.5
times as wide, and otherwise keeps the plain contact (the caller adds mechanical anchors and says so).
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Set, Tuple

from .layered import Q, Layered, connected

DEFAULTS: Dict[str, Any] = {
    "beam_width_mm": "auto",            # 2 x nozzle, snapped to the jig grid (interlocking_beam_width)
    "beam_layers": 2,                   # layers per beam group (interlocking_beam_layer_count)
    "layer_mm": 0.2,                    # the slicer's layer height
    "depth_cells": 2,                   # how far into each body the beams reach (interlocking_depth)
    "boundary_avoidance_cells": 2,      # keeps beam ends off outer surfaces (interlocking_boundary_avoidance)
    "orientation_deg": 22.5,            # beam direction of the first group (interlocking_orientation)
    "min_reach_ratio": 0.3,             # each material fills at least this share of the band on the other side
}
AIR = -2
MIXED = -1


def settings(params: Optional[Dict[str, Any]], nozzle_mm: float, res: float,
             calibrated_beam_mm: Optional[float] = None) -> Dict[str, Any]:
    """The interlock parameters with every "auto" worked out: beam width in cells (``w``), layer-group height in
    1/Q mm (``hz``), reach and avoidance in voxels."""
    p = dict(DEFAULTS)
    p.update({k: v for k, v in (params or {}).items() if k in DEFAULTS})
    bw = p["beam_width_mm"]
    if bw in (None, "auto"):
        bw = float(calibrated_beam_mm) if calibrated_beam_mm else 2.0 * float(nozzle_mm)
    bw = max(float(bw), 2.0 * float(nozzle_mm))
    w = max(1, int(math.ceil(bw / res - 1e-6)))
    hz = max(1, int(round(float(p["beam_layers"]) * float(p["layer_mm"]) * Q)))
    ori = float(p["orientation_deg"]) % 90.0
    return {"w": w, "beam_mm": round(w * res, 3), "hz": hz, "group_mm": hz / float(Q),
            "depth": max(1, int(p["depth_cells"])), "avoid": float(p["boundary_avoidance_cells"]),
            "diagonal": 22.5 < ori < 67.5, "orientation_deg": ori, "min_reach": float(p["min_reach_ratio"]),
            "nozzle_mm": float(nozzle_mm)}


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


def _dilate(S: Set[Tuple[int, int, int]], rh: int, rz: int) -> Set[Tuple[int, int, int]]:
    """Chebyshev dilation of a voxel set, rh cells sideways and rz layer groups up and down (separable)."""
    out = S
    for axis, r in ((0, rh), (1, rh), (2, rz)):
        if r <= 0:
            continue
        nxt = set(out)
        for v in out:
            for d in range(1, r + 1):
                a = list(v)
                a[axis] += d
                nxt.add(tuple(a))
                a[axis] -= 2 * d
                nxt.add(tuple(a))
        out = nxt
    return out


def _pattern(i: int, j: int, k: int, w: int, diagonal: bool, a: int, b: int) -> int:
    if diagonal:
        s = ((i + j) // w) if k % 2 == 0 else ((i - j) // w)
    else:
        s = (j // w) if k % 2 == 0 else (i // w)
    return a if s % 2 == 0 else b


def weave(L: Layered, a: int, b: int, st: Dict[str, Any], region: Optional[Set[Tuple[int, int]]] = None
          ) -> Dict[str, Any]:
    """Woodpile beams across every interface between materials ``a`` (the rigid body) and ``b`` within ``region``
    (cells; None: wherever ``b`` is). Changes ``L`` only when the result passes every check; returns the report:
    {"ok", "beams" (voxels swapped), "interface" (voxel faces), "reach": [a->b, b->a], "beam_mm", "orientation",
    "avoidance", "attempts", "note"}."""
    cells = region
    if cells is None:
        cells = {(i, j) for j in range(L.ny) for i in range(L.nx) if any(m == b for _x, _y, m in L.cols[j][i])}
    if not cells:
        return {"ok": False, "beams": 0, "interface": 0, "note": "no interface"}
    attempts = []
    w0 = st["w"]
    ladder = [(st["diagonal"], w0), (not st["diagonal"], w0), (st["diagonal"], int(math.ceil(w0 * 1.5)))]
    for diag, w in ladder:
        for avoid in _avoid_steps(st["avoid"]):
            rep = _try(L, a, b, cells, dict(st, w=w, diagonal=diag), avoid)
            attempts.append({"beam_mm": round(w * L.res, 3), "orientation": "diagonal" if diag else "x/y",
                             "avoidance": avoid, "ok": rep["ok"], "why": rep.get("why", "")})
            if rep["ok"]:
                rep["attempts"] = attempts
                if len(attempts) > 1:
                    rep["note"] = "beams %s mm %s, boundary avoidance %g (first try failed: %s)" % (
                        rep["beam_mm"], rep["orientation"], avoid, attempts[0]["why"])
                return rep
            if rep.get("why") != "no band left":
                break                         # a smaller avoidance only helps when the band was empty
    return {"ok": False, "beams": 0, "interface": attempts and 0, "attempts": attempts,
            "note": "no woodpile beams fit (%s): plain contact" % (attempts[-1]["why"] if attempts else "?")}


def _avoid_steps(avoid: float) -> List[float]:
    out = []
    for v in (avoid, 1.0, 0.5, 0.0):
        if v <= avoid and v not in out:
            out.append(v)
    return out


def _try(L: Layered, a: int, b: int, cells: Set[Tuple[int, int]], st: Dict[str, Any], avoid: float) -> Dict[str, Any]:
    nx, ny, hz, w = L.nx, L.ny, st["hz"], st["w"]
    rh = st["depth"] * w
    rz = st["depth"]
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
                kmax = max(kmax, int(math.ceil(c[-1][1] / float(hz))))
    vox: Dict[Tuple[int, int, int], int] = {}

    def V(i, j, k):
        if not (i0 <= i <= i1 and j0 <= j <= j1) or k < 0:
            return AIR if k >= 0 else MIXED            # outside the box: air sideways, the bed below
        key = (i, j, k)
        v = vox.get(key)
        if v is None:
            v = _voxel(L.cols[j][i], k * hz, (k + 1) * hz) if k <= kmax else AIR
            vox[key] = v
        return v
    # the interface: voxels of a or b next to the other one, within the region (and its reach)
    iface: Set[Tuple[int, int, int]] = set()
    faces = 0
    near = {(i + di, j + dj) for i, j in cells for di in (-1, 0, 1) for dj in (-1, 0, 1)}
    for i, j in near:
        if not (i0 <= i <= i1 and j0 <= j <= j1):
            continue
        for k in range(kmax + 1):
            v = V(i, j, k)
            if v not in (a, b):
                continue
            o = b if v == a else a
            for di, dj, dk in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                n = V(i + di, j + dj, k + dk)
                if n == MIXED and dk:                    # an interface inside a layer group: look one further
                    n = V(i, j, k + 2 * dk)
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
                if V(*v2) not in (a, b):
                    air.add(v2)
        # the surfaces near the band (air or anything else): no beam ends within the avoidance distance
        near_air = _dilate(air, ah, az)
        band = {v for v in band if v not in near_air}
    if not band:
        return {"ok": False, "why": "no band left", "beams": 0}
    new: Dict[Tuple[int, int, int], int] = {}
    for (i, j, k) in band:
        m = _pattern(i, j, k, w, st["diagonal"], a, b)
        if m != vox[(i, j, k)]:
            new[(i, j, k)] = m

    def mat(v):
        return new.get(v, V(*v))
    # no beam narrower than one beam width: a swapped voxel's run across its beam must be w long
    for _pass in range(2):
        drop = []
        for v, m in new.items():
            i, j, k = v
            if st["diagonal"] or k % 2 == 1:
                ax = (1, 0, 0)
            else:
                ax = (0, 1, 0)
            run = 1
            for sgn in (1, -1):
                q = (i + sgn * ax[0], j + sgn * ax[1], k)
                while mat(q) == m and abs(q[0] - i) + abs(q[1] - j) <= w:
                    run += 1
                    q = (q[0] + sgn * ax[0], q[1] + sgn * ax[1], k)
            if run < w:
                drop.append(v)
        for v in drop:
            new.pop(v, None)
        if not drop:
            break
    # nothing may hang free: flood each material from the bodies around the band; a swapped voxel that is not
    # reached goes back, and so do the swaps around an original voxel that the beams cut off
    D6 = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
    for _pass in range(8):
        iso = []
        for m in (a, b):
            seen: Set[Tuple[int, int, int]] = set()
            stack = []
            for v in band:
                if mat(v) != m:
                    continue
                i, j, k = v
                for d in D6:
                    q = (i + d[0], j + d[1], k + d[2])
                    if q not in band and V(*q) == m:
                        seen.add(v)
                        stack.append(v)
                        break
            while stack:
                i, j, k = stack.pop()
                for d in D6:
                    q = (i + d[0], j + d[1], k + d[2])
                    if q in band and q not in seen and mat(q) == m:
                        seen.add(q)
                        stack.append(q)
            iso += [v for v in band if mat(v) == m and v not in seen]
        if not iso:
            break
        for v in iso:
            if v in new:
                del new[v]
            else:
                i, j, k = v
                for d in D6:
                    new.pop((i + d[0], j + d[1], k + d[2]), None)
    if not new:
        return {"ok": False, "why": "every beam was narrower than one beam width", "beams": 0}
    # apply on the touched columns; keep it only if every check passes. A piece that the beams cut off (seen on
    # the bodies themselves, not the voxels) gets its swaps undone, up to a few rounds
    cols0 = {}
    pa, pb = len(pieces(L, a)), len(pieces(L, b))
    why = ""
    for _round in range(6):
        for (i, j), c in cols0.items():
            L.cols[j][i] = c
        touched = {(i, j) for (i, j, _k) in new}
        for c in touched:
            if c not in cols0:
                cols0[c] = list(L.cols[c[1]][c[0]])
        vol0 = _union(L, touched)
        for (i, j, k), m in new.items():
            L.set_range(i, j, k * hz, (k + 1) * hz, m)
        why = ""
        if abs(_union(L, touched) - vol0) > 0:
            why = "the volume changed"
            break
        if L.overlaps():
            why = "bodies overlap"
            break
        loose = []
        for m, p0 in ((a, pa), (b, pb)):
            pcs = pieces(L, m)
            if len(pcs) > p0:
                loose += [(m, pc) for pc in pcs[p0:]]
                why = "the %s body fell apart (%d pieces)" % (L.materials[m], len(pcs))
        if not loose:
            why = ""
            break
        for _m, pc in loose:
            for (i, j, z0, z1) in pc:
                for k in range(z0 // hz, max(z0 // hz, (z1 - 1) // hz) + 1):
                    new.pop((i, j, k), None)
                    for d in D6:
                        new.pop((i + d[0], j + d[1], k + d[2]), None)
        if not new:
            break
    if why or not new:
        for (i, j), c in cols0.items():
            L.cols[j][i] = c
        return {"ok": False, "why": why or "every beam was cut off", "beams": 0}
    na = sum(1 for v in band if vox[v] == a)
    nb = sum(1 for v in band if vox[v] == b)
    ra = sum(1 for v, m in new.items() if vox[v] == a) / float(max(1, na))      # a's band now b
    rb = sum(1 for v, m in new.items() if vox[v] == b) / float(max(1, nb))
    if min(ra, rb) < st["min_reach"] * 0.999:
        for (i, j), c in cols0.items():
            L.cols[j][i] = c
        return {"ok": False, "why": "the beams reach %.0f %% / %.0f %% across (< %.0f %%)" % (
            100 * ra, 100 * rb, 100 * st["min_reach"]), "beams": 0}
    anchored = sum(1 for v in iface if v in band) / float(max(1, len(iface)))
    return {"ok": True, "beams": len(new), "interface": faces, "band": len(band), "reach": [round(ra, 3), round(rb, 3)],
            "beam_mm": round(w * L.res, 3), "orientation": "diagonal" if st["diagonal"] else "x/y",
            "avoidance": avoid, "group_mm": st["group_mm"], "cells": sorted(touched),
            "anchored_share": round(anchored, 3)}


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
