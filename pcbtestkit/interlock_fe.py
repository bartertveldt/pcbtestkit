"""The mechanics of an interlock between two printed materials: a finite-element model of one repeating cell of the
woodpile weave (:mod:`pcbtestkit.interlock`), loaded in pull and in shear, bonded and with the bond broken.

The cell is a block of 8-node box elements (with Wilson's incompatible modes, so thin beams bend as beams do, not as
locked bricks) in the print frame: Z is the print direction, so every stress has a meaning for a printed part
(across the layers or along them). Mirror symmetry cuts the repeating cell to a quarter: the model is the block from
the middle of a beam of one material to the middle of a beam of the other, with the matching mirror conditions for
each load (symmetric for pull, antisymmetric for shear), so no periodic coupling is needed and the stiffness matrix
is banded: a banded Cholesky factor in plain Python solves a cell in about a second.

Two cases per load:

- **bonded**: the two materials share their nodes (welded where they touch). First failure is the first element
  whose stress reaches its material's strength, or the first interface face whose traction reaches the bond.
- **debonded**: every node where the two materials meet is doubled, and the two copies are tied by contact springs
  that only push (frictionless unilateral contact, solved by an active set). This is what holds once the bond has
  broken, or for a pair that never bonds: the weave's shape alone.

Linear elasticity has no size: a cell twice as big carries the same average stress. So the results depend only on
the shape (each material's share of the beams, the layer-group height against the beam period, the depth) and the
stiffness ratio of the two materials, and are kept as **peak stresses per unit average load** per stress component;
the strengths of a real pair are applied afterwards (:func:`capacity`). That is what makes the design charts
(:mod:`pcbtestkit.interlock_opt`) independent of the materials.

Standard library only.
"""
from __future__ import annotations

import bisect
import math
from operator import mul
from typing import Any, Dict, List, Optional, Sequence, Tuple

G = 1.0 / math.sqrt(3.0)
GP = [(a, b, c) for c in (-G, G) for b in (-G, G) for a in (-G, G)]
CORNERS = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
# Voigt order of the stresses: xx, yy, zz, yz, xz, xy
COMPONENTS = ("in_plane", "across_layers", "layer_shear", "in_plane_shear")
NU_RIGID, NU_SOFT = 0.36, 0.45                     # Poisson's ratios: rigid filaments, printed elastomers


def poisson_soft(ratio: float) -> float:
    """B's Poisson's ratio when A is ``ratio`` times stiffer: a rigid filament up to 3 x, an elastomer from 30 x,
    in between on a log scale (so the charts are smooth)."""
    t = min(1.0, max(0.0, math.log(max(ratio, 1.0) / 3.0) / math.log(10.0)))
    return NU_RIGID + t * (NU_SOFT - NU_RIGID)


def _elasticity(E: float, nu: float) -> List[List[float]]:
    c = E / ((1 + nu) * (1 - 2 * nu))
    a, b, s = c * (1 - nu), c * nu, c * (1 - 2 * nu) / 2
    return [[a, b, b, 0, 0, 0], [b, a, b, 0, 0, 0], [b, b, a, 0, 0, 0],
            [0, 0, 0, s, 0, 0], [0, 0, 0, 0, s, 0], [0, 0, 0, 0, 0, s]]


def _b_rows(dN: Sequence[Tuple[float, float, float]]) -> List[List[float]]:
    """Strain-displacement rows (6 x 3n) for shape-function gradients dN (n functions, d/dx, d/dy, d/dz)."""
    n = len(dN)
    B = [[0.0] * (3 * n) for _ in range(6)]
    for a, (gx, gy, gz) in enumerate(dN):
        B[0][3 * a] = gx
        B[1][3 * a + 1] = gy
        B[2][3 * a + 2] = gz
        B[3][3 * a + 1], B[3][3 * a + 2] = gz, gy
        B[4][3 * a], B[4][3 * a + 2] = gz, gx
        B[5][3 * a], B[5][3 * a + 1] = gy, gx
    return B


def _solve_dense(A: List[List[float]], Bm: List[List[float]]) -> List[List[float]]:
    """A^-1 B for a small dense A (Gauss-Jordan with partial pivoting)."""
    n = len(A)
    M = [list(A[i]) + list(Bm[i]) for i in range(n)]
    w = len(M[0])
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        M[c], M[p] = M[p], M[c]
        piv = M[c][c]
        M[c] = [v / piv for v in M[c]]
        for r in range(n):
            if r != c and M[r][c]:
                f = M[r][c]
                Mr, Mc = M[r], M[c]
                M[r] = [Mr[k] - f * Mc[k] for k in range(w)]
    return [row[n:] for row in M]


_ELEM_CACHE: Dict[Tuple, Dict[str, Any]] = {}


def element(dx: float, dy: float, dz: float, E: float, nu: float) -> Dict[str, Any]:
    """The condensed stiffness (24 x 24) of a dx x dy x dz box of an isotropic material, with Wilson's nine
    incompatible bubble modes, and the stress at its eight Gauss points as a matrix on the 24 corner displacements
    (``S``: 8 lists of 6 x 24)."""
    key = (round(dx, 9), round(dy, 9), round(dz, 9), round(E, 9), round(nu, 9))
    if key in _ELEM_CACHE:
        return _ELEM_CACHE[key]
    D = _elasticity(E, nu)
    jx, jy, jz = 2.0 / dx, 2.0 / dy, 2.0 / dz
    w = dx * dy * dz / 8.0
    Kuu = [[0.0] * 24 for _ in range(24)]
    Kua = [[0.0] * 9 for _ in range(24)]
    Kaa = [[0.0] * 9 for _ in range(9)]
    Bs = []
    for (xi, eta, ze) in GP:
        dN = [(cx * (1 + eta * cy) * (1 + ze * cz) / 8 * jx, cy * (1 + xi * cx) * (1 + ze * cz) / 8 * jy,
               cz * (1 + xi * cx) * (1 + eta * cy) / 8 * jz) for cx, cy, cz in CORNERS]
        Bu = _b_rows(dN)
        # bubbles (1 - xi^2), (1 - eta^2), (1 - zeta^2), each for u, v, w
        dP = [(-2 * xi * jx, 0.0, 0.0), (0.0, -2 * eta * jy, 0.0), (0.0, 0.0, -2 * ze * jz)]
        Ba = _b_rows(dP)
        DBu = [[sum(D[r][k] * Bu[k][c] for k in range(6)) for c in range(24)] for r in range(6)]
        DBa = [[sum(D[r][k] * Ba[k][c] for k in range(6)) for c in range(9)] for r in range(6)]
        for p in range(24):
            for q in range(24):
                Kuu[p][q] += w * sum(Bu[k][p] * DBu[k][q] for k in range(6))
            for q in range(9):
                Kua[p][q] += w * sum(Bu[k][p] * DBa[k][q] for k in range(6))
        for p in range(9):
            for q in range(9):
                Kaa[p][q] += w * sum(Ba[k][p] * DBa[k][q] for k in range(6))
        Bs.append((DBu, DBa))
    Kau = [[Kua[p][q] for p in range(24)] for q in range(9)]
    R = _solve_dense(Kaa, Kau)                                # alpha = -R u
    K = [[Kuu[p][q] - sum(Kua[p][k] * R[k][q] for k in range(9)) for q in range(24)] for p in range(24)]
    S = []
    for DBu, DBa in Bs:
        S.append([[DBu[r][c] - sum(DBa[r][k] * R[k][c] for k in range(9)) for c in range(24)] for r in range(6)])
    out = {"K": K, "S": S}
    _ELEM_CACHE[key] = out
    return out


# --------------------------------------------------------------------------------------------------------------- #
# Banded symmetric solver
# --------------------------------------------------------------------------------------------------------------- #
class Banded:
    """A symmetric positive-definite matrix in lower band storage: row i holds columns i - bw .. i."""

    def __init__(self, n: int, bw: int):
        self.n, self.bw = n, bw
        self.rows = [[0.0] * (bw + 1) for _ in range(n)]

    def add(self, i: int, j: int, v: float) -> None:
        if j > i:
            i, j = j, i
        self.rows[i][j - i + self.bw] += v

    def cholesky(self) -> None:
        n, bw, R = self.n, self.bw, self.rows
        for i in range(n):
            ri = R[i]
            j0 = max(0, i - bw)
            for j in range(j0, i + 1):
                rj = R[j]
                # columns k in [max(i, j) - bw, j): L[i][k] * L[j][k]
                k0 = max(i - bw, j - bw, 0)
                s = ri[j - i + bw]
                if k0 < j:
                    s -= sum(map(mul, ri[k0 - i + bw:j - i + bw], rj[k0 - j + bw:bw]))
                if j == i:
                    if s <= 0:
                        raise ArithmeticError("matrix not positive definite at %d (%g)" % (i, s))
                    ri[bw] = math.sqrt(s)
                else:
                    ri[j - i + bw] = s / rj[bw]

    def solve(self, b: List[float]) -> List[float]:
        n, bw, R = self.n, self.bw, self.rows
        y = list(b)
        for i in range(n):
            k0 = max(0, i - bw)
            if k0 < i:
                y[i] -= sum(map(mul, R[i][k0 - i + bw:bw], y[k0:i]))
            y[i] /= R[i][bw]
        x = y
        for i in range(n - 1, -1, -1):
            x[i] /= R[i][bw]
            xi = x[i]
            if xi:
                ri = R[i]
                for k in range(max(0, i - bw), i):
                    x[k] -= ri[k - i + bw] * xi
        return x


# --------------------------------------------------------------------------------------------------------------- #
# The model: a block of box elements, materials per element
# --------------------------------------------------------------------------------------------------------------- #
class Block:
    """nx x ny x nz box elements of sizes dxs[i], dys[j], dzs[k]; ``mat[k][j][i]`` is the material index (0 or 1)
    of each element. ``axis_order``: the axes from fastest to slowest in the node numbering (the longest axis
    last keeps the band narrow)."""

    def __init__(self, dxs: List[float], dys: List[float], dzs: List[float], mat: List[List[List[int]]],
                 axis_order: Tuple[int, int, int] = (0, 1, 2), beads: Optional[Sequence[Sequence[int]]] = None,
                 bead_fn=None):
        self.d = (list(dxs), list(dys), list(dzs))
        self.n = (len(dxs), len(dys), len(dzs))
        self.mat = mat
        self.order = axis_order
        # the bead each element belongs to, per axis: failure is judged on stresses averaged over a bead
        self.beads = [list(beads[a]) if beads else list(range(self.n[a])) for a in range(3)]
        self.bead_fn = bead_fn                          # a bead per element where it is not a product of axes
        self.x = [[0.0] for _ in range(3)]
        for a in range(3):
            for v in self.d[a]:
                self.x[a].append(self.x[a][-1] + v)

    def m(self, i: int, j: int, k: int) -> int:
        return self.mat[k][j][i]

    def bead(self, e: Tuple[int, int, int]) -> Tuple[int, int, int]:
        if self.bead_fn is not None:
            return self.bead_fn(e)
        return (self.beads[0][e[0]], self.beads[1][e[1]], self.beads[2][e[2]])

    def vol(self, e: Tuple[int, int, int]) -> float:
        return self.d[0][e[0]] * self.d[1][e[1]] * self.d[2][e[2]]

    def node_key(self, p: Tuple[int, int, int]) -> int:
        o = self.order
        N = (self.n[0] + 1, self.n[1] + 1, self.n[2] + 1)
        return (p[o[2]] * N[o[1]] + p[o[1]]) * N[o[0]] + p[o[0]]


def solve(block: Block, props: Sequence[Tuple[float, float]], fixed: Dict[Tuple[Tuple[int, int, int], int], float],
          bonded: bool = True, band: Optional[Sequence[Tuple[int, int]]] = None, load_face: Tuple[int, int] = (2, 1),
          load_dir: int = 2, penalty: float = 50.0, max_iter: int = 12, periodic: Any = None,
          ties: Optional[set] = None, scale: Optional[Dict[Tuple[int, int, int, int], float]] = None
          ) -> Dict[str, Any]:
    """Solve the block. ``props``: (E, nu) per material; ``fixed``: {(node position, component): value} (node
    positions in grid indices; mirror, grip and load conditions); ``bonded``: shared nodes where the materials meet,
    else doubled nodes with push-only contact. Returns the average traction on the load face (``traction``, the
    load-direction reaction over the face area), per material the peak of each stress component per unit traction
    within ``band`` (element index range along the load-face axis; all elements when None), the peak interface
    traction per unit traction (bonded), and the contact iterations used. ``periodic``: an axis along which the block
    is one whole period (its two end faces are the same nodes).

    For progressive failure (:mod:`pcbtestkit.interlock_nl`): ``ties``, the bonded faces that still hold (keys
    ``(bead, bead, axis)`` as in ``bond_groups``): the nodes are doubled as when debonded, the faces in ``ties`` are
    tied by stiff springs, the others touch by contact; ``scale``: a stiffness factor per (bead, material) (damaged
    beads). The raw bead stresses (``beads``) and per face group bond tractions (``bond_groups``) are returned too."""
    if ties is not None:
        bonded = False
    nx, ny, nz = block.n
    N = block.n

    per_axes = () if periodic is None else (periodic,) if isinstance(periodic, int) else tuple(periodic)

    def canon(p: Tuple[int, int, int]) -> Tuple[int, int, int]:
        if any(p[a] == N[a] for a in per_axes):
            return (0 if 0 in per_axes and p[0] == N[0] else p[0], 0 if 1 in per_axes and p[1] == N[1] else p[1],
                    0 if 2 in per_axes and p[2] == N[2] else p[2])
        return p
    # nodes: one per position, or one per (position, material) where the materials meet (debonded)
    elems = [(i, j, k) for k in range(nz) for j in range(ny) for i in range(nx)]
    pos_mats: Dict[Tuple[int, int, int], set] = {}
    for (i, j, k) in elems:
        m = block.m(i, j, k)
        for (cx, cy, cz) in CORNERS:
            p = canon((i + (cx + 1) // 2, j + (cy + 1) // 2, k + (cz + 1) // 2))
            pos_mats.setdefault(p, set()).add(m)
    keyed = sorted(pos_mats, key=block.node_key)
    nid: Dict[Tuple[Tuple[int, int, int], int], int] = {}
    count = 0
    for p in keyed:
        ms = sorted(pos_mats[p])
        for t, m in enumerate(ms):
            if bonded and t > 0:
                nid[(p, m)] = nid[(p, ms[0])]
            else:
                nid[(p, m)] = count
                count += 1
    nnode = count
    ndof = 3 * nnode
    # prescribed dofs: a condition on a position applies to every copy of the node there
    pres: Dict[int, float] = {}
    for (p, c), v in fixed.items():
        p = canon(p)
        for m in pos_mats.get(p, ()):
            pres[3 * nid[(p, m)] + c] = v
    free = [d for d in range(ndof) if d not in pres]
    fidx = {d: t for t, d in enumerate(free)}
    # element data
    E_info = []
    bw = 0
    for (i, j, k) in elems:
        m = block.m(i, j, k)
        f_el = scale.get(block.bead((i, j, k)) + (m,), 1.0) if scale else 1.0
        el = element(block.d[0][i], block.d[1][j], block.d[2][k], props[m][0] * f_el, props[m][1])
        dofs = []
        for (cx, cy, cz) in CORNERS:
            p = canon((i + (cx + 1) // 2, j + (cy + 1) // 2, k + (cz + 1) // 2))
            base = 3 * nid[(p, m)]
            dofs += [base, base + 1, base + 2]
        E_info.append((el, dofs, m, (i, j, k)))
        fd = [fidx[d] for d in dofs if d in fidx]
        if fd:
            bw = max(bw, max(fd) - min(fd))
    # contact pairs (debonded): for each face between elements of different materials, the 4 positions, the
    # face-normal axis and the spring stiffness per position
    # (node a, node b, axis) -> (closed stiffness, the softer material's scale); the normal from a to b
    pairs: Dict[Tuple[int, int, int], Tuple[float, float]] = {}
    tied: Dict[Tuple[int, int, int], float] = {}
    faces = []
    for (i, j, k) in elems:
        m = block.m(i, j, k)
        for ax, (di, dj, dk) in ((0, (1, 0, 0)), (1, (0, 1, 0)), (2, (0, 0, 1))):
            q = (i + di, j + dj, k + dk)
            if q[ax] >= N[ax]:
                if ax not in per_axes:
                    continue
                q = canon(q) if q[ax] == N[ax] else q     # the element across the periodic end
            m2 = block.m(*q)
            if m2 == m:
                continue
            faces.append(((i, j, k), q, ax))
            if bonded:
                continue
            o = [a for a in range(3) if a != ax]
            sz = (block.d[o[0]][(i, j, k)[o[0]]], block.d[o[1]][(i, j, k)[o[1]]])
            hn = min(block.d[ax][(i, j, k)[ax]], block.d[ax][q[ax]])
            area = sz[0] * sz[1] / hn / 4.0
            kf = penalty * max(props[m][0], props[m2][0]) * area
            ks = min(props[m][0], props[m2][0]) * area          # the softer side: scale of the open springs
            tie = ties is not None and (block.bead((i, j, k)), block.bead(q), ax) in ties
            for u in (0, 1):
                for v in (0, 1):
                    p = [0, 0, 0]
                    p[ax] = (i, j, k)[ax] + 1
                    p[o[0]] = (i, j, k)[o[0]] + u
                    p[o[1]] = (i, j, k)[o[1]] + v
                    p = canon((p[0], p[1], p[2]))
                    key = (nid[(p, m)], nid[(p, m2)], ax)
                    if tie:
                        tied[key] = tied.get(key, 0.0) + kf
                        continue
                    kf0, ks0 = pairs.get(key, (0.0, 0.0))
                    pairs[key] = (kf0 + kf, ks0 + ks)
    for (a, b, ax) in list(pairs) + list(tied):
        fa = ([fidx[3 * a + c] for c in range(3) if 3 * a + c in fidx] +
              [fidx[3 * b + c] for c in range(3) if 3 * b + c in fidx])
        if len(fa) > 1:
            bw = max(bw, max(fa) - min(fa))
    active = {key: True for key in pairs}
    tiny = 1e-6                                        # an open contact or its sliding: next to nothing
    u = [0.0] * ndof
    it = 0
    for it in range(1, max_iter + 1):
        Kb = Banded(len(free), bw)
        rhs = [0.0] * len(free)

        def stamp(dofs, K):
            for p, dp in enumerate(dofs):
                fp = fidx.get(dp)
                if fp is None:
                    continue
                Kp = K[p]
                for q, dq in enumerate(dofs):
                    fq = fidx.get(dq)
                    if fq is None:
                        if Kp[q] and pres[dq]:
                            rhs[fp] -= Kp[q] * pres[dq]
                    elif fq <= fp:
                        Kb.rows[fp][fq - fp + bw] += Kp[q]
        for el, dofs, m, _e in E_info:
            stamp(dofs, el["K"])
        for (a, b, ax), kt in tied.items():
            for c in range(3):
                stamp([3 * a + c, 3 * b + c], [[kt, -kt], [-kt, kt]])
        for (a, b, ax), (kf, ks) in pairs.items():
            kn = kf if active[(a, b, ax)] else ks * tiny
            for c in range(3):
                kc = kn if c == ax else ks * tiny
                stamp([3 * a + c, 3 * b + c], [[kc, -kc], [-kc, kc]])
        Kb.cholesky()
        xs = Kb.solve(rhs)
        u = [0.0] * ndof
        for d, v in pres.items():
            u[d] = v
        for t, d in enumerate(free):
            u[d] = xs[t]
        if bonded or not pairs:
            break
        changed = False
        for key in pairs:
            a, b, ax = key
            gap = u[3 * b + ax] - u[3 * a + ax]
            want = gap <= 1e-12
            if want != active[key]:
                active[key] = want
                changed = True
        if not changed:
            break
    # reaction on the load face (the load direction), its area, the average traction
    lf_axis, lf_side = load_face
    idx_face = block.n[lf_axis] if lf_side else 0
    o = [a for a in range(3) if a != lf_axis]
    area = block.x[o[0]][-1] * block.x[o[1]][-1]
    force = 0.0
    for el, dofs, m, e in E_info:
        ue = None
        for a, cn in enumerate(CORNERS):
            if e[lf_axis] + (cn[lf_axis] + 1) // 2 != idx_face:
                continue
            if ue is None:
                ue = [u[d] for d in dofs]
            force += sum(map(mul, el["K"][3 * a + load_dir], ue))
    traction = abs(force) / area if area else 0.0
    # stresses: the element averages, then the volume average over each bead (the stress a bead carries: the peak
    # at a sharp corner is infinite in a linear model and rounded off in a print); peaks per material and component
    peaks = [{c: 0.0 for c in COMPONENTS} for _ in props]
    gstress: Dict[Tuple[int, int, int], List[List[float]]] = {}
    acc: Dict[Tuple[int, int, int], List[float]] = {}
    for el, dofs, m, e in E_info:
        ue = [u[d] for d in dofs]
        sl = [[sum(map(mul, row, ue)) for row in Sg] for Sg in el["S"]]
        gstress[e] = sl
        if band is not None and not (band[0] <= e[lf_axis] < band[1]):
            continue
        v = block.vol(e)
        a6 = acc.setdefault(block.bead(e) + (m,), [0.0] * 7)
        for c in range(6):
            a6[c] += v * sum(g[c] for g in sl) / 8.0
        a6[6] += v
    # the strain concentration (Saldivar et al. 2023): each material's largest bead-averaged equivalent strain over
    # the cell's nominal strain (the grip's movement over the cell's length)
    nominal = max((abs(v) for v in fixed.values()), default=0.0) / block.x[lf_axis][-1]
    conc = [0.0 for _ in props]
    bead_s: Dict[Tuple[int, int, int, int], List[float]] = {}
    for key, a6 in acc.items():
        s6 = [a6[c] / a6[6] for c in range(6)]
        bead_s[key] = s6
        E_m, nu_m = props[key[3]]
        e = [(s6[0] - nu_m * (s6[1] + s6[2])) / E_m, (s6[1] - nu_m * (s6[0] + s6[2])) / E_m,
             (s6[2] - nu_m * (s6[0] + s6[1])) / E_m] + [(1 + nu_m) * s6[c] / E_m for c in (3, 4, 5)]
        em = (e[0] + e[1] + e[2]) / 3.0
        eq = math.sqrt(2.0 / 3.0 * (sum((e[c] - em) ** 2 for c in range(3)) + 2.0 * sum(e[c] ** 2 for c in (3, 4, 5))))
        if nominal > 0:
            conc[key[3]] = max(conc[key[3]], eq / nominal)
        pk = peaks[key[3]]
        pk["in_plane"] = max(pk["in_plane"], s6[0], s6[1])
        pk["across_layers"] = max(pk["across_layers"], s6[2])
        pk["layer_shear"] = max(pk["layer_shear"], math.hypot(s6[3], s6[4]))
        pk["in_plane_shear"] = max(pk["in_plane_shear"], abs(s6[5]))
    iface = {"tension": 0.0, "shear": 0.0}
    groups: Dict[Tuple, Tuple[float, float]] = {}
    if bonded or ties:
        # interface traction: per face, the mean of the four Gauss points next to it on each side; then the area
        # average over each pair of beads that touch (the bond a bead's face carries)
        fac: Dict[Tuple, List[float]] = {}
        for e1, e2, ax in faces:
            if ties is not None and (block.bead(e1), block.bead(e2), ax) not in ties:
                continue
            if band is not None and not (band[0] <= e1[lf_axis] < band[1] or band[0] <= e2[lf_axis] < band[1]):
                continue
            t6 = [0.0] * 6
            for e, side in ((e1, 1), (e2, -1)):
                for g, gp in enumerate(GP):
                    if (gp[ax] > 0) == (side > 0):
                        for c in range(6):
                            t6[c] += gstress[e][g][c] / 8.0
            o = [x for x in range(3) if x != ax]
            area = block.d[o[0]][e1[o[0]]] * block.d[o[1]][e1[o[1]]]
            comp = {0: (0, 5, 4), 1: (5, 1, 3), 2: (4, 3, 2)}[ax]
            f = fac.setdefault((block.bead(e1), block.bead(e2), ax), [0.0, 0.0, 0.0, 0.0])
            for c in range(3):
                f[c] += area * t6[comp[c]]
            f[3] += area
        for (b1, b2, ax), f in fac.items():
            t = [f[c] / f[3] for c in range(3)]
            ts = math.sqrt(sum(t[c] ** 2 for c in range(3) if c != ax))
            groups[(b1, b2, ax)] = (t[ax], ts)
            iface["tension"] = max(iface["tension"], t[ax])
            iface["shear"] = max(iface["shear"], ts)
    if traction > 0:
        for pk in peaks:
            for c in pk:
                pk[c] /= traction
        for c in iface:
            iface[c] /= traction
    return {"traction": traction, "peaks": peaks, "interface": iface, "strain_conc": conc, "iterations": it,
            "beads": bead_s, "bond_groups": groups, "force": force,
            "elements": {e: [sum(g[c] for g in sl) / 8.0 for c in range(6)] for e, sl in gstress.items()},
            "dofs": len(free),
            "band_width": bw, "active": sum(1 for v in active.values() if v), "contacts": len(active)}


# --------------------------------------------------------------------------------------------------------------- #
# The woodpile cells
# --------------------------------------------------------------------------------------------------------------- #
LOADS = {"floor": ("pull", "shear"), "wall": ("pull", "shear_z", "shear_y"), "wall_diag": ("pull", "shear_z", "shear_y")}
DIAG_MESH = 6                                      # elements across a period of the beams in the diagonal cell


SHEAR_AXIS = {"shear": 0, "shear_z": 2, "shear_y": 1}       # the load's direction: a whole period along it


def cell(kind: str, phi: float, eta: float, depth: int, ne: int = 2, el_group: int = 2, bulk: int = 2,
         full: Optional[int] = None) -> Tuple[Block, Tuple[int, int]]:
    """The repeating cell of a weave between material 0 (``A``) and 1 (``B``), in units of half the beam period:
    ``phi`` is A's share of the beams (A's beams are 2 phi wide, B's 2 (1 - phi), the period 2), ``eta`` the
    layer-group height over the period, ``depth`` the weave's depth (``floor``: layer groups on each side of the
    interface; ``wall``: periods across it). ``ne`` elements across each half beam, ``el_group`` elements up each
    layer group: the same mesh for every shape, so shapes compare fairly.

    Mirror planes cut it to a quarter (from the middle of an A beam to the middle of a B beam, and from the middle
    of one layer group to the middle of the next), except along ``full``: there it is one whole period, as a sheared
    weave with its bond broken presses one face of each beam and opens the other (no mirror image of that).

    ``floor``: the interface is horizontal (a liner's floor on the jig): bulk A below, 2 x depth woven layer groups,
    bulk B above; the groups' beams run along X and along Y in turn. ``wall``: the interface is vertical (normal X,
    a liner's wall): bulk A, the woven band, bulk B along X; one layer group has beams across the wall (fingers,
    material by Y), the next beams along it (bars, material by X). Returns the block and the element range of the
    band along the axis across the interface."""
    h = eta * 2.0
    half = [phi / ne] * ne + [(1.0 - phi) / ne] * ne
    whole = [phi / ne] * ne + [(1.0 - phi) / ne] * (2 * ne) + [phi / ne] * ne
    mh, mw = [0] * ne + [1] * ne, [0] * ne + [1] * (2 * ne) + [0] * ne
    bh, bw = [0] * ne + [1] * ne, [0] * ne + [1] * ne + [2] * ne + [3] * ne

    def across(axis):
        return (whole, mw, bw) if full == axis else (half, mh, bh)
    if kind == "floor":
        dx, mx, bx = across(0)
        dy, my, by = across(1)
        dzs = [1.0 / bulk] * bulk + [h / el_group] * (2 * depth * el_group) + [1.0 / bulk] * bulk
        nz = len(dzs)
        mat = []
        for k in range(nz):
            if k < bulk:
                mat.append([[0] * len(dx) for _ in dy])
            elif k >= nz - bulk:
                mat.append([[1] * len(dx) for _ in dy])
            elif ((k - bulk) // el_group) % 2 == 0:       # beams along X: material by y
                mat.append([[my[j]] * len(dx) for j in range(len(dy))])
            else:                                         # beams along Y: material by x
                mat.append([list(mx) for _j in dy])
        bz = list(range(bulk)) + [bulk + g for g in range(2 * depth) for _e in range(el_group)] + \
            [bulk + 2 * depth + q for q in range(bulk)]
        return Block(dx, dy, dzs, mat, axis_order=(0, 1, 2), beads=(bx, by, bz)), (bulk, nz - bulk)
    if kind == "wall":
        dy, my, by = across(1)
        nc = 2 * ne
        # the bars along the wall: B's first from A's body, A's last before B's (ITIL's order: each material's bar
        # sits behind one of the other's, so the band holds by its shape even one period deep)
        per = [2 * (1.0 - phi) / nc] * nc + [2 * phi / nc] * nc
        mper = [1] * nc + [0] * nc
        dxs = [1.0 / bulk] * bulk + per * depth + [1.0 / bulk] * bulk
        mx = [0] * bulk + mper * depth + [1] * bulk
        nx = len(dxs)
        hg = max(1, el_group // 2)
        if full == 2:                                     # a whole fingers group, then a whole bars group
            dzs = [h / (2 * hg)] * (4 * hg)
            kinds = [0] * (2 * hg) + [1] * (2 * hg)
        else:                                             # half of each
            dzs = [h / (2 * hg)] * (2 * hg)
            kinds = [0] * hg + [1] * hg
        mat = []
        for kk in kinds:
            rows = []
            for j in range(len(dy)):
                if kk == 0:                               # fingers across the wall: material by y
                    rows.append([0 if i < bulk else 1 if i >= nx - bulk else my[j] for i in range(nx)])
                else:                                     # bars along the wall: material by x
                    rows.append(list(mx))
            mat.append(rows)
        bx = list(range(bulk)) + [bulk + 4 * p + q for p in range(depth) for q in range(4) for _e in range(ne)] + \
            [bulk + 4 * depth + q for q in range(bulk)]
        bz = list(kinds)
        return Block(dxs, dy, dzs, mat, axis_order=(1, 2, 0), beads=(bx, by, bz)), (bulk, nx - bulk)
    raise ValueError(kind)


def _across(shares: Sequence[float], ne: int, whole: bool) -> Tuple[List[float], List[float]]:
    """The element sizes across the beams of a profiled cell and each element's middle (half a period from the
    middle of an A beam, 0, to the middle of a B beam, 1; a whole period mirrored about 1 when ``whole``): cuts where
    A's beam ends at each share it has along the band; ne elements in each half beam, a shoulder between two shares
    as fine as the narrowest beam."""
    lo, hi = min(shares), max(shares)
    cuts = sorted(set([0.0, 1.0] + [float(p) for p in shares]))
    if whole:
        cuts = cuts + [2.0 - c for c in reversed(cuts[:-1])]
    narrow = min(lo, 1.0 - hi)
    sizes: List[float] = []
    mids: List[float] = []
    for a0, a1 in zip(cuts, cuts[1:]):
        L = a1 - a0
        if L <= 1e-12:
            continue
        mid = 0.5 * (a0 + a1)
        d = min(mid, 2.0 - mid) if whole else mid          # distance from the middle of the nearest A beam
        shoulder = lo < d < hi
        n = max(1, min(ne, int(round(ne * L / narrow)))) if shoulder else ne
        sizes += [L / n] * n
        mids += [a0 + (q + 0.5) * L / n for q in range(n)]
    return sizes, mids


def profile_shares(phi: float, depth: int, profile: str = "plain", step: float = 0.0) -> List[float]:
    """A's share of the beams for each half period across the band (A's side first; ``2 depth`` of them).
    ``plain``: phi throughout. ``dovetail``: phi - step on A's side, phi + step on B's (each material's beams wider
    in the other's body: a head behind a neck). ``graded``: A's share falls in even steps from phi + step to
    phi - step across the band (each material thinning out as it reaches into the other, as in a graded joint)."""
    n = 2 * depth
    if profile == "plain" or step <= 0:
        return [phi] * n
    if profile == "dovetail":
        return [phi - step] * depth + [phi + step] * depth
    if profile == "graded":
        return [phi + step - 2.0 * step * q / (n - 1) for q in range(n)] if n > 1 else [phi]
    raise ValueError(profile)


def cell_tapered(kind: str, pa: float, pb: float, eta: float, depth: int, ne: int = 2, el_group: int = 2,
                 bulk: int = 2, full: Optional[int] = None) -> Tuple[Block, Tuple[int, int]]:
    """As :func:`cell`, but A's share of the beams is ``pa`` on A's side of the interface and ``pb`` on B's: with
    pb > pa a dovetail (its head cannot pass its neck), in the plane of the layers at a wall and across the layers
    at a floor. pa == pb is :func:`cell` itself."""
    return cell_profile(kind, [pa] * depth + [pb] * depth, eta, depth, ne, el_group, bulk, full)


def cell_profile(kind: str, shares: Sequence[float], eta: float, depth: int, ne: int = 2, el_group: int = 2,
                 bulk: int = 2, full: Optional[int] = None) -> Tuple[Block, Tuple[int, int]]:
    """As :func:`cell`, with A's share of the beams changing across the band: ``shares`` holds it for each half
    period (2 depth of them, A's side first; :func:`profile_shares`). At a floor each layer group has its own share;
    at a wall the beams across it (fingers) do, the bars along it keep the mean."""
    shares = [float(p) for p in shares]
    if len(shares) != 2 * depth:
        raise ValueError("a share for each of the 2 x %d half periods" % depth)
    if max(shares) - min(shares) < 1e-9:
        return cell(kind, shares[0], eta, depth, ne, el_group, bulk, full)
    h = eta * 2.0

    def dist(x: float, whole: bool) -> float:
        return min(x, 2.0 - x) if whole else x
    if kind == "floor":
        dx, xm = _across(shares, ne, full == 0)
        dy, ym = _across(shares, ne, full == 1)
        dzs = [1.0 / bulk] * bulk + [h / el_group] * (2 * depth * el_group) + [1.0 / bulk] * bulk
        nz = len(dzs)
        mat = []
        for k in range(nz):
            if k < bulk:
                mat.append([[0] * len(dx) for _ in dy])
                continue
            if k >= nz - bulk:
                mat.append([[1] * len(dx) for _ in dy])
                continue
            g = (k - bulk) // el_group
            p = shares[g]
            if g % 2 == 0:                                   # beams along X: material by y
                mat.append([[0 if dist(ym[j], full == 1) < p else 1] * len(dx) for j in range(len(dy))])
            else:                                            # beams along Y: material by x
                mat.append([[0 if dist(xm[i], full == 0) < p else 1 for i in range(len(dx))] for _j in dy])
        bz = list(range(bulk)) + [bulk + g for g in range(2 * depth) for _e in range(el_group)] + \
            [bulk + 2 * depth + q for q in range(bulk)]
        bx, by = _bead_runs(dx, xm, shares, full == 0), _bead_runs(dy, ym, shares, full == 1)
        return Block(dx, dy, dzs, mat, axis_order=(0, 1, 2), beads=(bx, by, bz)), (bulk, nz - bulk)
    if kind == "wall":
        dy, ym = _across(shares, ne, full == 1)
        band = 2.0 * depth                                   # half periods; A's side first
        nc = 2 * ne
        # bars along the wall (they run beside it, not across it: nothing to dovetail) as in :func:`cell`, at the
        # mean share; the band is cut where the fingers' share changes too
        pm = sum(shares) / len(shares)
        cuts = {0.0, band} | {float(q) for q in range(1, 2 * depth) if abs(shares[q] - shares[q - 1]) > 1e-12}
        if len(set(shares[:depth])) == 1 and len(set(shares[depth:])) == 1:
            cuts.add(float(depth))
        for m in range(depth + 1):
            for x in (2.0 * m, 2.0 * m + 2.0 * (1.0 - pm)):
                if 0.0 < x < band:
                    cuts.add(x)
        cuts_l = sorted(cuts)
        dxb: List[float] = []
        mxb: List[int] = []
        bxb: List[int] = []
        for sidx, (a0, a1) in enumerate(zip(cuts_l, cuts_l[1:])):
            L = a1 - a0
            if L <= 1e-12:
                continue
            isA = (0.5 * (a0 + a1)) % 2.0 >= 2.0 * (1.0 - pm)        # B's bar first (see :func:`cell`)
            full_bar = 2.0 * pm if isA else 2.0 * (1.0 - pm)
            n = max(1, int(round(nc * L / full_bar)))
            dxb += [L / n] * n
            mxb += [0 if isA else 1] * n
            bxb += [sidx] * n
        dxs = [1.0 / bulk] * bulk + dxb + [1.0 / bulk] * bulk
        mx = [0] * bulk + mxb + [1] * bulk
        xmid = []
        acc = 0.0
        for v in dxb:
            xmid.append(acc + 0.5 * v)
            acc += v
        nx = len(dxs)
        hg = max(1, el_group // 2)
        if full == 2:
            dzs = [h / (2 * hg)] * (4 * hg)
            kinds = [0] * (2 * hg) + [1] * (2 * hg)
        else:
            dzs = [h / (2 * hg)] * (2 * hg)
            kinds = [0] * hg + [1] * hg
        mat = []
        for kk in kinds:
            rows = []
            for j in range(len(dy)):
                if kk == 0:                                  # fingers across the wall: material by y, the share
                    row = []                                 # of the half period they are in
                    for i in range(nx):
                        if i < bulk:
                            row.append(0)
                        elif i >= nx - bulk:
                            row.append(1)
                        else:
                            p = shares[min(2 * depth - 1, int(xmid[i - bulk]))]
                            row.append(0 if dist(ym[j], full == 1) < p else 1)
                    rows.append(row)
                else:
                    rows.append(list(mx))
            mat.append(rows)
        bx = list(range(bulk)) + [bulk + b for b in bxb] + [bulk + len(cuts_l) + q for q in range(bulk)]
        by = _bead_runs(dy, ym, shares, full == 1)
        bz = list(kinds)
        return Block(dxs, dy, dzs, mat, axis_order=(1, 2, 0), beads=(bx, by, bz)), (bulk, nx - bulk)
    raise ValueError(kind)


def _bead_runs(sizes: List[float], mids: List[float], shares: Sequence[float], whole: bool) -> List[int]:
    """The bead of each element across the beams: the zones between the shares A's beams take (A's neck half, the
    shoulders, B's neck half; and their mirror images over a whole period), each one bead (stresses are judged
    averaged over a bead)."""
    levels = sorted(set(shares))
    out = []
    for x in mids:
        d = min(x, 2.0 - x) if whole else x
        zone = bisect.bisect_right(levels, d)
        out.append(zone + ((len(levels) + 1) if whole and x > 1.0 else 0))
    return out


def conditions(block: Block, kind: str, load: str, delta: float = 1e-3) -> Tuple[Dict, Tuple[int, int], int]:
    """Grips, mirror planes and the load of a cell: {(node, component): value}, the load face, the load direction.
    A shear's own direction has no mirror planes (the cell is a whole period along it: periodic)."""
    nx, ny, nz = block.n
    fx: Dict[Tuple[Tuple[int, int, int], int], float] = {}
    nax = 2 if kind == "floor" else 0                      # the axis across the interface
    N = (nx, ny, nz)
    ld = nax if load == "pull" else SHEAR_AXIS[load]
    for a in range(3):
        if a in (nax, ld):
            continue
        for side in (0, N[a]):                             # symmetric mirror: no movement across it
            for p in _plane(N, a, side):
                fx[(p, a)] = 0.0
    for p in _plane(N, nax, 0):
        for c in range(3):
            fx[(p, c)] = 0.0
    for p in _plane(N, nax, N[nax]):
        for c in range(3):
            fx[(p, c)] = delta if c == ld else 0.0
    return fx, (nax, 1), ld


def _plane(N, axis, idx):
    rng = [range(N[0] + 1), range(N[1] + 1), range(N[2] + 1)]
    rng[axis] = [idx]
    return [(i, j, k) for i in rng[0] for j in rng[1] for k in rng[2]]


def analyse(kind: str, phi: float, eta: float, depth: int, ratio: float, load: str, bonded: bool,
            ne: int = 2, el_group: int = 2, taper: float = 0.0, shares: Optional[Sequence[float]] = None
            ) -> Dict[str, Any]:
    """Peak stresses per unit average load of one weave shape, material A ``ratio`` times stiffer than B.
    ``taper``: a dovetail (:func:`cell_tapered`): A's share phi - taper on its own side, phi + taper on B's;
    ``shares``: any profile across the band (:func:`cell_profile`, overrides phi and taper)."""
    if kind == "wall_diag":
        ratio_props = [(1000.0, NU_RIGID), (1000.0 / ratio, poisson_soft(ratio))]
        blk, band = cell_diagonal(phi, eta, depth, n_across=DIAG_MESH, full_z=(load == "shear_z"))
        fx, lf, ld = conditions_periodic(blk, load)
        r = solve(blk, ratio_props, fx, bonded=bonded, band=band, load_face=lf, load_dir=ld,
                  periodic=(1, 2) if load == "shear_z" else 1)
        return {"peaks": r["peaks"], "interface": r["interface"], "stiffness": r["traction"] / 1e-3,
                "strain_conc": r["strain_conc"], "iterations": r["iterations"], "dofs": r["dofs"]}
    full = SHEAR_AXIS.get(load)
    if shares is not None:
        blk, band = cell_profile(kind, shares, eta, depth, ne, el_group, full=full)
    elif taper > 0:
        blk, band = cell_tapered(kind, phi - taper, phi + taper, eta, depth, ne, el_group, full=full)
    else:
        blk, band = cell(kind, phi, eta, depth, ne, el_group, full=full)
    fx, lf, ld = conditions(blk, kind, load)
    props = [(1000.0, NU_RIGID), (1000.0 / ratio, poisson_soft(ratio))]
    r = solve(blk, props, fx, bonded=bonded, band=band, load_face=lf, load_dir=ld, periodic=full)
    return {"peaks": r["peaks"], "interface": r["interface"], "stiffness": r["traction"] / 1e-3,
            "strain_conc": r["strain_conc"],
            "iterations": r["iterations"], "dofs": r["dofs"]}


def cell_itil(wa: float, wb: float, va: float, vb: float, hf: float, hc: float, ne: int = 2, bulk: int = 2,
              interlocked: bool = True) -> Tuple[Block, Tuple[int, int]]:
    """The straight ITIL cell at a wall (Kuipers et al., "ITIL", Additive Manufacturing 50, 2022, fig. 3): in one
    layer group fingers across the wall (A's ``wa`` wide, B's ``wb``, ``hf`` high), in the next crossbeams along it
    (``hc`` high), B's ``vb`` wide on A's side of the interface and A's ``va`` on B's (``interlocked``; else A's
    first, as a grid that happens to fall that way, which is a flat joint in that layer). Lengths in any unit.

    Mirror planes cut it to a quarter: Y from the middle of an A finger to the middle of a B finger, Z from the
    middle of a finger layer to the middle of a crossbeam layer. X across the wall: bulk A, the band (va + vb),
    bulk B, each bulk as long as the band."""
    L = va + vb
    first, second = ((vb, 1), (va, 0)) if interlocked else ((va, 0), (vb, 1))
    nb = 2 * ne
    dxs = [L / bulk] * bulk + [first[0] / nb] * nb + [second[0] / nb] * nb + [L / bulk] * bulk
    mx = [0] * bulk + [first[1]] * nb + [second[1]] * nb + [1] * bulk
    bx = list(range(bulk)) + [bulk] * nb + [bulk + 1] * nb + [bulk + 2 + q for q in range(bulk)]
    dy = [wa / 2.0 / ne] * ne + [wb / 2.0 / ne] * ne
    my = [0] * ne + [1] * ne
    by = [0] * ne + [1] * ne
    dzs = [hf / 2.0 / ne] * ne + [hc / 2.0 / ne] * ne
    kinds = [0] * ne + [1] * ne
    nx = len(dxs)
    mat = []
    for kk in kinds:
        rows = []
        for j in range(len(dy)):
            if kk == 0:                                   # fingers: material by y inside the band
                rows.append([0 if i < bulk else 1 if i >= nx - bulk else my[j] for i in range(nx)])
            else:                                         # crossbeams: material by x
                rows.append(list(mx))
        mat.append(rows)
    return Block(dxs, dy, dzs, mat, axis_order=(1, 2, 0), beads=(bx, by, kinds)), (bulk, nx - bulk)


def cell_diagonal(phi: float, eta: float, depth: int, n_across: int = 6, bulk: int = 2, full_z: bool = False
                  ) -> Tuple[Block, Tuple[int, int]]:
    """The weave at a wall with its beams diagonal (45 degrees to the wall, the two layer groups crossing at right
    angles): every beam crosses the wall, as in the diagonal ITIL variant (Kuipers et al. 2022, fig. 4). Units as
    :func:`cell`: half the beam period across the beams is 1, A's beams 2 phi wide. X across the wall (normal),
    the band 2 depth long (as the straight wall's); Y along it, one whole period (2 sqrt 2 along the wall: periodic,
    solve with ``periodic=1``); Z from the middle of one layer group to the middle of the next (mirror planes), or
    with ``full_z`` (a shear up the wall) both groups whole, periodic in Z too (``periodic=(1, 2)``).

    The mesh is square in X and Y (``n_across`` elements across a period of the beams), each element of the material
    at its middle: the same staircase the voxel weave prints. Beads: each beam's stretch of half a period along X."""
    P = 2.0 * math.sqrt(2.0)                     # the period along the wall
    ny = 2 * n_across
    e = P / ny
    band = 2.0 * depth
    nb = max(2, int(round(band / e)))
    dx_b = band / nb
    dxs = [1.0 / bulk] * bulk + [dx_b] * nb + [1.0 / bulk] * bulk
    dys = [e] * ny
    h = eta * 2.0
    groups = [0, 0, 1, 1] if full_z else [0, 1]
    dzs = [h / 2.0] * len(groups)
    xs = []
    acc = 0.0
    for v in dxs:
        xs.append(acc + 0.5 * v)
        acc += v
    x0 = 1.0                                     # where the band starts (after the bulk)
    mat = []
    info: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}
    for kz, k in enumerate(groups):
        rows = []
        for j in range(ny):
            y = (j + 0.5) * e
            row = []
            for i in range(len(dxs)):
                x = xs[i] - x0
                if i < bulk:
                    m = 0
                    stripe = -1
                elif i >= len(dxs) - bulk:
                    m = 1
                    stripe = -2
                else:
                    u = (x + y) / math.sqrt(2.0) if k == 0 else (x - y) / math.sqrt(2.0)
                    r = u % 2.0
                    m = 0 if r < 2.0 * phi else 1
                    stripe = int(math.floor(u / 2.0)) * 2 + m
                row.append(m)
                info[(i, j, kz)] = (stripe, int(math.floor(x / 0.5)) if 0 <= x < band else i, k)
            rows.append(row)
        mat.append(rows)
    return Block(dxs, dys, dzs, mat, axis_order=(1, 2, 0), bead_fn=lambda el: info[el]), (bulk, len(dxs) - bulk)


def conditions_periodic(block: Block, load: str, delta: float = 1e-3) -> Tuple[Dict, Tuple[int, int], int]:
    """Grips and the load of a wall cell that is one whole period along Y (periodic) with mirror planes in Z: the
    grips hold X faces; ``load`` pull (X), shear_y (along the wall) or shear_z (up the wall)."""
    nx, ny, nz = block.n
    N = (nx, ny, nz)
    fx: Dict[Tuple[Tuple[int, int, int], int], float] = {}
    ld = {"pull": 0, "shear_y": 1, "shear_z": 2}[load]
    if ld != 2:                                          # mirror planes in Z (none for a shear up the wall)
        for side in (0, nz):
            for p in _plane(N, 2, side):
                fx[(p, 2)] = 0.0
    for p in _plane(N, 0, 0):
        for c in range(3):
            fx[(p, c)] = 0.0
    for p in _plane(N, 0, nx):
        for c in range(3):
            fx[(p, c)] = delta if c == ld else 0.0
    return fx, (0, 1), ld
