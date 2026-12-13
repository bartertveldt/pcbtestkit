"""Smooth jig surfaces (1.4.0, S1): the grid's staircases straightened into smooth contours.

A jig is a height map: one height per 0.25 mm cell, so a pocket wall that runs at an angle, or round, is a staircase.
This module moves the grid corners on such staircases sideways (never more than ``LIMIT`` of a cell), so the walls
run along the line through the staircase's outer corners. The mesh keeps every vertex and face it had: only where
some of its corners are drawn changes, so it stays watertight at about the same size.

What keeps the fit check's guarantees (:mod:`pcbtestkit.jigfit` checks the grid):

* A corner only moves into the jig's material, never into a pocket: every point of the jig is then as high as the
  grid says or lower, so a part that clears the grid clears the smooth jig.
* Cells the caller keeps (every pocket's own cells, the posts, the registration and the engraving) never lose area:
  the surface under every part is the grid's, so every part still touches its pocket where the check says.
* :func:`low_map` gives the lowest surface the smoothing can leave in every cell, for a second check.

Only corners where two heights meet move (a corner of three heights stays where it is), and a corner moves only
when the four cells around it stay convex.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

LIMIT = 0.45          # the most a corner moves, in cells, along x and along y (0.5 would fold a cell flat)
MIN_RUN = 2           # a corner between two straight runs this long or longer is a real corner: it stays
LONG_RUN = 6          # a straight run this long (1.5 mm on the 0.25 mm grid) is a straight wall: it stays straight

Vertex = Tuple[int, int]


def _cell(H, nx, ny, i, j) -> int:
    return H[j][i] if 0 <= i < nx and 0 <= j < ny else 0


def _kind(H, nx, ny, x, y, keep) -> Tuple[str, int, int, int]:
    """The corner (x, y): ("tip" one high cell, "inner" three high, "run" two side by side, "saddle", "multi",
    "flat"), its low and high heights and the mask of high cells (1 LL, 2 LR, 4 UL, 8 UR)."""
    cs = ((x - 1, y - 1), (x, y - 1), (x - 1, y), (x, y))
    hs = [_cell(H, nx, ny, i, j) for i, j in cs]
    lv = sorted(set(hs))
    if len(lv) == 1:
        return "flat", lv[0], lv[0], 0
    if len(lv) > 2:
        return "multi", lv[0], lv[-1], 0
    lo, hi = lv
    mask = sum(1 << k for k in range(4) if hs[k] == hi)
    if keep is not None:
        for k, (i, j) in enumerate(cs):
            if mask & (1 << k) and 0 <= i < nx and 0 <= j < ny and keep[j][i]:
                return "kept", lo, hi, mask
    n = bin(mask).count("1")
    if n == 1:
        return "tip", lo, hi, mask
    if n == 3:
        return "inner", lo, hi, mask
    if mask in (3, 12, 5, 10):
        return "run", lo, hi, mask
    return "saddle", lo, hi, mask


# the corner's four edges: (dx, dy) to the next corner, and the two cells (as mask bits) on either side of it
_EDGES = (((1, 0), 2, 8), ((-1, 0), 1, 4), ((0, 1), 4, 8), ((0, -1), 1, 2))


def _edges(mask: int, x: int, y: int) -> List[Vertex]:
    """The neighbouring corners along the boundary edges at (x, y) (where the cells on either side differ)."""
    out = []
    for (dx, dy), a, b in _EDGES:
        if bool(mask & a) != bool(mask & b):
            out.append((x + dx, y + dy))
    return out


def _allowed(kind: str, mask: int, dx: float, dy: float) -> Tuple[float, float]:
    """The move (dx, dy) cut to where it only takes material away: into the high cell of a tip, into the high side
    of a straight run (along it is free)."""
    if kind == "tip":
        sx = 1 if mask & (2 | 8) else -1            # the high cell's side: right (LR, UR) or left
        sy = 1 if mask & (4 | 8) else -1            # up (UL, UR) or down
        dx = dx if dx * sx > 0 else 0.0
        dy = dy if dy * sy > 0 else 0.0
    elif kind == "run":
        if mask in (3, 12):                         # high below (LL+LR) or above (UL+UR): a run along x
            sy = 1 if mask == 12 else -1
            dy = dy if dy * sy > 0 else 0.0
        else:                                       # high left (LL+UL) or right (LR+UR): a run along y
            sx = 1 if mask == 10 else -1
            dx = dx if dx * sx > 0 else 0.0
    else:
        return 0.0, 0.0
    return max(-LIMIT, min(LIMIT, dx)), max(-LIMIT, min(LIMIT, dy))


def _project(p: Vertex, a: Vertex, b: Vertex) -> Tuple[float, float]:
    ax, ay = a
    vx, vy = b[0] - ax, b[1] - ay
    n = vx * vx + vy * vy
    if n == 0:
        return float(ax), float(ay)
    t = max(0.0, min(1.0, ((p[0] - ax) * vx + (p[1] - ay) * vy) / float(n)))
    return ax + t * vx, ay + t * vy


def _runs(path: List[Vertex], k: int, closed: bool) -> Tuple[int, int]:
    """How many straight edges the boundary runs from corner ``path[k]`` backwards and forwards."""
    n = len(path)

    def run(step):
        cnt, d0, idx = 0, None, k
        while cnt < n:
            nxt = idx + step
            if closed:
                nxt %= n
            elif not 0 <= nxt < n:
                break
            d = (path[nxt][0] - path[idx][0], path[nxt][1] - path[idx][1])
            if d0 is None:
                d0 = d
            elif d != d0:
                break
            cnt += 1
            idx = nxt
        return cnt
    return run(-1), run(1)


def warp(H: Sequence[Sequence[int]], nx: int, ny: int, keep: Optional[Sequence[Sequence[int]]] = None
         ) -> Dict[Vertex, Tuple[float, float, int, int]]:
    """The corners to move: {(x, y): (dx, dy, lo, hi)}, the move in cells and the heights (Q units) of the wall at
    that corner: only the corner's points from ``lo`` to ``hi`` move (below it, the corner is on no wall).
    ``keep``: rows of 0/1, cells that may not lose area."""
    kinds: Dict[Vertex, Tuple[str, int, int, int]] = {}
    for y in range(ny + 1):
        for x in range(nx + 1):
            k = _kind(H, nx, ny, x, y, keep)
            if k[0] != "flat":
                kinds[(x, y)] = k
    # walk the boundaries: through corners with two boundary edges; corners with more (saddles, three heights) end them
    nbr: Dict[Vertex, List[Vertex]] = {}
    for v, (kind, _lo, _hi, mask) in kinds.items():
        if kind in ("tip", "inner", "run", "kept"):
            nbr[v] = _edges(mask, v[0], v[1])
    seen_e = set()
    moves: Dict[Vertex, Tuple[float, float]] = {}

    def edge(a, b):
        return (a, b) if a <= b else (b, a)

    for start in list(nbr):
        for first in nbr[start]:
            if edge(start, first) in seen_e:
                continue
            # extend backwards to an end (or around a loop), then walk forwards
            path = [start, first]
            seen_e.add(edge(start, first))
            closed = False
            while True:
                cur, prev = path[-1], path[-2]
                nb = nbr.get(cur)
                if nb is None or len(nb) != 2:
                    break
                nxt = nb[0] if nb[1] == prev else nb[1]
                if nxt == path[0]:
                    seen_e.add(edge(cur, nxt))
                    closed = True
                    break
                if edge(cur, nxt) in seen_e:
                    break
                seen_e.add(edge(cur, nxt))
                path.append(nxt)
            if not closed:
                back = [start]
                nb = nbr.get(start)
                prev = first
                while nb is not None and len(nb) == 2:
                    nxt = nb[0] if nb[1] == prev else nb[1]
                    if edge(back[-1], nxt) in seen_e:
                        break
                    seen_e.add(edge(back[-1], nxt))
                    prev = back[-1]
                    back.append(nxt)
                    nb = nbr.get(nxt)
                path = back[::-1] + path[1:]
            _straighten(path, closed, kinds, nbr, moves)
    return _valid(moves, nx, ny)


def _straighten(path: List[Vertex], closed: bool, kinds, nbr, moves) -> None:
    """Every corner of one boundary between its anchors moved toward the line between them."""
    n = len(path)
    if n < 3:
        return
    anchor = []
    for k, v in enumerate(path):
        kind = kinds.get(v, ("multi",))[0]
        if (not closed and k in (0, n - 1)) or kind not in ("tip", "run") or len(nbr.get(v) or []) != 2:
            anchor.append(True)
        elif kind == "tip":
            a, b = _runs(path, k, closed)
            anchor.append(min(a, b) >= MIN_RUN)
        else:
            anchor.append(False)
    # a long straight run is a wall that is straight: every corner on it stays (a step at its end is not a slope)
    m_ = n if closed else n - 1
    k = 0
    while k < m_:
        d0 = (path[(k + 1) % n][0] - path[k][0], path[(k + 1) % n][1] - path[k][1])
        e = k
        while e + 1 < m_ and (path[(e + 2) % n][0] - path[(e + 1) % n][0],
                              path[(e + 2) % n][1] - path[(e + 1) % n][1]) == d0:
            e += 1
        if e - k + 1 >= LONG_RUN:
            for q in range(k, e + 2):
                anchor[q % n] = True
        k = e + 1
    idx = [k for k in range(n) if anchor[k]]
    if not idx:
        return                                      # a loop with no anchor (a cell or two on its own): leave it
    if closed:
        segs = [(idx[m], idx[(m + 1) % len(idx)]) for m in range(len(idx))]
    else:
        segs = [(idx[m], idx[m + 1]) for m in range(len(idx) - 1)]
    for a, b in segs:
        k = (a + 1) % n
        while k != b:
            v = path[k]
            tx, ty = _project(v, path[a], path[b])
            kind, lo, hi, mask = kinds[v]
            dx, dy = _allowed(kind, mask, tx - v[0], ty - v[1])
            if abs(dx) > 1e-6 or abs(dy) > 1e-6:
                moves[v] = (dx, dy, lo, hi)
            k = (k + 1) % n
            if not closed and k == 0:
                break


def _convex(pts) -> bool:
    n = len(pts)
    for k in range(n):
        ax, ay = pts[k]
        bx, by = pts[(k + 1) % n]
        cx, cy = pts[(k + 2) % n]
        if (bx - ax) * (cy - by) - (by - ay) * (cx - bx) < 0.02:
            return False
    return True


def _valid(moves: Dict, nx: int, ny: int) -> Dict:
    """Moves that leave every cell a convex quadrilateral (the others are undone, the largest first)."""
    for _round in range(6):
        bad = set()
        cells = {(x + di, y + dj) for (x, y) in moves for di in (-1, 0) for dj in (-1, 0)}
        for i, j in cells:
            if not (0 <= i < nx and 0 <= j < ny):
                continue
            pts = []
            for cx, cy in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)):
                d = moves.get((cx, cy), (0.0, 0.0, 0, 0))
                pts.append((cx + d[0], cy + d[1]))
            if not _convex(pts):
                cs = [c for c in ((i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)) if c in moves]
                bad.add(max(cs, key=lambda c: abs(moves[c][0]) + abs(moves[c][1])))
        if not bad:
            break
        for c in bad:
            moves.pop(c, None)
    return moves


def low_map(H: Sequence[Sequence[int]], nx: int, ny: int, moves: Dict
            ) -> List[List[int]]:
    """The lowest the smooth jig's surface can be in every cell: a cell that gives area to a lower one at a moved
    corner may be that low there."""
    L = [list(r) for r in H]
    for (x, y) in moves:
        cs = [(i, j) for i, j in ((x - 1, y - 1), (x, y - 1), (x - 1, y), (x, y)) if 0 <= i < nx and 0 <= j < ny]
        lo = min([H[j][i] for i, j in cs] + ([0] if len(cs) < 4 else []))
        for i, j in cs:
            if L[j][i] > lo:
                L[j][i] = lo
    return L


def solo_cells(moves, nx: int, ny: int, z: Optional[int] = None) -> set:
    """The cells with a moved corner (at height ``z``, or at any): their faces there are drawn on their own, so a
    face's corners stay where a fan of triangles can reach them."""
    return {(x + di, y + dj) for (x, y), d in moves.items() if z is None or d[2] <= z <= d[3]
            for di in (-1, 0) for dj in (-1, 0) if 0 <= x + di < nx and 0 <= y + dj < ny}


def at(moves, x: int, y: int, z: int):
    """The move of corner (x, y) at height z (Q units), or None."""
    d = moves.get((x, y))
    return d if d is not None and d[2] <= z <= d[3] else None


def keep_grid(nx: int, ny: int) -> List[bytearray]:
    return [bytearray(nx) for _ in range(ny)]


def summary(moves: Dict, res: float) -> Dict[str, float]:
    m = max([max(abs(d[0]), abs(d[1])) for d in moves.values()] or [0.0])
    return {"corners_moved": len(moves), "max_shift_mm": round(m * res, 3)}
