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
    def mesh(self, m: int, warp: Optional[Dict[Tuple[int, int], Tuple[float, float]]] = None
             ) -> List[Tuple[Tuple[float, float, float], ...]]:
        """The watertight body of material ``m`` as triangles (print frame: X = i * res, Y = j * res, Z mm).
        Tops and bottoms are merged into rectangles (with a vertex at every grid point on their border, as
        :func:`pcbtestkit.jig.heightmap_mesh` does), walls are split at every breakpoint of the cells around them.
        ``warp``: the smooth walls' moved corners (S1, :mod:`pcbtestkit.smooth`); every body of the jig takes the same,
        so the bodies still meet face to face."""
        nx, ny, r = self.nx, self.ny, self.res
        cols = self.cols
        own = [[[(a, b) for a, b, mm in c if mm == m] for c in row] for row in cols]
        tris: List[Tuple[Tuple[float, float, float], ...]] = []
        W = warp or {}

        def solo(z):
            return {(x + di, y + dj) for (x, y), d in W.items() if d[2] <= z <= d[3] for di in (-1, 0) for dj in (-1, 0)}

        def P(x, y, z):
            d = W.get((x, y))
            if d is not None and d[2] <= z <= d[3]:
                return (round((x + d[0]) * r, 5), round((y + d[1]) * r, 5), round(z / float(Q), 5))
            return (round(x * r, 5), round(y * r, 5), round(z / float(Q), 5))
        brk: Dict[Tuple[int, int], List[int]] = {}

        def bp(x: int, y: int) -> List[int]:
            k = (x, y)
            if k not in brk:
                zs = set()
                for jj in (y - 1, y):
                    for ii in (x - 1, x):
                        if 0 <= ii < nx and 0 <= jj < ny:
                            for a, b, _mm in cols[jj][ii]:
                                zs.add(a)
                                zs.add(b)
                brk[k] = sorted(zs)
            return brk[k]
        tops: Dict[int, Set[Tuple[int, int]]] = {}
        bots: Dict[int, Set[Tuple[int, int]]] = {}
        for j in range(ny):
            for i in range(nx):
                ivs = own[j][i]
                if not ivs:
                    continue
                for a, b in ivs:
                    tops.setdefault(b, set()).add((i, j))
                    bots.setdefault(a, set()).add((i, j))
                    for di, dj, c0, c1 in ((1, 0, (i + 1, j), (i + 1, j + 1)), (-1, 0, (i, j + 1), (i, j)),
                                           (0, 1, (i + 1, j + 1), (i, j + 1)), (0, -1, (i, j), (i + 1, j))):
                        ni, nj = i + di, j + dj
                        nb = own[nj][ni] if 0 <= ni < nx and 0 <= nj < ny else []
                        for lo, hi in _minus((a, b), nb):
                            _wall(tris, P, c0, c1, lo, hi, bp(*c0), bp(*c1))
        for faces, up in ((tops, True), (bots, False)):
            for z, cells in faces.items():
                for i0, j0, i1, j1 in _rects(cells, solo(z) if W else None):
                    poly = [P(i, j0, z) for i in range(i0, i1)] + [P(i1, j, z) for j in range(j0, j1)] + \
                           [P(i, j1, z) for i in range(i1, i0, -1)] + [P(i0, j, z) for j in range(j1, j0, -1)]
                    _fan(tris, poly if up else poly[::-1])
        return tris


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
