"""Every held part's true 3D distance to the holding jig, above it *and* beside it (1.4.0, V1.2).

The holding jig is a heightmap: in the closed stack its material is every column of the grid from its underside
``jig_bottom(i, j) = base - H[j][i] / Q`` upwards. The distance from a point to that material is exact: the smallest,
over the columns near it, of the distance to a square prism (sideways to the square, up to its underside). A point
inside the material gets minus its depth. The smooth walls (``jig.smooth``) only take material away from the grid's
columns, so the printed jig is never nearer than this.

:class:`JigField` measures; :func:`part_distances` does every vertex of a part's surface, its triangles split to at
most ``max_edge`` mm where they are near the jig (so the colour can change across a large face). The guide's cut
viewer colours the parts with it (:mod:`pcbtestkit.cutview`); :func:`part_meshes` and :func:`still` draw one part
with the built-in renderer, the pocket around it ghosted over it.

Colours: the bands' colours (dark blue: touching or snug .. red: far), magenta inside the jig.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

CAP_MM = 3.0                     # farther than this: "far" (the search stops there)
STEPS = (0.05, 0.1, 0.15, 0.2, 0.3, 0.4, 0.5, 0.7, 1.0, 1.5)     # colour steps (mm): ten, and far beyond the last


class JigField:
    """The holding jig of one jig set as a distance field. ``g``: its grid (H, nx, ny, res, ox, oy, support) in the
    board frame (y down), ``Q`` its units per mm, ``t`` the board's thickness."""

    def __init__(self, g: Dict[str, Any], Q: int, t: float):
        self.H, self.nx, self.ny = g["H"], int(g["nx"]), int(g["ny"])
        self.res, self.ox, self.oy = float(g["res"]), float(g["ox"]), float(g["oy"])
        self.base = float(t) + float(g["support"])
        self.Q = float(Q)

    def bottom(self, i: int, j: int) -> float:
        return self.base - self.H[j][i] / self.Q

    def dist(self, x: float, y: float, z: float,
             cap: float = CAP_MM) -> Tuple[float, Tuple[float, float, float], bool]:
        """(distance in mm, the nearest point of the jig, whether it is a wall) from the point (x, y, z); negative
        inside the jig; ``cap`` when nothing is nearer (the point then is the point itself). A wall: that column of
        the jig reaches below the point's height (beside it), not only to it or above (a ceiling)."""
        res, ox, oy, nx, ny = self.res, self.ox, self.oy, self.nx, self.ny
        i0 = int(math.floor((x - ox) / res))
        j0 = int(math.floor((y - oy) / res))
        if 0 <= i0 < nx and 0 <= j0 < ny:
            zb = self.bottom(i0, j0)
            if z > zb:                                       # inside the jig's material
                return zb - z, (x, y, zb), False
            best, at, wall = min(cap, zb - z), (x, y, zb), False
        else:
            best, at, wall = cap, (x, y, z), False
        rmax = int(math.ceil(cap / res)) + 1
        for r in range(1, rmax + 1):
            if (r - 1) * res >= best:                         # every column of this ring is farther than the best
                break
            for j in range(j0 - r, j0 + r + 1):
                if j < 0 or j >= ny:
                    continue
                edge = j in (j0 - r, j0 + r)
                for i in (range(i0 - r, i0 + r + 1) if edge else (i0 - r, i0 + r)):
                    if i < 0 or i >= nx:
                        continue
                    xa, ya = ox + i * res, oy + j * res
                    px = xa if x < xa else (xa + res if x > xa + res else x)
                    py = ya if y < ya else (ya + res if y > ya + res else y)
                    dxy2 = (x - px) ** 2 + (y - py) ** 2
                    if dxy2 >= best * best:
                        continue
                    zb = self.base - self.H[j][i] / self.Q
                    dz = zb - z if zb > z else 0.0
                    d = math.sqrt(dxy2 + dz * dz)
                    if d < best or (d == best and zb < z - 1e-6 and not wall):
                        best, at, wall = d, (px, py, max(z, zb)), zb < z - 1e-6
        return best, at, wall


def cut_at(tris: Sequence[Sequence[float]], z0: float) -> Tuple[List[Tuple[float, ...]], List[Tuple[float, ...]]]:
    """The triangles cut at the height ``z0``: (the parts above it, the parts below it), a triangle across it in
    three (so no triangle has corners on both sides)."""
    up: List[Tuple[float, ...]] = []
    down: List[Tuple[float, ...]] = []
    for tr in tris:
        P = [tuple(tr[0:3]), tuple(tr[3:6]), tuple(tr[6:9])]
        side = [p[2] >= z0 for p in P]
        if all(side) or not any(side):
            (up if side[0] else down).append(P[0] + P[1] + P[2])
            continue
        k = next(n for n in range(3) if side[n] != side[(n + 1) % 3] and side[n] != side[(n + 2) % 3])
        a, b, c = P[k], P[(k + 1) % 3], P[(k + 2) % 3]     # a alone on its side, the winding kept

        def at(p, q):
            f = (z0 - p[2]) / (q[2] - p[2])
            return (p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f, z0)
        ab, ac = at(a, b), at(a, c)
        lone, pair = (up, down) if side[k] else (down, up)
        lone.append(a + ab + ac)
        pair.append(ab + b + c)
        pair.append(ab + c + ac)
    return up, down


TOUCH_MM = 0.01                  # nearer than this counts as touching (the jig rests on its parts); deeper: inside


def part_distances(field: JigField, tris: Sequence[Sequence[float]], t: float, max_edge: float = 1.0,
                   grid: float = 0.05, keep_below: bool = False, far: float = 1.5) -> Dict[str, Any]:
    """A part's surface (its triangles above the board) measured: {"tris": its triangles, split where it matters,
    "d": per vertex (three per triangle), "min_mm", "at": the part's point nearest the jig, "jig_at": the jig's point
    nearest it, "where": "above" / "beside" / "inside", "beside_mm" and "beside_at": the nearest point whose nearest
    jig is a wall (:meth:`JigField.dist`): the room beside the part, at any height}.

    A triangle is halved across its longest edge until that edge is at most ``max_edge`` mm, unless all of it is
    farther than ``far`` from the jig: a distance changes no faster than the point moves, so no point of a triangle
    is nearer than its nearest corner less the longest edge. Vertices within ``grid`` mm of each other are measured
    once. ``keep_below``: the triangles under the board too (its leads, as they are), with None for their
    vertices. A vertex under the board's face (a lead) is never measured: None."""
    memo: Dict[Tuple[int, int, int], Tuple[float, Tuple[float, float, float], bool]] = {}

    def at(x: float, y: float, z: float) -> Tuple[float, Tuple[float, float, float], bool]:
        key = (int(round(x / grid)), int(round(y / grid)), int(round(z / grid)))
        r = memo.get(key)
        if r is None:
            r = memo[key] = field.dist(x, y, z)
        return r
    above, below = cut_at(tris, t)
    below = below if keep_below else []
    tl: List[Tuple[float, ...]] = []
    ds: List[float] = []
    best, near, jat, jwall = CAP_MM, None, None, False
    side, side_at = None, None
    m2 = max_edge * max_edge
    todo = list(above)
    while todo:
        tr = todo.pop()
        a, b, c = tr[0:3], tr[3:6], tr[6:9]
        r = [at(*a), at(*b), at(*c)]
        ls = [sum((p[k] - q[k]) ** 2 for k in range(3)) for p, q in ((a, b), (b, c), (c, a))]
        k = max(range(3), key=ls.__getitem__)
        if ls[k] > m2 and min(x[0] for x in r) - math.sqrt(ls[k]) < far and len(tl) + len(todo) < 400000:
            p, q, o = ((a, b, c), (b, c, a), (c, a, b))[k]
            mid = tuple((p[n] + q[n]) / 2.0 for n in range(3))
            todo.append(p + mid + o)
            todo.append(mid + q + o)
            continue
        tl.append(tr)
        for n, x in enumerate(r):
            if (a, b, c)[n][2] < t - TOUCH_MM:              # under the board's face: a lead, in the placement jig
                ds.append(None)
                continue
            ds.append(0.0 if -TOUCH_MM <= x[0] < 0.0 else x[0])     # touching, within the grid's height step
            p = (a, b, c)[n]
            if x[0] < best or near is None:
                best, near, jat, jwall = x[0], p, x[1], x[2]
            if x[2] and x[0] >= -TOUCH_MM and (side is None or x[0] < side):     # its nearest jig is a wall
                side, side_at = x[0], p
    if near is None:
        return {"tris": below, "d": [None] * (3 * len(below)), "min_mm": None, "at": None, "jig_at": None,
                "where": "", "beside_mm": None, "beside_at": None}
    if -TOUCH_MM <= best < 0:
        best = 0.0
    where = "inside" if best < 0 else ("beside" if jwall else "above")
    return {"tris": tl + below, "d": ds + [None] * (3 * len(below)), "min_mm": round(best, 3),
            "at": [round(v, 3) for v in near], "jig_at": [round(v, 3) for v in jat], "where": where,
            "beside_mm": None if side is None else round(max(0.0, side), 3),
            "beside_at": None if side_at is None else [round(v, 3) for v in side_at]}


def step_of(d: float) -> int:
    """The colour step of a distance: -1 inside the jig, 0 .. len(STEPS) (far)."""
    if d < -TOUCH_MM:
        return -1
    for k, s in enumerate(STEPS):
        if d <= s:
            return k
    return len(STEPS)


def palette(bands: Sequence[float]) -> List[Tuple[float, float, float]]:
    """A colour per step: the bands' colours (snug .. very loose) interpolated at each step's distance."""
    from .fitmap import band_colors, _rgb
    cols = [tuple(c / 255.0 for c in _rgb(h)) for h in band_colors(bands)]
    marks = [0.0] + [float(b) for b in bands]                  # where each band colour sits
    out = []
    for s in list(STEPS) + [max(STEPS) * 1.5]:
        if s >= marks[-1]:
            out.append(cols[-1])
            continue
        k = max(n for n in range(len(marks)) if marks[n] <= s)
        f = (s - marks[k]) / (marks[k + 1] - marks[k])
        a, b = cols[k], cols[min(k + 1, len(cols) - 1)]
        out.append(tuple(a[n] + (b[n] - a[n]) * f for n in range(3)))
    return out


def part_meshes(meas: Dict[str, Any], field: JigField, bands: Sequence[float], ghost: float = 0.22,
                margin: float = 2.0) -> List[Any]:
    """Meshes for :mod:`meshrender` (KiCad's 3D frame: y up): the part, one mesh per colour step (each triangle by
    its vertices' mean distance), and the jig's underside around it, see-through."""
    from . import meshrender as MR
    from .fitmap import INTERFERENCE, _rgb
    pal = palette(bands)
    by: Dict[int, Tuple[List[float], List[int]]] = {}
    tl, ds = meas["tris"], meas["d"]
    for n, tr in enumerate(tl):
        if ds[3 * n] is None:
            continue
        d = (ds[3 * n] + ds[3 * n + 1] + ds[3 * n + 2]) / 3.0
        v, f = by.setdefault(step_of(d), ([], []))
        b = len(v) // 3
        v += (tr[0], -tr[1], tr[2], tr[3], -tr[4], tr[5], tr[6], -tr[7], tr[8])
        f += (b, b + 1, b + 2)
    out = []
    for k, (v, f) in sorted(by.items()):
        rgb = tuple(c / 255.0 for c in _rgb(INTERFERENCE)) if k < 0 else pal[k]
        out.append(MR.Mesh(v, f, rgb))
    if tl and ghost > 0:
        xs = [p for tr in tl for p in (tr[0], tr[3], tr[6])]
        ys = [p for tr in tl for p in (tr[1], tr[4], tr[7])]
        out.append(MR.Mesh(*_underside(field, min(xs) - margin, min(ys) - margin, max(xs) + margin,
                                       max(ys) + margin), (0.62, 0.64, 0.68), ghost))
    return out


def _underside(field: JigField, x0: float, y0: float, x1: float, y1: float) -> Tuple[List[float], List[int]]:
    """The jig's underside over a window (KiCad's frame): a quad per run of equal columns along x, and the walls
    between columns of different height."""
    res, ox, oy = field.res, field.ox, field.oy
    i0, i1 = max(0, int((x0 - ox) / res)), min(field.nx - 1, int((x1 - ox) / res))
    j0, j1 = max(0, int((y0 - oy) / res)), min(field.ny - 1, int((y1 - oy) / res))
    v: List[float] = []
    f: List[int] = []

    def quad(a, b, c, d):
        n = len(v) // 3
        v.extend(a + b + c + d)
        f.extend((n, n + 1, n + 2, n, n + 2, n + 3))
    for j in range(j0, j1 + 1):
        ya, yb = -(oy + j * res), -(oy + (j + 1) * res)
        i = i0
        while i <= i1:
            z = field.bottom(i, j)
            k = i
            while k + 1 <= i1 and abs(field.bottom(k + 1, j) - z) < 1e-6:
                k += 1
            xa, xb = ox + i * res, ox + (k + 1) * res
            quad((xa, ya, z), (xb, ya, z), (xb, yb, z), (xa, yb, z))
            i = k + 1
        for i in range(i0, i1 + 1):                          # walls: to the next column and the next row
            z = field.bottom(i, j)
            if i < i1:
                z2 = field.bottom(i + 1, j)
                if abs(z2 - z) > 1e-6:
                    xw = ox + (i + 1) * res
                    quad((xw, ya, z), (xw, yb, z), (xw, yb, z2), (xw, ya, z2))
            if j < j1:
                z2 = field.bottom(i, j + 1)
                if abs(z2 - z) > 1e-6:
                    xa, xb = ox + i * res, ox + (i + 1) * res
                    quad((xa, yb, z), (xb, yb, z), (xb, yb, z2), (xa, yb, z2))
    return v, f


def still(meas: Dict[str, Any], field: JigField, bands: Sequence[float], t: float, path: str, w: int = 560,
          h: int = 380, rotate: str = "-55,0,30") -> Optional[str]:
    """A picture of one part coloured by its distance to the jig, the pocket ghosted over it, from the front at an
    angle: ``path`` (PNG), or None when the part has nothing to draw."""
    from . import meshrender as MR
    tl = meas.get("tris") or []
    if not tl:
        return None
    xs = [p for tr in tl for p in (tr[0], tr[3], tr[6])]
    ys = [p for tr in tl for p in (tr[1], tr[4], tr[7])]
    zs = [p for tr in tl for p in (tr[2], tr[5], tr[8])]
    pad = 0.35 * max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs), 1.0)
    box = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
    zmid = (min(zs) + max(zs)) / 2.0
    cam = MR.Camera(w, h, box, t, "top", rotate, pivot="0,0,%.4f" % ((zmid - t / 2.0) / 10.0))
    img = MR.draw(part_meshes(meas, field, bands), cam, ss=2)
    MR.write_png(path, bytes(img), w, h)
    return path
