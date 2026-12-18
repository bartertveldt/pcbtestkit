"""The PCB TestKit mark on the jigs (1.3.3): small "PCB TestKit" lettering repeated all over the bottom face of the
holding and placement jigs, cut ``jig.badge_mm`` (0.3 mm) into it (``jig.badge``); and on the hinged pair
"PCB TestKit" along each free side where the two jigs meet, split between them, so it reads whole when the pair is
closed (``jig.badge_sides``: 0.3 mm proud, never on the hinge side, over a latch or a finger notch).

The lettering is a geometric sans drawn as polylines and rasterised onto the jig's own grid, mirrored so it reads
from outside. It is only cut into the bottom: the jig's shape, its pockets and its size never change (a jig is
made first, then marked). A text is left out where it would cross a hole. The engraved label on top (board,
revision, role: :mod:`pcbtestkit.engrave`) stays.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

Q = 100
TEXT = "PCB TestKit"
STROKE = 1.4                   # stroke width in glyph units (cap height 10)
MIN_STROKE = 0.6               # mm: a narrower groove closes up in the first layer
GAP = 2.2                      # between glyphs
PAD = 3.0                      # between the text and its frame
FRAME_R = 2.6                  # the frame's corner radius
Pt = Tuple[float, float]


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
    # capitals, digits and signs for the labels engraved on top (engrave.py upper-cases them)
    g.update({
        "A": (6.4, [[(0, 0), (3.2, 10), (6.4, 0)], [(1.2, 3.6), (5.2, 3.6)]]),
        "D": (6.2, [[(0, 0), (0, 10), (2.8, 10)] + _arc(2.8, 5, 3.4, 5, 90, -90) + [(0, 0)]]),
        "E": (6.0, [[(6, 10), (0, 10), (0, 0), (6, 0)], [(0, 5.2), (4.6, 5.2)]]),
        "F": (6.0, [[(6, 10), (0, 10), (0, 0)], [(0, 5.2), (4.6, 5.2)]]),
        "G": (6.2, [_arc(3.6, 5, 3.6, 5, 45, 315) + [(6.2, 4.6), (3.8, 4.6)]]),
        "H": (6.0, [[(0, 0), (0, 10)], [(6, 0), (6, 10)], [(0, 5.2), (6, 5.2)]]),
        "I": (0.0, [[(0, 0), (0, 10)]]),
        "J": (4.5, [[(4.5, 10), (4.5, 2.6)] + _arc(2.25, 2.6, 2.25, 2.6, 0, -180)[1:]]),
        "L": (5.5, [[(0, 10), (0, 0), (5.5, 0)]]),
        "M": (7.2, [[(0, 0), (0, 10), (3.6, 3), (7.2, 10), (7.2, 0)]]),
        "N": (6.0, [[(0, 0), (0, 10), (6, 0), (6, 10)]]),
        "O": (6.8, [_arc(3.4, 5, 3.4, 5, 0, 360)]),
        "Q": (7.0, [_arc(3.4, 5, 3.4, 5, 0, 360), [(4.2, 2.4), (7.0, -0.6)]]),
        "R": (6.2, [[(0, 0), (0, 10), (3.6, 10)] + _arc(3.6, 7.6, 2.4, 2.4, 90, -90) + [(0, 5.2)], [(3.0, 5.2), (6.2, 0)]]),
        "S": (6.2, [_arc(3.1, 7.5, 3.0, 2.5, 15, 270) + _arc(3.1, 2.5, 3.1, 2.5, 90, -165)[1:]]),
        "U": (6.2, [[(0, 10), (0, 3.2)] + _arc(3.1, 3.2, 3.1, 3.2, 180, 360)[1:] + [(6.2, 10)]]),
        "V": (6.4, [[(0, 10), (3.2, 0), (6.4, 10)]]),
        "W": (8.0, [[(0, 10), (1.9, 0), (4.0, 7), (6.1, 0), (8, 10)]]),
        "X": (6.2, [[(0, 0), (6.2, 10)], [(0, 10), (6.2, 0)]]),
        "Y": (6.4, [[(0, 10), (3.2, 5), (6.4, 10)], [(3.2, 5), (3.2, 0)]]),
        "Z": (6.0, [[(0, 10), (6, 10), (0, 0), (6, 0)]]),
        "0": (5.6, [_arc(2.8, 5, 2.8, 5, 0, 360)]),
        "1": (5.0, [[(0.8, 8.2), (2.8, 10), (2.8, 0)], [(0.6, 0), (5.0, 0)]]),
        "2": (6.0, [_arc(3.0, 7.0, 2.8, 3.0, 165, -40) + [(0, 0), (6, 0)]]),
        "3": (6.0, [[(0.2, 10), (5.6, 10), (2.4, 6.0)] + _arc(3.0, 3.0, 3.0, 3.0, 101, -150)[1:]]),
        "4": (6.2, [[(4.6, 0), (4.6, 10), (0, 3), (6.2, 3)]]),
        "5": (6.0, [[(5.6, 10), (0.6, 10), (0.2, 5.8)] + _arc(3.0, 3.2, 3.0, 3.2, 137, -150)[1:]]),
        "6": (6.0, [_arc(4.8, 4.8, 4.8, 5.2, 70, 180) + [(0, 3.1)], _arc(3.0, 3.1, 3.0, 3.1, 0, 360)]),
        "7": (6.0, [[(0, 10), (6, 10), (2.2, 0)]]),
        "8": (6.0, [_arc(3.0, 7.6, 2.5, 2.4, 0, 360), _arc(3.0, 2.7, 3.0, 2.7, 0, 360)]),
        "9": (6.0, [_arc(3.0, 6.9, 3.0, 3.1, 0, 360), [(6.0, 6.9), (5.6, 2.4), (4.0, 0.3), (1.2, 0.6)]]),
        "-": (5.0, [[(0.5, 5), (5, 5)]]),
        "+": (5.0, [[(0, 5), (5, 5)], [(2.5, 2.5), (2.5, 7.5)]]),
        ".": (0.0, [[(0, 0), (0, 0.05)]]),
        "/": (5.0, [[(0, 0), (5, 10)]]),
        "_": (6.0, [[(0, 0), (6, 0)]]),
        "*": (5.0, [[(0, 5), (5, 5)], [(1, 1.5), (4, 8.5)], [(1, 8.5), (4, 1.5)]]),
    })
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


def _raster(lines: List[List[Pt]], unit: float, x0: float, y0: float, width: float, res: float
            ) -> Set[Tuple[int, int]]:
    """The grid cells (i, j) whose centres lie within ``width`` / 2 of a stroke; the text's (0, 0) at (x0, y0) mm."""
    cells: Set[Tuple[int, int]] = set()
    w2 = (width / 2.0) ** 2
    for pl in lines:
        pts = [(x0 + px * unit, y0 + py * unit) for px, py in pl]
        if len(pts) == 1:
            pts = pts * 2
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            i0, i1 = int((min(ax, bx) - width) / res), int((max(ax, bx) + width) / res) + 1
            j0, j1 = int((min(ay, by) - width) / res), int((max(ay, by) + width) / res) + 1
            for j in range(j0, j1 + 1):
                cy = (j + 0.5) * res
                for i in range(i0, i1 + 1):
                    cx = (i + 0.5) * res
                    tt = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((cx - ax) * dx + (cy - ay) * dy) / L2))
                    qx, qy = ax + tt * dx - cx, ay + tt * dy - cy
                    if qx * qx + qy * qy <= w2:
                        cells.add((i, j))
    return cells


def bottom_cells(H: List[List[int]], nx: int, ny: int, res: float, depth_q: int, letters_mm: float = 3.0,
                 text: str = TEXT, margin: float = 3.0) -> Tuple[Set[Tuple[int, int]], Dict[str, Any]]:
    """The cells of a jig's grid (print frame) where its bottom is cut: "PCB TestKit" in ``letters_mm`` letters,
    repeated in staggered rows over the whole bottom, mirrored so it reads from outside; a text that would cross a
    hole or a column too thin for the cut is left out. Returns the cells and {"count", "letters_mm", "depth_mm"}."""
    unit = letters_mm / 10.0
    sw = max(STROKE, MIN_STROKE / unit)
    lines, bw, bh = strokes((text,), sw, frame=False)
    w_mm, h_mm = bw * unit, bh * unit
    width = sw * unit
    pitch_x, pitch_y = w_mm + 9.0, h_mm + 5.0
    W, L = nx * res, ny * res
    cells: Set[Tuple[int, int]] = set()
    n = 0
    row = 0
    y = margin
    need = depth_q + 50                                  # the column under a letter keeps 0.5 mm at least
    while y + h_mm <= L - margin + 1e-9:
        x = margin + (pitch_x / 2.0 if row % 2 else 0.0)
        while x + w_mm <= W - margin + 1e-9:
            inst = {(nx - 1 - i, j) for i, j in _raster(lines, unit, x, y, width, res)}
            if inst and all(0 <= i < nx and 0 <= j < ny and H[j][i] >= need for i, j in inst):
                cells |= inst
                n += 1
            x += pitch_x
        y += pitch_y
        row += 1
    return cells, {"where": "bottom", "text": text, "count": n, "letters_mm": letters_mm,
                   "depth_mm": round(depth_q / float(Q), 2)}


# ------------------------------------------------------------------------------------------------------------- #
# The split side lettering of the closed pair
# ------------------------------------------------------------------------------------------------------------- #
PROUD = 0.3                    # how far the side letters stand out of the wall (mm)
SINK = 0.2                     # how far their prisms reach into it
Mesh = Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]
WALLS = ("Y0", "Y1", "X0", "X1")


def grid_wall(edge: str, frame: str) -> str:
    """A board edge (y0 = north, y1 = south, x0, x1) as a wall of a jig's grid: the holding jig's grid (``y_down``)
    runs with the board, the placement jig's (``y_up``) the other way in y."""
    if edge in ("x0", "x1"):
        return edge.upper()
    if frame == "y_down":
        return edge.upper()
    return {"y0": "Y1", "y1": "Y0"}[edge]


def _clip(poly: List[Pt], z: float, keep_below: bool) -> List[Pt]:
    out: List[Pt] = []
    for k in range(len(poly)):
        p, q = poly[k], poly[(k + 1) % len(poly)]
        kp = p[1] <= z if keep_below else p[1] >= z
        kq = q[1] <= z if keep_below else q[1] >= z
        if kp:
            out.append(p)
        if kp != kq:
            out.append((p[0] + (q[0] - p[0]) * (z - p[1]) / (q[1] - p[1]), z))
    return out if len(out) >= 3 else []


def _prism(poly: Sequence[Pt], place: Callable[[float, float, float], Tuple[float, float, float]]) -> Mesh:
    """A convex polygon on a wall (s along it, z up) standing from SINK inside the wall to PROUD out of it."""
    n = len(poly)
    verts = [place(a, b, -SINK) for a, b in poly] + [place(a, b, PROUD) for a, b in poly]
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


def _stroke_polys(lines: List[List[Pt]], unit: float, origin: Pt, width: float) -> List[List[Pt]]:
    """Convex polygons (wall coordinates) for every stroke: a quad per segment, a round cap at each end and bend."""
    w = width / 2.0
    out: List[List[Pt]] = []

    def cap(p: Pt) -> None:
        out.append([(p[0] + w * math.cos(2 * math.pi * k / 10), p[1] + w * math.sin(2 * math.pi * k / 10))
                    for k in range(10)])
    for pl in lines:
        pts = [(origin[0] + px * unit, origin[1] + py * unit) for px, py in pl]
        for k in range(len(pts) - 1):
            (ax, ay), (bx, by) = pts[k], pts[k + 1]
            L = math.hypot(bx - ax, by - ay)
            if L < 1e-6:
                continue
            nx_, ny_ = -(by - ay) / L * w, (bx - ax) / L * w
            out.append([(ax + nx_, ay + ny_), (ax - nx_, ay - ny_), (bx - nx_, by - ny_), (bx + nx_, by + ny_)])
        for k, p in enumerate(pts):
            if k in (0, len(pts) - 1):
                cap(p)
                continue
            t1 = math.atan2(p[1] - pts[k - 1][1], p[0] - pts[k - 1][0])
            t2 = math.atan2(pts[k + 1][1] - p[1], pts[k + 1][0] - p[0])
            if abs((t2 - t1 + math.pi) % (2 * math.pi) - math.pi) > math.radians(20):
                cap(p)
    return out


def _ccw2(poly: List[Pt]) -> List[Pt]:
    ar = sum(poly[k][0] * poly[(k + 1) % len(poly)][1] - poly[(k + 1) % len(poly)][0] * poly[k][1]
             for k in range(len(poly)))
    return poly if ar >= 0 else poly[::-1]


def split_sides(Hp: List[List[int]], nx: int, ny: int, res: float, hold_h: Callable[[float, float], Optional[int]],
                stack_q: int, skip: Sequence[str] = (), avoid: Optional[Dict[str, List[Tuple[float, float]]]] = None,
                sizes: Sequence[float] = (5.0, 4.5, 4.0, 3.5, 3.0), text: str = TEXT
                ) -> Tuple[List[Mesh], List[Mesh], List[Dict[str, Any]]]:
    """"PCB TestKit" along every free wall of the closed pair, centred on the line where the placement jig (below)
    meets the holding jig (above). Works in the placement jig's print frame (the closed stack as it stands):
    ``Hp`` its grid, ``hold_h(X, Y)`` the holding jig's column there (Q units, None outside it), ``stack_q`` the
    closed stack's height. Returns (the lower halves: placement frame, the upper halves: placement frame, to be moved
    into the holding jig's), and where it went: [{"wall", "letters_mm", "split"}]. A wall gets the letters only where
    the two jigs' faces meet flush (not at a finger notch, a latch or the hinge): the whole text in one stretch, or
    "PCB" and "TestKit" either side of a notch or a latch, in the largest letters that fit."""
    W, L = nx * res, ny * res
    walls = {
        "Y0": (W, lambda k: (k, 0), lambda s_, z, d: (s_, -d, z), lambda a: a),
        "Y1": (W, lambda k: (nx - 1 - k, ny - 1), lambda s_, z, d: (W - s_, L + d, z), lambda a: W - a),
        "X0": (L, lambda k: (0, ny - 1 - k), lambda s_, z, d: (-d, L - s_, z), lambda a: L - a),
        "X1": (L, lambda k: (nx - 1, k), lambda s_, z, d: (W + d, s_, z), lambda a: a),
    }
    low: List[Mesh] = []
    high: List[Mesh] = []
    info: List[Dict[str, Any]] = []
    for wall in WALLS:
        if wall in skip:
            continue
        length, cell, place, to_s = walls[wall]
        n = int(round(length / res))
        seam: List[Optional[Tuple[int, int]]] = []
        for k in range(n):
            i, j = cell(k)
            hp_ = Hp[j][i] if 0 <= i < nx and 0 <= j < ny else 0
            X, Y = (i + 0.5) * res, (j + 0.5) * res
            hh = hold_h(X, Y)
            ok = hp_ > 0 and hh is not None and 0 <= stack_q - (hp_ + hh) <= 60     # flush, or 0.6 mm apart
            seam.append((hp_, hh) if ok else None)
        for a0, a1 in (avoid or {}).get(wall, []):
            s0, s1 = sorted((to_s(a0), to_s(a1)))
            for k in range(n):
                if (k + 1) * res > s0 and k * res < s1:
                    seam[k] = None
        best = None
        words = text.split(" ")
        for size in sizes:
            unit = size / 10.0
            sw = max(STROKE, MIN_STROKE / unit)
            whole = strokes((text,), sw, frame=False)
            half = whole[2] * unit / 2.0
            runs, k = [], 0
            while k < n:
                sk = seam[k]
                if sk is None or sk[0] < (half + 1.0) * Q or sk[1] < (half + 1.0) * Q:
                    k += 1
                    continue
                k0, z0 = k, sk
                while k < n and seam[k] == z0:
                    k += 1
                runs.append((k0 * res + 2.0, k * res - 2.0, z0))
            mid = length / 2.0
            w_mm = whole[1] * unit
            fit = [r for r in runs if r[1] - r[0] >= w_mm]
            if fit:                                       # the whole text in one stretch, centred if it can be
                r = max(fit, key=lambda r: (r[0] <= mid - w_mm / 2 and r[1] >= mid + w_mm / 2, r[1] - r[0]))
                c = mid if r[0] <= mid - w_mm / 2 and r[1] >= mid + w_mm / 2 else (r[0] + r[1]) / 2.0
                best = (size, unit, sw, [(whole, c, r[2])])
                break
            if len(words) == 2:                           # "PCB" before a latch or a notch, "TestKit" after it
                pa, pb = strokes((words[0],), sw, frame=False), strokes((words[1],), sw, frame=False)
                wa, wb = pa[1] * unit, pb[1] * unit
                pairs = [(r1, r2) for r1 in runs for r2 in runs if r1[1] <= r2[0] and r1[1] - r1[0] >= wa and
                         r2[1] - r2[0] >= wb]
                if pairs:
                    r1, r2 = max(pairs, key=lambda q: min(q[0][1] - q[0][0] - wa, q[1][1] - q[1][0] - wb))
                    best = (size, unit, sw, [(pa, (r1[0] + r1[1]) / 2.0, r1[2]), (pb, (r2[0] + r2[1]) / 2.0, r2[2])])
                    break
        if best is None:
            continue
        size, unit, sw, parts = best
        for (lines, bw, bh), c, z0 in parts:
            # the seam (the placement jig's top, the holding jig's face just above it) runs through the capitals
            z_lo, z_hi = z0[0] / float(Q), (stack_q - z0[1]) / float(Q)
            zs = (z_lo + z_hi) / 2.0
            w_mm = bw * unit
            origin = (c - w_mm / 2.0, zs - 5.0 * unit - sw * unit / 2.0)
            for poly in _stroke_polys(lines, unit, (origin[0] + sw * unit / 2.0, origin[1] + sw * unit / 2.0),
                                      sw * unit):
                poly = _ccw2(poly)
                lo, hi = _clip(poly, z_lo, True), _clip(poly, z_hi, False)
                if len(lo) >= 3:
                    low.append(_prism(lo, place))
                if len(hi) >= 3:
                    high.append(_prism(hi, place))
        info.append({"wall": wall, "letters_mm": size, "split": len(parts) > 1})
    return low, high, info
