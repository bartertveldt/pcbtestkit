"""The magazine placer (E10, ``slide.tray: "magazine"``): one magazine per part position of one board, each a stack
of that part, one per board of the batch. One press of the button (or push of the slider) moves a shuttle under
every magazine at once: each shuttle pocket, one part thick, carries the bottom part of its stack over that part's
chute, and the whole board's set drops into place together. Let go and a spring brings the shuttle back: the next
part of every stack drops into its pocket. Move the placer to the next board (two pins in its mounting holes) and
press again.

Printed parts:

- the **slide block**: sits on the board on two pins with shoulders in its mounting holes, clears the paste and every
  other part, and holds a chute per part (as the batch placer's); on top, a raised **rail** under each magazine's
  pocket path (the part rides on it until it reaches its chute), side rails, a stop wall and a channel for the
  return spring;
- the **shuttle**: a plate between the side rails with a thin groove over each rail and a through pocket, a tongue
  that compresses the spring, and a push button at its end. The pocket follows the coin-dispenser rule: it is a
  whole number of layers (``slide.layer_mm``) *shallower* than the part, so the bottom part sticks out a little above
  the shuttle and the next part of the stack rests above the shuttle's top, never in the pocket: the pocket's wall
  pushes only the bottom part, and nothing can wedge between the shuttle and the tube;
- the **magazine plate**: a tube per part position (the part's outline plus a stacking clearance below half its
  thickness, so a part cannot turn over in the stack), as tall as the batch's stack, with a flared mouth and a slit
  along one side to see how many are left and to push them out. Its underside rests a layer above the shuttle and
  has a shallow relief along every pocket's path, so the bottom part (sticking out) passes under the tube's exit
  wall while the part above it, lying on the shuttle, is held back by that wall.

The checks of the batch placer run here too (chutes apart, angles, landing allowance, clearance, bed), plus: every
pocket takes exactly one part (at least 60 % of it in the pocket, the exit gap above the shuttle at most 60 % of
its height), rails and magazines never meet, the board has the two mounting holes the placer sits on.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from . import (Q, WALL_MM, Part, _allowance, _dilate, _qup, _shift, _void_clashes, _voids, clean_out, eligible,
               rod_size, settings)

SHUTTLE_T = 3.0
PLATE_T = 2.0
HANDLE_MM = 14.0
TONGUE_MM = 4.0
SPRING_W = 5.5
STOP_MM = 6.0


def plan_magazine(view, side: str, kind: str, refs: Sequence[str], st: Dict[str, Any], n_boards: int,
                  mounted: Optional[set] = None, paste_mm: float = 0.0, log: Optional[List[str]] = None
                  ) -> Dict[str, Any]:
    """The magazine placer of one pass, for a batch of ``n_boards``. Same result keys as
    :func:`pcbtestkit.slides.plan_pass` (``layered`` is the slide block), plus ``shuttle`` and ``magazines``
    grids and ``magazine`` details."""
    from ..jig import _inside_grid, mounting_holes, outline_segments, present_parts, view_meshes
    from ..layered import Layered
    from .. import parts3d as P3
    t = float(view.board.thickness)
    res = float((view.cfg.get("jig") or {}).get("resolution_mm", 0.25))
    bb = view.board.outline_bbox()
    lh = max(0.05, float(st.get("layer_mm", 0.1) or 0.1))   # the placer's print layer: heights the pocket needs
    lh_q = _qup(lh)
    left_m, right_m, side_m = 30.0, 40.0, 12.0            # room for the magazines (left), the stop and spring (right)
    X0, Y1 = bb.x0 - left_m, bb.y1 + side_m
    NX = int(math.ceil((bb.w + left_m + right_m) / res))
    NY = int(math.ceil((bb.h + 2 * side_m) / res))
    zt = t                                                # the board's face (z 0 = its underside)
    gap = float(st["landing_gap_mm"])
    zb = zt + paste_mm + gap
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
        if not pkg.get("stacks"):
            left.append({"ref": fp.ref, "value": fp.value, "why": "%s does not stack in a magazine" % pkg["name"]})
            continue
        h = max(0.2, pm.bbox[5] - t)
        if h < 0.35:
            left.append({"ref": fp.ref, "value": fp.value, "why": "%.2f mm thin: a pocket cannot take one at a time"
                         % h})
            continue
        stack_clr = round(min(0.25, 0.45 * h), 3)        # less than half its thickness: it cannot turn over
        # the coin-dispenser rule: the pocket a whole number of layers shallower than the part; the part sticks out
        # ``pr`` above the shuttle, the tube's exit wall clears it by 0.1 mm and still holds the part above it
        pt = math.floor((h - 0.04) / lh + 1e-9) * lh
        pr = h - pt
        exit_gap = lh + max(0, int(math.ceil((pr + 0.1 - lh) / lh - 1e-9))) * lh
        if pt < 0.6 * h - 1e-9 or pt - lh < lh - 1e-9 or exit_gap > 0.6 * h + 1e-9:
            left.append({"ref": fp.ref, "value": fp.value, "why": "%.2f mm thin: with %.2f mm layers a pocket cannot "
                         "take exactly one (print the placer with finer layers, slide.layer_mm)" % (h, lh)})
            continue
        p = Part(fp, pkg, pm, dict(st, load_clearance_mm=stack_clr), res, X0, Y1, NX, NY, t)
        p.stack_clr = stack_clr
        allow, awhy = _allowance(fp, pkg)
        drop = 0.25 * gap if p.travel == "lying" else 0.0
        p.pred = p.exit_mm + float(st.get("print_tolerance_mm", 0.05)) + drop
        p.allow, p.allow_why = allow, awhy
        if p.pred > allow + 1e-9:
            left.append({"ref": fp.ref, "value": fp.value, "why": "predicted offset %.2f mm is more than %s (%.2f mm)"
                         % (p.pred, awhy, allow)})
            continue
        p.t_pocket, p.protrude, p.exit_gap = round(pt, 3), round(pr, 3), round(exit_gap, 3)
        parts.append(p)
    wall_c = max(1, int(math.ceil(WALL_MM / res)))
    # ---- layout: the magazine straight above its chute where it fits, else along a ray ----------------------------
    lay = str(st.get("layout", "auto"))

    def tube(p):
        return _shift(p.load, p.slot_di, p.slot_dj)

    # the shuttle's travel: every pocket leaves its magazine completely
    d = max([max(i for i, _j in p.load) - min(i for i, _j in p.load) + 1 for p in parts] + [4]) + wall_c + 1

    def rail(p) -> Set[Tuple[int, int]]:
        s_ = tube(p)
        path = set()
        for k in range(0, d + 1):
            path |= _shift(s_, -k, 0)
        return path - s_

    def magazine(p) -> Set[Tuple[int, int]]:
        return _shift(tube(p), -d, 0)

    def clashes(ps):
        """Pairs whose chute mouths, rails (the pocket's path) or magazines come within a wall of each other."""
        f = []
        for p in ps:
            t_, r_, m_ = tube(p), rail(p), magazine(p)
            f.append((t_, r_, m_, _dilate(t_ | r_, wall_c), _dilate(m_, wall_c)))
        out = []
        for a in range(len(ps)):
            for b in range(a + 1, len(ps)):
                if f[a][3] & (f[b][0] | f[b][1]) or f[a][4] & f[b][2]:
                    out.append((ps[a], ps[b]))
        return out
    cx0 = sum(p.ci for p in parts) / len(parts) if parts else 0.0
    cy0 = sum(p.cj for p in parts) / len(parts) if parts else 0.0
    scale = 1.0
    radial = {id(p) for ab in clashes(parts) for p in ab} if lay in ("auto", "radial") else set()
    if lay == "radial":
        radial = {id(p) for p in parts}
    if radial:                                            # fan the magazines out until no path meets another
        ts = st.get("tray_scale", "auto")
        for s in ([float(ts)] if ts not in (None, "auto") else [1.0 + 0.1 * k for k in range(1, 26)]):
            for p in parts:
                if id(p) in radial:
                    p.layout = "radial"
                    p.slot_di = int(round((s - 1.0) * (p.ci - cx0)))
                    p.slot_dj = int(round((s - 1.0) * (p.cj - cy0)))
            scale = s
            if not clashes(parts):
                break
    while True:                                           # what still clashes is placed by hand, with the reason
        cl = clashes(parts)
        if not cl:
            break
        p = cl[0][1]
        parts.remove(p)
        left.append({"ref": p.ref, "value": p.fp.value, "why": "no room for its magazine and its path"})
    # ---- heights ---------------------------------------------------------------------------------------------
    for p in parts:
        p.zf = zb + p.settle
        p.run = math.hypot(p.slot_di, p.slot_dj) * res
        p.zslot = p.zf + p.run * math.tan(math.radians(p.angle))
    ztop = max([p.zslot + p.h + 1.0 for p in parts] + [zb + 5.0])
    for p in parts:
        p.slope = math.degrees(math.atan2(ztop - p.h - 1.0 - p.zf, p.run)) if p.run > 1e-6 else 90.0
    voids = {p.ref: _voids(p, res, zt, zb, ztop) for p in parts}
    bad = _void_clashes(parts, voids, wall_c, _qup(WALL_MM))
    for ref in bad:
        p = next((x for x in parts if x.ref == ref), None)
        if p is not None:
            parts.remove(p)
            voids.pop(ref, None)
            left.append({"ref": ref, "value": p.fp.value, "why": "its chute meets another one"})
    # ---- the slide block -------------------------------------------------------------------------------------
    zt_q, zb_q, ztop_q = _qup(zt), _qup(zb), _qup(ztop)
    zsb = ztop_q + lh_q                                  # the shuttle's underside, a layer over the block
    T_q = _qup(SHUTTLE_T)
    z_st = zsb + T_q                                     # the shuttle's top: the stacks stand on it
    g0_q = lh_q                                          # the magazine plate rests a layer above the shuttle
    rail_c = max(2, int(math.ceil(4.0 / res)))
    segs = outline_segments(view)
    gsegs = [((a_ - X0), (Y1 - b_), (c_ - X0), (Y1 - d_)) for a_, b_, c_, d_ in segs]
    ins = _inside_grid(gsegs, NX, NY, res)
    board = _dilate({(i, j) for j in range(NY) for i in range(NX) if ins[j][i]}, max(1, int(math.ceil(0.5 / res))))
    slid = {p.ref for p in parts}
    relief: Dict[Tuple[int, int], int] = {}
    for fp in present:
        if fp.ref in slid or fp.ref not in meshes:
            continue
        tris = [tr for tr in meshes[fp.ref].tris if max(tr[2], tr[5], tr[8]) > t + 0.01]
        if tris:
            for k, (_lo, hi) in P3.envelope(tris, X0, 0.0, res, NX, NY, 0.5, frame="y_up", ay1=Y1,
                                             exact=False).items():
                j, i = divmod(k, NX)
                relief[(i, j)] = max(relief.get((i, j), 0), _qup(hi + gap))
    avoid: Dict[Tuple[int, int], int] = {}             # the nest's stencil pins: pockets in the underside
    for px, py in st.get("_avoid") or []:
        ci, cj = (px - X0) / res, (Y1 - py) / res
        r = 2.0 / res
        for j in range(int(cj - r) - 1, int(cj + r) + 2):
            for i in range(int(ci - r) - 1, int(ci + r) + 2):
                if math.hypot(i + 0.5 - ci, j + 0.5 - cj) <= r:
                    avoid[(i, j)] = zt_q + _qup(2.5)
    i_stop = NX - int(math.ceil(STOP_MM / res)) - int(math.ceil(8.0 / res))     # the stop wall's face
    rails_top: Dict[Tuple[int, int], int] = {}
    for p in parts:
        top = z_st - _qup(p.t_pocket)                    # the part on the rail, its top ``protrude`` over the shuttle
        for c in rail(p):
            rails_top[c] = max(rails_top.get(c, 0), top)
    # the spring: a channel under the shuttle's tongue, through the stop wall's lower part
    jc0 = int(NY / 2 - SPRING_W / 2 / res)
    jc1 = int(math.ceil(NY / 2 + SPRING_W / 2 / res))
    tongue_c = int(math.ceil(TONGUE_MM / res))
    ch_i0 = i_stop - d - tongue_c - 2
    ch_i1 = i_stop + int(math.ceil(4.0 / res))
    cols: List[List[List[Tuple[int, int, int]]]] = [[[] for _ in range(NX)] for _ in range(NY)]
    for j in range(NY):
        for i in range(NX):
            lo = zb_q if (i, j) in board else zt_q + 15
            lo = max(lo, relief.get((i, j), 0), avoid.get((i, j), 0))
            top = ztop_q
            if j < rail_c or j >= NY - rail_c or i >= i_stop:
                top = z_st + g0_q                         # side rails and stop wall: the magazine plate rests here
            if (i, j) in rails_top:
                top = max(top, rails_top[(i, j)])
            if ch_i0 <= i < ch_i1 and jc0 <= j < jc1:
                top = ztop_q - _qup(5.0)                  # the spring channel
            if lo < top:
                cols[j][i] = [(lo, top, 0)]
    # two pins with shoulders in the board's mounting holes: the placer sits on the board itself
    holes = mounting_holes(view)
    pins_used = []
    if len(holes) >= 2:
        a, b = max(((h1, h2) for k, h1 in enumerate(holes) for h2 in holes[k + 1:]),
                   key=lambda hh: math.hypot(hh[0][0] - hh[1][0], hh[0][1] - hh[1][1]))
        for hx, hy, hr, ref in (a, b):
            ci, cj = (hx - X0) / res, (Y1 - hy) / res
            pin_len = min(t - 0.3, 1.5)
            for j in range(int(cj - (hr + 2) / res) - 1, int(cj + (hr + 2) / res) + 2):
                for i in range(int(ci - (hr + 2) / res) - 1, int(ci + (hr + 2) / res) + 2):
                    if not (0 <= i < NX and 0 <= j < NY) or not cols[j][i]:
                        continue
                    r = math.hypot(i + 0.5 - ci, j + 0.5 - cj) * res
                    if r <= hr - 0.15:
                        cols[j][i] = [(zt_q - _qup(pin_len), cols[j][i][-1][1], 0)]
                    elif r <= hr + 1.5:
                        cols[j][i] = [(zt_q, cols[j][i][-1][1], 0)]      # the shoulder rests on the board
            pins_used.append(ref)
    # the magazine plate's two locating pins on the side rail
    pin_c = max(2, int(math.ceil(1.5 / res)))
    lpins = [(int(NX * 0.15), rail_c // 2), (int(NX * 0.85), rail_c // 2)]
    for pi_, pj_ in lpins:
        for dj in range(-pin_c, pin_c + 1):
            for di in range(-pin_c, pin_c + 1):
                if di * di + dj * dj <= pin_c * pin_c and 0 <= pi_ + di < NX and 0 <= pj_ + dj < NY and \
                        cols[pj_ + dj][pi_ + di]:
                    c = cols[pj_ + dj][pi_ + di]
                    cols[pj_ + dj][pi_ + di] = [(c[0][0], z_st + g0_q + _qup(2.0), 0)]
    L = Layered(NX, NY, res, ["placer"])
    L.cols = cols
    for ref, vv in voids.items():
        for (i, j), ivs in vv.items():
            if 0 <= i < NX and 0 <= j < NY:
                for a_, b_ in ivs:
                    L.set_range(i, j, a_, b_ + T_q, None)           # the chute's mouth through its rail too
    # A10: how every chute is cleared (rod holes for the angled ones, opening under the shuttle)
    clear = clean_out(parts, voids, L, res, ztop_q, wall_c, _qup(WALL_MM), rod_size(parts, res))
    zmin = min([c[0][0] for row in L.cols for c in row if c] + [0])
    if zmin:
        L.cols = [[[(a_ - zmin, b_ - zmin, m_) for a_, b_, m_ in c] for c in row] for row in L.cols]
    # ---- the shuttle (print orientation: its top on the bed, so mirrored in Y) ---------------------------------
    handle_c = int(math.ceil(HANDLE_MM / res))
    xs0 = -handle_c                                       # load position, in the block's cells
    xs1 = i_stop - d - 1                                  # its right end at load; at the stop after the travel
    sj0, sj1 = rail_c + 1, NY - rail_c - 1                # between the side rails, 0.25 mm each side
    SW = xs1 - xs0 + 1
    thick = [[0] * SW for _ in range(NY)]
    for j in range(sj0, sj1):
        for i in range(SW):
            thick[j][i] = T_q
    for p in parts:
        tq = _qup(p.t_pocket) - lh_q                     # the skin over the rail, a layer above it
        groove = set()
        for k in range(0, 2 * d + 1):
            groove |= _shift(tube(p), -k, 0)
        for (i, j) in groove:
            ii = i - xs0
            if 0 <= ii < SW and sj0 <= j < sj1:
                thick[j][ii] = min(thick[j][ii], tq)
        for (i, j) in magazine(p):
            ii = i - xs0
            if 0 <= ii < SW and sj0 <= j < sj1:
                thick[j][ii] = 0                          # the pocket: through, one part thick
    for j in range(jc0 + 1, jc1 - 1):                     # the tongue that pushes the spring
        for i in range(SW - tongue_c, SW):
            thick[j][i] = T_q + _qup(4.0)
    shuttle = {"H": thick[::-1], "nx": SW, "ny": NY, "x0_cells": xs0, "top_q": z_st, "under_q": zsb}
    # ---- the magazine plate ------------------------------------------------------------------------------------
    n = max(1, int(n_boards))
    cap = float(st.get("max_height_mm", 120.0))
    plate_q = _qup(PLATE_T)
    Hm = [[plate_q] * NX for _ in range(NY)]
    relief_m: Dict[Tuple[int, int], int] = {}
    mags = []
    for p in parts:
        depth = n
        if PLATE_T + n * p.h + 4.0 > cap:
            depth = max(1, int((cap - PLATE_T - 4.0) / p.h))
        top_q = plate_q + _qup(depth * p.h + 4.0)
        hole = magazine(p)
        wall = _dilate(hole, wall_c) - hole
        ci = sum(i for i, _j in hole) / float(len(hole))
        jmax = max(j for _i, j in hole)
        for (i, j) in wall:
            if 0 <= i < NX and 0 <= j < NY:
                Hm[j][i] = max(Hm[j][i], top_q)
        for (i, j) in wall:                               # the slit on one side: see the stack, push it out
            if j > jmax and abs(i + 0.5 - ci - 0.5) * res <= 0.75 and 0 <= i < NX and 0 <= j < NY:
                Hm[j][i] = plate_q + _qup(1.0)
        flare = _dilate(hole, 1) & wall                   # the mouth: the inner ring 1 mm lower
        for (i, j) in flare:
            if 0 <= i < NX and 0 <= j < NY and Hm[j][i] == top_q:
                Hm[j][i] = top_q - _qup(1.0)
        for (i, j) in hole:
            if 0 <= i < NX and 0 <= j < NY:
                Hm[j][i] = 0
        rq = _qup(p.exit_gap) - g0_q                      # the relief along the pocket's path, under the plate
        if rq > 0:
            for (i, j) in (rail(p) | tube(p)) - hole:
                if 0 <= i < NX and 0 <= j < NY:
                    relief_m[(i, j)] = max(relief_m.get((i, j), 0), rq)
        mags.append({"ref": p.ref, "value": p.fp.value, "depth": depth, "height_mm": round(top_q / float(Q), 1),
                     "cells": sorted(hole), "at_cells": [ci, sum(j for _i, j in hole) / float(len(hole))],
                     "pocket_mm": round(p.t_pocket, 2), "part_mm": round(p.h, 2), "clearance_mm": p.stack_clr,
                     "exit_mm": round(p.exit_gap, 2)})
    r_ = pin_c + max(1, int(math.ceil(0.2 / res)))
    for pi_, pj_ in lpins:
        for dj in range(-r_, r_ + 1):
            for di in range(-r_, r_ + 1):
                if di * di + dj * dj <= r_ * r_ and 0 <= pi_ + di < NX and 0 <= pj_ + dj < NY:
                    Hm[pj_ + dj][pi_ + di] = 0
    PL = Layered(NX, NY, res, ["placer"])
    for j in range(NY):
        for i in range(NX):
            lo = relief_m.get((i, j), 0)
            if Hm[j][i] > lo:
                PL.cols[j][i] = [(lo, Hm[j][i], 0)]
    plate = {"H": Hm, "nx": NX, "ny": NY, "layered": PL, "z0_q": z_st + g0_q}
    # ---- checks ----------------------------------------------------------------------------------------------
    from ..printer import resolve as PRres
    bed = st.get("_bed_mm") or PRres({}).get("bed_mm") or [220, 220]
    bx, by_ = sorted(float(v) for v in bed[:2])

    def fit(a, b):
        a, b = sorted((a, b))
        return a <= bx + 1e-6 and b <= by_ + 1e-6
    angles = [(p.ref, round(p.slope, 1), p.angle) for p in parts]
    land = [{"ref": p.ref, "predicted_mm": round(p.pred, 3), "allowance_mm": round(p.allow, 3),
             "ok": p.pred <= p.allow + 1e-9} for p in parts]
    one = [{"ref": p.ref, "part_mm": round(p.h, 2), "pocket_mm": round(p.t_pocket, 2), "exit_mm": round(p.exit_gap, 2),
            "ok": 0.6 * p.h - 1e-6 <= p.t_pocket <= p.h - 0.04 + 1e-6 and p.exit_gap >= p.protrude + 0.1 - 1e-6 and
            p.exit_gap <= 0.6 * p.h + 1e-6 and p.stack_clr < p.h / 2.0} for p in parts]
    checks = {
        "sweep": {"ok": not bad, "excluded": bad},
        "angle": {"ok": all(a >= m - 0.05 for _r, a, m in angles),
                  "flattest": min(angles, key=lambda x: x[1] - x[2]) if angles else None},
        "landing": {"ok": all(x["ok"] for x in land), "parts": land},
        "clearance": {"ok": True, "gap_mm": round(zb - zt - paste_mm, 3)},
        "one_at_a_time": {"ok": all(x["ok"] for x in one), "parts": one},
        "registration": {"ok": len(pins_used) == 2, "holes": pins_used,
                         "why": "" if len(pins_used) == 2 else "the placer sits on two mounting holes; this board has %d"
                         % len(holes)},
        "gate": {"ok": True, "steps": 1},
        "clean_out": {"ok": clear["ok"], "parts": clear["parts"]},
        "bed": {"ok": fit(NX * res, NY * res) and fit(SW * res, NY * res), "size_mm": [round(NX * res, 1),
                                                                                        round(NY * res, 1)],
                "shuttle_mm": [round(SW * res, 1), round(NY * res, 1)], "bed_mm": [bx, by_]},
    }
    checks["ok"] = all(v["ok"] for v in checks.values() if isinstance(v, dict) and "ok" in v)
    for p in parts:
        p.step = 1
    spring = d * res + 6.0
    return {"kind": kind, "side": side, "grid": {"nx": NX, "ny": NY, "res": res, "ax0": X0, "ay1": Y1, "e": 0,
                                                 "zmin_q": zmin},
            "layered": L, "tray": {"H": None, "slots": [dict(m, board=1, step=1, polarised=False, keyed=True)
                                                        for m in mags]},
            "gate": {"kind": "magazine", "ok": True, "steps": 1, "travel_mm": round(d * res, 2)},
            "shuttle": shuttle, "plate": plate, "parts": parts, "left": left, "scale": round(scale, 2),
            "ztop_mm": round(ztop - zt, 2), "zb_mm": round(zb - zt, 3), "zt_mm": zt, "checks": checks, "shifts": [(0, 0)],
            "travel_cells": d, "layer_mm": lh, "clean_out": clear,
            "spring_box": {"i0": ch_i0, "i1": ch_i1, "j0": jc0, "j1": jc1, "z0_q": ztop_q - _qup(5.0), "stop_i": i_stop,
                           "tongue_c": tongue_c},
            "board_offsets": [(0.0, 0.0)], "per_board": True, "gate_kind": "magazine",
            "magazine": {"boards": n, "travel_mm": round(d * res, 2), "magazines": mags,
                         "spring": "a compression spring about 5 mm wide and %.0f mm long (or none: push and pull it "
                                   "by hand)" % spring, "pins": pins_used, "layer_mm": lh,
                         "actuator": str(st.get("actuator", "button"))}}


def write(plan: Dict[str, Any], stem: str, title: str) -> Dict[str, Any]:
    """The magazine placer's STLs: ``-slides.stl``, ``-shuttle.stl``, ``-magazines.stl`` and the clearing rod
    ``-rod.stl``."""
    import os
    from ..jig import heightmap_mesh, mesh_check, write_stl
    res = plan["grid"]["res"]
    files, meshes, vol = {}, {}, {}
    tris = plan["layered"].mesh(0)
    write_stl(stem + "-slides.stl", tris, "PCB TestKit magazine placer slides %s" % title)
    files["slides"], meshes["slides"] = os.path.basename(stem + "-slides.stl"), mesh_check(tris)
    vol["slides"] = sum(b - a for row in plan["layered"].cols for c in row for a, b, _m in c) / float(Q) * res * res
    for key, g in (("shuttle", plan["shuttle"]), ("magazines", plan["plate"])):
        tr = g["layered"].mesh(0) if g.get("layered") is not None else heightmap_mesh(g["H"], g["nx"], g["ny"], res)
        write_stl("%s-%s.stl" % (stem, key), tr, "PCB TestKit magazine placer %s %s" % (key, title))
        files[key], meshes[key] = os.path.basename("%s-%s.stl" % (stem, key)), mesh_check(tr)
        vol[key] = (sum(b - a for row in g["layered"].cols for c in row for a, b, _m in c) if g.get("layered") is not None
                    else sum(sum(r) for r in g["H"])) / float(Q) * res * res
    from . import write_rod
    write_rod(plan, stem, title, files, meshes, vol)
    return {"files": files, "mesh": meshes, "volume_mm3": {k: round(v, 0) for k, v in vol.items()}}
