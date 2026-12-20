"""Choosing the weave between two printed materials (E5 F5.7): the beam widths of each material, the layer-group
height and the depth that make the interface strongest, for the materials, the nozzle and the room there is.

The mechanics come from the design charts (:mod:`pcbtestkit.interlock_charts`, computed offline by
``tools/interlock_charts.py`` with the finite-element model of :mod:`pcbtestkit.interlock_fe`): for every weave
shape, the peak stress in each material and on the bond per unit load, for five loads (pulled off and pushed along
a floor; pulled off, pushed up and pushed along a wall), with the bond intact and with it broken. Here the
strengths of the actual pair are applied:

- along the beads: the material's ``tensile_mpa``; across the layers: ``interlayer_ratio`` times that; shear: the
  same over sqrt(3) (von Mises);
- an elastomer counts as failed at ``SOFT_STRAIN`` (30 %) strain: beyond that it squeezes out from under the beams
  and a linear model no longer describes it;
- the bond between the two: ``BOND_FACTOR`` (good 0.7, fair 0.35, poor 0) times the weaker interlayer strength:
  a pair that bonds poorly is held by the weave's shape alone.

A weave's strength under a load is the higher of: the load at which the first bead (or the bond) fails with the bond
intact, and the load the weave carries with the bond broken (it then holds by shape alone); its strength is its
weakest load, against the plain contact (a flat interface: the bond, nothing once that breaks). Two aims count: the
strength with the bond as rated, and the strength by shape alone (what still holds if the bond is weaker than its
rating, the roughest number here, or lets go). Every candidate the printer can make (beams of 2 nozzle widths and up,
1 to 4 layers per group, 1 to 3 deep) gets both; its score is the smaller of its two fractions of the best any
candidate reaches, so the chosen weave is never far behind the best in either (and one that comes apart without its
bond cannot win). Where the bodies are too thin for the full depth, the depth that fits is what is scored. The best
that fits the geometry is built (:func:`pcbtestkit.interlock.weave`).

These are first-failure estimates from a linear model on a typical strength per material, good for comparing
weaves and pairs; calibrate them with the interlock pull coupon (``pcbtestkit jig coupons --kinds interlock``).
"""
from __future__ import annotations

import bisect
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

SOFT_STRAIN = 0.3
SHEAR = 1.0 / math.sqrt(3.0)
BOND_FACTOR = {"good": 0.7, "fair": 0.35, "poor": 0.0}
INTERLAYER_DEFAULT = {"rigid": 0.55, "flexible": 0.8, "elastomer_cast": 1.0, "sheet": 1.0}
LOADS = (("floor", "pull"), ("floor", "shear"), ("wall", "pull"), ("wall", "shear_z"), ("wall", "shear_y"))
LOAD_TEXT = {"floor.pull": "pulled off a floor", "floor.shear": "pushed along a floor",
             "wall.pull": "pulled off a wall", "wall.shear_z": "pushed up or down a wall",
             "wall.shear_y": "pushed along a wall"}
COMP_TEXT = {"in_plane": "along its beads", "across_layers": "across its layers", "layer_shear": "in shear between "
             "its layers", "in_plane_shear": "in shear along its layers"}
# what the jig asks of every interface: all five loads count (a board pressed in and pulled out drags a liner along
# its floor and walls and pulls it off them)
MAX_LAYERS = 4
MAX_DEPTH = 3
MAX_TAPER = 0.25   # a dovetail's shoulder over its period, at most (the charts' range)
# A dovetail holds by the stiffness of its head: a flexible material squeezes it through its neck (Kuipers et al.,
# "ITIL", Additive Manufacturing 50, 2022: dovetails tested well below the interlaced lattice). The linear model
# cannot see that, so dovetails are offered only between materials this close in stiffness.
DOVETAIL_MAX_RATIO = 8.0
# A stiff-to-flexible joint is tougher the longer its transition: interleaving PETG and TPU over 2 mm took the
# strain far better than over 1 mm (Frenkel, Ginsbury, Sharabi, Biomimetics 7(4):170, 2022), and longer graded
# transitions moved failure away from the interface (Saldivar et al., Nat. Commun. 14:7919, 2023). The first-
# failure model here cannot see toughness, so between such materials a weave reaching this far across (both sides
# together) goes first whenever one scores within FLEX_SCORE of the best.
FLEX_TRANSITION_MM = 2.0
FLEX_SCORE = 0.9


def upper_bound(a: Dict[str, Any], b: Dict[str, Any]) -> float:
    """The most any interlock between ``a`` and ``b`` can carry, MPa: each material's share of the section in
    proportion to the other's strength, so both fail together, 1 / (1/sa + 1/sb) (ITIL, eq. 1); with the strengths
    the model fails each material at (a flexible one at the strain it is rated to)."""
    sa, sb = strengths(a)["in_plane"], strengths(b)["in_plane"]
    return 1.0 / (1.0 / sa + 1.0 / sb)
LOCK = 0.01        # a debonded weave this much less stiff than bonded holds nothing by its shape (it comes apart)

_CH: Dict[str, Any] = {}


def charts() -> Dict[str, Any]:
    if not _CH:
        from .interlock_charts import CHARTS
        _CH.update(CHARTS)
        _CH["_dims"] = [len(CHARTS["axes"][k]) for k in ("phi", "eta", "depth", "ratio")]
    return _CH


def _row(tab: List[List[float]], phi: float, eta: float, depth: int, ratio: float) -> List[float]:
    C = charts()
    ax = C["axes"]
    n_p, n_e, n_d, n_r = C["_dims"]
    ip, tp = _locate(ax["phi"], phi, False)
    ie, te = _locate(ax["eta"], eta, True)
    ir, tr = _locate(ax["ratio"], max(1.0, ratio), True)
    d = min(max(int(depth), ax["depth"][0]), ax["depth"][-1])
    idd = ax["depth"].index(d)
    out = [0.0] * len(C["fields"])
    for dp, wp in ((0, 1 - tp), (1, tp)):
        for de, we in ((0, 1 - te), (1, te)):
            for dr, wr in ((0, 1 - tr), (1, tr)):
                w = wp * we * wr
                if w <= 0:
                    continue
                row = tab[(((ip + dp) * n_e + ie + de) * n_d + idd) * n_r + ir + dr]
                for f in range(len(out)):
                    out[f] += w * row[f]
    return out


def strengths(mat: Dict[str, Any]) -> Dict[str, float]:
    """The stress (MPa) a bead of ``mat`` takes in each component, in the print frame."""
    st = float(mat.get("tensile_mpa") or 30.0)
    r = float(mat.get("interlayer_ratio") or INTERLAYER_DEFAULT.get(mat.get("kind", "rigid"), 0.55))
    out = {"in_plane": st, "across_layers": r * st, "layer_shear": SHEAR * r * st, "in_plane_shear": SHEAR * st}
    if mat.get("kind") in ("flexible", "elastomer_cast"):
        cap = float(mat.get("modulus_mpa") or 10.0) * SOFT_STRAIN
        out = {k: min(v, cap * (SHEAR if "shear" in k else 1.0)) for k, v in out.items()}
    return out


def bond_strength(a: Dict[str, Any], b: Dict[str, Any], bond: str) -> float:
    """The tensile strength (MPa) of the bond between two printed materials."""
    za = float(a.get("tensile_mpa") or 30.0) * float(a.get("interlayer_ratio") or
                                                       INTERLAYER_DEFAULT.get(a.get("kind", "rigid"), 0.55))
    zb = float(b.get("tensile_mpa") or 30.0) * float(b.get("interlayer_ratio") or
                                                       INTERLAYER_DEFAULT.get(b.get("kind", "rigid"), 0.55))
    return BOND_FACTOR.get(bond, 0.0) * min(za, zb)


def _locate(axis: Sequence[float], x: float, log: bool) -> Tuple[int, float]:
    x = min(max(x, axis[0]), axis[-1])
    i = max(0, min(len(axis) - 2, bisect.bisect_right(axis, x) - 1))
    a, b = axis[i], axis[i + 1]
    if log:
        t = (math.log(x) - math.log(a)) / (math.log(b) - math.log(a))
    else:
        t = (x - a) / (b - a)
    return i, min(1.0, max(0.0, t))


def lookup(case: str, phi: float, eta: float, depth: int, ratio: float, taper: float = 0.0) -> List[float]:
    """The chart entry of a shape (interpolated: linear in phi and the taper, on a log scale in eta and the
    stiffness ratio). ``taper``: a dovetail's shoulder over its period (the wall charts have it; 0 elsewhere)."""
    C = charts()
    if case not in C["charts"]:
        # the diagonal wall's debonded shear up the wall is the straight wall's (tools/interlock_charts.py)
        case = case.replace("wall_diag.", "wall.")
    base = _row(C["charts"][case], phi, eta, depth, ratio)
    tap = (C.get("taper") or {}).get(case)
    if taper <= 1e-9 or not tap:
        return base
    axis = [0.0] + list(C["axes"]["taper"])
    it, tt = _locate(axis, min(taper, axis[-1]), False)
    rows = [base if it + q == 0 else _row(tap[it + q - 1], phi, eta, depth, ratio) for q in (0, 1)]
    return [(1 - tt) * u + tt * v for u, v in zip(rows[0], rows[1])]


def _worst(row: List[float], SA: Dict[str, float], SB: Dict[str, float], bond: Optional[float],
           names: Tuple[str, str]) -> Tuple[float, str]:
    """The largest stress over strength of a chart row, and what it is."""
    C = charts()
    worst, what = 0.0, ""
    for f, v in zip(C["fields"], row):
        if "." not in f:
            continue
        side, comp = f.split(".")
        if side == "bond":
            if bond is None:
                continue
            s = bond if comp == "tension" else SHEAR * bond
            if s <= 0:
                return float("inf"), "the bond"
            u = v / s
            label = "the bond"
        else:
            S = SA if side == "A" else SB
            u = v / S[comp] if S[comp] > 0 else float("inf")
            label = "%s %s" % (names[0 if side == "A" else 1], COMP_TEXT[comp])
        if u > worst:
            worst, what = u, label
    return worst, what


def capacity(stiff: Dict[str, Any], soft: Dict[str, Any], bond: str, phi: float, eta: float, depth: int,
             kind: str, load: str, taper: float = 0.0) -> Dict[str, Any]:
    """The average stress (MPa) a weave carries under one load: ``stiff`` is the stiffer material, ``phi`` its share
    of the beams (the mean of its neck and head on a dovetail), ``taper`` the dovetail's shoulder over the period
    (beams across a wall only). Returns {"mpa", "bonded", "debonded", "governs"}."""
    ratio = float(stiff.get("modulus_mpa") or 1000.0) / max(0.01, float(soft.get("modulus_mpa") or 1000.0))
    SA, SB = strengths(stiff), strengths(soft)
    names = (stiff.get("name", stiff.get("id", "A")), soft.get("name", soft.get("id", "B")))
    bs = bond_strength(stiff, soft, bond)
    out: Dict[str, Any] = {}
    rows = {b: lookup("%s.%s.%s" % (kind, load, b), phi, eta, depth, ratio, taper if kind == "wall" else 0.0)
            for b in ("bonded", "debonded")}
    si = charts()["fields"].index("stiffness")
    for b in ("bonded", "debonded"):
        row = rows[b]
        if b == "debonded" and row[si] < LOCK * rows["bonded"][si]:
            out[b] = (0.0, "nothing: it comes apart once the bond breaks")
            continue
        w, what = _worst(row, SA, SB, bs if b == "bonded" else None, names)
        out[b] = (0.0 if w == float("inf") else 1.0 / w if w > 0 else float("inf"), what)
    if out["bonded"][0] >= out["debonded"][0]:
        mpa, gov = out["bonded"][0], "%s (bond intact)" % out["bonded"][1]
    else:
        mpa, gov = out["debonded"][0], "%s (held by shape)" % out["debonded"][1]
    return {"mpa": mpa, "bonded": out["bonded"][0], "debonded": out["debonded"][0], "governs": gov}


def plain(a: Dict[str, Any], b: Dict[str, Any], bond: str, kind: str, load: str) -> float:
    """A flat interface (no weave) under one load: the bond, or the weaker material, whichever goes first."""
    bs = bond_strength(a, b, bond)
    Sa, Sb = strengths(a), strengths(b)
    comp = {"floor.pull": "across_layers", "floor.shear": "layer_shear", "wall.pull": "in_plane",
            "wall.shear_z": "layer_shear", "wall.shear_y": "in_plane_shear"}["%s.%s" % (kind, load)]
    return min(bs * (SHEAR if "shear" in load else 1.0), Sa[comp], Sb[comp])


def design(a: Dict[str, Any], b: Dict[str, Any], bond: str, res: float, layer_mm: float, w_min: int,
           room: Optional[Dict[str, float]] = None, pins: Optional[Dict[str, Any]] = None,
           q: int = 100, f_min: Any = None, orient: Optional[bool] = None) -> Dict[str, Any]:
    """Every weave between ``a`` and ``b`` the printer can make, scored and ranked (best first). ``w_min``: the
    narrowest beam in cells (two lines of the nozzle that prints it, or the calibrated beam; a pair: a's and b's,
    as each material may print with its own nozzle); ``room``: {"floor", "wall"} the depth (mm)
    each side of the interface has for the band (None: as much as needed) and "strip", how wide the interface is
    across (mm; a beam crossing a strip narrower than itself is too short to hold, so no beam is wider than the
    strip, down to ``w_min``); ``pins``: fixed ``w`` (both widths),
    ``layers`` or ``depth``; ``f_min``: one line of each nozzle in cells (a pair, or one for both): a dovetail's
    shoulder is at least that (a printed inside corner is rounded by about half a line: a smaller step would not
    hold), no dovetails when None; ``orient``: the beams diagonal (True) or straight (False), None: both are tried,
    each scored with its own wall cell (diagonal beams cross every wall; straight ones cross a wall in every other
    group and lie along it in the rest). Returns {"candidates": [...], "plain": {load: MPa}, "plain_min"}; a candidate
    is {"wa", "wb", "s" (the dovetail's shoulder, cells; 0: straight beams), "layers", "hz", "depth", "loads":
    {load: MPa}, "min", "governs", "held" (the weakest load once the bond has broken: what holds by shape alone),
    "gain", "depth_fits"}."""
    pins = pins or {}
    ea, eb = float(a.get("modulus_mpa") or 1000.0), float(b.get("modulus_mpa") or 1000.0)
    a_stiff = ea >= eb
    stiff, soft = (a, b) if a_stiff else (b, a)
    wa_min, wb_min = (int(w_min[0]), int(w_min[1])) if isinstance(w_min, (tuple, list)) else (int(w_min),) * 2

    def span(lo):
        if pins.get("w"):
            return [max(int(pins["w"]), lo)]            # pinned, but never below what the printer prints
        ws = list(range(lo, 2 * lo + 1))
        if room and room.get("strip"):
            ws = [w for w in ws if w * res <= room["strip"] + 1e-9] or [lo]
        return ws
    widths_a, widths_b = span(wa_min), span(wb_min)
    if f_min is None:
        s_min = 0
    else:
        s_min = max(int(f_min[0]), int(f_min[1])) if isinstance(f_min, (tuple, list)) else int(f_min)

    def shoulders(wa: int, wb: int) -> List[int]:
        out = [0]
        if s_min > 0 and not pins.get("w") and max(ea, eb) / max(0.01, min(ea, eb)) <= DOVETAIL_MAX_RATIO:
            sm = s_min
            while sm <= MAX_TAPER * (wa + wb + 2 * sm) + 1e-9:
                out.append(sm)
                sm += 1
        return out
    layers = [int(pins["layers"])] if pins.get("layers") else list(range(1, MAX_LAYERS + 1))
    depths = [int(pins["depth"])] if pins.get("depth") else list(range(1, MAX_DEPTH + 1))
    pl = {"%s.%s" % kl: plain(a, b, bond, *kl) for kl in LOADS}
    pmin = min(pl.values())
    memo: Dict[Tuple, Dict[str, Any]] = {}
    cands = []
    orients = [False, True] if orient is None else [bool(orient)]
    combos = [(wa, wb, sh, dg) for dg in orients for wa in widths_a for wb in widths_b
              for sh in (shoulders(wa, wb) if not dg else [0])]
    for wa, wb, sh, dg in combos:
            per = (wa + wb + 2 * sh) * res
            phi = ((wa if a_stiff else wb) + sh) / float(wa + wb + 2 * sh)
            tau = sh / float(wa + wb + 2 * sh)
            for nl in layers:
                hmm = nl * layer_mm
                eta = hmm / per
                for d in depths:
                    fits = {"floor": d, "wall": d}
                    if room is not None:
                        fits["floor"] = min(d, int(math.floor(room.get("floor", 1e9) / hmm + 1e-9)))
                        fits["wall"] = min(d, int(math.floor(room.get("wall", 1e9) / (0.5 * per) + 1e-9)))
                    loads = {}
                    gov, worst, held = "", float("inf"), float("inf")
                    for kind, load in LOADS:
                        key = "%s.%s" % (kind, load)
                        if fits[kind] < 1:
                            c = {"mpa": pl[key], "debonded": 0.0, "governs": "plain contact (no room for beams)"}
                        else:
                            tk = tau if kind == "wall" else 0.0
                            ck = "wall_diag" if dg and kind == "wall" else kind
                            mk = (round(phi, 4), round(eta, 4), fits[kind], ck, load, round(tk, 4))
                            c = memo.get(mk)
                            if c is None:
                                c = memo[mk] = capacity(stiff, soft, bond, phi, eta, fits[kind], ck, load, tk)
                        loads[key] = round(c["mpa"], 2)
                        held = min(held, c["debonded"])
                        if c["mpa"] < worst:
                            worst, gov = c["mpa"], "%s: %s" % (LOAD_TEXT[key], c["governs"])
                    cands.append({"wa": wa, "wb": wb, "s": sh, "diagonal": dg, "layers": nl,
                                  "hz": int(round(hmm * q)), "depth": d,
                                  "loads": loads, "min": round(worst, 3), "governs": gov,
                                  "held": round(held, 3),
                                  "gain": round(worst / pmin, 2) if pmin > 0 else None,
                                  "depth_fits": fits, "beam_mm": [round(wa * res, 3), round(wb * res, 3)],
                                  "shoulder_mm": round(sh * res, 3), "group_mm": round(hmm, 3),
                                  "transition_mm": round(max(fits["wall"] * per, 2 * fits["floor"] * hmm), 3)})
    # two aims, both counted: strong with the bond as rated (``min``), and strong by shape alone should the bond
    # be weaker than rated or let go (``held``; the bond ratings are the roughest data here). A weave's score is the
    # smaller of its two fractions of the best any weave reaches (max-min: never far behind the best in either);
    # among equals (within 2 %) the stronger with the bond, load by load from the weakest, then the smaller band,
    # then the narrower beams
    best_min = max([c["min"] for c in cands] or [0.0])
    best_held = max([c["held"] for c in cands] or [0.0])
    for c in cands:
        c["score"] = round(min(c["min"] / best_min if best_min > 0 else 1.0,
                               c["held"] / best_held if best_held > 0 else 1.0), 4)

    def step(v):
        return -int(math.floor(math.log(v) / math.log(1.02))) if v > 0 else 10 ** 6       # nothing: last
    # with the bond: weakest load first, then the next weakest (leximin: where every weave that fits fails one
    # load, the others still decide)
    flexible = max(ea, eb) / max(0.01, min(ea, eb)) > DOVETAIL_MAX_RATIO
    long_ok = flexible and any(c["transition_mm"] >= FLEX_TRANSITION_MM - 1e-9 and c["score"] >= FLEX_SCORE
                               for c in cands)
    for c in cands:
        c["long"] = bool(long_ok and c["transition_mm"] >= FLEX_TRANSITION_MM - 1e-9 and c["score"] >= FLEX_SCORE)
    cands.sort(key=lambda c: (not c["long"], step(c["score"]), [step(v) for v in sorted(c["loads"].values())],
                              step(c["held"]),
                              c["depth"] * c["layers"], c["wa"] + c["wb"] + 2 * c["s"], c["s"], c["layers"]))
    return {"candidates": cands, "plain": {k: round(v, 2) for k, v in pl.items()}, "plain_min": round(pmin, 3),
            "best_mpa": round(best_min, 3), "best_held_mpa": round(best_held, 3),
            "stiffer": stiff.get("id"), "bond": bond, "bond_mpa": round(bond_strength(a, b, bond), 2),
            "upper_mpa": round(upper_bound(a, b), 2), "flexible": flexible}


def distinct(cands: List[Dict[str, Any]], n: int) -> List[Dict[str, Any]]:
    """The best ``n`` candidates with different footprints (a later one that is no smaller in every way than an
    earlier one cannot fit where that one did not)."""
    out: List[Dict[str, Any]] = []
    for c in cands:
        if any(o.get("diagonal") == c.get("diagonal") and o["wa"] <= c["wa"] and o["wb"] <= c["wb"] and
               o.get("s", 0) <= c.get("s", 0) and
               o["depth"] <= c["depth"] and o["layers"] <= c["layers"] for o in out):
            continue
        out.append(c)
        if len(out) >= n:
            break
    return out


def verify(a: Dict[str, Any], b: Dict[str, Any], bond: str, cand: Dict[str, Any], res: float) -> Dict[str, Any]:
    """Load a chosen weave to failure (:func:`interlock_nl.progressive`): pulled off its floor and off its wall, with
    the bond as rated and without it. Per case the first failure, the ultimate strength, what holds by shape alone
    once every bond face has gone (MPa) and the work to pull it apart (kJ/m2, per area of the interface). Kept in
    the cache on disk."""
    from . import interlock_fe as FE
    from . import interlock_nl as NL
    ea, eb = float(a.get("modulus_mpa") or 1000.0), float(b.get("modulus_mpa") or 1000.0)
    stiff, soft = (a, b) if ea >= eb else (b, a)
    ratio = max(ea, eb) / max(0.01, min(ea, eb))
    props = [(max(ea, eb), FE.NU_RIGID), (min(ea, eb), FE.poisson_soft(ratio))]
    sts = [strengths(stiff), strengths(soft)]
    bs = bond_strength(a, b, bond)
    wa, wb, sh = cand["wa"], cand["wb"], cand.get("s", 0)
    per = (wa + wb + 2 * sh) * res
    phi = ((wa if ea >= eb else wb) + sh) / float(wa + wb + 2 * sh)
    tau = sh / float(wa + wb + 2 * sh)
    eta = cand["group_mm"] / per
    fits = cand.get("depth_fits") or {"floor": cand["depth"], "wall": cand["depth"]}
    out: Dict[str, Any] = {}
    for kind in ("floor", "wall"):
        d = fits.get(kind, 0)
        if d < 1:
            continue
        if kind == "wall" and cand.get("diagonal"):
            ck, shares = "wall_diag", [phi]
        else:
            ck = kind
            shares = FE.profile_shares(phi, d, "dovetail" if (tau > 0 and kind == "wall") else "plain", tau)
        for bonded in (True, False):
            args = {"kind": ck, "shares": [round(x, 6) for x in shares], "eta": round(eta, 6), "depth": d,
                    "props": props, "strengths": sts, "bond": round(bs, 6), "bonded": bonded}
            r = NL.cached("progressive", args, lambda: NL.progressive(
                ck, shares, eta, d, props, sts, bs, bonded=bonded))
            half = per / 2.0
            out["%s.pull.%s" % (kind, "bonded" if bonded else "debonded")] = {
                "first_mpa": round(r["first"], 2), "ultimate_mpa": round(r["ultimate"], 2),
                "held_mpa": round(r["held"], 2), "work_kj_m2": round(r["work"] * half, 4),
                "failed": r["events"][:3]}
    return out


def verified_score(v: Dict[str, Any]) -> float:
    """One number for a weave loaded to failure (:func:`verify`): the smaller of its weakest ultimate strength with
    the bond and its weakest by shape alone, each over 1 MPa (max-min, as :func:`design` ranks)."""
    bonded = [x["ultimate_mpa"] for k, x in v.items() if k.endswith(".bonded")]
    shape = [x["ultimate_mpa"] for k, x in v.items() if k.endswith(".debonded")]
    if not bonded:
        return 0.0
    return min(min(bonded), min(shape) if shape else 0.0)
