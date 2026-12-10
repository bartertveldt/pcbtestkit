"""How snug every part sits in its jig (E3 F3.1, A7): the gap field between a jig and the board, per-part statistics in
bands, a coloured top view, and the clay that shows it in the video (E3 F3.2).

The gap field, on the jig grid, with the jig closed in its working position:

  holding jig    G = J - C: the jig's pocket surface over a cell (board z) less the highest part surface there;
                 the gap above every held part's top.
  placement jig  G = C - J: the lowest content (the board's underside, leads, parts below it) less the jig's top;
                 the gap under the board.

``G < 0`` is interference (a passing fit check has none). Lead wells, heat-insert room, ``jig.room``, relief pockets
and soft liners are *intentional room*: drawn hatched in grey with a legend, never judged as a bad fit.

Bands (``jig.snug_bands_mm``, default [0.2, 0.5, 1.0]) give four colours plus interference, from a colour-blind safe
palette (Okabe and Ito), the same in pages and the video.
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


def band_labels(b: Sequence[float]) -> List[str]:
    out = []
    lo = 0.0
    for k, lim in enumerate(b):
        out.append("%s (up to %.2g mm)" % (BAND_NAMES[min(k, len(BAND_NAMES) - 1)], lim) if k == 0 else
                   "%s (%.2g to %.2g mm)" % (BAND_NAMES[min(k, len(BAND_NAMES) - 1)], lo, lim))
        lo = lim
    out.append("%s (more than %.2g mm)" % (BAND_NAMES[-1], lo))
    return out


def band_colors(b: Sequence[float]) -> List[str]:
    n = len(b) + 1
    if n == len(COLORS):
        return list(COLORS)
    return [COLORS[min(len(COLORS) - 1, int(round(k * (len(COLORS) - 1) / max(1, n - 1))))] for k in range(n)]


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
               side_play: Optional[Dict[str, Dict[str, float]]] = None, hold_clr: float = 0.15) -> Dict[str, Any]:
    """Per part: smallest and largest gap, share of its face in each band, and a verdict."""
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
        elif lat is not None and lat > b[min(1, len(b) - 1)]:
            verdict = "loose: consider a flexible liner"
        elif min(gaps) > b[0]:
            verdict = "loose: consider a flexible liner"
        else:
            verdict = "snug"
        out[ref] = {"min_gap_mm": round(min(gaps), 3), "max_gap_mm": round(max(gaps), 3), "cells": len(gaps),
                    "share_pct": share, "interference_pct": round(100.0 * cnt[-1] / n, 1),
                    "side_play_min_mm": lat, "verdict": verdict}
    return out


def loose_parts(stats: Dict[str, Any]) -> List[str]:
    return sorted(r for r, s in stats.items() if s["verdict"].startswith("loose"))


# ------------------------------------------------------------------------------------------------------------- #
# Top view (a PNG from the gap field, no script) and its legend
# ------------------------------------------------------------------------------------------------------------- #
def _rgb(hexc: str) -> Tuple[int, int, int]:
    h = hexc.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def write_png(path: str, field: Dict[str, Any], b: Sequence[float], H: Optional[List[List[int]]] = None,
              scale: int = 3, max_px: int = 1200) -> None:
    """The gap field as a top view: band colours over the held parts, hatched grey where the room is intentional,
    the jig's own surface shaded faintly around them. Image row 0 is the top (max Y); a y_up grid is drawn as is."""
    nx, ny = field["nx"], field["ny"]
    s = max(1, min(scale, int(max_px / float(max(nx, ny))) or 1))
    cols = [_rgb(c) for c in band_colors(b)]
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


def legend_html(b: Sequence[float], esc) -> str:
    items = ["<span class='sw' style='background:%s'></span>%s" % (c, esc(lab))
             for c, lab in zip(band_colors(b), band_labels(b))]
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
