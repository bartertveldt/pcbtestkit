"""The PCB TestKit badge on the jigs' outer walls (1.3.2, ``jig.badge``).

"PCB TestKit" in raised letters inside a rounded frame, standing ``DEPTH`` (0.6 mm) out of every outer wall of the
holding and placement jigs where it fits: never on the hinge side, never over a latch, a finger notch or a wall too
low for it. The letters are strokes (a geometric sans drawn as polylines, 0.8 mm or wider) made of closed prisms that
reach 0.3 mm into the wall, so slicers join them; they read upright on the jig as it is printed (and as it stands on
the bench while it is used). The engraved label on top (board, revision, role: :mod:`pcbtestkit.engrave`) stays.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

Q = 100
DEPTH = 0.6                    # how far the badge stands out of the wall (mm)
SINK = 0.3                     # how far its prisms reach into the wall
TEXT = "PCB TestKit"
STROKE = 1.4                   # stroke width in glyph units (cap height 10)
MIN_STROKE = 0.6               # mm: thinner does not print on a wall
# (lines, framed): framed first; without the frame where a framed badge does not fit (a low wall, beside a latch)
LAYOUTS = (((TEXT,), True), (("PCB", "TestKit"), True), ((TEXT,), False), (("PCB", "TestKit"), False))
GAP = 2.2                      # between glyphs
PAD = 3.0                      # between the text and its frame
FRAME_R = 2.6                  # the frame's corner radius
Pt = Tuple[float, float]
Mesh = Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]


def _arc(cx: float, cy: float, rx: float, ry: float, a0: float, a1: float, step: float = 12.0) -> List[Pt]:
    n = max(2, int(math.ceil(abs(a1 - a0) / step)))
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * k / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * k / n))) for k in range(n + 1)]


def _glyphs() -> Dict[str, Tuple[float, List[List[Pt]]]]:
    """{char: (advance width, [polylines])}, cap height 10, x-height 7, baseline 0."""
    g: Dict[str, Tuple[float, List[List[Pt]]]] = {}
    g["P"] = (6.0, [[(0, 0), (0, 10), (3.6, 10)] + _arc(3.6, 7.6, 2.4, 2.4, 90, -90) + [(0, 5.2)]])
    g["C"] = (7.6, [_arc(4.6, 5.0, 4.6, 5.0, 50, 310)])
    g["B"] = (6.45, [[(0, 0), (0, 10), (3.4, 10)] + _arc(3.4, 7.65, 2.35, 2.35, 90, -90) + [(0, 5.3)],
                     [(0, 5.3), (3.8, 5.3)] + _arc(3.8, 2.65, 2.65, 2.65, 90, -90) + [(0, 0)]])
    g["T"] = (7.0, [[(0, 10), (7, 10)], [(3.5, 10), (3.5, 0)]])
    g["e"] = (6.8, [[(0.1, 3.68), (6.7, 3.68)] + _arc(3.4, 3.5, 3.3, 3.5, 3, 320)])
    g["s"] = (5.2, [_arc(2.7, 5.2, 2.4, 1.8, 20, 270) + _arc(2.7, 1.7, 2.5, 1.7, 90, -160)[1:]])
    g["t"] = (4.2, [[(1.6, 9.2), (1.6, 2.0)] + _arc(3.6, 2.0, 2.0, 2.0, 180, 270)[1:], [(0, 7), (4.2, 7)]])
    g["K"] = (6.5, [[(0, 0), (0, 10)], [(6.3, 10), (0, 3.7)], [(2.2, 5.9), (6.5, 0)]])
    g["i"] = (0.0, [[(0, 0), (0, 7)], [(0, 9.4), (0, 9.45)]])
    g[" "] = (3.0, [])
    return g


def strokes(lines_text: Sequence[str] = (TEXT,), sw: float = STROKE, frame: bool = True
            ) -> Tuple[List[List[Pt]], float, float]:
    """The badge's polylines (its lines of text, centred, and the frame) in glyph units, from (0, 0), and its width
    and height. ``sw``: the stroke width in glyph units; the spacing grows with it, so thick strokes never touch."""
    gl = _glyphs()
    extra = max(0.0, sw - STROKE)
    gap, pad, lead = GAP + 1.5 * extra, PAD + extra, 3.0 + 1.5 * extra
    rows = []
    for text in lines_text:
        pls_: List[List[Pt]] = []
        x = 0.0
        for k, ch in enumerate(text):
            w, pls = gl.get(ch, gl[" "])
            pls_ += [[(x + px, py) for px, py in pl] for pl in pls]
            x += w + (gap if k < len(text) - 1 else 0.0)
        rows.append((pls_, x))
    tw = max(w for _, w in rows)
    lines: List[List[Pt]] = []
    n = len(rows)
    for r, (pls_, w) in enumerate(rows):
        dx_, dy_ = (tw - w) / 2.0, (n - 1 - r) * (10.0 + lead)
        lines += [[(px + dx_, py + dy_) for px, py in pl] for pl in pls_]
    th = n * 10.0 + (n - 1) * lead
    if not frame:
        x0, y0, x1, y1 = -sw / 2, -sw / 2, tw + sw / 2, th + sw / 2
        lines = [[(px - x0, py - y0) for px, py in pl] for pl in lines]
        return lines, x1 - x0, y1 - y0
    # the frame: a rounded rectangle ``pad`` around the text (its strokes' edges included)
    x0, y0, x1, y1 = -pad - sw / 2, -pad - sw / 2, tw + pad + sw / 2, th + pad + sw / 2
    r = FRAME_R + extra
    fr = (_arc(x1 - r, y0 + r, r, r, -90, 0) + _arc(x1 - r, y1 - r, r, r, 0, 90) + _arc(x0 + r, y1 - r, r, r, 90, 180)
          + _arc(x0 + r, y0 + r, r, r, 180, 270))
    lines.append(fr + [fr[0]])
    dx, dy = -x0 + sw / 2, -y0 + sw / 2
    lines = [[(px + dx, py + dy) for px, py in pl] for pl in lines]
    return lines, x1 - x0 + sw, y1 - y0 + sw


def _prism(poly: Sequence[Pt], d0: float, d1: float, place: Callable[[float, float, float], Tuple[float, float, float]]
           ) -> Mesh:
    """A convex polygon (wall coordinates s, z) extruded from d0 to d1 along the wall's outward normal."""
    n = len(poly)
    verts = [place(s, z, d0) for s, z in poly] + [place(s, z, d1) for s, z in poly]
    faces = []
    for k in range(1, n - 1):
        faces.append((0, k + 1, k))
        faces.append((n, n + k, n + k + 1))
    for k in range(n):
        k1 = (k + 1) % n
        faces += [(k, k1, n + k1), (k, n + k1, n + k)]
    vol = 0.0
    for a, b, c in faces:
        A, B, C = verts[a], verts[b], verts[c]
        vol += A[0] * (B[1] * C[2] - B[2] * C[1]) - A[1] * (B[0] * C[2] - B[2] * C[0]) + A[2] * (B[0] * C[1] - B[1] * C[0])
    if vol < 0:
        faces = [(a, c, b) for a, b, c in faces]
    return verts, faces


def meshes(lines: List[List[Pt]], unit: float, origin: Pt, place: Callable[[float, float, float],
           Tuple[float, float, float]]) -> List[Mesh]:
    """Closed prisms for every stroke: a box along each segment, a round cap at each end and at every sharp bend."""
    w = max(MIN_STROKE, STROKE * unit) / 2.0
    out: List[Mesh] = []

    def cap(p: Pt) -> None:
        out.append(_prism([(p[0] + w * math.cos(2 * math.pi * k / 10), p[1] + w * math.sin(2 * math.pi * k / 10))
                           for k in range(10)], -SINK, DEPTH, place))
    for pl in lines:
        pts = [(origin[0] + px * unit, origin[1] + py * unit) for px, py in pl]
        for k in range(len(pts) - 1):
            (ax, ay), (bx, by) = pts[k], pts[k + 1]
            L = math.hypot(bx - ax, by - ay)
            if L < 1e-6:
                continue
            nx_, ny_ = -(by - ay) / L * w, (bx - ax) / L * w
            out.append(_prism([(ax + nx_, ay + ny_), (ax - nx_, ay - ny_), (bx - nx_, by - ny_), (bx + nx_, by + ny_)],
                              -SINK, DEPTH, place))
        closed = len(pts) > 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) < 1e-6
        for k, p in enumerate(pts):
            if k in (0, len(pts) - 1) and not closed:
                cap(p)
                continue
            a_ = pts[k - 1] if k > 0 else pts[-2]
            b_ = pts[k + 1] if k < len(pts) - 1 else pts[1]
            t1 = math.atan2(p[1] - a_[1], p[0] - a_[0])
            t2 = math.atan2(b_[1] - p[1], b_[0] - p[0])
            turn = abs((t2 - t1 + math.pi) % (2 * math.pi) - math.pi)
            if turn > math.radians(20):
                cap(p)
    return out


WALLS = ("Y0", "Y1", "X0", "X1")


def grid_wall(edge: str, frame: str) -> str:
    """A board edge (y0 = north, y1 = south, x0, x1) as a wall of a jig's grid: the holding jig's grid (``y_down``)
    runs with the board, the placement jig's (``y_up``) the other way in y."""
    if edge in ("x0", "x1"):
        return edge.upper()
    if frame == "y_down":
        return edge.upper()
    return {"y0": "Y1", "y1": "Y0"}[edge]


def _wall(H: List[List[int]], nx: int, ny: int, res: float, wall: str):
    """(length, heights of the outer cells in reading order (mm), place(s, z, d) -> (X, Y, Z), along -> s)."""
    W, L = nx * res, ny * res
    if wall == "Y0":
        return W, [H[0][i] / float(Q) for i in range(nx)], (lambda s, z, d: (s, -d, z)), (lambda a: a)
    if wall == "Y1":
        return W, [H[ny - 1][i] / float(Q) for i in reversed(range(nx))], (lambda s, z, d: (W - s, L + d, z)), \
            (lambda a: W - a)
    if wall == "X0":
        return L, [H[j][0] / float(Q) for j in reversed(range(ny))], (lambda s, z, d: (-d, L - s, z)), (lambda a: L - a)
    return L, [H[j][nx - 1] / float(Q) for j in range(ny)], (lambda s, z, d: (W + d, s, z)), (lambda a: a)


def badge(H: List[List[int]], nx: int, ny: int, res: float, skip: Sequence[str] = (),
          avoid: Optional[Dict[str, List[Tuple[float, float]]]] = None,
          units: Sequence[float] = (0.6, 0.52, 0.45, 0.4, 0.35, 0.3)) -> Tuple[List[Tuple], List[Dict[str, Any]]]:
    """The badge's triangles on every wall of a jig's heightmap (its print frame: X = i * res, Y = j * res) where it
    fits, and where it went: [{"wall", "letters_mm", "lines", "frame", "size_mm": [w, h]}]. On each wall the largest
    letters that fit, on one line or two ("PCB" over "TestKit"), in a frame where it fits. ``avoid``: {wall: [(from,
    to)]} in the grid's coordinate
    along that wall (X for the Y walls, Y for the X walls)."""
    tris: List[Tuple] = []
    info: List[Dict[str, Any]] = []
    for wall in WALLS:
        if wall in skip:
            continue
        length, hs, place, to_s = _wall(H, nx, ny, res, wall)
        bad = [False] * len(hs)
        for a0, a1 in (avoid or {}).get(wall, []):
            s0, s1 = sorted((to_s(a0), to_s(a1)))
            for k in range(len(hs)):
                if (k + 1) * res > s0 and k * res < s1:
                    bad[k] = True
        best = None
        tries = [(u, lay, fr_) for want in (True, False) for u in units for lay, fr_ in LAYOUTS if fr_ == want]
        for u, lay, framed in tries:
            lines, bw, bh = strokes(lay, max(STROKE, MIN_STROKE / u), framed)
            need_h, need_w = bh * u + 2.0, bw * u
            runs, k = [], 0
            while k < len(hs):
                if bad[k] or hs[k] < need_h:
                    k += 1
                    continue
                k0 = k
                while k < len(hs) and not bad[k] and hs[k] >= need_h:
                    k += 1
                runs.append((k0 * res + 2.0, k * res - 2.0, min(hs[k0:k])))
            runs = [r for r in runs if r[1] - r[0] >= need_w]
            if not runs:
                continue
            mid = length / 2.0
            s0, s1, hmin = max(runs, key=lambda r: (r[0] <= mid - need_w / 2 and r[1] >= mid + need_w / 2,
                                                    r[1] - r[0]))
            c = mid if s0 <= mid - need_w / 2 and s1 >= mid + need_w / 2 else (s0 + s1) / 2.0
            best = (u, c, hmin, lines, bw, bh, lay, framed)
            break
        if best is None:
            continue
        u, c, hmin, lines, bw, bh, lay, framed = best
        origin = (c - bw * u / 2.0, hmin / 2.0 - bh * u / 2.0)
        for m in meshes(lines, u, origin, place):
            v, f = m
            tris += [(v[a], v[b], v[cc]) for a, b, cc in f]
        info.append({"wall": wall, "letters_mm": round(10 * u, 1), "lines": len(lay), "frame": framed,
                     "size_mm": [round(bw * u, 1), round(bh * u, 1)]})
    return tris, info
