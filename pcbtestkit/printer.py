"""Printer profiles (``pcbtestkit/printers/*.json``): bed, number of tools, what the printer can print, what is on
hand. ``printer`` in pcbtestkit.json (or in settings.json for every project) is a profile id or an object that
overrides a profile's fields (``{"id": "generic-idex", "inventory": ["petg", "tpu-95a", "pa-cf"]}``).
``batch.bed_mm`` stays an alias for the bed. Generic profiles ship instead of brand names.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from . import datalib as DL
from . import material as M

TOOL_TYPES = ("single", "idex", "toolchanger", "mmu_single_nozzle")
SCHEMA: DL.Schema = {
    "id": ("str", True, None), "name": ("str", True, None), "tool_type": ("str", True, TOOL_TYPES),
    "tools": ("int", True, (1, 16)), "bed_mm": ("list", True, None), "nozzle_mm": ("num", True, (0.1, 2.0)),
    "max_nozzle_c": ("num", True, (150, 500)), "enclosed": ("bool", True, None), "hardened": ("bool", True, None),
    "purge_mm3": ("num", False, (0, 10000)), "inventory": ("list", True, None), "calibration": ("dict", False, None),
}
DEFAULT = "generic-single"


def load(project_dir: str = "") -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    return DL.load("printers", project_dir)


def resolve(cfg: Dict[str, Any], project_dir: str = "", user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The printer this project prints on: pcbtestkit.json ``printer``, else settings.json ``printer``, else the
    generic single-nozzle profile; ``batch.bed_mm`` of ``user`` (the project's own settings) sets the bed."""
    from . import settings
    lib, _w = load(project_dir)
    want = cfg.get("printer")
    if not want:
        want = settings.load().get("printer")
    base_id = want if isinstance(want, str) else (want or {}).get("id") or DEFAULT
    prof = dict(lib.get(str(base_id)) or lib.get(DEFAULT) or {"id": DEFAULT, "name": "generic", "tool_type": "single",
                                                              "tools": 1, "bed_mm": [220, 220, 250], "nozzle_mm": 0.4,
                                                              "max_nozzle_c": 260, "enclosed": False, "hardened": False,
                                                              "purge_mm3": 0, "inventory": ["pla", "petg"]})
    if isinstance(want, dict):
        prof.update({k: v for k, v in want.items() if k != "id"})
    user_bed = (((user if user is not None else cfg) or {}).get("batch") or {}).get("bed_mm")
    if user_bed and not (isinstance(want, dict) and "bed_mm" in want):
        prof["bed_mm"] = list(user_bed) + list(prof.get("bed_mm", [0, 0, 250])[2:3])
    prof.pop("_file", None)
    prof["inventory"] = [str(x).lower() for x in prof.get("inventory") or []]
    return prof


def can_print(prof: Dict[str, Any], mat: Dict[str, Any]) -> Tuple[bool, str]:
    """(printable, why not) for a material on a printer."""
    if not mat.get("printed"):
        return False, "%s is not printed (a sheet or a cast material)" % mat["name"]
    pr = mat.get("print") or {}
    if float(pr.get("nozzle_c", 0)) > float(prof.get("max_nozzle_c", 260)):
        return False, "%s needs a %d C nozzle (the printer reaches %d C)" % (mat["name"], pr["nozzle_c"],
                                                                         prof.get("max_nozzle_c", 260))
    if pr.get("enclosure") and not prof.get("enclosed"):
        return False, "%s needs an enclosed printer" % mat["name"]
    if pr.get("hardened_nozzle") and not prof.get("hardened"):
        return False, "%s needs a hardened nozzle" % mat["name"]
    return True, ""


def on_hand(prof: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None, project_dir: str = "") -> List[Dict[str, Any]]:
    """The materials on hand that this printer can print, in the inventory's order."""
    lib = M.library(cfg, project_dir)
    out = []
    for mid in prof.get("inventory") or []:
        m = lib.get(mid)
        if m and can_print(prof, m)[0]:
            out.append(m)
    return out


def multi_material(prof: Dict[str, Any]) -> bool:
    return int(prof.get("tools", 1)) > 1


def _run_test(vec: Dict[str, Any], recs: Dict[str, Dict[str, Any]]) -> str:
    p = recs.get(str(vec.get("printer")))
    if p is None:
        return "unknown printer %r" % vec.get("printer")
    if vec.get("check") == "can_print":
        m = M.get(str(vec.get("material")))
        if m is None:
            return "unknown material %r" % vec.get("material")
        got: Any = can_print(p, m)[0]
    elif vec.get("check") == "multi":
        got = multi_material(p)
    else:
        return "unknown check %r" % vec.get("check")
    return "" if got == vec.get("expect") else "got %r, expected %r" % (got, vec.get("expect"))


def _extra(rec: Dict[str, Any]) -> List[str]:
    errs = []
    bed = rec.get("bed_mm") or []
    if not (2 <= len(bed) <= 3 and all(isinstance(x, (int, float)) and x > 0 for x in bed)):
        errs.append("bed_mm must be [x, y] or [x, y, z] in mm")
    for mid in rec.get("inventory") or []:
        if M.get(str(mid)) is None:
            errs.append("inventory names an unknown material %r" % mid)
    if rec.get("tool_type") == "single" and int(rec.get("tools", 1)) != 1:
        errs.append("a single-nozzle printer has one tool")
    return errs


def validate(paths: Optional[List[str]] = None, project_dir: str = "") -> Dict[str, Any]:
    return DL.validate_kind("printers", SCHEMA, _run_test, paths, project_dir, _extra)
