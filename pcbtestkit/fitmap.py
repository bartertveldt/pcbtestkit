"""How snug every part sits in its jig (E3 F3.1, A7): the gap field between a jig and the board, per-part statistics in
bands, a coloured top view, and the clay that shows it in the video (E3 F3.2).

The gap field, on the jig grid, with the jig closed in its working position:

  holding jig    G = J - C: the jig's pocket surface over a cell (board z) less the highest part surface there;
                 the gap above every held part's top.
  placement jig  G = C - J: the lowest content (the board's underside, leads, parts below it) less the jig's top;
                 the gap under the board.

``G < 0`` is interference (a passing fit check has none). Lead wells, heat-insert room, ``jig.room``, relief pockets
and soft liners are *intentional room*: drawn hatched in grey with a legend, never judged as a bad fit.

Bands give four colours plus interference, from a colour-blind safe palette (Okabe and Ito), the same in pages and
the video: ``jig.snug_bands_mm`` (default [0.2, 0.5, 1.0]), snug .. very loose. The holding jig is meant to rest on
the parts' tops (that is how it holds them), so the gap above a part is judged by these bands alone.

``jig.fit_bands`` "printer" (1.4.0, V1.4, the default) judges the side play, the room between a part and its pocket
walls, against the printer that prints the jig: tight (0 .. T: a wall that lands T too far in stops the part going
in), snug (to T + 0.2), close (to T + 0.5), loose, with T the printer's accuracy for walls in the jig's material
(:func:`printer.tolerance`); every part gets its chances to bind and to rattle from the printer's errors
(:func:`fit_chances`). "fixed": the side play is judged by the bands above too, as in 1.3.
"""
from __future__ import annotations

import math
import struct
import zlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

DEFAULT_BANDS = (0.2, 0.5, 1.0)
# snug .. looser, then interference and intentional room (Okabe-Ito: colour-blind safe)
COLORS = ["#0072B2", "#56B4E9", "#E69F00", "#D55E00"]
INTERFERENCE = "#CC79A7"
INTENTIONAL = "#999999"
BOARD = "#2E5E3E"
BAND_NAMES = ["snug", "close", "loose", "very loose"]
TOL = 1e-3
# V1.4: the bands relative to the printer (Okabe-Ito yellow for tight)
SCHEMES = {"fixed": {"names": BAND_NAMES, "colors": COLORS},
           "printer": {"names": ["tight, may bind", "snug", "close", "loose"],
                       "colors": ["#F0E442", "#0072B2", "#56B4E9", "#E69F00"]}}
RATTLE_MM = 0.5             # a part that can move more than this in its pocket rattles


def printer_bands(t: float) -> Tuple[float, float, float]:
    """The band limits for a printer accurate to +-t mm: tight, snug, close, loose."""
    return round(t, 3), round(t + 0.2, 3), round(t + 0.5, 3)


def scheme(cfg: Dict[str, Any]) -> str:
    return "fixed" if str((cfg.get("jig") or {}).get("fit_bands") or "printer").lower() == "fixed" else "printer"


def of_jig(jig: Optional[Dict[str, Any]], cfg: Dict[str, Any]) -> Tuple[Tuple[float, ...], str]:
    """(bands, scheme) a jig's fit was judged with (its ``fit.snug``), else the settings' fixed bands."""
    sn = ((jig or {}).get("fit") or {}).get("snug") or {}
    if sn.get("bands"):
        return tuple(float(x) for x in sn["bands"]), str(sn.get("scheme") or "fixed")
    return bands(cfg), "fixed"


def fit_chances(gap_min: Optional[float], side_min: Optional[float], half_mm: float, tol: Dict[str, Any], key: str,
                n: int = 200) -> Tuple[float, float]:
    """V1.4: (% of prints in which the part binds, % in which it rattles) from the printer's errors: walls uniform in
    +-xy, floors in +-z, a shrink up to shrink_pct over the pocket's half width (``half_mm``). It binds when a wall
    lands inside it (no side play left); it rattles when it can move more than RATTLE_MM sideways (twice its side
    play) or up. Seeded by ``key``: the same numbers every run."""
    import random
    rnd = random.Random(zlib.crc32(key.encode("utf-8")))
    xy, z = float(tol.get("xy_mm") or 0.0), float(tol.get("z_mm") or 0.0)
    sh = float(tol.get("shrink_pct") or 0.0) / 100.0
    bind = rattle = 0
    for _ in range(n):
        ez, exy, sf = rnd.uniform(-z, z), rnd.uniform(-xy, xy), rnd.uniform(0.0, sh)
        g = None if gap_min is None else gap_min + ez
        sd = None if side_min is None else side_min + exy - sf * (half_mm + side_min)
        if sd is not None and sd < 0.0:
            bind += 1
        elif (sd is not None and 2.0 * sd > RATTLE_MM) or (g is not None and g > RATTLE_MM):
            rattle += 1
    return round(100.0 * bind / n, 1), round(100.0 * rattle / n, 1)


def bands(cfg: Dict[str, Any]) -> Tuple[float, ...]:
    b = (cfg.get("jig") or {}).get("snug_bands_mm") or DEFAULT_BANDS
    try:
        out = tuple(sorted(float(x) for x in b))[:6]
        return out if out else DEFAULT_BANDS
    except (TypeError, ValueError):
        return DEFAULT_BANDS


def band_of(gap: float, b: Sequence[float]) -> int:
    """0 .. len(b): the band a gap falls in; -1 = interference."""
    if gap < -TOL:
        return -1
    for k, lim in enumerate(b):
        if gap <= lim + 1e-9:
            return k
    return len(b)


def band_labels(b: Sequence[float], scheme: str = "fixed") -> List[str]:
    names = SCHEMES.get(scheme, SCHEMES["fixed"])["names"]
    out = []
    lo = 0.0
    for k, lim in enumerate(b):
        out.append("%s (up to %.2g mm)" % (names[min(k, len(names) - 1)], lim) if k == 0 else
                   "%s (%.2g to %.2g mm)" % (names[min(k, len(names) - 1)], lo, lim))
        lo = lim
    out.append("%s (more than %.2g mm)" % (names[-1], lo))
    return out


def band_colors(b: Sequence[float], scheme: str = "fixed") -> List[str]:
    cols = SCHEMES.get(scheme, SCHEMES["fixed"])["colors"]
    n = len(b) + 1
    if n == len(cols):
        return list(cols)
    return [cols[min(len(cols) - 1, int(round(k * (len(cols) - 1) / max(1, n - 1))))] for k in range(n)]


# ------------------------------------------------------------------------------------------------------------- #
# The gap field
# ------------------------------------------------------------------------------------------------------------- #
def holding_field(view: Any, g: Dict[str, Any], meshes: Dict[str, Any], hold: List[str], Q: int,
                  intentional: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """{"cells": {key: (gap, ref)}, "intentional": {key: why}} over the held parts' top faces in a holding jig."""
    from . import parts3d as P3
    t = float(view.board.thickness)
    H, nx, ny, res, ox, oy = g["H"], g["nx"], g["ny"], g["res"], g["ox"], g["oy"]
    base = t + g["support"]
    cells: Dict[int, Tuple[float, str]] = {}
    for ref in hold:
        pm = meshes.get(ref)
        if pm is None:
            continue
        tris = [tr for tr in pm.tris if max(tr[2], tr[5], tr[8]) > t + 0.05]
        for key, (_lo, hi) in P3.envelope(tris, ox, oy, res, nx, ny, 0.0).items():
            if hi <= t + 0.05:
                continue
            j, i = divmod(key, nx)
            gap = base - H[j][i] / float(Q) - hi
            cur = cells.get(key)
            if cur is None or gap < cur[0]:
                cells[key] = (round(gap, 4), ref)
    return {"cells": cells, "intentional": dict(intentional or {}), "nx": nx, "ny": ny, "res": res, "frame": "y_down"}


def placement_field(view: Any, g: Dict[str, Any], meshes: Dict[str, Any], Q: int) -> Dict[str, Any]:
    """The gap under the board in a placement jig: board underside (z 0) or lower content, less the jig's top."""
    from . import parts3d as P3
    H, nx, ny, res, ax0, ay1, rest = g["H"], g["nx"], g["ny"], g["res"], g["ax0"], g["ay1"], g["rest"]
    low: Dict[int, Tuple[float, str]] = {}
    for ref, pm in meshes.items():
        tris = [tr for tr in pm.tris if min(tr[2], tr[5], tr[8]) < -0.01]
        if not tris:
            continue
        for key, (lo, _hi) in P3.envelope(tris, ax0, 0.0, res, nx, ny, 0.0, "y_up", ay1).items():
            cur = low.get(key)
            if cur is None or lo < cur[0]:
                low[key] = (lo, ref)
    inside = _board_cells_y_up(view, nx, ny, res, ax0, ay1)
    cells: Dict[int, Tuple[float, str]] = {}
    intent: Dict[int, str] = {}
    for key in inside:
        j, i = divmod(key, nx)
        top = H[j][i] / float(Q) - rest
        c, ref = low.get(key, (0.0, ""))
        c = min(0.0, c)
        gap = c - top
        cells[key] = (round(gap, 4), ref or "board")
        if ref:
            intent[key] = "room for leads"
        elif gap > 1.0:
            intent[key] = "relief"
    return {"cells": cells, "intentional": intent, "nx": nx, "ny": ny, "res": res, "frame": "y_up"}


# ------------------------------------------------------------------------------------------------------------- #
# V1.1: the true cut through the closed stack (holding jig, parts, board), measured, and drawn for the guide
# ------------------------------------------------------------------------------------------------------------- #
def section_rows(field: Dict[str, Any], stats: Dict[str, Any], k: int = 3,
                 apart: float = 2.0) -> List[Tuple[int, str, str]]:
    """The rows worth cutting: through the part with the least side play (else the smallest gap above it), then the
    rows across the most held parts; at least ``apart`` mm from each other. [(row, why, the part it is through or
    "")]."""
    nx, res = field["nx"], float(field["res"])
    by_ref: Dict[str, List[int]] = {}
    per_row: Dict[int, set] = {}
    for key, (_g, ref) in field["cells"].items():
        j = key // nx
        by_ref.setdefault(ref, []).append(j)
        per_row.setdefault(j, set()).add(ref)
    judged = {r: x for r, x in stats.items() if x.get("verdict") != "intentional room" and r in by_ref}
    out: List[Tuple[int, str, str]] = []

    def far(j):
        return all(abs(j - o) * res >= apart for o, _w, _r in out)
    if judged:
        tight = min(judged, key=lambda r: (judged[r].get("side_play_min_mm") if judged[r].get("side_play_min_mm")
                                           is not None else 99.0, judged[r]["min_gap_mm"], r))
        rows = sorted(by_ref[tight])
        out.append((rows[len(rows) // 2], "through %s, the part with the least room" % tight, tight))
    for j in sorted(per_row, key=lambda j: (-len(per_row[j]), j)):
        if len(out) >= k:
            break
        if far(j):
            out.append((j, "across %s" % ", ".join(sorted(per_row[j])), ""))
    return out


def section(view: Any, g: Dict[str, Any], meshes: Dict[str, Any], hold: List[str], Q: int, row: int,
            margin: float = 4.0) -> Optional[Dict[str, Any]]:
    """The cut through the closed holding jig at grid row ``row``: the jig's underside and every held part's column
    profile along it (grid columns of ``g["res"]`` mm), and per part the smallest gap above it and beside it, left and
    right, at any height (the distance along the cut to the pocket wall). None when no part is cut."""
    from . import parts3d as P3
    t = float(view.board.thickness)
    H, nx, res, ox, oy = g["H"], g["nx"], float(g["res"]), g["ox"], g["oy"]
    base = t + g["support"]
    zj = [base - H[row][i] / float(Q) for i in range(nx)]
    cols: Dict[str, Dict[int, Tuple[float, float]]] = {}
    cuts: Dict[str, List[Tuple[float, float, float, float]]] = {}
    y0 = oy + (row + 0.5) * res
    for ref in hold:
        pm = meshes.get(ref)
        if pm is None:
            continue
        tris = [tr for tr in pm.tris if max(tr[2], tr[5], tr[8]) > t + 0.05]
        env = P3.envelope(tris, ox, oy + row * res, res, nx, 1, 0.0)
        c = {i: (max(t, lo), hi) for i, (lo, hi) in env.items() if hi > t + 0.05}
        if c:
            cols[ref] = c
            cuts[ref] = _slice_y(tris, y0)
    if not cols:
        return None
    lo_i = max(0, min(min(c) for c in cols.values()) - int(margin / res))
    hi_i = min(nx - 1, max(max(c) for c in cols.values()) + int(margin / res))
    occupied = {i for c in cols.values() for i in c}
    gaps = []
    for ref, c in sorted(cols.items()):
        vert = min(((zj[i] - hi, i) for i, (_lo, hi) in c.items()), default=(None, None))
        sides: List[Optional[float]] = []
        for step in (-1, 1):
            best = None
            top = max(hi for _lo, hi in c.values())
            z = t + 0.1
            while z <= top + 1e-9:
                at = [i for i, (_lo, hi) in c.items() if hi >= z]
                ext = _extent_at(cuts.get(ref) or [], z)    # the part's true sides at this height, in the cut
                if at and ext is not None:                  # (nothing of it in the cutting plane: nothing to say)
                    edge = min(at) if step < 0 else max(at)
                    k = edge + step
                    # a wall is jig below this height: where the pocket's ceiling is only level with it (the part's
                    # top grown by the clearance, at the part's top), the wall is further out
                    while lo_i <= k <= hi_i and zj[k] > z - 1e-6 and (k not in occupied or k in c):
                        k += step
                    if lo_i <= k <= hi_i and zj[k] <= z - 1e-6:
                        wall = ox + (k + 1) * res if step < 0 else ox + k * res     # the wall column's near edge
                        d = max(0.0, (ext[0] - wall) if step < 0 else (wall - ext[1]))
                        best = d if best is None else min(best, d)
                z += 0.1
            sides.append(None if best is None else round(best, 3) + 0.0)
        gaps.append({"ref": ref, "vertical_min_mm": None if vert[0] is None else round(vert[0], 3) + 0.0,
                     "x_mm": None if vert[1] is None else round(ox + (vert[1] + 0.5) * res, 3), "side_min_mm": sides})
    return {"row": row, "y_mm": round(oy + (row + 0.5) * res, 3), "res": res, "t": round(t, 3),
            "x0_mm": round(ox + lo_i * res, 3), "base": round(base, 3),
            "jig": [round(zj[i], 3) for i in range(lo_i, hi_i + 1)],
            "parts": {ref: [[i - lo_i, round(lo, 3), round(hi, 3)] for i, (lo, hi) in sorted(c.items())]
                      for ref, c in cols.items()},
            "gaps": gaps}


def _slice_y(tris: Sequence[Sequence[float]], y0: float) -> List[Tuple[float, float, float, float]]:
    """The segments (x1, z1, x2, z2) where the plane y = y0 cuts the triangles."""
    out = []
    for tr in tris:
        pts = [(tr[0], tr[1], tr[2]), (tr[3], tr[4], tr[5]), (tr[6], tr[7], tr[8])]
        hit = []
        for a in range(3):
            p, q = pts[a], pts[(a + 1) % 3]
            if (p[1] - y0) * (q[1] - y0) < 0.0:
                f = (y0 - p[1]) / (q[1] - p[1])
                hit.append((p[0] + f * (q[0] - p[0]), p[2] + f * (q[2] - p[2])))
            elif abs(p[1] - y0) < 1e-9:
                hit.append((p[0], p[2]))
        if len(hit) >= 2:
            out.append((hit[0][0], hit[0][1], hit[1][0], hit[1][1]))
    return out


def _extent_at(segs: Sequence[Tuple[float, float, float, float]], z: float) -> Optional[Tuple[float, float]]:
    """(lowest x, highest x) of the cut at heights z and above, None when nothing reaches z."""
    xs: List[float] = []
    for x1, z1, x2, z2 in segs:
        if z1 >= z:
            xs.append(x1)
        if z2 >= z:
            xs.append(x2)
        if (z1 - z) * (z2 - z) < 0.0:
            xs.append(x1 + (z - z1) / (z2 - z1) * (x2 - x1))
    return (min(xs), max(xs)) if xs else None


def sections(view: Any, g: Dict[str, Any], meshes: Dict[str, Any], hold: List[str], Q: int, field: Dict[str, Any],
             stats: Dict[str, Any], k: int = 3) -> List[Dict[str, Any]]:
    """V1.1: up to ``k`` cuts through the closed stack (:func:`section_rows`, :func:`section`)."""
    out = []
    for row, why, ref in section_rows(field, stats, k):
        sec = section(view, g, meshes, hold, Q, row)
        if sec:
            sec["why"] = why
            if ref:
                sec["focus"] = ref
            out.append(sec)
    return out


def section_svg(sec: Dict[str, Any], b: Sequence[float], esc) -> str:
    """A section (:func:`section`) drawn true to scale: the jig hatched above, the board, every part, the room above
    each part in its band's colour, every part named (the numbers: :func:`section_rows_html`)."""
    res, t = float(sec["res"]), float(sec["t"])
    jig = sec["jig"]
    w = len(jig) * res
    ztop = max(max(jig), float(sec["base"])) + 0.8
    zbot = -0.6
    fs = max(0.6, min(1.6, w / 40.0))
    # the names: over the part, on the first of three rows where they do not touch another
    rows: List[List[Tuple[float, float]]] = [[], [], []]
    names = []
    for gp in sorted(sec["gaps"], key=lambda x: x["ref"]):
        runs = sec["parts"][gp["ref"]]
        cx = (runs[0][0] + runs[-1][0] + 1) * res / 2.0
        top = max(r[2] for r in runs)
        half_w = 0.33 * fs * len(gp["ref"]) + 0.3 * fs
        tx = min(max(cx, half_w), w - half_w)
        k = 0
        while k < 2 and any(not (tx + half_w < x0 or tx - half_w > x1) for x0, x1 in rows[k]):
            k += 1
        rows[k].append((tx - half_w, tx + half_w))
        names.append((gp["ref"], tx, k, cx, top))
    n_rows = max(1, max(k for _r, _x, k, _c, _t in names) + 1) if names else 1
    lab_h = n_rows * 1.25 * fs + 0.5 * fs
    hgt = ztop - zbot + lab_h

    def Y(z):
        return lab_h + (ztop - z)
    o = ["<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 %.2f %.2f' width='100%%' role='img' "
         "aria-label='Cut through the closed jigs' shape-rendering='crispEdges' "
         "style='max-height:340px;background:#fff'>" % (w, hgt),
         "<defs><pattern id='hatch' width='0.6' height='0.6' patternUnits='userSpaceOnUse' "
         "patternTransform='rotate(45)'><line x1='0' y1='0' x2='0' y2='0.6' stroke='#888' stroke-width='0.12'/>"
         "</pattern></defs>"]
    o.append("<rect x='0' y='%.3f' width='%.3f' height='%.3f' fill='%s'/>" % (Y(t), w, t, BOARD))
    i = 0
    while i < len(jig):                                     # the jig, column runs of one height
        k = i
        while k + 1 < len(jig) and abs(jig[k + 1] - jig[i]) < 1e-6:
            k += 1
        for fill in ("#d9d9d9", "url(#hatch)"):
            o.append("<rect x='%.3f' y='%.3f' width='%.3f' height='%.3f' fill='%s'/>" % (
                i * res, Y(ztop), (k - i + 1) * res, ztop - jig[i], fill))
        i = k + 1
    cols = band_colors(b)
    for ref, runs in sorted(sec["parts"].items()):
        k0 = 0
        while k0 < len(runs):                               # the part, column runs of one profile
            k1 = k0
            while (k1 + 1 < len(runs) and runs[k1 + 1][0] == runs[k1][0] + 1
                   and abs(runs[k1 + 1][1] - runs[k0][1]) < 1e-6 and abs(runs[k1 + 1][2] - runs[k0][2]) < 1e-6):
                k1 += 1
            o.append("<rect x='%.3f' y='%.3f' width='%.3f' height='%.3f' fill='#3b3b3b'/>" % (
                runs[k0][0] * res, Y(runs[k0][2]), (runs[k1][0] - runs[k0][0] + 1) * res,
                max(0.0, runs[k0][2] - runs[k0][1])))
            k0 = k1 + 1
        for ci, _lo, hi in runs:
            gap = jig[ci] - hi
            if 0.0 < gap < 3.0:
                k_ = band_of(gap, b)
                o.append("<rect x='%.3f' y='%.3f' width='%.3f' height='%.3f' fill='%s' fill-opacity='0.85'/>" % (
                    ci * res, Y(jig[ci]), res, gap, INTERFERENCE if k_ < 0 else cols[k_]))
            elif gap < -TOL:
                o.append("<rect x='%.3f' y='%.3f' width='%.3f' height='%.3f' fill='%s'/>" % (
                    ci * res, Y(hi), res, -gap, INTERFERENCE))
    for ref, tx, k, cx, top in names:
        ty = (k + 1) * 1.25 * fs
        o.append("<line x1='%.3f' y1='%.3f' x2='%.3f' y2='%.3f' stroke='#222' stroke-width='%.3f' "
                 "shape-rendering='geometricPrecision'/>" % (tx, ty + 0.25 * fs, cx, Y(top), 0.05 * fs))
        o.append("<text x='%.3f' y='%.3f' font-size='%.3f' font-weight='bold' text-anchor='middle' "
                 "font-family='sans-serif'>%s</text>" % (tx, ty, fs, esc(ref)))
    o.append("</svg>")
    return "".join(o)


def section_rows_html(sec: Dict[str, Any], esc) -> str:
    """The numbers of a section (:func:`section`) as table rows: every part's smallest gap above it and beside it."""
    def mm(v):
        return "-" if v is None else "%.2f" % v
    return "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
        esc(gp["ref"]), mm(gp["vertical_min_mm"]), mm(gp["side_min_mm"][0]), mm(gp["side_min_mm"][1]))
        for gp in sorted(sec["gaps"], key=lambda x: x["ref"]))


def _board_cells_y_up(view: Any, nx: int, ny: int, res: float, ax0: float, ay1: float) -> List[int]:
    from .jig import outline_segments, point_inside
    b = view.board
    segs = outline_segments(view)
    bb = b.outline_bbox()
    out = []
    for j in range(ny):
        y = ay1 - (j + 0.5) * res
        if y < bb.y0 or y > bb.y1:
            continue
        for i in range(nx):
            x = ax0 + (i + 0.5) * res
            if bb.x0 <= x <= bb.x1 and (not segs or point_inside(x, y, segs)):
                out.append(j * nx + i)
    return out


def part_stats(field: Dict[str, Any], b: Sequence[float], room: Optional[Dict[str, Any]] = None,
               side_play: Optional[Dict[str, Dict[str, float]]] = None, hold_clr: float = 0.15,
               tol: Optional[Dict[str, Any]] = None, half: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Per part: smallest and largest gap, share of its face in each band, and a verdict. ``tol`` (V1.4, the printer's
    :func:`printer.tolerance`): the side play is judged against the printer's walls (:func:`printer_bands`), a part
    that may bind on this printer is "tight", and every part gets its chances to bind and to rattle (``half``: half
    the part's width, mm, for the shrink)."""
    side_b = printer_bands(float(tol["xy_mm"])) if tol else None
    room = room or {}
    nx = field["nx"]
    keys: Dict[str, set] = {}
    for key, (_gap, ref) in field["cells"].items():
        keys.setdefault(ref, set()).add(key)
    by: Dict[str, List[float]] = {}
    for key, (gap, ref) in field["cells"].items():
        # the part's face: cells inside its silhouette (the border cells are its walls: the side play measures those)
        own = keys[ref]
        j, i = divmod(key, nx)
        if len(own) > 8 and not all(k in own for k in (key - 1 if i > 0 else -1, key + 1 if i + 1 < nx else -1,
                                                          key - nx, key + nx)):
            continue
        by.setdefault(ref, []).append(gap)
    out: Dict[str, Any] = {}
    for ref, gaps in sorted(by.items()):
        cnt = [0] * (len(b) + 2)                          # bands..., interference last
        for gp in gaps:
            k = band_of(gp, b)
            cnt[k if k >= 0 else len(b) + 1] += 1
        n = float(len(gaps))
        share = [round(100.0 * c / n, 1) for c in cnt[:len(b) + 1]]
        sp = (side_play or {}).get(ref) or {}
        rm = room.get(ref)
        lat = None
        if sp:
            rr = min(float(rm.get("x_mm", 0.0)), float(rm.get("y_mm", 0.0))) if isinstance(rm, dict) else 0.0
            lat = round(min(sp.values()) - rr, 3)
        if any(gp < -TOL for gp in gaps):
            verdict = "interference"
        elif rm:
            verdict = "intentional room"
        elif side_b is not None:                              # V1.4: the side play against the printer
            if lat is not None and lat <= side_b[0] + 1e-9:
                verdict = "tight: may bind on this printer"
            elif (lat is not None and lat > side_b[1]) or min(gaps) > b[0]:
                verdict = "loose: consider a flexible liner"
            else:
                verdict = "snug"
        elif lat is not None and lat > b[min(1, len(b) - 1)]:
            verdict = "loose: consider a flexible liner"
        elif min(gaps) > b[0]:
            verdict = "loose: consider a flexible liner"
        else:
            verdict = "snug"
        out[ref] = {"min_gap_mm": round(min(gaps), 3), "max_gap_mm": round(max(gaps), 3), "cells": len(gaps),
                    "share_pct": share, "interference_pct": round(100.0 * cnt[-1] / n, 1),
                    "side_play_min_mm": lat, "verdict": verdict}
        if side_b is not None and lat is not None:
            out[ref]["side_band"] = SCHEMES["printer"]["names"][band_of(max(0.0, lat), side_b)]
        if tol and not rm:
            out[ref]["bind_pct"], out[ref]["rattle_pct"] = fit_chances(
                min(gaps), lat, float((half or {}).get(ref, 2.0)), tol, ref)
    return out


def loose_parts(stats: Dict[str, Any]) -> List[str]:
    return sorted(r for r, s in stats.items() if s["verdict"].startswith("loose"))


def tight_parts(stats: Dict[str, Any]) -> List[str]:
    """V1.4: the parts that may bind on the printer that prints the jig."""
    return sorted(r for r, s in stats.items() if s["verdict"].startswith("tight"))


# ------------------------------------------------------------------------------------------------------------- #
# Top view (a PNG from the gap field, no script) and its legend
# ------------------------------------------------------------------------------------------------------------- #
def _rgb(hexc: str) -> Tuple[int, int, int]:
    h = hexc.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def write_png(path: str, field: Dict[str, Any], b: Sequence[float], H: Optional[List[List[int]]] = None,
              scale: int = 3, max_px: int = 1200, scheme: str = "fixed") -> None:
    """The gap field as a top view: band colours over the held parts, hatched grey where the room is intentional,
    the jig's own surface shaded faintly around them. Image row 0 is the top (max Y); a y_up grid is drawn as is."""
    nx, ny = field["nx"], field["ny"]
    s = max(1, min(scale, int(max_px / float(max(nx, ny))) or 1))
    cols = [_rgb(c) for c in band_colors(b, scheme)]
    inter, intent = _rgb(INTERFERENCE), _rgb(INTENTIONAL)
    zmax = max(max(r) for r in H) if H else 1
    rows = []
    for jj in range(ny * s - 1, -1, -1) if field.get("frame") == "y_down" else range(ny * s):
        j = jj // s
        row = bytearray([0])
        for ii in range(nx * s):
            i = ii // s
            key = j * nx + i
            if key in field["intentional"]:
                c = intent if ((ii + jj) // 2) % 3 else (235, 235, 235)
            elif key in field["cells"]:
                k = band_of(field["cells"][key][0], b)
                c = inter if k < 0 else cols[k]
            elif H is not None:
                v = int(200 + 45 * (H[j][i] / float(zmax or 1)))
                c = (v, v, v)
            else:
                c = (245, 245, 245)
            row += bytes(c)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", nx * s, ny * s, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(png)


def legend_html(b: Sequence[float], esc, scheme: str = "fixed") -> str:
    items = ["<span class='sw' style='background:%s'></span>%s" % (c, esc(lab))
             for c, lab in zip(band_colors(b, scheme), band_labels(b, scheme))]
    items.append("<span class='sw' style='background:%s'></span>%s" % (INTERFERENCE, esc("interference")))
    items.append("<span class='sw hatch' style='background:%s'></span>%s" % (
        INTENTIONAL, esc("intentional room (leads, inserts, room you asked for)")))
    return "<div class='legend small'>%s</div>" % "".join(items)


# ------------------------------------------------------------------------------------------------------------- #
# The clay (E3 F3.2): a slab of thickness T0 squeezed to min(T0, G), the excess flowing to cells with room
# ------------------------------------------------------------------------------------------------------------- #
def squeeze(field: Dict[str, Any], t0: float = 2.0, passes: int = 2000) -> Dict[str, Any]:
    """The clay after the jig has closed: {"thick": {key: mm}, "excess": mm3 that reached the frame, "pooled": mm3,
    "volume_in": mm3}. Every cell starts at ``t0`` and is squeezed to min(t0, gap); the pushed-out volume flows by
    relaxation to neighbouring cells with room (gap > thickness) until it is absorbed or reaches the edge of the field,
    where it is counted as excess curling out over the frame."""
    res = float(field["res"])
    a = res * res
    gap = {k: max(0.0, v[0]) for k, v in field["cells"].items()}
    thick = {k: min(t0, g_) for k, g_ in gap.items()}
    carry = {k: (t0 - thick[k]) * a for k in gap if t0 > gap[k]}
    nx = field["nx"]
    excess = 0.0
    pooled = 0.0
    vin = t0 * a * len(gap)
    for _p in range(passes):
        if not carry:
            break
        nxt: Dict[int, float] = {}
        for k, vol in carry.items():
            j, i = divmod(k, nx)
            nb = [kk for kk in ((j * nx + i + 1) if i + 1 < nx else -1, (j * nx + i - 1) if i > 0 else -1,
                                ((j + 1) * nx + i), ((j - 1) * nx + i) if j > 0 else -1) if kk >= 0]
            room = [kk for kk in nb if kk in gap and gap[kk] - thick[kk] > 1e-9]
            if not room:
                if any(kk not in gap for kk in nb):
                    excess += vol                          # reaches the frame: curls out over the edge
                else:
                    pooled += vol                          # trapped: piles up on itself (shown as a bead)
                continue
            share = vol / len(room)
            for kk in room:
                space = (gap[kk] - thick[kk]) * a
                take = min(space, share)
                thick[kk] += take / a
                if share - take > 1e-12:
                    nxt[kk] = nxt.get(kk, 0.0) + (share - take)
        carry = {k: v for k, v in nxt.items() if v > 1e-12}
    left = sum(carry.values())
    excess += left
    shown = sum(thick.values()) * a
    return {"thick": thick, "excess_mm3": round(excess, 4), "pooled_mm3": round(pooled, 4),
            "volume_in_mm3": round(vin, 4), "volume_shown_mm3": round(shown, 4)}
