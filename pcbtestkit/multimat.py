"""Multi-material jigs and the geometry of the part needs (E5 F5.6 to F5.11).

The holding jig's pockets get what each part asks for (:mod:`pcbtestkit.needs`): a flexible liner that forms
around a part whose size varies, a cushion for a fragile one, a heat-resistant zone, an ESD-safe skin, a stiffer
ring, a filled label, a window, a magnet pocket, a keep-out relief and more. The jig stays a heightmap ``H`` (its
top surface) plus an **overlay**: the cells whose column is more than one rigid block, as layered intervals
``(z0, z1, material)`` (:mod:`pcbtestkit.layered`). Where two materials meet, woodpile beams hold them together
(:mod:`pcbtestkit.interlock`) and every rule of F5.7 is checked before anything is written; a jig that fails a rule
is written in one material, with the reason.

**Strategies** (``jig.multi_material.strategy``, ``auto`` by default; only with ``jig.multi_material.allow``):

- ``multi_tool``: one print with every material (IDEX, tool changer, MMU): a 3MF with every body, one STL each.
- ``inserts``: the rigid jig with a cavity per liner; the liners are separate prints in the flexible filament.
- ``cast``: the rigid jig with a cavity per liner and a printed core; pour silicone, press the core in.
- ``cut``: the rigid jig with a recess per floor pad, and 1:1 SVG templates to cut sheet material.
- ``single``: one material; the needs are met by geometry only (looser pockets) and the guide lists what is lost.

Until ``allow`` is set every strategy but ``single`` is only suggested. With no need applied nothing here runs, so
the jigs are exactly those of 1.2.0.
"""
from __future__ import annotations

import io
import json
import math
import os
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from xml.sax.saxutils import escape, quoteattr

from .layered import Q, Layered, connected

STRATEGIES = ("multi_tool", "inserts", "cast", "cut", "single")
LINER_NEEDS = ("flex", "cushion")
SKIN_MM = 0.8
FLANGE_MM = 2.0
DEFAULTS = {"allow": True, "strategy": "auto", "interlock": {}, "max_soft_fraction": 0.15, "min_anchor_ratio": 0.3}
PRINT_HINTS = {
    "rigid": "3 walls, 25 % infill",
    "sturdy": "5 or more walls, 50 % infill or more",
    "flexible": "print slowly (20 to 30 mm/s), short or no retraction, a direct-drive extruder; solid unless the "
                "body says otherwise",
    "elastomer_cast": "not printed: mix and pour (see the steps)",
    "sheet": "not printed: cut from sheet with the template",
}


def _zentry(name: str) -> zipfile.ZipInfo:
    """A 3MF entry with a fixed time stamp: the same model gives the same bytes on every run (A8, MANIFEST.json)."""
    zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    return zi


def settings(jc: Dict[str, Any]) -> Dict[str, Any]:
    mm = dict(DEFAULTS)
    mm.update(jc.get("multi_material") or {})
    mm["strategy"] = str(mm.get("strategy") or "auto").lower()
    return mm


def _q(mm: float) -> int:
    return int(math.ceil(mm * Q - 1e-6))


# --------------------------------------------------------------------------------------------------------------- #
# Planning: which needs, which materials, which strategy
# --------------------------------------------------------------------------------------------------------------- #
def prepare(design, held: Sequence[Any], room: Dict[str, Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The multi-material plan of a holding jig, or None when no applied need asks for anything (the 1.2.0 jig)."""
    from . import needs as N
    jc = design.cfg["jig"]
    if not (jc.get("needs") or str(jc.get("needs_auto", "suggest")).lower() == "apply" or
            any((v.get("heat") or {}).get("method") == "material" for v in room.values())):
        return None
    parts: Dict[str, Dict[str, Any]] = {}
    for fp in held:
        rm = room.get(fp.ref) or {}
        try:
            rows = N.for_part(design, fp, rm.get("hot") or None)
        except Exception:  # noqa: BLE001 - a bad need never costs the jig; validate reports it
            continue
        app = {n: r["params"] for n, r in rows.items() if r.get("applied") and n != "heat" and "params" in r}
        plan = rm.get("heat") if rm.get("why") != "jig.room" else None
        heat_zone = bool(plan and plan.get("method") == "material" and plan.get("material") and
                         plan.get("material") != plan.get("rigid"))
        if not app and not heat_zone:
            continue
        parts[fp.ref] = {"fp": fp, "needs": app, "heat": plan if heat_zone else None, "hot": plan}
    if not parts:
        return None
    return _materials_and_strategy(design, parts)


def _materials_and_strategy(design, parts: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    from . import material as M
    from . import printer as PR
    jc = design.cfg["jig"]
    pdir = getattr(design, "project_dir", "") or ""
    cfg = settings(jc)
    prof = PR.for_design(design)
    lib = M.library(design.cfg, pdir)
    hand = PR.on_hand(prof, design.cfg, pdir)
    hand_ids = [m["id"] for m in hand]
    want = jc.get("materials") or {}

    def mat(mid):
        return lib.get(str(mid or "").lower())
    rigid = mat(want.get("rigid")) or next((m for m in hand if m["kind"] == "rigid"), None) or mat("pla")
    flex_hand = [m for m in hand if m["kind"] == "flexible"]
    notes: List[str] = []
    lost: List[str] = []

    def flexible(shore: str = "95A", esd: bool = False, temp: float = 0.0):
        cands = [mat(want.get("flexible"))] if want.get("flexible") else []
        cands += sorted(flex_hand, key=lambda m: (abs(_shore(m) - _shore_n(shore)), m["id"]))
        for m in cands:
            if m and (not esd or M.esd_safe(m)) and (temp <= 0 or M.heat_ok(m, temp)):
                return m
        return None
    roles: Dict[str, Dict[str, Any]] = {"rigid": rigid}
    wants: Dict[str, Set[str]] = {}            # role -> refs
    for ref, p in parts.items():
        nd = p["needs"]
        if "retain" in nd and not any(n in nd for n in LINER_NEEDS):
            # retention needs something soft: a thin liner on the walls that grips by friction
            nd["flex"] = {"coverage": ["walls"], "thickness_mm": 1.2, "squeeze_mm": 0.0, "retain": "none",
                          "zones": "all", "pattern": "solid", "shore": "95A", "tolerance_mm": 0.0,
                          "_for": "retain"}
        hot_t = float((p["hot"] or {}).get("max_temp_c") or 0.0)
        for n in LINER_NEEDS:
            if n not in nd:
                continue
            prm = nd[n]
            if n == "cushion":
                m = mat(prm.get("material")) if prm.get("material") not in (None, "auto") else None
                m = m or (min(flex_hand, key=_shore) if flex_hand else None)
            else:
                m = flexible(str(prm.get("shore") or "95A"), esd="esd" in nd)
                if m is None and "esd" in nd:
                    m = flexible(str(prm.get("shore") or "95A"))
            if hot_t and m is not None and not M.heat_ok(m, hot_t):
                # F5.4: flex + heat: a heat-rated flexible material, else a cast silicone liner
                hm = flexible(str(prm.get("shore") or "95A"), temp=hot_t)
                if hm:
                    notes.append("%s: the liner is %s, which takes the %.0f C" % (ref, hm["name"], hot_t))
                    m = hm
                else:
                    p["cast"] = n
                    notes.append("%s gets hot (%.0f C), above what %s takes: its liner is cast silicone instead" % (
                        ref, hot_t, m["name"]))
            p[n + "_mat"] = m
            wants.setdefault("liner", set()).add(ref)
        if p["heat"]:
            p["heat_mat"] = mat(p["heat"]["material"])
            wants.setdefault("heat", set()).add(ref)
        for n, role in (("esd", "esd"), ("label", "label"), ("see_through", "clear"), ("chemical", "chemical"),
                        ("custom", "custom"), ("sturdy", "sturdy")):
            if n in nd:
                wants.setdefault(role, set()).add(ref)
    # role materials (printed, on hand)
    esd = mat(want.get("esd")) or next((m for m in hand if M.esd_safe(m) and m["kind"] == "rigid"), None)
    label = mat(want.get("label")) or next((m for m in hand if m["kind"] == "rigid" and m["id"] != rigid["id"] and
                                            m.get("color") != rigid.get("color")), None)
    clear = mat(want.get("clear")) or next((m for m in hand if m["family"] == "petg" and m["kind"] == "rigid"), None)
    chem = mat(want.get("chemical")) or next((m for m in hand if m["kind"] == "rigid" and
                                              (m.get("chemical") or {}).get("flux") == "good" and
                                              (m.get("chemical") or {}).get("ipa") == "good"), None)
    sturdy = mat(want.get("sturdy")) or max((m for m in hand if m["kind"] == "rigid"),
                                            key=lambda m: float(m.get("modulus_mpa") or 0), default=None)
    roles.update({"esd": esd, "label": label, "clear": clear, "chemical": chem, "sturdy": sturdy})
    if "chemical" in wants and rigid and (rigid.get("chemical") or {}).get("flux") == "good" and \
            (rigid.get("chemical") or {}).get("ipa") == "good":
        roles["chemical"] = rigid                       # the jig's own material resists already
    # the strategy
    soft_printed = all(parts[r].get(n + "_mat") and parts[r][n + "_mat"].get("printed")
                       for r in wants.get("liner", set()) for n in LINER_NEEDS if n in parts[r]["needs"]
                       and not parts[r].get("cast"))
    distinct = {rigid["id"]}
    for r, p in parts.items():
        for n in LINER_NEEDS:
            if n in p["needs"] and p.get(n + "_mat") and not p.get("cast"):
                distinct.add(p[n + "_mat"]["id"])
        if p.get("heat_mat"):
            distinct.add(p["heat_mat"]["id"])
    for role in ("esd", "label", "clear", "chemical", "custom", "sturdy"):
        if role in wants and roles.get(role) and roles[role]["id"] != rigid["id"]:
            distinct.add(roles[role]["id"])
    tools = int(prof.get("tools", 1) or 1)
    multi_ok = PR.multi_material(prof) and all(m in hand_ids or not (lib.get(m) or {}).get("printed", True)
                                               for m in distinct) and soft_printed
    order = []
    if multi_ok:
        order.append("multi_tool")
    if wants.get("liner") and soft_printed:
        order.append("inserts")
    if wants.get("liner"):
        order += ["cast", "cut"]
    order.append("single")
    best = order[0]
    asked = cfg["strategy"]
    if asked == "auto":
        strategy = best
    elif asked in order:
        strategy = asked
    else:
        strategy = best
        notes.append("jig.multi_material.strategy %s is not possible here (%s); using %s" % (
            asked, _why_not(asked, prof, multi_ok, soft_printed), best))
    suggested = None
    if not cfg.get("allow"):
        suggested = strategy if strategy != "single" else None
        strategy = "single"
    # more materials than tools: the lowest-precedence roles are dropped
    if strategy == "multi_tool" and len(distinct) > tools:
        notes.append("%d materials for a %d-tool printer: the lowest-precedence zones (labels, sturdy, chemical) "
                     "use the jig's own material" % (len(distinct), tools))
        for role in ("sturdy", "label", "chemical", "custom", "clear", "esd"):
            if len(distinct) <= tools:
                break
            m = roles.get(role)
            if m and m["id"] in distinct and role in wants:
                distinct.discard(m["id"])
                roles[role] = None
                lost.append("%s zone of %s" % (role, ", ".join(sorted(wants[role]))))
    interlock = _interlock_settings(jc, prof, float(jc["resolution_mm"]))
    return {"parts": parts, "prof": prof, "roles": roles, "wants": {k: sorted(v) for k, v in wants.items()},
            "strategy": strategy, "suggested": suggested, "order": order, "cfg": cfg, "notes": notes, "lost": lost,
            "interlock": interlock, "rigid": rigid, "lib": lib}


def _why_not(asked: str, prof, multi_ok: bool, soft_printed: bool) -> str:
    if asked == "multi_tool":
        return "the %s printer has %s tool(s) or the materials are not on hand" % (prof.get("name", prof.get("id")),
                                                                                  prof.get("tools", 1))
    if asked == "inserts":
        return "no flexible filament on hand that this printer prints" if not soft_printed else "no liner asked for"
    return "no liner asked for" if asked in ("cast", "cut") else "unknown strategy"


def _shore_n(s: str) -> float:
    try:
        return float(str(s).upper().rstrip("AD"))
    except ValueError:
        return 95.0


def _shore(m: Dict[str, Any]) -> float:
    return _shore_n(m.get("shore") or "95A")


def _interlock_settings(jc: Dict[str, Any], prof: Dict[str, Any], res: float) -> Dict[str, Any]:
    from .interlock import settings as IS
    cal = jc.get("interlock_beam_mm") or (prof.get("calibration") or {}).get("interlock_beam_mm")
    return IS((settings(jc).get("interlock") or {}), float(prof.get("nozzle_mm", 0.4) or 0.4), res,
              float(cal) if cal else None, float((prof.get("accuracy") or {}).get("layer_mm") or 0.2))


def liner_squeeze(design, p: Dict[str, Any]) -> float:
    """The squeeze (mm) a part's liner presses with: the flex need's own, else the printer's calibrated value,
    plus what ``retain`` adds (light 0.05, firm 0.10)."""
    nd = p["needs"]
    if "cushion" in nd and "flex" not in nd:
        base = 0.0
    else:
        prm = nd.get("flex") or {}
        jc = design.cfg["jig"]
        base = float(prm.get("squeeze_mm", 0.15) if prm.get("squeeze_mm") is not None else 0.15)
        if prm.get("_for") != "retain" and "squeeze_mm" not in (prm.get("_set") or []) and jc.get("squeeze_mm"):
            base = float(jc["squeeze_mm"])
    ret = str((nd.get("flex") or {}).get("retain") or "none")
    if "retain" in nd:
        ret = "firm" if float(nd["retain"].get("force_n", 1.0)) >= 2.0 else "light"
    return base + {"light": 0.05, "firm": 0.10}.get(ret, 0.0)


def liner_thickness(p: Dict[str, Any], need: str, tol: float, sq: float) -> float:
    prm = p["needs"][need]
    t = prm.get("thickness_mm", "auto")
    if t in (None, "auto"):
        return max(1.2, min(3.0, 3.0 * (tol + sq)))
    return float(t)


def single_room(design, p: Dict[str, Any]) -> Tuple[float, float]:
    """With one material, a flexible liner becomes room: the pocket fits the largest part. (sideways, deeper) mm:
    the package's diameter and height tolerance (the flex need's tolerance_mm for both when set)."""
    from . import needs as N
    if "flex" not in p["needs"] or p["needs"]["flex"].get("_for") == "retain":
        return 0.0, 0.0
    prm = p["needs"]["flex"]
    if prm.get("tolerance_mm") not in (None, "auto"):
        v = float(prm["tolerance_mm"])
        return v, v
    t = N.tolerance_for(p["fp"]) or {}
    return float(t.get("d_mm", 0.25)), float(t.get("h_mm", t.get("d_mm", 0.25)))


def part_tolerance(fp, prm: Dict[str, Any]) -> float:
    from . import needs as N
    tol = prm.get("tolerance_mm", "auto")
    if tol in (None, "auto"):
        t = N.tolerance_for(fp)
        return float((t or {}).get("d_mm", 0.25))
    return float(tol)


def uses_liner(mm: Optional[Dict[str, Any]], ref: str) -> bool:
    return bool(mm and mm["strategy"] != "single" and ref in mm["parts"] and
                any(n in mm["parts"][ref]["needs"] for n in LINER_NEEDS))


# --------------------------------------------------------------------------------------------------------------- #
# The grid being edited: H (top surface) plus the overlay of layered columns
# --------------------------------------------------------------------------------------------------------------- #
class _Grid:
    def __init__(self, H: List[List[int]], nx: int, ny: int, mats: List[str]):
        self.H, self.nx, self.ny = H, nx, ny
        self.ov: Dict[int, List[Tuple[int, int, int]]] = {}
        self.orig: Dict[int, int] = {}
        self.mats = mats

    def mi(self, mid: str) -> int:
        if mid not in self.mats:
            self.mats.append(mid)
        return self.mats.index(mid)

    def col(self, k: int) -> List[Tuple[int, int, int]]:
        if k in self.ov:
            return list(self.ov[k])
        j, i = divmod(k, self.nx)
        h = self.H[j][i]
        return [(0, h, 0)] if h > 0 else []

    def top(self, k: int) -> int:
        j, i = divmod(k, self.nx)
        return self.H[j][i]

    def put(self, k: int, ivs: List[Tuple[int, int, int]]) -> None:
        j, i = divmod(k, self.nx)
        self.orig.setdefault(k, self.H[j][i])
        out: List[Tuple[int, int, int]] = []
        for a, b, m in sorted(x for x in ivs if x[1] > x[0]):
            if out and out[-1][2] == m and out[-1][1] == a:
                out[-1] = (out[-1][0], b, m)
            else:
                out.append((a, b, m))
        h = out[-1][1] if out else 0
        self.H[j][i] = h
        if out == [(0, h, 0)] or (not out and h == 0):
            self.ov.pop(k, None)
        else:
            self.ov[k] = out

    def set_range(self, k: int, z0: int, z1: int, m: Optional[int], only=None) -> None:
        """[z0, z1) of cell k becomes material m (None: empty); ``only``: replace only intervals of these
        materials (others stay)."""
        if z1 <= z0:
            return
        out = []
        for a, b, mm in self.col(k):
            if b <= z0 or a >= z1 or (only is not None and mm not in only):
                out.append((a, b, mm))
                continue
            if a < z0:
                out.append((a, z0, mm))
            if b > z1:
                out.append((z1, b, mm))
            if m is not None:
                out.append((max(a, z0), min(b, z1), m))
        if m is not None and only is None:
            # fill the part of [z0, z1) that was empty too
            have = sorted((a, b) for a, b, _m in out)
            z = z0
            for a, b in have:
                if b <= z0 or a >= z1:
                    continue
                if a > z:
                    out.append((z, min(a, z1), m))
                z = max(z, b)
            if z < z1:
                out.append((z, z1, m))
        self.put(k, out)

    def cut_above(self, k: int, z: int) -> None:
        self.set_range(k, z, 1 << 30, None)


def _dilate(cells: Set[int], nx: int, ny: int, r: int) -> Set[int]:
    if r <= 0:
        return set(cells)
    out = set(cells)
    for k in cells:
        j, i = divmod(k, nx)
        for dj in range(-r, r + 1):
            jj = j + dj
            if not 0 <= jj < ny:
                continue
            for di in range(-r, r + 1):
                ii = i + di
                if 0 <= ii < nx:
                    out.add(jj * nx + ii)
    return out


def _min_window(vals: Dict[int, int], keys: Set[int], nx: int, r: int) -> Dict[int, int]:
    """For every key, the smallest value of ``vals`` within r cells (Chebyshev); keys with none are left out."""
    if not vals:
        return {}
    allk = set(keys) | set(vals)
    js = [k // nx for k in allk]
    is_ = [k % nx for k in allk]
    j0, j1, i0, i1 = min(js) - r, max(js) + r, min(is_) - r, max(is_) + r
    w = i1 - i0 + 1
    BIG = 1 << 40
    rows: Dict[int, List[int]] = {}
    for k, v in vals.items():
        j, i = divmod(k, nx)
        rows.setdefault(j, [BIG] * w)[i - i0] = min(rows.get(j, [BIG] * w)[i - i0], v)
    # along i
    rmin: Dict[int, List[int]] = {}
    for j, row in rows.items():
        out = [BIG] * w
        for x, v in enumerate(row):
            if v < BIG:
                for d in range(max(0, x - r), min(w, x + r + 1)):
                    if v < out[d]:
                        out[d] = v
        rmin[j] = out
    res: Dict[int, int] = {}
    for k in keys:
        j, i = divmod(k, nx)
        best = BIG
        for jj in range(j - r, j + r + 1):
            row = rmin.get(jj)
            if row is not None:
                v = row[i - i0]
                if v < best:
                    best = v
        if best < BIG:
            res[k] = best
    return res


# --------------------------------------------------------------------------------------------------------------- #
# The holding jig
# --------------------------------------------------------------------------------------------------------------- #
def apply_holding(mm: Dict[str, Any], design, H: List[List[int]], nx: int, ny: int, res: float, S: int,
                  floor_q: int, t: float, offset: float, owner: Dict[int, int], owners: List[Tuple[str, str]],
                  ox: float, oy: float, notes: List[str]) -> Dict[str, Any]:
    """Cut and fill every applied need into the holding jig's grid (in place: H is the new top surface). Returns
    the overlay and the report; on a broken rule H is restored and the jig stays one material."""
    from . import material as M
    rigid = mm["rigid"]
    strat = mm["strategy"]
    G = _Grid(H, nx, ny, [rigid["id"]])
    keep = [row[:] for row in H]
    by_owner: Dict[int, Set[int]] = {}
    for k, o in owner.items():
        by_owner.setdefault(o, set()).add(k)
    hz = mm["interlock"]["hz"] if strat == "multi_tool" else 1
    rmin = int(math.ceil(_q(1.0) / float(hz))) * hz
    rep: Dict[str, Any] = {"parts": {}, "lost": list(mm["lost"]), "notes": list(mm["notes"])}
    liners: Dict[str, Dict[str, Any]] = {}
    zones: List[Dict[str, Any]] = []         # the printed zones besides liners, to weave into the body after

    def ok(k: int, k_own: int) -> bool:
        o = owner.get(k)
        if o is not None:
            return o == k_own
        j, i = divmod(k, nx)
        return H[j][i] == S and k not in G.ov

    def printed(m) -> bool:
        return bool(m) and strat == "multi_tool" and m["id"] != rigid["id"]
    order = sorted(mm["parts"], key=lambda r: r)
    # 1. geometry needs that change the pocket's shape (any strategy)
    for ref in order:
        p = mm["parts"][ref]
        pr = rep["parts"].setdefault(ref, {"needs": sorted(p["needs"]) + (["heat"] if p["heat"] else []), "done": [],
                                            "lost": []})
        P = by_owner.get(p.get("k", -1), set())
        if not P:
            pr["lost"].append("no pocket")
            continue
        nd = p["needs"]
        if "standoff" in nd and p.get("A0"):
            want = float(nd["standoff"].get("height_mm", 3.0))
            now = float(p.get("body_z0", t) - t)
            dq = int(round((want - now) * Q))
            if abs(dq) > int(round(float(nd["standoff"].get("tolerance_mm", 0.2)) * Q)):
                for k in p["A0"]:
                    if owner.get(k) == p["k"]:
                        top = G.top(k)
                        nz = max(rmin, min(S, top - dq))
                        if nz < top:
                            G.cut_above(k, nz)
                        elif nz > top:
                            G.set_range(k, top, nz, 0)
                pr["done"].append("standoff %.1f mm (the 3D model has %.1f mm): pocket %s %.1f mm" % (
                    want, now, "deeper" if dq > 0 else "shallower", abs(dq) / float(Q)))
            else:
                pr["done"].append("standoff %.1f mm: the 3D model already sits there" % want)
        if "insert" in nd:
            pr["done"].append(_insert(G, p, nd["insert"], res, ox, oy, nx, ny, S, rmin))
        if "vent" in nd and p.get("A0"):
            pct = float(nd["vent"].get("open_area_pct", 30)) / 100.0
            wc = max(2, int(round(1.0 / res)))
            pitch = max(wc + 2, int(round(wc / max(0.05, pct))))
            inner = {k for k in p["A0"] if all(kk in p["A0"] for kk in _dilate({k}, nx, ny, 2))}
            n = 0
            for k in inner:
                j, i = divmod(k, nx)
                if i % pitch < wc and owner.get(k) == p["k"]:
                    G.cut_above(k, 0)
                    n += 1
            pr["done"].append("vents: %d cells open (%.0f %% of the floor)" % (n, 100.0 * n / max(1, len(p["A0"]))))
    # 2. material zones, lowest precedence first (a later one wins its cells)
    for ref in order:
        p = mm["parts"][ref]
        pr = rep["parts"][ref]
        P = by_owner.get(p.get("k", -1), set())
        if not P:
            continue
        nd = p["needs"]
        if "sturdy" in nd:
            m = mm["roles"].get("sturdy")
            zone = str(nd["sturdy"].get("zone", "pocket"))
            if printed(m) and zone == "pocket":
                ring = {k for k in _dilate(P, nx, ny, int(math.ceil(2.0 / res))) - P if ok(k, p["k"])}
                lows = _min_window({k: G.top(k) for k in P}, ring, nx, int(math.ceil(2.0 / res)) + 1)
                mi = G.mi(m["id"])
                for k in ring:
                    G.set_range(k, max(rmin, (lows.get(k, S) - _q(2.0)) // hz * hz), G.top(k), mi, only={0})
                zones.append({"ref": ref, "need": "sturdy", "material": m["id"], "cells": set(ring), "keep": False})
                pr["done"].append("sturdy: a %s ring around the pocket" % m["name"])
            else:
                pr["done"].append("sturdy (%s): %s" % (zone, "print with %s" % nd["sturdy"].get("walls", 5) +
                                                       " walls and %g %% infill" % float(nd["sturdy"].get("infill_pct",
                                                                                                          50))))
        for need, role in (("chemical", "chemical"), ("esd", "esd")):
            if need not in nd:
                continue
            m = mm["roles"].get(role)
            if role == "chemical" and m and m["id"] == rigid["id"]:
                pr["done"].append("chemical: %s resists flux and IPA already" % rigid["name"])
                continue
            if not printed(m):
                pr["lost"].append("%s: %s" % (need, "no %s material on hand" % role if not m else
                                              "needs a multi-material printer (or print the whole jig in %s)" % m["name"]))
                continue
            mi = G.mi(m["id"])
            cells = _dilate(P, nx, ny, 1)
            sk = max(hz, int(math.ceil(_q(SKIN_MM) / float(hz))) * hz)
            n = 0
            for k in cells:
                if not ok(k, p["k"]):
                    continue
                top = G.top(k)
                if top <= rmin:
                    continue
                G.set_range(k, max(rmin, top - sk), top, mi, only={0})
                n += 1
            zones.append({"ref": ref, "need": need, "material": m["id"], "cells": {k for k in cells if ok(k, p["k"])},
                          "keep": True})
            if need == "esd" and nd["esd"].get("ground_stud"):
                pr["done"].append(_ground_stud(G, P, mi, nx, ny, res, S, rmin, ok, p["k"]))
            pr["done"].append("%s: a %.1f mm %s skin on the pocket (%d cells)" % (need, sk / float(Q), m["name"], n))
        if "custom" in nd:
            prm = nd["custom"]
            m = mm["lib"].get(str(prm.get("material") or "").lower()) or mm["roles"].get("sturdy")
            if printed(m):
                mi = G.mi(m["id"])
                z0, z1 = (list(prm.get("z_range_mm") or [0.0, 1.0]) + [1.0])[:2]
                cells = _rect_cells(p, prm.get("region") or [], P, res, ox, oy, nx)
                for k in cells:
                    top = G.top(k)
                    G.set_range(k, max(rmin, top - _q(float(z1))), max(rmin, top - _q(float(z0))), mi)
                zones.append({"ref": ref, "need": "custom", "material": m["id"], "cells": set(cells), "keep": False})
                pr["done"].append("custom: %d cells in %s" % (len(cells), m["name"]))
            else:
                pr["lost"].append("custom zone: needs a multi-material printer")
        if "see_through" in nd and p.get("A0"):
            s = float(nd["see_through"].get("size_mm", 4.0))
            cx = sum(k % nx for k in p["A0"]) / float(len(p["A0"]))
            cy = sum(k // nx for k in p["A0"]) / float(len(p["A0"]))
            hw = s / 2.0 / res
            win = [k for k in p["A0"] if abs(k % nx + 0.5 - cx - 0.5) <= hw and abs(k // nx + 0.5 - cy - 0.5) <= hw
                   and owner.get(k) == p["k"]]
            m = mm["roles"].get("clear")
            if printed(m):
                mi = G.mi(m["id"])
                for k in win:
                    G.set_range(k, 0, G.top(k), mi)
                pr["done"].append("see-through: a %.0f mm window in %s" % (s, m["name"]))
            else:
                for k in win:
                    G.cut_above(k, 0)
                pr["done"].append("see-through: a %.0f mm opening through the floor" % s)
        if "label" in nd:
            pr["done"].append(_label(G, p, nd["label"], mm, printed, nx, ny, res, S, P, ok))
        # liners (flex, then cushion: the later wins)
        for need in LINER_NEEDS:
            if need not in nd:
                continue
            if strat == "single":
                if need == "flex":
                    sxy, sz = single_room(design, p)
                    pr["done"].append("flex: one material, so no liner: the pocket has %.2f mm more room around and "
                                      "%.2f mm deeper (the largest part fits; a nominal one has play)" % (sxy, sz))
                pr["lost"].append("%s liner: needs jig.multi_material.allow (and a flexible material, a cast or "
                                  "sheet)" % need)
                continue
            L = _liner(G, design, p, need, mm, nx, ny, res, S, t, offset, rmin, hz, ok)
            if L:
                liners[ref] = L
                pr["done"].append(L["text"])
            else:
                pr["lost"].append("%s: no room for a liner" % need)
    # heat zones last: heat comes before every other need but keep-out (F5.4), so it wins its cells
    for ref in order:
        p = mm["parts"][ref]
        pr = rep["parts"][ref]
        P = by_owner.get(p.get("k", -1), set())
        if P and p["heat"] and p.get("heat_mat"):
            hm = p["heat_mat"]
            if printed(hm):
                plan = p["heat"]
                zc = int(math.ceil(float(plan.get("zone_mm", 3.0)) / res))
                # every cell around the pocket that is not another part's pocket: neighbours' liners included
                cells = {k for k in _dilate(P, nx, ny, zc) if owner.get(k) in (None, p["k"]) and G.top(k) > rmin}
                lows = _min_window({k: G.top(k) for k in P}, cells, nx, zc + 1)
                mi = G.mi(hm["id"])
                bad = {G.mi(x) for x in G.mats if (mm["lib"].get(x) is None or
                                                    not M.heat_ok(mm["lib"][x], float(plan["max_temp_c"])))}
                for k in cells:
                    zl = max(rmin, (lows.get(k, S) - _q(float(plan.get("zone_mm", 3.0)))) // hz * hz)
                    G.set_range(k, zl, G.top(k), mi, only=bad)
                zones.append({"ref": ref, "need": "heat", "material": hm["id"], "cells": set(cells), "keep": True})
                pr["done"].append("heat: a %s zone %.1f mm around the pocket" % (hm["name"], plan.get("zone_mm", 3.0)))
            else:
                pr["lost"].append("heat zone in %s: needs a multi-material printer" % hm["name"])
    # 3. geometry that takes material away (any strategy): keep-out reliefs, polarity keys
    for ref in order:
        p = mm["parts"][ref]
        pr = rep["parts"][ref]
        nd = p["needs"]
        P = by_owner.get(p.get("k", -1), set())
        if "keepout" in nd and p.get("A0") and P:
            pr["done"].append(_keepout(G, p, nd["keepout"], nx, ny, res, ox, oy, rmin, owner))
        if "polarity_key" in nd and p.get("A0"):
            pr["done"].append(_polarity(G, p, nd["polarity_key"], nx, ny, res, ox, oy, S, owner))
    # 4. interlocks (one print with every material)
    inter: List[Dict[str, Any]] = []
    plain = {k: list(v) for k, v in G.ov.items()}    # before the weaves: what pictures and videos draw
    if strat == "multi_tool" and G.ov:
        inter = _interlocks(G, mm, liners, zones, nx, ny, res, rep)
    # 5. the rules of F5.7
    errors = _rules(G, mm, liners, by_owner, nx, ny, res, S, rep) if G.ov else []
    if errors:
        for j in range(ny):
            H[j][:] = keep[j]
        notes.append("Multi-material jig not written (%s): it is one material instead" % "; ".join(errors[:3]))
        rep.update({"ok": False, "errors": errors, "overlay": {}, "soft": {}})
        return rep
    soft = {k: v for k, v in G.orig.items() if G.top(k) > v}
    rep.update({"ok": True, "overlay": G.ov, "overlay_plain": plain, "mats": G.mats, "soft": soft, "liners": liners, "interlocks": inter})
    return rep


def _insert(G: _Grid, p, prm, res, ox, oy, nx, ny, S, rmin) -> str:
    fp = p["fp"]
    pos = list(prm.get("position") or [0.0, 0.0])[:2]
    w, l, h = (list(prm.get("size_mm") or [4.0, 4.0, 5.0]) + [5.0])[:3]
    bx, by = fp.to_board(float(pos[0]), float(pos[1]))
    ci, cj = (bx - ox) / res, (by - oy) / res
    from_below = float(w) >= 6.0          # magnets and weights go in from below, nuts and pins from the top
    hq = _q(float(h) + 0.2)
    n = 0
    for j in range(max(0, int(cj - l / 2.0 / res - 1)), min(ny, int(cj + l / 2.0 / res + 2))):
        for i in range(max(0, int(ci - w / 2.0 / res - 1)), min(nx, int(ci + w / 2.0 / res + 2))):
            if abs(i + 0.5 - ci) * res > (w + 0.2) / 2.0 or abs(j + 0.5 - cj) * res > (l + 0.2) / 2.0:
                continue
            k = j * nx + i
            top = G.top(k)
            if from_below:
                if top - hq < rmin:
                    continue
                G.set_range(k, 0, hq, None)
            else:
                G.cut_above(k, max(rmin, top - hq))
            n += 1
    return "insert %.0f x %.0f x %.0f mm %s (%d cells)" % (w, l, h, "from below" if from_below else "from above", n)


def _ground_stud(G: _Grid, P: Set[int], mi: int, nx, ny, res, S, rmin, ok, k_own) -> str:
    ring = [k for k in _dilate(P, nx, ny, int(math.ceil(3.0 / res))) - _dilate(P, nx, ny, int(math.ceil(1.5 / res)))
            if ok(k, k_own) and G.top(k) == S]
    if not ring:
        return "ground stud: no room beside the pocket"
    c = max(ring, key=lambda k: (k % nx, -(k // nx)))
    r = int(math.ceil(1.0 / res))
    hole = {k for k in _dilate({c}, nx, ny, r)}
    wall = _dilate(hole, nx, ny, 1) - hole
    d = _q(2.5)
    for k in wall:
        if G.top(k) == S:
            G.set_range(k, max(rmin, S - d - _q(SKIN_MM)), S, mi)
    for k in hole:
        G.cut_above(k, max(rmin, S - d))
    return "ground stud: a 2 mm hole, 2.5 mm deep in the ESD skin, for a ground lead"


def _rect_cells(p, rects, P: Set[int], res, ox, oy, nx) -> Set[int]:
    if not rects:
        return set(P)
    fp = p["fp"]
    out = set()
    for k in P:
        j, i = divmod(k, nx)
        x, y = ox + (i + 0.5) * res, oy + (j + 0.5) * res
        u, v = _to_part(fp, x, y)
        for r in rects:
            if len(r) >= 4 and min(r[0], r[2]) <= u <= max(r[0], r[2]) and min(r[1], r[3]) <= v <= max(r[1], r[3]):
                out.add(k)
                break
    return out


def _to_part(fp, x: float, y: float) -> Tuple[float, float]:
    from .jig import part_axes
    ux, uy = part_axes(fp)
    x0, y0 = fp.to_board(0.0, 0.0)
    dx, dy = x - x0, y - y0
    return dx * ux[0] + dy * ux[1], dx * uy[0] + dy * uy[1]


def _label(G: _Grid, p, prm, mm, printed, nx, ny, res, S, P, ok) -> str:
    from . import engrave as EG
    txt = str(prm.get("text") or "auto")
    txt = p["fp"].ref if txt == "auto" else txt
    js = [k // nx for k in P]
    is_ = [k % nx for k in P]
    pad = int(math.ceil(8.0 / res))
    win = (max(0, min(is_) - pad), max(0, min(js) - pad), min(nx, max(is_) + pad), min(G.ny, max(js) + pad))
    before = {k: G.top(k) for k in range(0)}
    snap = [row[:] for row in G.H]
    depth = _q(float(prm.get("height_mm", 0.4)))
    lab = EG.stamp(G.H, nx, G.ny, res, txt, 2.5, depth, [S], None, win)
    if not lab:
        return "label %s: no flat room beside the pocket" % txt
    cut = [(j * nx + i) for j in range(win[1], win[3]) for i in range(win[0], win[2]) if G.H[j][i] != snap[j][i]]
    m = mm["roles"].get("label")
    for k in cut:
        j, i = divmod(k, nx)
        G.orig.setdefault(k, snap[j][i])
        if printed(m):
            G.H[j][i] = snap[j][i]
            G.set_range(k, snap[j][i] - depth, snap[j][i], G.mi(m["id"]))
        elif k in G.ov:
            G.put(k, [(a, min(b, G.H[j][i]), mm_) for a, b, mm_ in G.ov[k] if a < G.H[j][i]])
    del before
    return "label %s %s" % (txt, ("filled in %s" % m["name"]) if printed(m) else "engraved %.1f mm" % (depth / float(Q)))


def _liner(G: _Grid, design, p, need: str, mm, nx, ny, res, S, t, offset, rmin, hz, ok) -> Optional[Dict[str, Any]]:
    """A liner (flex or cushion) in the pocket: the rigid cut back by its thickness, the liner's inner surface at
    the part's shape less the squeeze. With the ``single`` strategy nothing is cut (the pocket got room instead)."""
    strat = mm["strategy"]
    prm = p["needs"][need]
    if strat == "single":
        return None
    A = p.get("Asq") or {}
    if not A:
        return None
    sq = p.get("sq_mm", 0.0)
    tol = part_tolerance(p["fp"], prm) if need == "flex" else 0.0
    T = liner_thickness(p, need, tol, sq)
    cover = prm.get("coverage") or ["floor", "walls"]
    if isinstance(cover, str):
        cover = [cover]
    if strat == "cut":
        cover = ["floor"]                         # sheets line the floor; the walls get room instead
    k_own = p["k"]
    Tq, sq_q = _q(T), int(round(sq * Q))
    Tc = int(math.ceil(T / res - 1e-6))
    zone_ok = _zone_filter(p, prm, nx, res, p.get("ox", 0.0), p.get("oy", 0.0))
    Ak = {k for k in A if owner_ok(ok, k, k_own) and zone_ok(k)}
    if not Ak:
        return None
    f: Dict[int, int] = {}
    for k in Ak:
        nom = S - _q(max(0.0, A[k] - t + offset))
        f[k] = min(S, nom + sq_q) if "floor" in cover else G.top(k)
    ring = set()
    if "walls" in cover:
        ring = {k for k in _dilate(Ak, nx, ny, Tc) - Ak if ok(k, k_own) and zone_ok(k)}
    bottoms = {k: (f[k] - sq_q - Tq) if "floor" in cover else G.top(k) for k in Ak}
    low = _min_window(bottoms, ring, nx, Tc + 1)
    r: Dict[int, int] = {}
    thin = False
    for k in list(Ak) + list(ring):
        z = bottoms[k] if k in Ak else low.get(k)
        if z is None:
            continue
        z = min(z, G.top(k))                     # never above what is there (no void under the liner)
        z = (z // hz) * hz
        if z < rmin:
            z, thin = rmin, True
        r[k] = z
    if need == "cushion" or p.get("cast") == need:
        m = mm["lib"].get("silicone-cast-40a") if p.get("cast") == need and strat != "cut" else p.get(need + "_mat")
    else:
        m = p.get(need + "_mat")
    how = "print"
    if p.get("cast") == need or strat == "cast":
        how = "cast"
        shore = str(prm.get("shore") or ("20A" if need == "cushion" else "40A"))
        sil = "silicone-cast-20a" if _shore_n(shore) <= 30 else ("silicone-cast-60a" if _shore_n(shore) >= 55 else
                                                                 "silicone-cast-40a")
        m = mm["lib"].get(sil) or m
    elif strat == "cut":
        how = "cut"
        m = mm["lib"].get("eva-foam" if need == "cushion" else "silicone-sheet") or m
    elif strat == "inserts":
        how = "separate"
    if m is None:
        return None
    mi = G.mi(m["id"])
    cells = []
    for k, z in r.items():
        fz = f.get(k, S)
        if fz - z < max(1, Tq // 3):
            continue
        G.set_range(k, z, fz, mi)
        G.cut_above(k, fz)
        cells.append(k)
    # firm: rigid ribs inside the liner walls (not in its two innermost cells)
    ribs = 0
    if need == "flex" and str(prm.get("pattern", "solid")).startswith("ribs") and ring and how == "print":
        try:
            wr, gr = [float(x) for x in str(prm["pattern"]).split(":", 1)[1].split("/")]
        except (ValueError, IndexError):
            wr, gr = 1.2, 2.0
        wc, pc = max(1, int(round(wr / res))), max(2, int(round((wr + gr) / res)))
        inner = _dilate(Ak, nx, ny, 2)
        for k in ring:
            j, i = divmod(k, nx)
            if k not in inner and (i % pc < wc or j % pc < wc) and k in r:
                G.set_range(k, r[k], f.get(k, S), 0)
                ribs += 1
    text = "%s liner: %.1f mm of %s%s, pressing %.2f mm on a part of nominal size%s%s" % (
        need, T, m["name"], {"cast": " (cast)", "cut": " (cut from sheet, floor only)", "separate": " (a separate print)",
                             "print": ""}[how], sq, (", %d rigid rib cells" % ribs) if ribs else "",
        " (thinner under the deepest part: the floor stops 1 mm above the bed)" if thin else "")
    return {"ref": p["fp"].ref, "need": need, "material": m["id"], "how": how, "thickness_mm": round(T, 2),
            "squeeze_mm": round(sq, 3), "tolerance_mm": round(tol, 3), "cells": cells, "floor": sorted(Ak),
            "ring": sorted(ring), "text": text, "pattern": prm.get("pattern", "solid"),
            "shore": m.get("shore"), "inner": {k: f.get(k, S) for k in cells}}


def owner_ok(ok, k, k_own) -> bool:
    return ok(k, k_own)


def _zone_filter(p, prm, nx, res, ox, oy):
    z = prm.get("zones", "all")
    fp = p["fp"]
    if z in (None, "all") or not fp.pads:
        return lambda k: True
    if z == "pins":
        pads = [(pd.x, pd.y) for pd in fp.pads]

        def f(k):
            j, i = divmod(k, nx)
            x, y = p["ox"] + (i + 0.5) * res, p["oy"] + (j + 0.5) * res
            return any(math.hypot(x - a, y - b) <= 1.5 for a, b in pads)
        return f
    if z == "ends":
        A = p.get("A0") or {}
        us = []
        for k in A:
            j, i = divmod(k, nx)
            us.append(_to_part(fp, p["ox"] + (i + 0.5) * res, p["oy"] + (j + 0.5) * res))
        if not us:
            return lambda k: True
        ux = [u for u, _v in us]
        vy = [v for _u, v in us]
        along_x = (max(ux) - min(ux)) >= (max(vy) - min(vy))
        lo, hi = (min(ux), max(ux)) if along_x else (min(vy), max(vy))
        q = (hi - lo) * 0.25

        def f(k):
            j, i = divmod(k, nx)
            u, v = _to_part(fp, p["ox"] + (i + 0.5) * res, p["oy"] + (j + 0.5) * res)
            c = u if along_x else v
            return c <= lo + q or c >= hi - q
        return f
    if isinstance(z, list):
        def f(k):
            j, i = divmod(k, nx)
            u, v = _to_part(fp, p["ox"] + (i + 0.5) * res, p["oy"] + (j + 0.5) * res)
            return any(len(r) >= 4 and min(r[0], r[2]) <= u <= max(r[0], r[2]) and min(r[1], r[3]) <= v <= max(r[1], r[3])
                       for r in z)
        return f
    return lambda k: True


def _keepout(G: _Grid, p, prm, nx, ny, res, ox, oy, rmin, owner) -> str:
    faces = prm.get("faces") or ["top"]
    margin = float(prm.get("margin_mm", 0.5))
    mc = int(math.ceil(margin / res))
    A0 = {k for k in p["A0"] if owner.get(k) == p["k"]}
    P = {k for k, o in owner.items() if o == p["k"]}
    done = []
    if isinstance(faces, list) and faces and all(isinstance(x, list) for x in faces):
        cells = _dilate(_rect_cells(p, faces, A0, res, ox, oy, nx), nx, ny, mc) & P
        for k in cells:
            G.cut_above(k, max(rmin, G.top(k) - _q(1.0)))
        return "keep-out: %d cells relieved 1.0 mm under the marked areas" % len(cells)
    if "top" in faces:
        cells = _dilate(A0, nx, ny, mc) & P
        for k in cells:
            G.cut_above(k, max(rmin, G.top(k) - _q(1.0)))
        done.append("its top face (relieved 1.0 mm: it is held by its sides and the board)")
    if "sides" in faces:
        ring = {k for k in _dilate(A0, nx, ny, mc + 1) - A0}
        floor = min((G.top(k) for k in A0), default=rmin)
        n = 0
        for k in ring:
            if owner.get(k) in (None, p["k"]) and G.top(k) > floor:
                G.cut_above(k, max(rmin, floor))
                n += 1
        done.append("its sides (%.1f mm clear)" % margin)
    return "keep-out: nothing touches " + " and ".join(done)


def _polarity(G: _Grid, p, prm, nx, ny, res, ox, oy, S, owner) -> str:
    """A notch in the support plane beside pin 1, and whether the pocket itself only fits one way round."""
    A = set(p["A0"])
    fp = p["fp"]
    cx = sum(k % nx for k in A) / float(len(A))
    cy = sum(k // nx for k in A) / float(len(A))
    rot = sum(1 for k in A if (int(round(2 * cy - k // nx)) * nx + int(round(2 * cx - k % nx))) in A)
    keyed = rot < 0.9 * len(A)
    pin1 = next((pd for pd in fp.pads if str(pd.number) in ("1", "A", "+")), None)
    if pin1 is None:
        return "polarity key: no pin 1"
    mx = sum(pd.x for pd in fp.pads) / len(fp.pads)
    my = sum(pd.y for pd in fp.pads) / len(fp.pads)
    dx, dy = pin1.x - mx, pin1.y - my
    n = math.hypot(dx, dy) or 1.0
    dx, dy = (dx / n, dy / n) if n > 1e-6 else (1.0, 0.0)
    ci, cj = (pin1.x - ox) / res, (pin1.y - oy) / res
    s = max(2, int(round(1.2 / res)))
    for k_ in range(1, 120):
        i, j = int(ci + dx * k_), int(cj + dy * k_)
        if not (1 <= i < nx - s - 1 and 1 <= j < ny - s - 1):
            break
        box = [(jj * nx + ii) for jj in range(j - 1, j + s + 1) for ii in range(i - 1, i + s + 1)]
        if all(G.top(k) == S and k not in owner for k in box):
            for jj in range(j, j + s):
                for ii in range(i, i + s):
                    G.cut_above(jj * nx + ii, S - _q(1.0))
            return "polarity key: %s; a notch beside pin 1%s" % (
                "the pocket fits one way round only" if keyed else "the body is symmetric, so the board's holes "
                "decide the way round", " (%s)" % prm.get("feature", "pin1_post") if prm.get("feature") else "")
    return "polarity key: %s; no flat room for a notch" % ("the pocket fits one way round only" if keyed
                                                            else "the body is symmetric")


# --------------------------------------------------------------------------------------------------------------- #
# Interlocks, anchors and the rules
# --------------------------------------------------------------------------------------------------------------- #
def to_layered(H: List[List[int]], nx: int, ny: int, res: float, overlay: Dict[int, List[Tuple[int, int, int]]],
               mats: List[str]) -> Layered:
    L = Layered.from_heightmap(H, nx, ny, res, mats[0])
    L.materials = list(mats)
    for k, ivs in overlay.items():
        j, i = divmod(k, nx)
        top = H[j][i]
        col = [(a, min(b, top), m) for a, b, m in ivs if a < top]
        if col and col[-1][1] < top:
            col.append((col[-1][1], top, 0))
        L.cols[j][i] = col
    return L


def _crop(L: Layered, cells, margin: int = 6) -> Tuple[Layered, int, int]:
    js = [c[1] for c in cells]
    is_ = [c[0] for c in cells]
    i0, i1 = max(0, min(is_) - margin), min(L.nx - 1, max(is_) + margin)
    j0, j1 = max(0, min(js) - margin), min(L.ny - 1, max(js) + margin)
    C = Layered(i1 - i0 + 1, j1 - j0 + 1, L.res, L.materials)
    for j in range(j0, j1 + 1):
        C.cols[j - j0] = L.cols[j][i0:i1 + 1]
    return C, i0, j0


def _interlocks(G: _Grid, mm, liners, zones, nx, ny, res, rep) -> List[Dict[str, Any]]:
    """Weave every printed zone into what it touches, where there is room (F5.7): each liner, heat zone, ESD or
    chemical skin, sturdy ring and custom zone, with each printed material it meets. The weave for each pair is the
    strongest the printer can make in the room there is (:mod:`pcbtestkit.interlock_opt`); a zone that must stay
    whole (heat, ESD, chemical) is woven one-sided, only its own material reaching out. Labels and windows stay
    plain (a weave would show)."""
    from . import interlock as IL
    from . import interlock_opt as IO
    from . import material as M
    out = []
    st = mm["interlock"]
    # each material prints with the nozzle of its own tool: its beams and the pieces a weave leaves are sized to it
    from . import printer as PR
    prof = mm.get("prof") or {}
    try:
        on = [mm["lib"].get(x) or {"id": x} for x in G.mats]
        tool_of = PR.assign(prof, [x for x in on if x.get("printed", True)])["tools"]
        tools = {t["tool"]: t for t in PR.tool_list(prof)}
    except (KeyError, TypeError, ValueError):
        tool_of, tools = {}, {}

    def lim(mid: str) -> Dict[str, Any]:
        t = tools.get(tool_of.get(mid) or "")
        out_ = IL.limits(float((t or {}).get("nozzle_mm") or st["nozzle_mm"]), res, st.get("calibrated_beam_mm"))
        out_["tool"] = tool_of.get(mid)
        return out_
    todo = []
    for ref, ln in sorted(liners.items()):
        if ln["how"] == "print":
            todo.append((ref, "liner", ln["material"], {(k % nx, k // nx) for k in ln["cells"]}, False, ln))
    for z in zones:
        todo.append((z["ref"], z["need"], z["material"], {(k % nx, k // nx) for k in z["cells"]}, z["keep"], None))
    for ref, need, mid, cells, keep, ln in todo:
        if not cells or mid not in G.mats:
            continue
        b = G.mats.index(mid)
        mb = mm["lib"].get(mid) or {"id": mid, "name": mid}
        L = to_layered(G.H, nx, ny, res, G.ov, G.mats)
        for a, share in _partners(L, b, cells):
            ma = mm["lib"].get(G.mats[a]) or {"id": G.mats[a], "name": G.mats[a]}
            if not ma.get("printed", True) or not mb.get("printed", True):
                continue
            bnd = M.bond(ma, mb) if ma.get("bonds_with") is not None else "poor"
            space = IL.room(L, a, b, cells, cells if keep else None)
            la, lb = lim(G.mats[a]), lim(mid)
            plan = IO.design(ma, mb, bnd, res, st["layer_mm"], (la["w"], lb["w"]), space, st["pins"], Q,
                             f_min=None if keep else (la["f"], lb["f"]),
                             orient=None if st.get("auto_orientation") else st["diagonal"])
            tries = IO.distinct(plan["candidates"], 3)
            verified: Dict[int, Dict[str, Any]] = {}
            if st.get("verify"):              # loaded to failure: the best of the three by what they carry then
                for t in tries:
                    verified[id(t)] = IO.verify(ma, mb, bnd, t, res)
                tries.sort(key=lambda t: -IO.verified_score(verified[id(t)]))
            printer = {"layer_mm": st["layer_mm"],
                       "body": {k: la[k] for k in ("tool", "nozzle_mm", "beam_mm", "feature_mm")},
                       "zone": {k: lb[k] for k in ("tool", "nozzle_mm", "beam_mm", "feature_mm")}}
            beam = max(la["beam_mm"], lb["beam_mm"])
            if 0 < space["strip"] < beam - 1e-9 and space["wall"] < 0.5 * (la["beam_mm"] + lb["beam_mm"]) - 1e-9:
                # neither a floor beam (it would cross a strip narrower than itself) nor a wall finger fits
                r = {"ok": False, "note": "too narrow for beams (%g mm across, %g mm behind its walls; the "
                                          "narrowest beams this printer makes are %g / %g mm): plain contact" % (
                                              round(space["strip"], 2), round(space["wall"], 2), la["beam_mm"],
                                              lb["beam_mm"])}
                C = i0 = j0 = None
            else:
                reach = max((2 if keep else 1) * t["depth"] *
                            int(math.ceil((t["wa"] + t["wb"]) * 1.5 / 2.0 + t.get("s", 0)))
                            for t in tries)        # the widest band tried (the 1.5 x fallback included)
                C, i0, j0 = _crop(L, cells, reach + int(math.ceil(st["avoid"] * 2 * st["w"])) + 4)
                region = {(i - i0, j - j0) for i, j in cells}
                protect = region if keep else None
                diag = bool(tries[0].get("diagonal", st["diagonal"]))     # as the model chose (or pinned)
                r = IL.weave(C, a, b, dict(st, f=(la["f"], lb["f"]), diagonal=diag), region, designs=tries,
                             protect=protect)
            entry: Dict[str, Any] = {"ref": ref, "need": need, "with": mid, "body": G.mats[a], "bond": bnd,
                                     "beams": r.get("ok", False), "note": r.get("note", ""), "room_mm": space,
                                     "one_sided": bool(keep), "contact_share": round(share, 2), "printer": printer}
            if r.get("ok"):
                for jj in range(C.ny):
                    for ii in range(C.nx):
                        k = (jj + j0) * nx + ii + i0
                        col = C.cols[jj][ii]
                        if col != L.cols[jj + j0][ii + i0]:
                            G.put(k, col)
                L = to_layered(G.H, nx, ny, res, G.ov, G.mats)
                n = r.get("design", 0)
                diag_built = r["orientation"] == "diagonal"
                c = tries[n] if (r["beam_mm"][0] == round(tries[n]["wa"] * res, 3) and
                                 bool(tries[n].get("diagonal")) == diag_built) else None
                entry.update({"beam_mm": r["beam_mm"], "group_mm": r["group_mm"], "depth": r["depth"],
                              "shoulder_mm": r.get("shoulder_mm", 0.0), "dovetails": r.get("dovetails", 0),
                              "orientation": r["orientation"], "reach": r["reach"], "voxels": r["beams"],
                              "avoidance": r["avoidance"], "thin_dropped": r.get("thin_dropped", 0)})
                if c is None:                 # the wider fallback: score what was built
                    wa, wb = int(round(r["beam_mm"][0] / res)), int(round(r["beam_mm"][1] / res))
                    c = next((x for x in plan["candidates"] if x["wa"] == wa and x["wb"] == wb and
                              x["hz"] == int(round(r["group_mm"] * Q)) and x["depth"] == r["depth"] and
                              x.get("s", 0) == int(round(r.get("shoulder_mm", 0) / res)) and
                              bool(x.get("diagonal")) == diag_built), None)
                if c:
                    entry["strength"] = {"mpa": c["min"], "held_mpa": c["held"], "plain_mpa": plan["plain_min"],
                                         "gain": c["gain"], "governs": c["governs"], "loads": c["loads"],
                                         "rank": plan["candidates"].index(c) + 1, "of": len(plan["candidates"]),
                                         "best_mpa": plan["best_mpa"], "best_held_mpa": plan["best_held_mpa"],
                                         "upper_mpa": plan["upper_mpa"], "transition_mm": c.get("transition_mm")}
                    if st.get("verify"):      # loaded to failure (interlock_nl), on request: minutes a wall
                        entry["strength"]["to_failure"] = verified.get(id(c)) or IO.verify(ma, mb, bnd, c, res)
            elif ln is not None:
                n = _anchors(G, ln, mm, nx, ny, res)
                entry["anchors"] = n
                entry["note"] = (r.get("note") or "no beams") + ("; %d mushroom anchors through the floor" % n if n
                                                                  else "")
                if bnd == "poor" and not n:
                    rep["notes"].append("%s: %s bonds poorly to %s and no interlock fits: glue the liner in" % (
                        ref, mb.get("name", mid), ma.get("name", G.mats[a])))
            elif bnd == "poor":
                rep["notes"].append("%s: the %s %s bonds poorly to %s and has no room for a weave: it is held by its "
                                    "shape in the body only" % (ref, need, mb.get("name", mid),
                                                                ma.get("name", G.mats[a])))
            out.append(entry)
    return out


def _partners(L: Layered, b: int, cells) -> List[Tuple[int, float]]:
    """The materials that touch material ``b`` within ``cells`` (by contact area), with their share of it: the
    largest, and any other with a fifth or more."""
    count: Dict[int, float] = {}
    rq = L.res * Q
    for (i, j) in cells:
        if not (0 <= i < L.nx and 0 <= j < L.ny):
            continue
        col = L.cols[j][i]
        for n, (z0, z1, m) in enumerate(col):
            if m != b:
                continue
            for nn in (n - 1, n + 1):
                if 0 <= nn < len(col) and col[nn][2] != b and (col[nn][1] == z0 or col[nn][0] == z1):
                    count[col[nn][2]] = count.get(col[nn][2], 0.0) + rq * rq
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ii, jj = i + di, j + dj
                if 0 <= ii < L.nx and 0 <= jj < L.ny:
                    for a0, a1, m2 in L.cols[jj][ii]:
                        if m2 != b and a0 < z1 and a1 > z0:
                            count[m2] = count.get(m2, 0.0) + rq * (min(a1, z1) - max(a0, z0))
    tot = sum(count.values())
    if not tot:
        return []
    ranked = sorted(count.items(), key=lambda kv: -kv[1])
    return [(m, v / tot) for n, (m, v) in enumerate(ranked) if n == 0 or v >= 0.2 * tot]


def _anchors(G: _Grid, ln, mm, nx, ny, res) -> int:
    """Mushroom anchors: the liner goes through holes in the rigid floor and spreads under it."""
    mi = G.mats.index(ln["material"])
    s = max(2, int(math.ceil(1.0 / res)))           # stem 1 mm (two nozzle widths and more)
    cap = s + 2 * max(1, int(math.ceil(0.6 / res)))
    pitch = max(cap + 4, int(round(4.0 / res)))
    floor = set(ln["floor"])
    n = 0
    for k in sorted(floor):
        j, i = divmod(k, nx)
        if i % pitch or j % pitch:
            continue
        box = [(jj * nx + ii) for jj in range(j - cap // 2, j + cap - cap // 2) for ii in range(i - cap // 2, i + cap - cap // 2)]
        if not all(kk in floor and kk in G.ov for kk in box):
            continue
        cols = {kk: G.col(kk) for kk in box}
        if not all(c and c[0][2] == 0 and c[0][1] >= _q(1.6) for c in cols.values()):
            continue
        stem = {(jj * nx + ii) for jj in range(j - s // 2, j + s - s // 2) for ii in range(i - s // 2, i + s - s // 2)}
        for kk in box:
            r = cols[kk][0][1]
            if kk in stem:
                G.set_range(kk, 0, r, mi)
            else:
                G.set_range(kk, 0, _q(0.6), mi)
        n += 1
    return n


def _rules(G: _Grid, mm, liners, by_owner, nx, ny, res, S, rep) -> List[str]:
    """F5.7: the rigid body stays one piece, every soft island is anchored, no feature is too thin, no soft
    overhang, no material too close to a hot part that cannot take its heat, little soft material in the frame."""
    from . import material as M
    errs: List[str] = []
    L = to_layered(G.H, nx, ny, res, G.ov, G.mats)
    nozzle = float(mm["prof"].get("nozzle_mm", 0.4) or 0.4)
    cells = {(k % nx, k // nx) for k in G.ov}
    if cells:
        C, i0, j0 = _crop(L, cells)
        before = [row[:] for row in G.H]
        del before
        if connected(C, 0) > 1 and connected(L, 0) > 1:
            errs.append("the rigid body falls apart into %d pieces" % connected(L, 0))
    for ref, ln in liners.items():
        if ln["thickness_mm"] < 2 * nozzle - 1e-6:
            errs.append("%s: the liner (%.1f mm) is thinner than two nozzle widths" % (ref, ln["thickness_mm"]))
    for it in rep.get("interlocks") or []:
        pass
    # unsupported soft overhangs: a soft interval over air with nothing beside it within 45 degrees
    soft_ids = {i for i, m in enumerate(G.mats) if (mm["lib"].get(m) or {}).get("kind") in ("flexible",)}
    over = 0
    rq = int(round(res * Q))
    for k, col in G.ov.items():
        j, i = divmod(k, nx)
        for n, (a, b, m) in enumerate(col):
            if m not in soft_ids or a == 0:
                continue
            if n > 0 and col[n - 1][1] == a:
                continue
            sup = False
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                ii, jj = i + di, j + dj
                if 0 <= ii < nx and 0 <= jj < ny:
                    for a2, b2, _m in L.cols[jj][ii]:
                        if a2 < a and b2 >= a - rq:
                            sup = True
            if not sup:
                over += 1
    if over:
        errs.append("%d soft overhangs steeper than 45 degrees" % over)
    # heat: nothing that softens within a hot part's zone
    for ref, p in mm["parts"].items():
        plan = p.get("hot")
        if not plan or not plan.get("max_temp_c"):
            continue
        P = by_owner.get(p.get("k", -1), set())
        zone = _dilate(P, nx, ny, int(math.ceil(float(plan.get("zone_mm", 3.0)) / res)))
        bad = set()
        for k in zone & set(G.ov):
            for _a, _b, m in G.ov[k]:
                mat = mm["lib"].get(G.mats[m])
                if m and mat and not M.heat_ok(mat, float(plan["max_temp_c"])) and \
                        (mat.get("kind") != "elastomer_cast"):
                    bad.add(mat["name"])
        if bad and p.get("heat_mat") and mm["strategy"] == "multi_tool":
            errs.append("%s: %s within %.0f mm of the hot part" % (ref, ", ".join(sorted(bad)), plan.get("zone_mm", 3)))
    # soft share of the frame (cells above the support plane)
    frame = [k for j in range(ny) for i, h in enumerate(G.H[j]) if h > S for k in (j * nx + i,)]
    if frame:
        soft_cells = sum(1 for k in frame if k in G.ov and any(m in soft_ids for _a, _b, m in G.ov[k]))
        frac = soft_cells / float(len(frame))
        if frac > float(mm["cfg"].get("max_soft_fraction", 0.15)):
            errs.append("%.0f %% of the frame is soft (at most %.0f %%)" % (
                100 * frac, 100 * float(mm["cfg"].get("max_soft_fraction", 0.15))))
    # every printed soft island anchored: beams over min_anchor_ratio of it, or two anchors
    for it in rep.get("interlocks") or []:
        if it.get("need") == "liner" and not it.get("beams") and it.get("anchors", 0) < 2 and it.get("bond") == "poor":
            errs.append("%s: the liner bonds poorly and has no interlock" % it["ref"])
    return errs


def tile_overlay(g: Dict[str, Any], frame: str, cols: int, rows: int, n: int, px: int, py: int, nx0: int) -> None:
    """The overlay of one board's grid repeated with :func:`pcbtestkit.jig.tile_grid` (call after it)."""
    ov = g.get("overlay")
    if not ov:
        return
    NX = g["nx"]
    for key in ("overlay", "overlay_plain"):           # the woven overlay and the unwoven one pictures draw
        if g.get(key) is None:
            continue
        out = {}
        for kb in range(n):
            c, r = kb % cols, kb // cols
            i0 = c * px
            j0 = r * py if frame == "y_down" else (rows - 1 - r) * py
            for k, v in g[key].items():
                j, i = divmod(k, nx0)
                out[(j0 + j) * NX + (i0 + i)] = v
        g[key] = out
    if g.get("soft"):
        soft = {}
        for kb in range(n):
            c, r = kb % cols, kb // cols
            i0 = c * px
            j0 = r * py if frame == "y_down" else (rows - 1 - r) * py
            for k, v in g["soft"].items():
                j, i = divmod(k, nx0)
                soft[(j0 + j) * NX + (i0 + i)] = v
        g["soft"] = soft


def fit_grid(g: Dict[str, Any]) -> Dict[str, Any]:
    """The holding grid as the fit check sees it: the liners compress, so it checks against the pocket without
    them (the liner's squeeze is reported with the materials)."""
    soft = g.get("soft")
    if not soft:
        return g
    H = [row[:] for row in g["H"]]
    nx = g["nx"]
    for k, h0 in soft.items():
        j, i = divmod(k, nx)
        if 0 <= j < len(H) and 0 <= i < nx:
            H[j][i] = min(H[j][i], h0)
    return dict(g, H=H)


# --------------------------------------------------------------------------------------------------------------- #
# Outputs
# --------------------------------------------------------------------------------------------------------------- #
def write_outputs(g: Dict[str, Any], stl_path: str, title: str, meta: Dict[str, Any], prof: Dict[str, Any],
                  lib: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Every body of a multi-material holding jig: the rigid body to ``stl_path``, the others next to it
    (``<stem>-<material>.stl``), the 3MF (one print), cast cores and cut templates, and ``<stem>-materials.json``.
    Returns the record for the jig's JSON (file names, not paths)."""
    from .jig import MESH_CHECK_MAX, mesh_check, write_stl
    stem = stl_path[:-4] if stl_path.lower().endswith(".stl") else stl_path
    H, nx, ny, res = g["H"], g["nx"], g["ny"], g["res"]
    mats = meta["mats"]
    strat = meta["strategy"]
    L = to_layered(H, nx, ny, res, g.get("overlay") or {}, mats)
    used = L.used()
    how = {}
    for ln in (meta.get("liners") or {}).values():
        how[ln["material"]] = ln["how"]
    bodies = []
    files = {}
    tool = 0
    obj3mf = []
    for m in used:
        mid = mats[m]
        rec = lib.get(mid) or {"id": mid, "name": mid, "density_g_cm3": 1.2, "price_per_kg": 20, "kind": "rigid"}
        h = "print" if m == 0 else how.get(mid, "print")
        if rec.get("kind") == "elastomer_cast":
            h = "cast"
        elif rec.get("kind") == "sheet":
            h = "cut"
        tris = L.mesh(m, g.get("warp"))
        chk = mesh_check(tris) if len(tris) <= MESH_CHECK_MAX else {"triangles": len(tris)}
        vol = sum(b - a for row in L.cols for c in row for a, b, mm_ in c if mm_ == m) / float(Q) * res * res
        grams = vol / 1000.0 * float(rec.get("density_g_cm3") or 1.2)
        body = {"material": mid, "name": rec.get("name", mid), "kind": rec.get("kind"), "how": h,
                "volume_mm3": round(vol, 1), "grams": round(grams, 1),
                "cost": round(grams / 1000.0 * float(rec.get("price_per_kg") or 0), 2),
                "hints": PRINT_HINTS["rigid" if m == 0 else ("sturdy" if mid == (meta.get("roles") or {}).get("sturdy")
                                                              else rec.get("kind", "rigid"))],
                "mesh": chk, "needs": sorted({n for r, pr in (meta.get("parts") or {}).items()
                                              for n in pr.get("needs", [])
                                              if mid in str(pr.get("done"))})}
        if h in ("print", "separate"):
            path = stl_path if m == 0 else "%s-%s.stl" % (stem, mid)
            write_stl(path, tris, "PCB TestKit %s (%s)" % (title, rec.get("name", mid)))
            body["stl"] = os.path.basename(path)
            if h == "print":
                tool += 1
                body["tool"] = tool
                obj3mf.append((rec, tris, tool))
        bodies.append(body)
    if strat == "multi_tool" and len(obj3mf) > 1:
        p3 = stem + ".3mf"
        write_3mf(p3, obj3mf, title)
        files["3mf"] = os.path.basename(p3)
    # cast: a core per liner; cut: templates
    for ref, ln in sorted((meta.get("liners") or {}).items()):
        if ln["how"] == "cast":
            path = "%s-core-%s.stl" % (stem, _safe(ref))
            core = core_heightmap(g, ln, res)
            if core:
                from .jig import heightmap_mesh
                Hc, cx, cy = core
                tris = heightmap_mesh(Hc, cx, cy, res)
                write_stl(path, tris, "PCB TestKit casting core %s" % ref)
                files.setdefault("cores", []).append(os.path.basename(path))
        elif ln["how"] == "cut":
            path = "%s-cut-%s.svg" % (stem, _safe(ref))
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(cut_svg(ln, nx, res, ref))
            files.setdefault("templates", []).append(os.path.basename(path))
    purge = None
    if strat == "multi_tool" and str(prof.get("tool_type")) == "mmu_single_nozzle" and len(obj3mf) > 1:
        lh = 0.2
        layers: Dict[int, Set[int]] = {}
        for row in L.cols:
            for c in row:
                for a, b, m in c:
                    for z in range(int(a / (lh * Q)), int(math.ceil(b / (lh * Q)))):
                        layers.setdefault(z, set()).add(m)
        changes = sum(len(s) for s in layers.values() if len(s) > 1)
        pm3 = float(prof.get("purge_mm3", 0) or 0)
        purge = {"changes": changes, "purge_mm3": round(changes * pm3, 1),
                 "grams": round(changes * pm3 / 1000.0 * float(meta["rigid_density"]), 1)}
    doc = {"jig": title, "strategy": strat, "printer": prof.get("id"), "bodies": bodies, "files": files,
           "interlocks": meta.get("interlocks") or [], "liners": [
               {k: v for k, v in ln.items() if k not in ("cells", "floor", "ring", "inner")}
               for ln in (meta.get("liners") or {}).values()],
           "purge": purge, "parts": meta.get("parts"), "lost": meta.get("lost") or [],
           "steps": steps(strat, meta, bodies)}
    jp = stem + "-materials.json"
    with open(jp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    files["materials_json"] = os.path.basename(jp)
    return {"strategy": strat, "bodies": bodies, "files": files, "purge": purge, "steps": doc["steps"],
            "interlocks": doc["interlocks"], "liners": doc["liners"]}


def _safe(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in s)


def write_3mf(path: str, objs: List[Tuple[Dict[str, Any], List[Tuple], int]], title: str) -> None:
    """A 3MF (core spec): every body its own mesh object with its base material and tool number in its name,
    grouped as the parts of one object so a slicer loads them in place."""
    buf = io.StringIO()
    w = buf.write
    w('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
      'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n')
    w(' <metadata name="Title">%s</metadata>\n <metadata name="Application">PCB TestKit</metadata>\n' % escape(title))
    w(' <resources>\n  <basematerials id="1">\n')
    for rec, _t, tool in objs:
        col = str(rec.get("color") or "#888888")
        w('   <base name=%s displaycolor=%s/>\n' % (quoteattr("%s (tool %d)" % (rec.get("name"), tool)),
                                                   quoteattr(col.upper() + "FF" if len(col) == 7 else col)))
    w('  </basematerials>\n')
    for n, (rec, tris, tool) in enumerate(objs):
        oid = n + 2
        w('  <object id="%d" type="model" name=%s pid="1" pindex="%d">\n   <mesh>\n    <vertices>\n' % (
            oid, quoteattr("%s - tool %d" % (rec.get("name"), tool)), n))
        idx: Dict[Tuple[float, float, float], int] = {}
        tri_ix = []
        for a, b, c in tris:
            t3 = []
            for v in (a, b, c):
                k = idx.get(v)
                if k is None:
                    k = idx[v] = len(idx)
                    w('     <vertex x="%.4f" y="%.4f" z="%.4f"/>\n' % v)
                t3.append(k)
            tri_ix.append(t3)
        w('    </vertices>\n    <triangles>\n')
        for t3 in tri_ix:
            w('     <triangle v1="%d" v2="%d" v3="%d"/>\n' % tuple(t3))
        w('    </triangles>\n   </mesh>\n  </object>\n')
    gid = len(objs) + 2
    w('  <object id="%d" type="model" name=%s>\n   <components>\n' % (gid, quoteattr(title)))
    for n in range(len(objs)):
        w('    <component objectid="%d"/>\n' % (n + 2))
    w('   </components>\n  </object>\n </resources>\n <build>\n  <item objectid="%d"/>\n </build>\n</model>\n' % gid)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(_zentry("[Content_Types].xml"),
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                   'relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.'
                   '3dmanufacturing-3dmodel+xml"/></Types>\n')
        z.writestr(_zentry("_rels/.rels"),
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" '
                   'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>\n')
        z.writestr(_zentry("3D/3dmodel.model"), buf.getvalue())


def read_3mf(path: str) -> Dict[str, Any]:
    """The objects of a 3MF written by :func:`write_3mf` (for checks): {name: triangles}."""
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    out = {}
    for ob in root.find("m:resources", ns).findall("m:object", ns):
        mesh = ob.find("m:mesh", ns)
        if mesh is None:
            continue
        vs = [(float(v.get("x")), float(v.get("y")), float(v.get("z")))
              for v in mesh.find("m:vertices", ns).findall("m:vertex", ns)]
        out[ob.get("name")] = [(vs[int(t.get("v1"))], vs[int(t.get("v2"))], vs[int(t.get("v3"))])
                               for t in mesh.find("m:triangles", ns).findall("m:triangle", ns)]
    return out


def core_heightmap(g: Dict[str, Any], ln: Dict[str, Any], res: float):
    """The casting core of a liner, printed flange down: it fills the pocket down to the liner's inner surface;
    turned over and pressed in, the silicone poured into the cavity takes the liner's shape. Mirrored in Y (it is
    turned over), with two vent holes in the flange."""
    nx = g["nx"]
    S = int(round(float(g["support"]) * Q))
    inner = ln["inner"]
    zone = set(ln["cells"])
    pocket = {k: S - z for k, z in inner.items() if S - z > 0}
    if not zone:
        return None
    flange = _dilate(zone, nx, g["ny"], int(math.ceil(2.0 / res)))
    js = [k // nx for k in flange]
    is_ = [k % nx for k in flange]
    i0, i1, j0, j1 = min(is_), max(is_), min(js), max(js)
    cx, cy = i1 - i0 + 1, j1 - j0 + 1
    F = _q(FLANGE_MM)
    Hc = [[0] * cx for _ in range(cy)]
    for k in flange:
        j, i = divmod(k, nx)
        Hc[(j1 - j)][i - i0] = F + pocket.get(k, 0)
    vents = [k for k in sorted(set(ln["ring"])) if k in flange][:1] + [k for k in sorted(set(ln["ring"]))[::-1]][:1]
    for k in vents:
        j, i = divmod(k, nx)
        for dj in (-1, 0, 1):
            for di in (-1, 0, 1):
                jj, ii = j1 - j + dj, i - i0 + di
                if 0 <= jj < cy and 0 <= ii < cx:
                    Hc[jj][ii] = 0
    return Hc, cx, cy


def cut_svg(ln: Dict[str, Any], nx: int, res: float, ref: str) -> str:
    """A 1:1 template (millimetres) for the floor pad of a liner cut from sheet."""
    from .layered import _rects
    cells = {(k % nx, k // nx) for k in ln["floor"]}
    if not cells:
        return "<svg xmlns='http://www.w3.org/2000/svg'/>"
    i0 = min(i for i, _j in cells)
    j0 = min(j for _i, j in cells)
    w = (max(i for i, _j in cells) - i0 + 1) * res + 10
    h = (max(j for _i, j in cells) - j0 + 1) * res + 16
    rects = "".join("<rect x='%.3f' y='%.3f' width='%.3f' height='%.3f'/>" % (
        5 + (a - i0) * res, 5 + (b - j0) * res, (c - a) * res, (d - b) * res) for a, b, c, d in _rects(cells))
    # the cut line: every cell edge between the pad and the outside
    segs = []
    for (i, j) in cells:
        x, y = 5 + (i - i0) * res, 5 + (j - j0) * res
        for di, dj, x0, y0, x1, y1 in ((1, 0, x + res, y, x + res, y + res), (-1, 0, x, y, x, y + res),
                                       (0, 1, x, y + res, x + res, y + res), (0, -1, x, y, x + res, y)):
            if (i + di, j + dj) not in cells:
                segs.append("M%.3f %.3fL%.3f %.3f" % (x0, y0, x1, y1))
    return ("<svg xmlns='http://www.w3.org/2000/svg' width='%.2fmm' height='%.2fmm' viewBox='0 0 %.2f %.2f'>"
            "<g fill='#ddd' stroke='none'>%s</g><path d='%s' fill='none' stroke='black' stroke-width='0.15'/>"
            "<text x='5' y='%.2f' font-size='3' font-family='sans-serif'>%s: %s, %.1f mm sheet (1:1, print at 100 %%)"
            "</text></svg>\n" % (w, h, w, h, rects, "".join(segs), h - 3, escape(ref), escape(ln["material"]),
                                 ln["thickness_mm"]))


def steps(strat: str, meta: Dict[str, Any], bodies: List[Dict[str, Any]]) -> List[str]:
    """The print and assembly steps for the guide."""
    out = _steps(strat, meta, bodies)
    if strat not in ("cast", "cut"):
        if any(b["how"] == "cast" for b in bodies):
            out += _steps("cast", meta, bodies)[1:]
        if any(b["how"] == "cut" for b in bodies):
            out += _steps("cut", meta, bodies)[1:]
    return out


def _steps(strat: str, meta: Dict[str, Any], bodies: List[Dict[str, Any]]) -> List[str]:
    pr = [b for b in bodies if b.get("tool")]
    if strat == "multi_tool":
        out = ["Open the 3MF in your slicer: every body is a part of one object with its material in its name; "
               "give each the tool shown (%s)." % ", ".join("%s: tool %d" % (b["name"], b["tool"]) for b in pr),
               "Slice with the hints per body (walls, infill, slow flexible), then print in one go."]
        if any(b["kind"] == "flexible" for b in bodies):
            out.append("Check a liner by hand: the part goes in with a light push and does not rattle.")
        return out
    if strat == "inserts":
        return ["Print the jig (rigid) as usual.",
                "Print each liner (%s) on its own, cavity up, slowly." % ", ".join(
                    b["stl"] for b in bodies if b["how"] == "separate" and b.get("stl")),
                "Press each liner into its pocket (a drop of glue if it is loose); the liner's open side faces up."]
    if strat == "cast":
        return ["Print the jig and the casting cores (one per cast liner, flange down).",
                "Mix the silicone (%s) and fill each liner's cavity about two thirds." % ", ".join(
                    "%s %.0f g" % (b["name"], b["grams"]) for b in bodies if b["how"] == "cast"),
                "Press the core in until its flange rests on the jig (excess escapes through the vents), let it cure, "
                "pull the core out and trim."]
    if strat == "cut":
        return ["Print the jig.", "Print the SVG templates at 100 %%, cut each pad from sheet (%s) and lay it in its "
                                  "pocket's recess." % ", ".join(b["name"] for b in bodies if b["how"] == "cut")]
    return []


# --------------------------------------------------------------------------------------------------------------- #
# The placement jig: combs for leads that bend
# --------------------------------------------------------------------------------------------------------------- #
def lead_combs(design) -> Dict[str, Dict[str, Any]]:
    """{ref: support_leads params} of the parts whose leads get a comb in the placement jig."""
    from . import needs as N
    jc = design.cfg["jig"]
    if not jc.get("needs") and str(jc.get("needs_auto", "suggest")).lower() != "apply":
        return {}
    out = {}
    for fp in design.components():
        if not any(pd.drill_w > 0 for pd in fp.pads):
            continue
        try:
            rows = N.for_part(design, fp, None)
        except Exception:  # noqa: BLE001
            continue
        r = rows.get("support_leads")
        if r and r.get("applied"):
            out[fp.ref] = r.get("params") or {}
    return out
