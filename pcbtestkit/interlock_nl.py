"""What a weave carries past its first crack: progressive failure of one repeating cell (:mod:`interlock_fe`).

The linear model (:mod:`pcbtestkit.interlock_fe`) gives the load at which the first bead or bond face fails. A weave
goes on holding after that (ITIL, Kuipers et al. 2022: a lattice still carries load once a cross beam has sheared),
so its ultimate strength and the work it takes to pull it apart are what tests measure. They are found here by a
sequentially linear analysis (Rots & Invernizzi, "Regularized sequentially linear saw-tooth softening model", Int.
J. Numer. Anal. Meth. Geomech. 28, 2004): solve the cell for a unit grip movement, scale the load to the bead or bond
face nearest its strength, weaken that bead one tooth of a saw-tooth softening law (or let that bond face go, after
which it only touches), and solve again, until the cell has come apart. Every step is a linear solve, so it always
converges; the envelope of the scaled loads is the load-displacement curve.

Unlike the charts this depends on the materials (their strengths against each other), so it runs per pair; the
results are kept in a cache on disk (:func:`cached`).

Standard library only.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import interlock_fe as FE

# the saw-tooth softening of a bead: (stiffness factor, strength factor) per tooth, then it is gone (a printed bead
# breaks nearly brittle across its lines; the teeth stand for the lines of a bead that do not all break at once)
TEETH = [(1.0, 1.0), (0.3, 0.6), (0.08, 0.35)]
GONE = 1e-4
SHEAR = 1.0 / math.sqrt(3.0)          # shear strength over tensile strength (von Mises), as interlock_opt
MAX_EVENTS = 400
LOCK = 0.01                           # without the bond, less than this share of the bonded stiffness:
                                      # held only by the solver's open springs, a mechanism
VERSION = 1


def _components(s6: Sequence[float]) -> Dict[str, float]:
    return {"in_plane": max(s6[0], s6[1]), "across_layers": s6[2], "layer_shear": math.hypot(s6[3], s6[4]),
            "in_plane_shear": abs(s6[5])}


def progressive(kind: str, shares: Sequence[float], eta: float, depth: int, props: Sequence[Tuple[float, float]],
                strengths: Sequence[Dict[str, float]], bond_mpa: float, load: str = "pull", bonded: bool = True,
                ne: int = 2, el_group: int = 2, max_events: int = MAX_EVENTS) -> Dict[str, Any]:
    """Load a cell (A's share per half period ``shares``, :func:`interlock_fe.cell_profile`) until it comes apart.
    ``props``: (E, nu) of A and B; ``strengths``: their strengths per component (MPa, as
    :func:`interlock_opt.strengths`); ``bond_mpa``: the bond's tensile strength (0 or ``bonded=False``: no bond).
    Returns the curve (grip movement in half periods, average stress in MPa), the first failure, the ultimate
    strength, the strength held by shape alone once every bond face has gone, the work to failure per unit area
    (MPa x half periods) and what failed, in order."""
    full = FE.SHEAR_AXIS.get(load)
    periodic: Any = full
    if kind == "itil":                    # shares: (wa, wb, va, vb, hf, hc) of :func:`interlock_fe.cell_itil`
        if full is not None:
            raise ValueError("the ITIL cell is for pull")
        blk, _band = FE.cell_itil(*shares, ne=ne)
        fx, lf, ld = FE.conditions(blk, "wall", load)
    elif kind == "wall_diag":             # shares: (phi,)
        blk, _band = FE.cell_diagonal(shares[0], eta, depth, n_across=FE.DIAG_MESH, full_z=(load == "shear_z"))
        fx, lf, ld = FE.conditions_periodic(blk, load)
        periodic = (1, 2) if load == "shear_z" else 1
    else:
        blk, _band = FE.cell_profile(kind, shares, eta, depth, ne, el_group, full=full)
        fx, lf, ld = FE.conditions(blk, kind, load)
    delta = max(abs(v) for v in fx.values())
    # every bonded face group, from a solve with all of them tied
    r0 = FE.solve(blk, props, fx, ties=set(), load_face=lf, load_dir=ld, periodic=periodic)
    ties = set()
    if bonded and bond_mpa > 0:
        rb = FE.solve(blk, props, fx, bonded=True, load_face=lf, load_dir=ld, periodic=periodic)
        ties = set(rb["bond_groups"])
        r0 = FE.solve(blk, props, fx, ties=set(ties), load_face=lf, load_dir=ld, periodic=periodic)
    # a cell that holds only by the solver's open springs is a mechanism: it slides apart (as the charts' LOCK)
    length = blk.x[lf[0]][-1]
    if not ties:
        rb = FE.solve(blk, props, fx, bonded=True, load_face=lf, load_dir=ld, periodic=periodic)
    if not ties and r0["traction"] < LOCK * rb["traction"]:
        return {"first": 0.0, "ultimate": 0.0, "held": 0.0, "work": 0.0, "curve": [(0.0, 0.0), (delta * 50, 0.0)],
                "events": ["slides apart"], "stiffness": r0["traction"] / delta, "length": length}
    teeth: Dict[Tuple[int, int, int, int], int] = {}
    curve: List[Tuple[float, float]] = [(0.0, 0.0)]
    events: List[str] = []
    k0 = r0["traction"]
    first = None
    held = 0.0
    r = r0
    for _ in range(max_events):
        if r["traction"] < 0.01 * k0:
            break
        # the most loaded bead or bond face
        cands: List[Tuple[float, Any]] = []
        for key, s6 in r["beads"].items():
            t = teeth.get(key, 0)
            if t >= len(TEETH):
                continue
            S = strengths[key[3]]
            f = TEETH[t][1]
            c = _components(s6)
            u = max(c[k] / (S[k] * f) if S[k] > 0 else float("inf") for k in c)
            cands.append((u, ("bead", key)))
        for g, (tn, ts) in r["bond_groups"].items():
            if g in ties:
                u = max(tn / bond_mpa if tn > 0 else 0.0, ts / (SHEAR * bond_mpa))
                cands.append((u, ("bond", g)))
        if not cands:
            break
        umax = max(c[0] for c in cands)
        if umax <= 0:
            break
        lam = 1.0 / umax
        t_ev = lam * r["traction"]
        curve.append((lam * delta, t_ev))
        if first is None:
            first = t_ev
        if not ties:
            held = max(held, t_ev)
        for u, (what, key) in cands:
            if u < 0.999 * umax:
                continue
            if what == "bond":
                ties.discard(key)
                events.append("bond")
            else:
                teeth[key] = teeth.get(key, 0) + 1
                events.append("AB"[key[3]] + (" breaks" if teeth[key] >= len(TEETH) else " cracks"))
        scale = {k: (TEETH[t][0] if t < len(TEETH) else GONE) for k, t in teeth.items()}
        r = FE.solve(blk, props, fx, ties=set(ties), scale=scale, load_face=lf, load_dir=ld, periodic=periodic)
        if len(curve) > 6 and max(c[1] for c in curve[-5:]) < 0.05 * max(c[1] for c in curve):
            break
    ult = max(c[1] for c in curve)
    work = 0.0
    seen = 0.0
    prev = curve[0]
    for pt in curve[1:]:
        if pt[0] > seen:                 # the envelope: a snap back (the grip moving back) adds no work
            work += 0.5 * (pt[1] + prev[1]) * (pt[0] - seen)
            seen = pt[0]
        prev = pt
    return {"first": first or 0.0, "ultimate": ult, "held": held, "work": work, "curve": curve,
            "events": events, "stiffness": k0 / delta, "length": blk.x[lf[0]][-1]}


# --------------------------------------------------------------------------------------------------------------- #
# A cache on disk: the analyses take seconds to minutes, the same pair and shape come back in every build
# --------------------------------------------------------------------------------------------------------------- #
def _cache_dir() -> str:
    base = os.environ.get("PCBTESTKIT_CACHE") or os.path.join(os.path.expanduser("~"), ".pcbtestkit", "cache")
    return os.path.join(base, "interlock_nl")


def cached(fn_name: str, args: Dict[str, Any], compute) -> Dict[str, Any]:
    """``compute()`` once per distinct ``args`` (and model version), then from the cache on disk."""
    key = hashlib.sha256(json.dumps([VERSION, fn_name, args], sort_keys=True).encode()).hexdigest()[:24]
    path = os.path.join(_cache_dir(), key + ".json")
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        pass
    out = compute()
    try:
        os.makedirs(_cache_dir(), exist_ok=True)
        tmp = path + ".%d.tmp" % os.getpid()
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(out, fh)
        os.replace(tmp, path)
    except OSError:
        pass
    return out
