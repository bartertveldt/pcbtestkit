"""The materials a jig can be made of (``pcbtestkit/materials/*.json``, data like the class systems): filaments for
the printer and sheets or cast silicone for inserts. ``pcbtestkit materials list|show ID|validate``.

Your own: a file in ``~/.pcbtestkit/materials/`` or ``<project>/.pcbtestkit/materials/``, or inline in
pcbtestkit.json (``"materials": [{"id": ..., ...}]``). A later record with the same id replaces an earlier one.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from . import datalib as DL

KINDS = ("rigid", "flexible", "elastomer_cast", "sheet")
BOND = ("good", "fair", "poor")
SCHEMA: DL.Schema = {
    "id": ("str", True, None), "name": ("str", True, None), "family": ("str", True, None),
    "kind": ("str", True, KINDS), "shore": ("str|null", False, None),
    "modulus_mpa": ("num", True, (0.01, 300000)), "elongation_pct": ("num", False, (0, 5000)),
    "tensile_mpa": ("num", False, (0, 5000)), "interlayer_ratio": ("num", False, (0.05, 1.0)),
    "poisson": ("num", False, (0.0, 0.499)), "hdt_c": ("num|null", True, (0, 500)),
    "max_service_c": ("num", True, (0, 500)), "density_g_cm3": ("num", True, (0.01, 25)),
    "price_per_kg": ("num", True, (0, 100000)), "currency": ("str", False, None),
    "print": ("dict|null", True, None), "surface_resistivity_ohm": ("num|null", False, (1, 1e16)),
    "thermal_conductivity_w_mk": ("num|null", False, (0, 500)), "chemical": ("dict", False, None),
    "bonds_with": ("dict", True, None), "color": ("str", False, None), "printed": ("bool", True, None),
    "source": ("str", False, None), "verified": ("str|null", False, None),
}


def _extra(rec: Dict[str, Any]) -> List[str]:
    errs = []
    if rec.get("printed") and not isinstance(rec.get("print"), dict):
        errs.append("a printed material needs 'print' (nozzle_c, bed_c, enclosure, hardened_nozzle, max_flow_mm3_s)")
    if isinstance(rec.get("print"), dict):
        errs += DL.check_fields(rec["print"], {"nozzle_c": ("num", True, (100, 500)), "bed_c": ("num", True, (0, 200)),
                                               "enclosure": ("bool", True, None), "hardened_nozzle": ("bool", True, None),
                                               "max_flow_mm3_s": ("num", True, (0.1, 100))}, "print")
    for k, v in (rec.get("bonds_with") or {}).items():
        if v not in BOND:
            errs.append("bonds_with[%s] = %r is not good, fair or poor" % (k, v))
    if rec.get("kind") in ("flexible", "elastomer_cast") and not rec.get("shore"):
        errs.append("a flexible material needs its shore hardness (e.g. '95A')")
    return errs


def load(cfg: Optional[Dict[str, Any]] = None, project_dir: str = "") -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    return DL.load("materials", project_dir, (cfg or {}).get("materials") if isinstance((cfg or {}).get("materials"), list)
                   else None)


_CACHE: Dict[str, Dict[str, Dict[str, Any]]] = {}


def library(cfg: Optional[Dict[str, Any]] = None, project_dir: str = "") -> Dict[str, Dict[str, Any]]:
    key = project_dir + "|" + repr((cfg or {}).get("materials"))
    if key not in _CACHE:
        _CACHE[key] = load(cfg, project_dir)[0]
    return _CACHE[key]


def get(mid: str, cfg: Optional[Dict[str, Any]] = None, project_dir: str = "") -> Optional[Dict[str, Any]]:
    return library(cfg, project_dir).get(str(mid or "").lower())


def heat_ok(mat: Dict[str, Any], temp_c: float, margin: float = 20.0) -> bool:
    """The material may sit next to something at ``temp_c``: its HDT (or, for silicone and sheets, the service
    temperature) is at least ``temp_c`` + ``margin``."""
    lim = mat.get("hdt_c")
    if lim is None:
        lim = float(mat.get("max_service_c") or 0.0) + margin       # sheets and silicone: rated service temperature
    return float(lim) >= float(temp_c) + margin


def bond(a: Dict[str, Any], b: Dict[str, Any]) -> str:
    if a["id"] == b["id"]:
        return "good"
    x = (a.get("bonds_with") or {}).get(b["id"]) or (b.get("bonds_with") or {}).get(a["id"])
    if x:
        return x
    return "good" if a.get("family") == b.get("family") else "poor"


def esd_safe(mat: Dict[str, Any]) -> bool:
    r = mat.get("surface_resistivity_ohm")
    return r is not None and 1e4 <= float(r) <= 1e11


def _run_test(vec: Dict[str, Any], recs: Dict[str, Dict[str, Any]]) -> str:
    c = vec.get("check")
    m = recs.get(str(vec.get("material") or vec.get("a") or ""))
    if m is None:
        return "unknown material %r" % (vec.get("material") or vec.get("a"))
    if c == "heat_ok":
        got: Any = heat_ok(m, float(vec["temp_c"]))
    elif c == "bond":
        o = recs.get(str(vec.get("b")))
        if o is None:
            return "unknown material %r" % vec.get("b")
        got = bond(m, o)
    elif c == "esd":
        got = esd_safe(m)
    elif c == "kind":
        got = m.get("kind")
    else:
        return "unknown check %r" % c
    return "" if got == vec.get("expect") else "got %r, expected %r" % (got, vec.get("expect"))


def validate(paths: Optional[List[str]] = None, project_dir: str = "") -> Dict[str, Any]:
    return DL.validate_kind("materials", SCHEMA, _run_test, paths, project_dir, _extra)


def rows(lib: Dict[str, Dict[str, Any]]) -> List[List[Any]]:
    """Compact rows [id, name, kind, shore, hdt_c, price_per_kg, printed]."""
    return [[m["id"], m["name"], m["kind"], m.get("shore"), m.get("hdt_c"), m.get("price_per_kg"), m.get("printed")]
            for m in sorted(lib.values(), key=lambda m: (KINDS.index(m.get("kind", "rigid")) if m.get("kind") in KINDS
                                                         else 9, m["id"]))]
