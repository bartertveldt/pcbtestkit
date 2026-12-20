"""The layered heightmap (E5 F5.6): every cell of a jig is a short stack of intervals ``(z0, z1, material)`` from the
print bed up, so several materials can share a cell. A single-material jig is the special case of one interval per
cell (its mesh is then exactly the heightmap's).

Meshing: each material's body is the union of its intervals; the faces are the cells' tops and bottoms where the
material ends and the side walls where the neighbouring cell does not continue the same material. Side walls are
split at every height where any interval of the cells around that vertical edge starts or ends, so every edge is
shared by exactly two faces: one watertight body per material, touching the others exactly (shared faces, no gap, no
overlap). Heights are integers (``Q`` per mm), so nothing is lost to rounding.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

Q = 100
Interval = Tuple[int, int, int]          # z0, z1 (in 1/Q mm), material index


class Layered:
    """A layered heightmap: ``cols[j][i]`` is a sorted list of non-overlapping intervals (z0 < z1)."""

    def __init__(self, nx: int, ny: int, res: float, materials: Sequence[str]):
        self.nx, self.ny, self.res = nx, ny, float(res)
        self.materials = list(materials)
        self.cols: List[List[List[Interval]]] = [[[] for _ in range(nx)] for _ in range(ny)]

    @classmethod
    def from_heightmap(cls, H: List[List[int]], nx: int, ny: int, res: float, material: str = "rigid") -> "Layered":
        L = cls(nx, ny, res, [material])
        for j in range(ny):
            row = H[j]
            out = L.cols[j]
            for i in range(nx):
                if row[i] > 0:
                    out[i] = [(0, row[i], 0)]
        return L

    def mid(self, name: str) -> int:
        if name not in self.materials:
            self.materials.append(name)
        return self.materials.index(name)

    def top(self, i: int, j: int) -> int:
        c = self.cols[j][i]
        return c[-1][1] if c else 0

    def heightmap(self) -> List[List[int]]:
        return [[(c[-1][1] if c else 0) for c in row] for row in self.cols]

    def set_range(self, i: int, j: int, z0: int, z1: int, m: Optional[int]) -> None:
        """Make [z0, z1) of a cell material ``m`` (None: empty), splitting what was there."""
        if z1 <= z0:
            return
        out: List[Interval] = []
        for a, b, mm in self.cols[j][i]:
            if b <= z0 or a >= z1:
                out.append((a, b, mm))
                continue
            if a < z0:
                out.append((a, z0, mm))
            if b > z1:
                out.append((z1, b, mm))
        if m is not None:
            out.append((z0, z1, m))
        out.sort()
        self.cols[j][i] = _merge(out)

    def material_at(self, i: int, j: int, z: int) -> Optional[int]:
        for a, b, m in self.cols[j][i]:
            if a <= z < b:
                return m
        return None

    def volumes(self) -> Dict[str, float]:
        a = self.res * self.res
        v = [0.0] * len(self.materials)
        for row in self.cols:
            for c in row:
                for z0, z1, m in c:
                    v[m] += (z1 - z0) / float(Q) * a
        return {self.materials[k]: round(x, 2) for k, x in enumerate(v) if x > 0}

    def used(self) -> List[int]:
        s: Set[int] = set()
        for row in self.cols:
            for c in row:
                for _a, _b, m in c:
                    s.add(m)
        return sorted(s)

    def overlaps(self) -> int:
        """Intervals that overlap in a cell (always 0 for a well-formed grid)."""
        n = 0
        for row in self.cols:
            for c in row:
                for k in range(1, len(c)):
                    if c[k][0] < c[k - 1][1]:
                        n += 1
        return n

    # --------------------------------------------------------------------------------------------------- #
    def mesh(self, m: int, warp: Optional[Dict[Tuple[int, int], Tuple[float, float]]] = None, outer: bool = False
             ) -> List[Tuple[Tuple[float, float, float], ...]]:
        """The watertight body of material ``m`` as triangles (print frame: X = i * res, Y = j * res, Z mm).
        Flat faces are merged: tops and bottoms into rectangles, side walls along their straight runs. An edge where
        faces meet gets a vertex wherever another face has a corner on it (no T-junctions), and nowhere else, so
        every edge is shared by exactly two faces. ``warp``: the smooth walls' moved corners (S1,
        :mod:`pcbtestkit.smooth`); every body of the jig takes the same, so the bodies still meet face to face (the
        faces at a moved corner are not merged across it). ``outer``: only the faces on air, for drawing (where two
        bodies touch, inside the jig, nothing can be seen: a woven band adds no triangles); not watertight on its
        own, but all the bodies' outer faces together close the jig's surface (their edges share vertices too)."""
        W = warp or {}
        if outer:
            # every body's faces on air at once (callers ask for each body in turn): the vertices are shared
            # across bodies, so the jig's whole surface is closed
            fp = (id(warp), len(W), hash(tuple(tuple(tuple(c) for c in row) for row in self.cols)))
            cached = getattr(self, "_outer_cache", None)
            if cached is None or cached[0] != fp:
                faces = {mm: self._faces(mm, W, True) for mm in range(len(self.materials))}
                cached = (fp, faces, _index([f for fl in faces.values() for f in fl], W, self))
                self._outer_cache = cached
            return self._emit(cached[1].get(m, []), cached[2], W)
        faces = self._faces(m, W, False)
        return self._emit(faces, _index(faces, W, self), W)

    def _faces(self, m: int, W: Dict[Tuple[int, int], Any], outer: bool) -> List[List[Tuple[int, int, int]]]:
        """Material m's faces as corner loops (grid x, y and z in 1/Q mm; counter-clockwise seen from outside)."""
        nx, ny = self.nx, self.ny
        cols = self.cols
        tops: Dict[int, Set[Tuple[int, int]]] = {}
        bots: Dict[int, Set[Tuple[int, int]]] = {}
        # unit wall pieces per plane: (side, plane) -> {(lo, hi): [position along the plane]}
        walls: Dict[Tuple[int, int], Dict[Tuple[int, int], List[int]]] = {}
        for j in range(ny):
            row = cols[j]
            for i in range(nx):
                c = row[i]
                for a, b, mm in c:
                    if mm != m:
                        continue
                    if not outer or not any(z0 == b for z0, _z1, _m in c):
                        tops.setdefault(b, set()).add((i, j))
                    if not outer or not any(z1 == a for _z0, z1, _m in c):
                        bots.setdefault(a, set()).add((i, j))
                    for side, ni, nj, plane, pos in ((0, i + 1, j, i + 1, j), (1, i - 1, j, i, j),
                                                     (2, i, j + 1, j + 1, i), (3, i, j - 1, j, i)):
                        if 0 <= ni < nx and 0 <= nj < ny:
                            nb = [(a2, b2) for a2, b2, m2 in cols[nj][ni] if outer or m2 == m]
                        else:
                            nb = []
                        for lo, hi in (_minus((a, b), nb) if nb else ((a, b),)):
                            walls.setdefault((side, plane), {}).setdefault((lo, hi), []).append(pos)
        out: List[List[Tuple[int, int, int]]] = []
        for (side, plane), spans in walls.items():
            for (lo, hi), ps in spans.items():
                ps.sort()
                k = 0
                while k < len(ps):
                    s0 = s1 = ps[k]
                    k += 1
                    # run on while the next piece follows on; a piece at or next to a moved corner (S1) stays on
                    # its own, so a run ends at a vertex whose faces are all flat (the smooth shading of a moved
                    # corner then stays within its cells, as on a wall cut per cell)
                    if not W or not _near_moved(W, side, plane, s0, lo, hi):
                        while k < len(ps) and ps[k] == s1 + 1 and not _near_moved(W, side, plane, s1 + 1, lo, hi):
                            s1 = ps[k]
                            k += 1
                    s1 += 1
                    if side == 0:                      # +x face, along +y
                        c0, c1 = (plane, s0), (plane, s1)
                    elif side == 1:                    # -x face, along -y
                        c0, c1 = (plane, s1), (plane, s0)
                    elif side == 2:                    # +y face, along -x
                        c0, c1 = (s1, plane), (s0, plane)
                    else:                              # -y face, along +x
                        c0, c1 = (s0, plane), (s1, plane)
                    out.append([(c0[0], c0[1], lo), (c1[0], c1[1], lo), (c1[0], c1[1], hi), (c0[0], c0[1], hi)])

        def solo(z):
            return {(x + di, y + dj) for (x, y), d in W.items() if d[2] <= z <= d[3] for di in (-1, 0) for dj in (-1, 0)}
        for faces, up in ((tops, True), (bots, False)):
            for z, cells in faces.items():
                for i0, j0, i1, j1 in _rects(cells, solo(z) if W else None):
                    loop = [(i0, j0, z), (i1, j0, z), (i1, j1, z), (i0, j1, z)]
                    out.append(loop if up else loop[::-1])
        return out

    def _emit(self, faces: List[List[Tuple[int, int, int]]], index, W) -> List[Tuple[Tuple[float, float, float], ...]]:
        """Triangles of the faces, each edge split at every corner the index has on it."""
        r = self.res
        xl, yl, zl = index
        pts: Dict[Tuple[int, int, int], Tuple[float, float, float]] = {}

        def P(v):
            p = pts.get(v)
            if p is None:
                x, y, z = v
                d = W.get((x, y))
                if d is not None and d[2] <= z <= d[3]:
                    p = (round((x + d[0]) * r, 5), round((y + d[1]) * r, 5), round(z / float(Q), 5))
                else:
                    p = (round(x * r, 5), round(y * r, 5), round(z / float(Q), 5))
                pts[v] = p
            return p
        tris: List[Tuple[Tuple[float, float, float], ...]] = []
        add = tris.append
        for loop in faces:
            poly: List[Tuple[int, int, int]] = []
            plain = []                                # corners whose two edges have no extra vertex
            extra = []
            for k in range(4):
                p, q = loop[k], loop[(k + 1) % 4]
                poly.append(p)
                if p[0] != q[0]:
                    line, a, b = xl.get((p[1], p[2])), p[0], q[0]
                    mk = lambda t, p=p: (t, p[1], p[2])
                elif p[1] != q[1]:
                    line, a, b = yl.get((p[0], p[2])), p[1], q[1]
                    mk = lambda t, p=p: (p[0], t, p[2])
                else:
                    line, a, b = zl.get((p[0], p[1])), p[2], q[2]
                    mk = lambda t, p=p: (p[0], p[1], t)
                ins = []
                if line:
                    lo, hi = (a, b) if a < b else (b, a)
                    i0 = bisect_right(line, lo)
                    i1 = bisect_left(line, hi)
                    if i1 > i0:
                        ins = line[i0:i1] if a < b else line[i0:i1][::-1]
                extra.append(bool(ins))
                poly.extend(mk(t) for t in ins)
            if len(poly) == 4:
                a, b, c, d = P(poly[0]), P(poly[1]), P(poly[2]), P(poly[3])
                add((a, b, c))
                add((a, c, d))
                continue
            if loop[0][2] == loop[1][2] != loop[2][2] and not extra[0] and not extra[2]:
                # a wall split only up its two sides: a strip between them, step by step up (a moved corner's
                # side bends where its range starts and ends, and the strip follows it exactly)
                c0, c1 = loop[0], loop[1]
                Ls = [loop[0][2]] + [q[2] for q in poly[poly.index(loop[3]) + 1:]][::-1] + [loop[3][2]]
                Rs = [q[2] for q in poly[poly.index(loop[1]):poly.index(loop[2]) + 1]]
                li = ri = 0
                while li < len(Ls) - 1 or ri < len(Rs) - 1:
                    if ri < len(Rs) - 1 and (li == len(Ls) - 1 or Rs[ri + 1] <= Ls[li + 1]):
                        add((P((c0[0], c0[1], Ls[li])), P((c1[0], c1[1], Rs[ri])), P((c1[0], c1[1], Rs[ri + 1]))))
                        ri += 1
                    else:
                        add((P((c0[0], c0[1], Ls[li])), P((c1[0], c1[1], Rs[ri])), P((c0[0], c0[1], Ls[li + 1]))))
                        li += 1
                continue
            # fan from a corner whose own two edges are whole (n - 2 triangles), else from the middle
            n = len(poly)
            start = -1
            for k in range(4):
                if not extra[k] and not extra[k - 1]:
                    start = poly.index(loop[k])
                    break
            if start >= 0:
                v = [P(poly[(start + t) % n]) for t in range(n)]
                for t in range(1, n - 1):
                    add((v[0], v[t], v[t + 1]))
            else:
                v = [P(q) for q in poly]
                c = (round(sum(p[0] for p in v) / n, 5), round(sum(p[1] for p in v) / n, 5),
                     round(sum(p[2] for p in v) / n, 5))
                for t in range(n):
                    add((c, v[t], v[(t + 1) % n]))
        return tris


def _moved(W, side: int, plane: int, s: int, lo: int, hi: int) -> bool:
    """Whether the corner between two wall pieces (at position s along the plane) is a moved one over [lo, hi]."""
    if not W:
        return False
    d = W.get((plane, s) if side < 2 else (s, plane))
    return d is not None and d[2] <= hi and d[3] >= lo          # a range that only touches it moves its ends too


def _near_moved(W, side: int, plane: int, s: int, lo: int, hi: int) -> bool:
    """Whether the wall piece from s to s + 1 along the plane is at or next to a moved corner over [lo, hi]."""
    return any(_moved(W, side, plane, t, lo, hi) for t in (s - 1, s, s + 1, s + 2))


def _index(faces: List[List[Tuple[int, int, int]]], W, L: "Layered") -> Tuple[Dict, Dict, Dict]:
    """Every corner of the faces, by the axis-parallel line it is on: x along (y, z), y along (x, z), z along (x, y),
    sorted. A moved corner's (S1) vertical line, and its neighbours', also get every height where one of the four
    cells around them changes: the walls there bend with the moved corner at exactly those heights."""
    xs: Dict[Tuple[int, int], Set[int]] = {}
    ys: Dict[Tuple[int, int], Set[int]] = {}
    zs: Dict[Tuple[int, int], Set[int]] = {}
    for loop in faces:
        for x, y, z in loop:
            xs.setdefault((y, z), set()).add(x)
            ys.setdefault((x, z), set()).add(y)
            zs.setdefault((x, y), set()).add(z)
    near = {(x + dx, y + dy) for (x, y) in (W or {}) for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))}
    for (x, y) in near:
        if (x, y) in zs:
            for jj in (y - 1, y):
                for ii in (x - 1, x):
                    if 0 <= ii < L.nx and 0 <= jj < L.ny:
                        for a, b, _m in L.cols[jj][ii]:
                            zs[(x, y)].update((a, b))
    return ({k: sorted(v) for k, v in xs.items() if len(v) > 2}, {k: sorted(v) for k, v in ys.items() if len(v) > 2},
            {k: sorted(v) for k, v in zs.items() if len(v) > 2})


def _rects(cells: Set[Tuple[int, int]], solo: Optional[Set[Tuple[int, int]]] = None) -> List[Tuple[int, int, int, int]]:
    """Greedy rectangles (i0, j0, i1, j1) covering a set of cells exactly; a cell of ``solo`` is one on its own."""
    left = set(cells)
    out = []
    solo = solo or set()
    for (i, j) in sorted(cells, key=lambda c: (c[1], c[0])):
        if (i, j) not in left:
            continue
        if (i, j) in solo:
            left.discard((i, j))
            out.append((i, j, i + 1, j + 1))
            continue
        w = 1
        while (i + w, j) in left and (i + w, j) not in solo:
            w += 1
        h = 1
        while all((k, j + h) in left and (k, j + h) not in solo for k in range(i, i + w)):
            h += 1
        for jj in range(j, j + h):
            for k in range(i, i + w):
                left.discard((k, jj))
        out.append((i, j, i + w, j + h))
    return out


def _fan(tris, poly) -> None:
    if len(poly) == 4:
        tris.append((poly[0], poly[1], poly[2]))
        tris.append((poly[0], poly[2], poly[3]))
        return
    c = (round(sum(p[0] for p in poly) / len(poly), 5), round(sum(p[1] for p in poly) / len(poly), 5), poly[0][2])
    for k in range(len(poly)):
        tris.append((c, poly[k], poly[(k + 1) % len(poly)]))


def _merge(ivs: List[Interval]) -> List[Interval]:
    out: List[Interval] = []
    for a, b, m in ivs:
        if out and out[-1][2] == m and out[-1][1] == a:
            out[-1] = (out[-1][0], b, m)
        else:
            out.append((a, b, m))
    return out


def _minus(span: Tuple[int, int], cover: Iterable[Tuple[int, int]]) -> List[Tuple[int, int]]:
    """The parts of ``span`` that no interval of ``cover`` covers."""
    out = [span]
    for c0, c1 in cover:
        nxt = []
        for a, b in out:
            if c1 <= a or c0 >= b:
                nxt.append((a, b))
                continue
            if a < c0:
                nxt.append((a, c0))
            if c1 < b:
                nxt.append((c1, b))
        out = nxt
    return out


def _wall(tris, P, c0, c1, lo: int, hi: int, b0: List[int], b1: List[int]) -> None:
    """A vertical wall from corner c0 to corner c1 (outward normal to the right of c0 -> c1 seen from above), from lo
    to hi, with a vertex at every breakpoint on either vertical edge: a strip of triangles between the two edges."""
    L = [lo] + [z for z in b0 if lo < z < hi] + [hi]
    R = [lo] + [z for z in b1 if lo < z < hi] + [hi]
    li = ri = 0
    while li < len(L) - 1 or ri < len(R) - 1:
        if ri < len(R) - 1 and (li == len(L) - 1 or R[ri + 1] <= L[li + 1]):
            # advance on the c1 edge
            tris.append((P(c0[0], c0[1], L[li]), P(c1[0], c1[1], R[ri]), P(c1[0], c1[1], R[ri + 1])))
            ri += 1
        else:
            tris.append((P(c0[0], c0[1], L[li]), P(c1[0], c1[1], R[ri]), P(c0[0], c0[1], L[li + 1])))
            li += 1


def connected(L: Layered, m: int) -> int:
    """Number of separate pieces of material ``m`` (6-connected intervals): a body must be one piece."""
    seen: Set[Tuple[int, int, int]] = set()
    pieces = 0
    for j in range(L.ny):
        for i in range(L.nx):
            for k, (a, b, mm) in enumerate(L.cols[j][i]):
                if mm != m or (i, j, k) in seen:
                    continue
                pieces += 1
                stack = [(i, j, k)]
                seen.add((i, j, k))
                while stack:
                    ci, cj, ck = stack.pop()
                    a0, b0, _m = L.cols[cj][ci][ck]
                    # the intervals next to it in the same column (touching ends) and in the four neighbours
                    for ni, nj in ((ci, cj), (ci + 1, cj), (ci - 1, cj), (ci, cj + 1), (ci, cj - 1)):
                        if not (0 <= ni < L.nx and 0 <= nj < L.ny):
                            continue
                        for nk, (a1, b1, m1) in enumerate(L.cols[nj][ni]):
                            if m1 != m or (ni, nj, nk) in seen:
                                continue
                            touch = (a1 < b0 and b1 > a0) if (ni, nj) != (ci, cj) else (a1 == b0 or b1 == a0)
                            if touch:
                                seen.add((ni, nj, nk))
                                stack.append((ni, nj, nk))
    return pieces
