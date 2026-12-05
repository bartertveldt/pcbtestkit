"""Wear (A5): how many cycles the fixture's pogo pins and the jigs are rated for, and what replacing them costs.

The test plan carries it (``plan["wear"]``); the runner counts every tested board per fixture site and for the
jigs (``results/.wear.json``) and warns at 90 % of the rated life with the replacement's price
(``pcbtest_runner.py wear [--reset fixture|jig]``). Ratings: the pogo family's spring life
(``testplan.pogo_life_cycles`` to set your own) and the jig material's (lower next to a hot part: its heat need's
``max_cycles``; ``jig.life_cycles`` to set your own).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

POGO_LIFE = {"P50": 100000, "P75": 250000, "P100": 250000}
JIG_LIFE = {"pla": 3000, "petg": 8000, "abs": 8000, "asa": 8000, "pc": 15000, "pa": 15000, "pei": 20000}


def plan_wear(design, plan: Dict[str, Any], jig: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    from . import costs as K
    from . import material as M
    from . import printer as PR
    tp = design.cfg.get("testplan") or {}
    T = K.tables(design.cfg, getattr(design, "project_dir", "") or "")
    cur = T.get("currency", "EUR")
    fam = str((plan.get("pogo") or {}).get("family") or tp.get("pogo", "P75"))
    pins = len(plan.get("probes") or [])
    rated = int(tp.get("pogo_life_cycles") or POGO_LIFE.get(fam, 100000))
    pr = K.item_price(T, "pogo_%s" % fam)
    out: Dict[str, Any] = {"warn_at": 0.9, "fixture": {
        "rated_cycles": rated, "pins": pins, "family": fam,
        "replace": "about %s %.0f for %d %s pins per site" % (cur, pr[1] * pins, pins, fam)}}
    if jig:
        prof = PR.resolve(design.cfg, getattr(design, "project_dir", "") or "", getattr(design, "user_config", None))
        rid = str(((design.cfg.get("jig") or {}).get("materials") or {}).get("rigid") or
                  (prof.get("inventory") or ["pla"])[0])
        mat = M.get(rid) or {"id": rid, "family": rid, "name": rid}
        life = JIG_LIFE.get(str(mat.get("family", "")).split("-")[0], 5000)
        why = "%s jigs" % mat.get("name", rid)
        for ref, rm in (jig.get("room") or {}).items():
            c = (rm.get("heat") or {}).get("max_cycles")
            if c and int(c) < life:
                life, why = int(c), "%s next to hot %s" % (mat.get("name", rid), ref)
        own = (design.cfg.get("jig") or {}).get("life_cycles")
        if own:
            life, why = int(own), "jig.life_cycles"
        vols = [float((j.get("mesh") or {}).get("volume_mm3") or 0) for j in
                [jig, jig.get("placement") or {}] + list((jig.get("extra") or {}).values())]
        cost = sum(K.printed(T, "jig", v, mat)["unit"][1] for v in vols if v)
        out["jigs"] = {"rated_cycles": life, "why": why, "replace": "about %s %.0f to print the set again" % (cur, cost)}
    return out
