"""Printers (P1 to P5): a parameter set that describes virtually any FDM printer, presets by brand and model with
add-ons, your own catalog of printers, and the best printer for a board's jigs.

**The parameter set** (``PARAMS`` lists every field with its unit and an explanation):

- ``bed_mm`` [x, y, z]: the build volume; ``bed`` {max_c, surfaces}; ``chamber`` {enclosed, max_c, heated, filtration}.
- ``heads``: the tool heads, each ``{count, nozzle_mm, nozzle_options_mm, nozzle (features: brass, hardened,
  high_flow, high_temp, ...), max_nozzle_c, drive (direct | bowden), slots, flexible_slots, max_flow_mm3_s}``.
  ``count`` repeats one head (INDX with 8 tools: one head, count 8); ``slots`` is how many filaments feed that head
  (an AMS, an MMU: 4 or 5 on one nozzle); ``flexible_slots`` how many of them take flexible filament.
- ``head_change``: how the heads take turns: ``none`` (one head), ``toolchanger`` (INDX, Prusa XL, Snapmaker U1),
  ``idex`` (two independent carriages), ``multi_extruder`` (fixed nozzles side by side: Bambu H2D, Ultimaker S7).
  ``change_s`` {head, slot}, ``purge`` {head_mm3, slot_mm3, tower, wipe}, ``max_materials`` (a cap in one print).
- ``motion`` {kinematics, max_speed_mm_s, accel_mm_s2}, ``supports`` {breakaway, soluble}, ``costs`` {price,
  currency, power_w, hour_rate}, ``calibration`` (the coupons' values), ``inventory`` (material ids on hand).

The old flat profile fields (``tool_type``, ``tools``, ``nozzle_mm``, ``max_nozzle_c``, ``enclosed``, ``hardened``,
``purge_mm3``) are still read, and every resolved printer carries them, worked out from the parameters.

**Presets** are the files in ``pcbtestkit/printers/`` (one per brand): records with ``"type": "printer"`` (a model)
or ``"type": "addon"`` (an INDX, an AMS, a hotend: ``fits`` the models it goes on, ``excludes`` what it can't go
with, ``set`` the fields it changes, ``each_head`` what it changes on every head). Your own preset files go in
``~/.pcbtestkit/printers/`` or ``<project>/.pcbtestkit/printers/``.

**Your catalog** (``~/.pcbtestkit/printer_catalog.json``): the printers you have, each a preset with add-ons and
changes (``{"id", "name", "preset", "addons", "set", "inventory"}``) or a whole parameter set.

**Which printer**: ``printer`` in pcbtestkit.json is ``"auto"`` or ``""`` (the best printer of your catalog for the
board, :func:`choose`; with no catalog the default setup), a catalog or preset id, or an object
``{"id", "addons", ...fields}`` that changes it. The default setup is the Prusa CORE One+ with the INDX tool
changer (4 tools) and hardened nozzles: hot parts get a PA-CF zone woven into the jig, flexible liners print in the
same job.
"""
from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict, List, Optional, Tuple

from . import datalib as DL
from . import material as M

TOOL_TYPES = ("single", "idex", "toolchanger", "mmu_single_nozzle", "multi_extruder")
HEAD_CHANGES = ("none", "toolchanger", "idex", "multi_extruder")
NOZZLE_FEATURES = ("brass", "stainless", "plated_copper", "hardened", "ruby", "tungsten_carbide", "high_flow",
                   "high_temp")
ABRASION_PROOF = ("hardened", "ruby", "tungsten_carbide")
DRIVES = ("direct", "bowden")
KINEMATICS = ("bedslinger", "cartesian", "corexy", "corexz", "delta", "belt", "other")
CHAMBER_HEAT = ("none", "passive", "active")
RECORD_TYPES = ("printer", "addon")

DEFAULT_SETUP: Dict[str, Any] = {"id": "default", "name": "Prusa CORE One+ with INDX (4 tools), hardened nozzles",
                                 "preset": "prusa-core-one-plus", "addons": ["prusa-indx-4", "indx-hardened-nozzles"],
                                 "inventory": ["petg", "pa-cf", "tpu-95a", "esd-petg", "pc"]}
DEFAULT = "prusa-core-one-plus"            # the model of the default setup
FALLBACK = {"id": "generic-single", "type": "printer", "brand": "Generic", "model": "single nozzle",
            "name": "Generic single nozzle", "bed_mm": [220, 220, 250],
            "heads": [{"count": 1, "nozzle_mm": 0.4, "nozzle": ["brass"], "max_nozzle_c": 260, "drive": "direct",
                       "slots": 1, "flexible_slots": 1}],
            "head_change": "none", "chamber": {"enclosed": False}, "inventory": ["pla", "petg"]}

# Every parameter: (path, type, unit, choices or (low, high), explanation). The windows and the MCP tools show these.
PARAMS: List[Tuple[str, str, str, Any, str]] = [
    ("id", "str", "", None, "A short id, lower case with dashes (my-core-one)."),
    ("name", "str", "", None, "The name shown everywhere."),
    ("brand", "str", "", None, "The maker (Prusa Research, Bambu Lab, ...)."),
    ("model", "str", "", None, "The model, as the maker names it."),
    ("bed_mm", "list", "mm", (40, 2000), "Build volume: [x, y, z]. With a tool changer, what every tool reaches."),
    ("bed.max_c", "num", "C", (0, 200), "Hottest the bed gets."),
    ("bed.surfaces", "list", "", None, "Build plates you have (smooth PEI, textured PEI, ...): words, for the guide."),
    ("chamber.enclosed", "bool", "", None, "Closed on every side (ABS, ASA, PC and nylons need it)."),
    ("chamber.max_c", "num", "C", (0, 200), "Warmest the chamber gets (0: not heated)."),
    ("chamber.heated", "str", "", CHAMBER_HEAT, "How: none, passive (by the bed), active (its own heater)."),
    ("chamber.filtration", "bool", "", None, "A filter for fumes and particles."),
    ("heads", "list", "", None, "The tool heads: one entry per kind of head (see heads[].*)."),
    ("heads[].count", "int", "", (1, 32), "How many of this head (INDX 8-tool: 8)."),
    ("heads[].nozzle_mm", "num", "mm", (0.1, 2.0), "The nozzle fitted now."),
    ("heads[].nozzle_options_mm", "list", "mm", (0.1, 2.0), "Nozzle diameters you have or can fit."),
    ("heads[].nozzle", "list", "", NOZZLE_FEATURES, "What the nozzle is: brass, stainless, plated_copper, hardened, "
                                                   "ruby, tungsten_carbide (the last three take abrasive "
                                                   "filaments like PA-CF), high_flow, high_temp."),
    ("heads[].max_nozzle_c", "num", "C", (150, 500), "Hottest the nozzle gets."),
    ("heads[].drive", "str", "", DRIVES, "Extruder: direct (on the head; soft filaments print well) or bowden."),
    ("heads[].slots", "int", "", (1, 32), "Filaments feeding this head and switched during a print (AMS, MMU: 4 "
                                         "or 5; 1 without one)."),
    ("heads[].flexible_slots", "int", "", (0, 32), "How many of those slots take flexible filament (TPU). Most "
                                                  "filament switchers take none."),
    ("heads[].max_flow_mm3_s", "num", "mm3/s", (1, 200), "Most plastic the hotend melts per second."),
    ("head_change", "str", "", HEAD_CHANGES, "How several heads take turns: none, toolchanger, idex (two "
                                             "carriages), multi_extruder (nozzles side by side)."),
    ("change_s.head", "num", "s", (0, 600), "Seconds a head change takes."),
    ("change_s.slot", "num", "s", (0, 600), "Seconds a filament change on one head takes (unload, load, purge)."),
    ("purge.head_mm3", "num", "mm3", (0, 10000), "Plastic primed after a head change."),
    ("purge.slot_mm3", "num", "mm3", (0, 10000), "Plastic purged after a filament change on one nozzle."),
    ("purge.tower", "bool", "", None, "Prints a purge (wipe) tower."),
    ("purge.wipe", "bool", "", None, "Wipes the nozzle on a brush or a pad."),
    ("max_materials", "int|null", "", (1, 64), "Most materials in one print, if the printer limits it below its "
                                               "heads and slots."),
    ("motion.kinematics", "str", "", KINEMATICS, "bedslinger, cartesian, corexy, corexz, delta, belt or other."),
    ("motion.max_speed_mm_s", "num|null", "mm/s", (1, 2000), "Fastest travel."),
    ("motion.accel_mm_s2", "num|null", "mm/s2", (100, 100000), "Highest acceleration."),
    ("accuracy.xy_mm", "num|null", "mm", (0.01, 1.0), "How far a printed wall may land from where it should, either "
                                                     "way (null: from the motion system, 0.1 for CoreXY)."),
    ("accuracy.z_mm", "num|null", "mm", (0.01, 1.0), "How far a printed floor may land from its height, either way "
                                                    "(null: half a layer)."),
    ("accuracy.layer_mm", "num", "mm", (0.05, 0.6), "The layer height the jigs are printed with."),
    ("supports.breakaway", "bool", "", None, "Prints supports that break away (every FDM printer)."),
    ("supports.soluble", "bool", "", None, "Can print soluble supports (PVA, BVOH) with another head or slot."),
    ("costs.price", "num|null", "", (0, 1000000), "What the printer cost (for the cost of an hour)."),
    ("costs.currency", "str", "", None, "Currency of the price and the hour rate."),
    ("costs.power_w", "num|null", "W", (0, 10000), "Average power while printing."),
    ("costs.hour_rate", "num|null", "", (0, 10000), "What an hour of printing costs you (wear, power, time)."),
    ("inventory", "list", "", None, "Material ids you have for it ('pcbtestkit materials list')."),
    ("calibration", "dict", "", None, "Measured fits from the test coupons ('pcbtestkit printers calibrate')."),
    ("source", "str", "", None, "Where the values come from."),
    ("verified", "str|null", "", None, "When you checked them on your printer (a date), else null."),
]

SCHEMA: DL.Schema = {
    "id": ("str", True, None), "name": ("str", True, None), "type": ("str", False, RECORD_TYPES),
    "brand": ("str", False, None), "model": ("str", False, None), "tool_type": ("str", False, TOOL_TYPES),
    "tools": ("int", False, (1, 64)), "bed_mm": ("list", False, None), "nozzle_mm": ("num", False, (0.1, 2.0)),
    "max_nozzle_c": ("num", False, (150, 500)), "enclosed": ("bool", False, None), "hardened": ("bool", False, None),
    "purge_mm3": ("num", False, (0, 10000)), "inventory": ("list", False, None), "calibration": ("dict", False, None),
    "heads": ("list", False, None), "head_change": ("str", False, HEAD_CHANGES), "bed": ("dict", False, None),
    "chamber": ("dict", False, None), "change_s": ("dict", False, None), "purge": ("dict", False, None),
    "max_materials": ("int|null", False, (1, 64)), "motion": ("dict", False, None), "accuracy": ("dict", False, None), "supports": ("dict", False, None),
    "costs": ("dict", False, None), "fits": ("list", False, None), "excludes": ("list", False, None),
    "requires": ("list", False, None), "set": ("dict", False, None), "each_head": ("dict", False, None),
    "kind": ("str", False, None), "note": ("str", False, None), "source": ("str", False, None),
    "verified": ("str|null", False, None), "preset": ("str", False, None), "addons": ("list", False, None),
}
LEGACY = ("tool_type", "tools", "nozzle_mm", "max_nozzle_c", "enclosed", "hardened", "purge_mm3")
CATALOG_FILE = "printer_catalog.json"


# --------------------------------------------------------------------------------------------------------------- #
# Records: loading, expanding, add-ons
# --------------------------------------------------------------------------------------------------------------- #
def load(project_dir: str = "") -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    """({id: record}, warnings): every preset and add-on file (built in, yours, the project's)."""
    return DL.load("printers", project_dir)


def presets(project_dir: str = "") -> Dict[str, Dict[str, Any]]:
    return {k: v for k, v in load(project_dir)[0].items() if v.get("type", "printer") == "printer"}


def addons(project_dir: str = "") -> Dict[str, Dict[str, Any]]:
    return {k: v for k, v in load(project_dir)[0].items() if v.get("type") == "addon"}


def addons_for(model_id: str, project_dir: str = "") -> List[Dict[str, Any]]:
    """The add-ons that fit a model, in file order."""
    return [a for a in addons(project_dir).values() if model_id in (a.get("fits") or [])]


def brands(project_dir: str = "") -> Dict[str, List[str]]:
    """{brand: [model ids]} of the presets, brands and models sorted by name."""
    out: Dict[str, List[str]] = {}
    pre = presets(project_dir)
    for pid, p in pre.items():
        out.setdefault(str(p.get("brand") or "Other"), []).append(pid)
    return {b: sorted(v, key=lambda i: str(pre[i].get("model") or pre[i].get("name") or i).lower())
            for b, v in sorted(out.items(), key=lambda kv: (kv[0] == "Generic", kv[0].lower()))}


def _merge(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """``b`` over ``a``: dicts merge, everything else (lists too) is replaced."""
    out = dict(a)
    for k, v in (b or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _flat_to_heads(p: Dict[str, Any]) -> None:
    """A 1.3 profile (tool_type, tools, nozzle_mm, ...) as heads."""
    tools = max(1, int(p.get("tools", 1) or 1))
    tt = str(p.get("tool_type") or "single")
    head = {"nozzle_mm": float(p.get("nozzle_mm", 0.4) or 0.4),
            "nozzle": ["hardened"] if p.get("hardened") else ["brass"],
            "max_nozzle_c": float(p.get("max_nozzle_c", 260) or 260), "drive": "direct", "slots": 1,
            "flexible_slots": 1}
    if tt == "mmu_single_nozzle":
        p["heads"] = [dict(head, count=1, slots=tools, flexible_slots=1)]
        p.setdefault("head_change", "none")
        p.setdefault("purge", {"slot_mm3": float(p.get("purge_mm3", 0) or 0), "tower": True})
    elif tt == "single" or tools == 1:
        p["heads"] = [dict(head, count=1)]
        p.setdefault("head_change", "none")
    else:
        p["heads"] = [dict(head, count=tools)]
        p.setdefault("head_change", tt if tt in HEAD_CHANGES else "toolchanger")
        p.setdefault("purge", {"head_mm3": float(p.get("purge_mm3", 0) or 0)})
    p.setdefault("chamber", {"enclosed": bool(p.get("enclosed"))})


def _apply_legacy(p: Dict[str, Any], over: Dict[str, Any]) -> None:
    """Flat 1.3 fields given in an override change the parameters they stand for."""
    heads = p.get("heads") or []
    if "hardened" in over:
        for h in heads:
            feats = [f for f in (h.get("nozzle") or []) if f not in ABRASION_PROOF and f != "brass"]
            h["nozzle"] = (["hardened"] + feats) if over["hardened"] else (feats or ["brass"])
    if "max_nozzle_c" in over:
        for h in heads:
            h["max_nozzle_c"] = float(over["max_nozzle_c"])
    if "nozzle_mm" in over:
        for h in heads:
            h["nozzle_mm"] = float(over["nozzle_mm"])
    if "enclosed" in over:
        p.setdefault("chamber", {})["enclosed"] = bool(over["enclosed"])
    if "tools" in over or "tool_type" in over:
        q = {k: p.get(k) for k in LEGACY}
        q.update({k: over[k] for k in LEGACY if k in over})
        q["tools"] = over.get("tools", summary_tools(p))
        q["tool_type"] = over.get("tool_type", p.get("tool_type"))
        q["nozzle_mm"] = (heads[0] if heads else {}).get("nozzle_mm", 0.4)
        q["max_nozzle_c"] = max([float(h.get("max_nozzle_c", 260)) for h in heads] or [260])
        q["hardened"] = any(_abrasion_proof(h) for h in heads)
        for k in ("heads", "head_change", "purge"):
            p.pop(k, None)
        _flat_to_heads(q)
        p.update({k: q[k] for k in ("heads", "head_change") if k in q})
        if "purge" in q:
            p["purge"] = q["purge"]


def _abrasion_proof(h: Dict[str, Any]) -> bool:
    return any(f in ABRASION_PROOF for f in (h.get("nozzle") or []))


def summary_tools(p: Dict[str, Any]) -> int:
    """How many materials one print can have: every head times its slots, capped by ``max_materials``."""
    n = sum(max(1, int(h.get("count", 1) or 1)) * max(1, int(h.get("slots", 1) or 1)) for h in p.get("heads") or [])
    cap = p.get("max_materials")
    return max(1, min(n, int(cap)) if cap else n)


def expand(rec: Dict[str, Any]) -> Dict[str, Any]:
    """A printer record with every section filled in and the 1.3 summary fields worked out."""
    p = copy.deepcopy(DL.public(rec))
    if not p.get("heads"):
        _flat_to_heads(p)
    heads = []
    for h in p.get("heads") or []:
        h = dict(h)
        h["count"] = max(1, int(h.get("count", 1) or 1))
        h["nozzle_mm"] = float(h.get("nozzle_mm", 0.4) or 0.4)
        h.setdefault("nozzle_options_mm", [h["nozzle_mm"]])
        h["nozzle"] = [str(f).lower() for f in (h.get("nozzle") or ["brass"])]
        h["max_nozzle_c"] = float(h.get("max_nozzle_c", 260) or 260)
        h["drive"] = str(h.get("drive") or "direct").lower()
        h["slots"] = max(1, int(h.get("slots", 1) or 1))
        h["flexible_slots"] = max(0, min(h["slots"], int(h.get("flexible_slots", 1 if h["slots"] == 1 else 0))))
        heads.append(h)
    p["heads"] = heads
    p.setdefault("type", "printer")
    p["head_change"] = str(p.get("head_change") or ("none" if sum(h["count"] for h in heads) == 1 else "toolchanger"))
    p["bed_mm"] = [float(x) for x in (p.get("bed_mm") or [220, 220, 250])][:3]
    if len(p["bed_mm"]) == 2:
        p["bed_mm"].append(250.0)
    p["bed"] = _merge({"max_c": 100, "surfaces": []}, p.get("bed") or {})
    p["chamber"] = _merge({"enclosed": False, "max_c": 0, "heated": "none", "filtration": False}, p.get("chamber") or {})
    p["change_s"] = _merge({"head": 0, "slot": 0}, p.get("change_s") or {})
    p["purge"] = _merge({"head_mm3": 0, "slot_mm3": 0, "tower": False, "wipe": False}, p.get("purge") or {})
    p["motion"] = _merge({"kinematics": "other", "max_speed_mm_s": None, "accel_mm_s2": None}, p.get("motion") or {})
    p["accuracy"] = _merge({"xy_mm": None, "z_mm": None, "layer_mm": 0.2}, p.get("accuracy") or {})
    p["supports"] = _merge({"breakaway": True, "soluble": False}, p.get("supports") or {})
    p["costs"] = _merge({"price": None, "currency": "EUR", "power_w": None, "hour_rate": None}, p.get("costs") or {})
    p.setdefault("calibration", {})
    p["inventory"] = [str(x).lower() for x in p.get("inventory") or []]
    p.setdefault("max_materials", None)
    # the 1.3 summary
    n_heads = sum(h["count"] for h in heads)
    p["tools"] = summary_tools(p)
    if n_heads > 1:
        p["tool_type"] = p["head_change"] if p["head_change"] in TOOL_TYPES else "toolchanger"
    else:
        p["tool_type"] = "mmu_single_nozzle" if p["tools"] > 1 else "single"
    p["nozzle_mm"] = heads[0]["nozzle_mm"] if heads else 0.4
    p["max_nozzle_c"] = max([h["max_nozzle_c"] for h in heads] or [260])
    p["enclosed"] = bool(p["chamber"].get("enclosed"))
    p["hardened"] = any(_abrasion_proof(h) for h in heads)
    p["purge_mm3"] = float(p["purge"].get("slot_mm3") if p["tool_type"] == "mmu_single_nozzle" else
                           p["purge"].get("head_mm3") or 0)
    for k in ("fits", "excludes", "each_head", "set", "preset", "addons_ok"):
        p.pop(k, None)
    return p


def compose(preset_id: str, addon_ids: Optional[List[str]] = None, over: Optional[Dict[str, Any]] = None,
            project_dir: str = "", lib: Optional[Dict[str, Dict[str, Any]]] = None) -> Tuple[Dict[str, Any], List[str]]:
    """(printer, errors): a preset with add-ons and your changes, expanded."""
    lib = lib if lib is not None else load(project_dir)[0]
    errs: List[str] = []
    base = lib.get(str(preset_id))
    if base is None or base.get("type", "printer") != "printer":
        return expand(FALLBACK), ["no printer preset %r ('pcbtestkit printers presets' lists them)" % preset_id]
    p = copy.deepcopy(DL.public(base))
    names = []
    chosen = [str(a) for a in (addon_ids or [])]
    for aid in chosen:
        a = lib.get(aid)
        if a is None or a.get("type") != "addon":
            errs.append("no add-on %r" % aid)
            continue
        if preset_id not in (a.get("fits") or []):
            errs.append("%s does not fit the %s" % (a.get("name", aid), base.get("name", preset_id)))
            continue
        clash = [x for x in chosen if x in (a.get("excludes") or []) and x != aid]
        if clash:
            errs.append("%s can't go with %s" % (a.get("name", aid), ", ".join(
                (lib.get(x) or {}).get("name", x) for x in clash)))
            continue
        missing = [x for x in a.get("requires") or [] if x not in chosen]
        if missing:
            errs.append("%s needs %s" % (a.get("name", aid), ", ".join((lib.get(x) or {}).get("name", x)
                                                                       for x in missing)))
            continue
        p = _merge(p, a.get("set") or {})
        if a.get("each_head"):
            p["heads"] = [_merge(h, a["each_head"]) for h in p.get("heads") or []]
        names.append(str(a.get("short") or a.get("name") or aid))
    if names:
        p["name"] = "%s + %s" % (base.get("name", preset_id), " + ".join(names))
    p["preset"] = str(preset_id)
    p["addons"] = chosen
    over = dict(over or {})
    if over:
        legacy = {k: over.pop(k) for k in LEGACY if k in over}
        p = _merge(p, over)
        if legacy:
            _apply_legacy(p, legacy)
    out = expand(p)
    out["preset"] = str(preset_id)
    out["addons"] = chosen
    return out, errs


# --------------------------------------------------------------------------------------------------------------- #
# What a printer prints
# --------------------------------------------------------------------------------------------------------------- #
def tool_list(prof: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every head as its own tool (T0, T1, ...): {"tool", "head", nozzle fields, "slots", "flexible_slots"}."""
    out: List[Dict[str, Any]] = []
    heads = prof["heads"] if prof.get("heads") and "bed" in prof else expand(prof)["heads"]
    for i, h in enumerate(heads):
        for _k in range(max(1, int(h.get("count", 1) or 1))):
            out.append(dict(h, tool="T%d" % len(out), head=i))
    return out


def _head_why_not(prof: Dict[str, Any], h: Dict[str, Any], mat: Dict[str, Any]) -> str:
    pr = mat.get("print") or {}
    if float(pr.get("nozzle_c", 0) or 0) > float(h.get("max_nozzle_c", 260)):
        return "%s needs a %d C nozzle (the printer reaches %d C)" % (mat["name"], pr["nozzle_c"],
                                                                     h.get("max_nozzle_c", 260))
    if pr.get("hardened_nozzle") and not _abrasion_proof(h):
        return "%s needs a hardened nozzle" % mat["name"]
    if mat.get("kind") == "flexible":
        if int(h.get("flexible_slots", 1)) < 1:
            return "%s is flexible: the printer's filament feeders don't take it" % mat["name"]
        try:
            shore = float(str(mat.get("shore") or "95A").upper().rstrip("AD"))
        except ValueError:
            shore = 95.0
        if shore < 90 and str(h.get("drive", "direct")) == "bowden":
            return "%s (shore %s) needs a direct-drive extruder" % (mat["name"], mat.get("shore"))
    return ""


def can_print(prof: Dict[str, Any], mat: Dict[str, Any]) -> Tuple[bool, str]:
    """(printable, why not) for a material on a printer (any of its heads)."""
    if not mat.get("printed"):
        return False, "%s is not printed (a sheet or a cast material)" % mat["name"]
    p = prof if prof.get("heads") and "bed" in prof else expand(prof)
    pr = mat.get("print") or {}
    if pr.get("enclosure") and not p.get("chamber", {}).get("enclosed", p.get("enclosed")):
        return False, "%s needs an enclosed printer" % mat["name"]
    bed_c = float(pr.get("bed_c", 0) or 0)
    if bed_c and bed_c > float((p.get("bed") or {}).get("max_c") or 0) + 5:
        return False, "%s needs a %d C bed (the printer's reaches %d C)" % (mat["name"], bed_c,
                                                                          (p.get("bed") or {}).get("max_c") or 0)
    whys = [_head_why_not(p, h, mat) for h in p.get("heads") or []]
    if any(not w for w in whys):
        return True, ""
    return False, whys[0] if whys else "the printer has no heads"


# V1.4: how far a wall lands from where it should on a printer whose accuracy is not given, by its motion system
XY_BY_KINEMATICS = {"corexy": 0.1, "cartesian": 0.1, "corexz": 0.12, "bedslinger": 0.15, "delta": 0.2, "belt": 0.2,
                    "other": 0.15}
# how much a printed part shrinks as it cools (%), by material family, where the material does not say (shrink_pct)
SHRINK_BY_FAMILY = {"pla": 0.3, "petg": 0.4, "abs": 0.7, "asa": 0.6, "pc": 0.7, "pa": 1.0, "pei": 0.6, "tpu": 0.5,
                    "tpe": 0.5, "peba": 0.5}


def tolerance(prof: Dict[str, Any], material: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """V1.4: how accurately this printer prints a jig in ``material``: {"xy_mm" (walls, either way), "z_mm" (floors),
    "layer_mm", "shrink_pct", "why"}. From the printer's ``accuracy`` where given, else its motion system, its nozzle
    and half a layer; the material's shrink (``shrink_pct``, else its family's)."""
    acc = prof.get("accuracy") or {}
    why = []
    layer = float(acc.get("layer_mm") or 0.2)
    if acc.get("xy_mm"):
        xy = float(acc["xy_mm"])
        why.append("walls +-%.2f mm (the printer's accuracy)" % xy)
    else:
        kin = str((prof.get("motion") or {}).get("kinematics") or "other")
        xy = XY_BY_KINEMATICS.get(kin, 0.15)
        noz = float(prof.get("nozzle_mm") or 0.4)
        if noz > 0.4:
            xy += 0.25 * (noz - 0.4)                  # a wider nozzle rounds corners more
        why.append("walls +-%.2f mm (%s%s)" % (xy, kin, ", %.1f mm nozzle" % noz if noz > 0.4 else ""))
    if acc.get("z_mm"):
        z = float(acc["z_mm"])
        why.append("floors +-%.2f mm (the printer's accuracy)" % z)
    else:
        z = layer / 2.0
        why.append("floors +-%.2f mm (half a %.2f mm layer)" % (z, layer))
    shrink = 0.0
    if material:
        if material.get("shrink_pct") is not None:
            shrink = float(material["shrink_pct"])
        else:
            shrink = SHRINK_BY_FAMILY.get(str(material.get("family") or "").lower(), 0.4)
        why.append("%s shrinks up to %.1f %%" % (material.get("name") or material.get("id"), shrink))
    return {"xy_mm": round(xy, 3), "z_mm": round(z, 3), "layer_mm": layer, "shrink_pct": shrink,
            "material": (material or {}).get("id"), "printer": prof.get("id"), "why": why}


def fit_tolerance(design) -> Optional[Dict[str, Any]]:
    """:func:`tolerance` of the printer this board's jigs are made for, in their rigid material (as the multi-material
    planner picks it). None when it cannot be worked out."""
    try:
        from . import material as M
        prof = for_design(design)
        pdir = getattr(design, "project_dir", "") or ""
        lib = M.library(design.cfg, pdir)
        want = ((design.cfg.get("jig") or {}).get("materials") or {}).get("rigid")
        rigid = lib.get(str(want or "").lower()) or next(
            (m for m in on_hand(prof, design.cfg, pdir) if m.get("kind") == "rigid"), None) or lib.get("pla")
        return tolerance(prof, rigid)
    except Exception:  # noqa: BLE001 - the fixed bands then
        return None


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


def assign(prof: Dict[str, Any], mats: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Which tool prints which material, in precedence order (the first is the jig's own material): {"tools":
    {material id: "T1"}, "dropped": [ids with no tool left], "why": {id: why not}}. A head with several slots takes
    several materials (purged between them); a material goes to the tool that suits it and is needed least by the
    materials after it."""
    tools = tool_list(prof)
    cap = int(prof.get("max_materials") or 0) or 10 ** 6
    free = {t["tool"]: [int(t.get("slots", 1)), int(t.get("flexible_slots", 0))] for t in tools}
    out: Dict[str, str] = {}
    dropped: List[str] = []
    why: Dict[str, str] = {}
    seen: List[str] = []
    for i, m in enumerate(mats):
        if m["id"] in seen:
            continue
        seen.append(m["id"])
        if len(out) >= cap:
            dropped.append(m["id"])
            why[m["id"]] = "the printer prints at most %d materials at once" % cap
            continue
        flex = m.get("kind") == "flexible"
        ok = [t for t in tools if not _head_why_not(prof, t, m) and free[t["tool"]][0] > 0 and
              (not flex or free[t["tool"]][1] > 0)]
        if not ok:
            dropped.append(m["id"])
            why[m["id"]] = next((_head_why_not(prof, t, m) for t in tools if _head_why_not(prof, t, m)),
                                "every tool that prints it is taken")
            continue
        rest = [x for x in mats[i + 1:] if x["id"] not in seen]

        def demand(t):
            return sum(1 for x in rest if not _head_why_not(prof, t, x)) + (2 if t.get("flexible_slots", 0) and
                                                                           not flex else 0)
        t = min(ok, key=lambda t: (demand(t), -free[t["tool"]][0], t["tool"]))
        free[t["tool"]][0] -= 1
        if flex:
            free[t["tool"]][1] -= 1
        else:
            free[t["tool"]][1] = min(free[t["tool"]][1], free[t["tool"]][0])
        out[m["id"]] = t["tool"]
    return {"tools": out, "dropped": dropped, "why": why}


def describe(prof: Dict[str, Any]) -> str:
    """One line: heads, nozzle, temperatures, bed."""
    p = expand(prof) if "bed" not in prof else prof
    hs = []
    for h in p["heads"]:
        feats = "/".join(f for f in h.get("nozzle") or [] if f != "brass") or "brass"
        hs.append("%s%g mm %s nozzle%s to %d C%s" % (
            "%d x " % h["count"] if h["count"] > 1 else "", h["nozzle_mm"], feats, "s" if h["count"] > 1 else "",
            h["max_nozzle_c"], (", %d filaments each" % h["slots"]) if h["slots"] > 1 else ""))
    return "%s; %s; bed %s mm to %d C%s" % (
        "; ".join(hs), {"none": "one head", "toolchanger": "tool changer", "idex": "IDEX",
                        "multi_extruder": "nozzles side by side"}.get(p["head_change"], p["head_change"]),
        " x ".join("%g" % x for x in p["bed_mm"]), (p.get("bed") or {}).get("max_c") or 0,
        ", enclosed" + (" (chamber to %d C)" % p["chamber"]["max_c"] if p["chamber"].get("max_c") else "")
        if p["chamber"].get("enclosed") else "")


def prints(prof: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None, project_dir: str = ""
           ) -> Tuple[List[str], Dict[str, str]]:
    """([material ids it prints], {material id: why not}) over the whole material library."""
    ok, no = [], {}
    for mid, m in sorted(M.library(cfg, project_dir).items()):
        if not m.get("printed"):
            continue
        good, why = can_print(prof, m)
        if good:
            ok.append(mid)
        else:
            no[mid] = why
    return ok, no


def param_info(path: str) -> Optional[Tuple[str, str, str, Any, str]]:
    """The PARAMS row of a path (``heads[0].nozzle_mm`` finds ``heads[].nozzle_mm``)."""
    import re
    key = re.sub(r"\[\d*\]", "[]", path)
    return next((r for r in PARAMS if r[0] == key), None)


def parse_value(path: str, text: Any) -> Any:
    """A parameter's value from text (or as given), checked against its type and range; ValueError if wrong."""
    info = param_info(path)
    if info is None:
        raise ValueError("unknown parameter %r ('pcbtestkit printers params' lists them)" % path)
    _p, typ, unit, extra, _t = info
    if not isinstance(text, str):
        v = text
    elif typ.startswith("num") or typ.startswith("int"):
        t = text.strip().lower()
        if "null" in typ and t in ("", "null", "none", "-"):
            return None
        try:
            v = int(t) if typ.startswith("int") else float(t.replace(",", "."))
        except ValueError:
            raise ValueError("%s must be a number%s" % (path, (" (%s)" % unit) if unit else ""))
    elif typ == "bool":
        if text.strip().lower() not in ("true", "false", "yes", "no", "1", "0", "on", "off"):
            raise ValueError("%s is yes or no" % path)
        v = text.strip().lower() in ("true", "yes", "1", "on")
    elif typ == "list":
        v = [x.strip() for x in text.replace(";", ",").split(",") if x.strip()]
        if unit in ("mm", "C"):
            try:
                v = [float(x) for x in v]
            except ValueError:
                raise ValueError("%s is a list of numbers" % path)
    elif typ == "dict":
        try:
            v = json.loads(text) if text.strip() else {}
        except ValueError:
            raise ValueError("%s is a JSON object" % path)
    else:
        v = text.strip()
        if "null" in typ and v.lower() in ("", "null", "none"):
            return None
    if isinstance(extra, tuple) and extra and isinstance(extra[0], (int, float)) and not isinstance(extra[0], bool):
        vals = v if isinstance(v, list) else [v]
        for x in vals:
            if isinstance(x, (int, float)) and not (extra[0] <= x <= extra[1]):
                raise ValueError("%s: %g is outside %g to %g%s" % (path, x, extra[0], extra[1],
                                                                   (" " + unit) if unit else ""))
    elif isinstance(extra, tuple) and extra:
        vals = v if isinstance(v, list) else [v]
        bad = [x for x in vals if x not in extra]
        if bad:
            raise ValueError("%s: %s is not one of %s" % (path, ", ".join(map(str, bad)), ", ".join(extra)))
    return v


def set_param(rec: Dict[str, Any], path: str, value: Any) -> None:
    """Set one parameter of a printer record (or of a catalog entry's ``set``) by its path: ``chamber.max_c``,
    ``heads[1].slots``, ``heads[].nozzle`` (every head)."""
    import re
    parts = path.split(".")
    cur: Any = rec
    for k, part in enumerate(parts):
        last = k == len(parts) - 1
        m = re.match(r"^(\w+)\[(\d*)\]$", part)
        if m:
            lst = cur.setdefault(m.group(1), [])
            idx = range(len(lst)) if m.group(2) == "" else [int(m.group(2))]
            for i in idx:
                if i >= len(lst):
                    raise ValueError("%s: there is no head %d" % (path, i))
            if last:
                for i in idx:
                    lst[i] = value
                return
            rest = ".".join(parts[k + 1:])
            for i in idx:
                set_param(lst[i], rest, value)
            return
        if last:
            cur[part] = value
            return
        cur = cur.setdefault(part, {})


# --------------------------------------------------------------------------------------------------------------- #
# Your catalog (~/.pcbtestkit/printer_catalog.json)
# --------------------------------------------------------------------------------------------------------------- #
def catalog_path() -> str:
    from . import settings
    return os.path.join(settings.home(), CATALOG_FILE)


def catalog() -> Dict[str, Any]:
    """{"printers": [entries], "default": id or ""}."""
    try:
        with open(catalog_path(), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    d["printers"] = [e for e in d.get("printers") or [] if isinstance(e, dict) and e.get("id")]
    d.setdefault("default", "")
    return d


def save_catalog(d: Dict[str, Any]) -> None:
    from . import settings
    os.makedirs(settings.home(), exist_ok=True)
    tmp = catalog_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"printers": d.get("printers") or [], "default": d.get("default") or ""}, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, catalog_path())


def entry_printer(entry: Dict[str, Any], project_dir: str = "", lib: Optional[Dict[str, Dict[str, Any]]] = None
                  ) -> Tuple[Dict[str, Any], List[str]]:
    """(printer, errors) of a catalog entry: a preset with add-ons and changes, or a whole parameter set."""
    lib = lib if lib is not None else load(project_dir)[0]
    e = DL.public(entry)
    if e.get("preset"):
        over = {k: v for k, v in e.items() if k not in ("id", "name", "preset", "addons", "set")}
        over = _merge(over, e.get("set") or {})
        p, errs = compose(str(e["preset"]), list(e.get("addons") or []), over, project_dir, lib)
    else:
        p, errs = expand(e), []
    p["id"] = str(e.get("id") or p.get("id"))
    if e.get("name"):
        p["name"] = str(e["name"])
    p["catalog"] = True
    return p, errs


def edit_entry(entry: Dict[str, Any], path: str, value: Any, project_dir: str = "") -> Dict[str, Any]:
    """A catalog entry with one parameter changed (text is parsed and checked: ValueError). A preset-based entry
    keeps the change in its ``set``; a change to a head copies the preset's heads there first."""
    v = parse_value(path, value)
    e = copy.deepcopy(entry)
    if path in ("id", "name", "inventory") or not e.get("preset"):
        set_param(e, path, v)
        return e
    st = e.setdefault("set", {})
    if path.startswith("heads") and "heads" not in st:
        cur, _err = entry_printer(e, project_dir)
        st["heads"] = [{k: h[k] for k in ("count", "nozzle_mm", "nozzle_options_mm", "nozzle", "max_nozzle_c",
                                          "drive", "slots", "flexible_slots", "max_flow_mm3_s") if k in h}
                       for h in cur["heads"]]
    set_param(st, path, v)
    return e


def your_printers(project_dir: str = "") -> Dict[str, Dict[str, Any]]:
    """{id: printer} of your catalog, in its order."""
    lib = load(project_dir)[0]
    out: Dict[str, Dict[str, Any]] = {}
    for e in catalog()["printers"]:
        p, _errs = entry_printer(e, project_dir, lib)
        out[p["id"]] = p
    return out


def check(entry: Dict[str, Any], project_dir: str = "") -> Dict[str, Any]:
    """Check a printer (a catalog entry or a whole parameter set): {"ok", "errors", "warnings", "printer",
    "summary", "prints", "cannot"}. Nothing is saved."""
    errs: List[str] = []
    warns: List[str] = []
    if not isinstance(entry, dict):
        return {"ok": False, "errors": ["a printer is an object"], "warnings": []}
    e = DL.public(entry)
    if not str(e.get("id") or "").strip():
        errs.append("give an id (lower case, dashes: my-core-one)")
    elif not all(c.isalnum() or c in "-_." for c in str(e["id"])):
        errs.append("the id %r may only have letters, digits, dashes, dots and underscores" % e["id"])
    if not e.get("preset"):
        if not e.get("name"):
            errs.append("give a name")
        errs += DL.check_fields(e, SCHEMA, str(e.get("id") or "printer"))
    p, cerrs = entry_printer(e, project_dir)
    errs += cerrs
    errs += _check_params(p)
    for mid in p.get("inventory") or []:
        m = M.get(str(mid), None, project_dir)
        if m is None:
            errs.append("inventory names an unknown material %r" % mid)
        elif not can_print(p, m)[0]:
            warns.append("%s is on hand but this printer can't print it: %s" % (mid, can_print(p, m)[1]))
    if not p.get("inventory"):
        warns.append("no materials on hand (inventory): the jigs fall back to PLA")
    ok_ids, no = prints(p, None, project_dir)
    if not p.get("source") and not e.get("preset"):
        warns.append("say where the values come from (source), so they can be checked")
    return {"ok": not errs, "errors": errs, "warnings": warns, "printer": p, "summary": describe(p),
            "tools": p["tools"], "prints": ok_ids, "cannot": no}


def _check_params(p: Dict[str, Any]) -> List[str]:
    errs = []
    bed = p.get("bed_mm") or []
    if not (2 <= len(bed) <= 3 and all(isinstance(x, (int, float)) and 40 <= x <= 2000 for x in bed)):
        errs.append("bed_mm must be [x, y, z], 40 to 2000 mm")
    if not p.get("heads"):
        errs.append("a printer needs at least one head")
    for i, h in enumerate(p.get("heads") or []):
        w = "heads[%d]" % i
        if not 0.1 <= float(h.get("nozzle_mm", 0)) <= 2.0:
            errs.append("%s: nozzle_mm must be 0.1 to 2 mm" % w)
        if not 150 <= float(h.get("max_nozzle_c", 0)) <= 500:
            errs.append("%s: max_nozzle_c must be 150 to 500 C" % w)
        bad = [f for f in h.get("nozzle") or [] if f not in NOZZLE_FEATURES]
        if bad:
            errs.append("%s: unknown nozzle features %s (known: %s)" % (w, ", ".join(bad), ", ".join(NOZZLE_FEATURES)))
        if h.get("drive") not in DRIVES:
            errs.append("%s: drive must be direct or bowden" % w)
        if int(h.get("flexible_slots", 0)) > int(h.get("slots", 1)):
            errs.append("%s: more flexible slots than slots" % w)
    if p.get("head_change") not in HEAD_CHANGES:
        errs.append("head_change must be one of %s" % ", ".join(HEAD_CHANGES))
    if p.get("head_change") == "none" and sum(int(h.get("count", 1)) for h in p.get("heads") or []) > 1:
        errs.append("several heads need a head_change (toolchanger, idex or multi_extruder)")
    if (p.get("chamber") or {}).get("heated") not in CHAMBER_HEAT:
        errs.append("chamber.heated must be none, passive or active")
    if (p.get("motion") or {}).get("kinematics") not in KINEMATICS:
        errs.append("motion.kinematics must be one of %s" % ", ".join(KINEMATICS))
    return errs


def add(entry: Dict[str, Any], replace: bool = False, make_default: bool = False, project_dir: str = ""
        ) -> Dict[str, Any]:
    """Add a printer to your catalog (checked first). {"ok", "id", "errors", "warnings", "replaced"}."""
    r = check(entry, project_dir)
    if not r["ok"]:
        return {"ok": False, "errors": r["errors"], "warnings": r["warnings"]}
    d = catalog()
    e = DL.public(entry)
    ids = [x["id"] for x in d["printers"]]
    replaced = e["id"] in ids
    if replaced and not replace:
        return {"ok": False, "errors": ["you have a printer %r already (replace it, or give another id)" % e["id"]],
                "warnings": r["warnings"]}
    if replaced:
        d["printers"][ids.index(e["id"])] = e
    else:
        d["printers"].append(e)
    if make_default or not d.get("default"):
        d["default"] = e["id"]
    save_catalog(d)
    return {"ok": True, "id": e["id"], "errors": [], "warnings": r["warnings"], "replaced": replaced,
            "summary": r["summary"], "default": d["default"]}


def remove(pid: str) -> bool:
    d = catalog()
    keep = [e for e in d["printers"] if e["id"] != pid]
    if len(keep) == len(d["printers"]):
        return False
    d["printers"] = keep
    if d.get("default") == pid:
        d["default"] = keep[0]["id"] if keep else ""
    save_catalog(d)
    return True


def set_default(pid: str) -> bool:
    d = catalog()
    if pid not in [e["id"] for e in d["printers"]]:
        return False
    d["default"] = pid
    save_catalog(d)
    return True


def export(path: str, ids: Optional[List[str]] = None, whole: bool = True) -> int:
    """Write your printers to a file to share: {"records": [...]}, each a whole parameter set (``whole``) or the
    catalog entry as it is. A printers file: it can be imported, or put in a printers folder as presets."""
    return export_entries(catalog()["printers"], path, ids, whole)


def export_entries(entries: List[Dict[str, Any]], path: str, ids: Optional[List[str]] = None, whole: bool = True) -> int:
    """:func:`export` of the given catalog entries (the Printers window's, before they are saved)."""
    lib = load()[0]
    recs = []
    for e in entries:
        if ids and e["id"] not in ids:
            continue
        if whole:
            p, _e = entry_printer(e, "", lib)
            p = {k: v for k, v in p.items() if k not in LEGACY and k not in ("catalog", "preset", "addons")}
            if e.get("preset"):
                p["source"] = "preset %s%s" % (e["preset"], (" with " + ", ".join(e.get("addons") or []))
                                                if e.get("addons") else "")
            recs.append(p)
        else:
            recs.append(dict(e))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"records": recs}, fh, indent=2)
        fh.write("\n")
    return len(recs)


def import_file(path: str, replace: bool = False) -> Dict[str, Any]:
    """Add every printer of a file (one record, a list, or {"records": [...]}) to your catalog."""
    recs, _t, err = DL.read_file(path)
    if err:
        return {"ok": False, "added": [], "errors": [err]}
    added, errors = [], []
    for r in recs:
        r = DL.public(r)
        if r.get("type") == "addon":
            continue
        r.pop("type", None)
        res = add(r, replace=replace)
        if res["ok"]:
            added.append(res["id"])
        else:
            errors += ["%s: %s" % (r.get("id", "?"), e) for e in res["errors"]]
    return {"ok": not errors and bool(added), "added": added, "errors": errors}


# --------------------------------------------------------------------------------------------------------------- #
# The printer of a project
# --------------------------------------------------------------------------------------------------------------- #
def default_printer(project_dir: str = "") -> Dict[str, Any]:
    """Your catalog's default printer, else the default setup (CORE One+ with INDX and hardened nozzles)."""
    yours = your_printers(project_dir)
    d = catalog().get("default")
    if d in yours:
        return yours[d]
    if yours:
        return next(iter(yours.values()))
    p, _e = entry_printer(DEFAULT_SETUP, project_dir)
    p["catalog"] = False
    return p


def _lookup(pid: str, project_dir: str) -> Optional[Dict[str, Any]]:
    yours = your_printers(project_dir)
    if pid in yours:
        return yours[pid]
    lib = load(project_dir)[0]
    rec = lib.get(pid)
    if rec is not None and rec.get("type", "printer") == "printer":
        p, _e = compose(pid, [], None, project_dir, lib)
        p["id"] = pid
        return p
    if pid == DEFAULT_SETUP["id"]:
        p, _e = entry_printer(DEFAULT_SETUP, project_dir, lib)
        return p
    return None


def resolve(cfg: Dict[str, Any], project_dir: str = "", user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The printer this project prints on, without looking at the board: pcbtestkit.json ``printer`` (an id of
    your catalog or of a preset, or an object that changes one), else settings.json ``printer`` (1.3), else your
    catalog's default, else the default setup. ``batch.bed_mm`` of ``user`` (the project's own settings) sets the bed.
    ``auto`` needs the board: :func:`for_design`."""
    from . import settings
    want = cfg.get("printer")
    if not want or want == "auto":
        want = settings.load().get("printer") or ""
    base_id = want if isinstance(want, str) else str((want or {}).get("id") or (want or {}).get("preset") or "")
    prof = None
    if base_id and base_id != "auto":
        prof = _lookup(base_id, project_dir)
    if prof is None:
        prof = default_printer(project_dir)
    if isinstance(want, dict):
        over = {k: v for k, v in want.items() if k not in ("id", "preset", "addons")}
        if want.get("addons") is not None or want.get("preset"):
            pre = str(want.get("preset") or prof.get("preset") or base_id)
            adds = list(want.get("addons") if want.get("addons") is not None else prof.get("addons") or [])
            p2, _e = compose(pre, adds, None, project_dir)
            p2["id"] = prof["id"] if prof.get("catalog") else pre
            prof = p2
        if over:
            legacy = {k: over.pop(k) for k in LEGACY if k in over}
            prof = expand(_merge(prof, over))
            if legacy:
                _apply_legacy(prof, legacy)
                prof = expand(prof)
    prof = dict(prof)
    user_bed = (((user if user is not None else cfg) or {}).get("batch") or {}).get("bed_mm")
    if user_bed and not (isinstance(want, dict) and "bed_mm" in want):
        prof["bed_mm"] = [float(x) for x in list(user_bed)[:2]] + list(prof.get("bed_mm", [0, 0, 250])[2:3])
    prof["inventory"] = [str(x).lower() for x in prof.get("inventory") or []]
    return prof


def for_design(design) -> Dict[str, Any]:
    """The printer for this board's jigs: as :func:`resolve`, and with ``printer`` "auto" (or nothing set while you
    have printers in your catalog) the best of your printers for the board (:func:`choose`). Kept on the design."""
    cfg = design.cfg
    key = json.dumps([cfg.get("printer"), ((getattr(design, "user_config", None) or {}).get("batch") or {})
                      .get("bed_mm"), _catalog_stamp()], sort_keys=True, default=str)
    cache = getattr(design, "_printer_cache", None)
    if cache and cache[0] == key:
        return cache[1]
    pdir = getattr(design, "project_dir", "") or ""
    want = cfg.get("printer")
    prof = None
    if (not want or want == "auto") and len(your_printers(pdir)) > 1:
        from . import settings
        if want == "auto" or not settings.load().get("printer"):
            ch = choose(design)
            try:
                design._printer_choice = ch
            except AttributeError:
                pass
            if ch.get("chosen"):
                prof = dict(ch["printer"])
                prof["inventory"] = [str(x).lower() for x in prof.get("inventory") or []]
                user_bed = ((getattr(design, "user_config", None) or {}).get("batch") or {}).get("bed_mm")
                if user_bed:
                    prof["bed_mm"] = [float(x) for x in list(user_bed)[:2]] + list(prof["bed_mm"][2:3])
    if prof is None:
        prof = resolve(cfg, pdir, getattr(design, "user_config", None))
    try:
        design._printer_cache = (key, prof)
    except AttributeError:
        pass
    return prof


def _catalog_stamp() -> str:
    try:
        st = os.stat(catalog_path())
        return "%d-%d" % (st.st_mtime_ns, st.st_size)
    except OSError:
        return ""


# --------------------------------------------------------------------------------------------------------------- #
# The best printer for a board (P4)
# --------------------------------------------------------------------------------------------------------------- #
HEAT_MATERIALS = ("petg", "asa", "pc", "pa12", "pa-cf", "pei-1010")


def board_needs(design) -> Dict[str, Any]:
    """What the board's jigs ask of a printer: {"jig_mm" [x, y] one jig, "pair_mm" the hinged pair printed
    unfolded, "hot": {ref: max C}, "min_hdt_c", "flexible": [refs], "esd": [refs]}. Kept on the design."""
    key = json.dumps(design.cfg.get("jig"), sort_keys=True, default=str)
    got = getattr(design, "_board_needs", None)
    if got and got[0] == key:
        return got[1]
    out = _board_needs(design)
    try:
        design._board_needs = (key, out)
    except AttributeError:
        pass
    return out


def explain(design, pid: str) -> Dict[str, Any]:
    """What a printer choice of the KiCad window does for this board: "auto" (the best of your printers) or an id.
    {"printer", "how", "why", "lacks"}."""
    pdir = getattr(design, "project_dir", "") or ""
    yours = your_printers(pdir)
    if pid == "auto" and len(yours) > 1:
        ch = choose(design, yours)
        return {"printer": ch["printer"], "how": "the best of your %d printers for this board" % len(yours),
                "why": ch["why"], "lacks": ch["lacks"], "tools": ch["tools"]}
    p = default_printer(pdir) if pid == "auto" else (_lookup(pid, pdir) or default_printer(pdir))
    how = ("your printer" if yours else "the default setup: add your printers with Printers...") if pid == "auto" \
        else ("one of your printers" if pid in yours else "a preset")
    r = rate(p, board_needs(design), design.cfg, pdir)
    return {"printer": p, "how": how, "why": r["why"], "lacks": r["lacks"], "tools": r.get("tools") or {}}


def _board_needs(design) -> Dict[str, Any]:
    from . import heat as H
    from . import needs as N
    from .jig import select_parts
    jc = design.cfg["jig"]
    bb = design.board.outline_bbox()
    m = float(jc.get("margin_mm", 8.0) or 8.0)
    w, h = bb.w + 2 * m, bb.h + 2 * m
    try:
        held = select_parts(design)[0]
    except Exception:  # noqa: BLE001 - no parts: nothing held
        held = []
    hot = H.hot_parts(design, held)
    out: Dict[str, Any] = {"jig_mm": [round(w, 1), round(h, 1)], "pair_mm": [round(2 * w + 6, 1), round(h, 1)],
                           "hot": {}, "flexible": [], "esd": [], "min_hdt_c": 0.0}
    for fp in held:
        try:
            nd = N.for_part(design, fp, hot.get(fp.ref))
        except Exception:  # noqa: BLE001 - a bad need never costs the choice
            continue
        ht = nd.get("heat")
        if ht and ht.get("applied"):
            t = float((ht.get("params") or {}).get("max_temp_c") or 150)
            out["hot"][fp.ref] = t
            hdt = (ht.get("params") or {}).get("min_hdt_c")
            out["min_hdt_c"] = max(out["min_hdt_c"], float(hdt) if hdt not in (None, "auto") else t + 20.0)
        if any((nd.get(n) or {}).get("applied") for n in ("flex", "cushion", "retain")):
            out["flexible"].append(fp.ref)
        if (nd.get("esd") or {}).get("applied"):
            out["esd"].append(fp.ref)
    return out


def _fits(bed: List[float], size: List[float]) -> bool:
    return (size[0] <= bed[0] and size[1] <= bed[1]) or (size[0] <= bed[1] and size[1] <= bed[0])


def rate(prof: Dict[str, Any], need: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None, project_dir: str = ""
         ) -> Dict[str, Any]:
    """How well one printer makes this board's jigs: {"ok", "score", "why" [what it does], "lacks" [what it
    can't], "materials" {role: id}, "tools" {id: tool}}."""
    p = prof if "bed" in prof else expand(prof)
    hand = on_hand(p, cfg, project_dir)
    why: List[str] = []
    lacks: List[str] = []
    score = 0.0
    bed = p["bed_mm"][:2]
    if _fits(bed, need["pair_mm"]):
        score += 3
        why.append("the hinged pair prints in one piece on its %g x %g mm bed" % tuple(bed))
    elif _fits(bed, need["jig_mm"]):
        score += 1
        lacks.append("the hinged pair does not fit its %g x %g mm bed unfolded: two pieces on a pin" % tuple(bed))
    else:
        return {"ok": False, "score": -1, "why": [], "lacks": ["one jig (%g x %g mm) does not fit its %g x %g mm bed" % (
            need["jig_mm"][0], need["jig_mm"][1], bed[0], bed[1])], "materials": {}, "tools": {}}
    rigid = [m for m in hand if m["kind"] == "rigid"]
    if not rigid:
        return {"ok": False, "score": -1, "why": why, "lacks": lacks + ["no rigid material on hand that it prints"],
                "materials": {}, "tools": {}}
    base = rigid[0]
    mats = {"rigid": base}
    if need["hot"]:
        hdt = need["min_hdt_c"]
        if float(base.get("hdt_c") or 0) >= hdt:
            score += 3
            why.append("its %s takes the hot parts' heat (HDT %d C, %d C needed)" % (base["name"], base["hdt_c"], hdt))
        else:
            hm = next((m for mid in HEAT_MATERIALS for m in hand if m["id"] == mid and
                       float(m.get("hdt_c") or 0) >= hdt), None)
            if hm and multi_material(p):
                mats["heat"] = hm
                score += 4
                why.append("hot parts (%s) get a %s zone woven into the jig (HDT %d C, %d C needed)" % (
                    ", ".join(sorted(need["hot"])[:4]), hm["name"], hm["hdt_c"], hdt))
            elif hm:
                score += 2
                lacks.append("one material per print: the whole jig in %s for the hot parts, or heat inserts" %
                             hm["name"])
            else:
                lacks.append("no material on hand that takes %d C: the hot parts get heat-resistant inserts" % hdt)
    if need["flexible"]:
        fl = [m for m in hand if m["kind"] == "flexible"]
        if fl and multi_material(p):
            mats["flexible"] = fl[0]
            score += 3
            why.append("flexible liners (%s) in %s, in the same print" % (", ".join(sorted(need["flexible"])[:4]),
                                                                          fl[0]["name"]))
        elif fl:
            score += 1
            lacks.append("flexible liners printed apart and pressed in (one material per print)")
        else:
            lacks.append("no flexible filament it prints: liners cast in silicone or cut from sheet")
    if need["esd"]:
        es = next((m for m in hand if M.esd_safe(m) and m["kind"] == "rigid"), None)
        if es and (es["id"] == base["id"] or multi_material(p)):
            mats["esd"] = es
            score += 1
            why.append("ESD-safe zones in %s" % es["name"])
        else:
            lacks.append("no ESD-safe material in the same print")
    order = [mats[k] for k in ("rigid", "heat", "flexible", "esd") if k in mats]
    asg = assign(p, order)
    for mid in asg["dropped"]:
        role = next(k for k, v in mats.items() if v["id"] == mid)
        if role != "rigid":
            score -= 2 if role in ("heat", "flexible") else 1
            lacks.append("no free tool for the %s material (%s)" % (role, asg["why"].get(mid, "")))
    if p["chamber"].get("enclosed"):
        score += 0.2
    return {"ok": True, "score": round(score, 2), "why": why, "lacks": lacks,
            "materials": {k: v["id"] for k, v in mats.items()}, "tools": asg["tools"]}


def choose(design, candidates: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The best printer for this board's jigs from your catalog (or ``candidates``): the one that meets the most
    needs; between equals the simplest (fewest tools), then the cheapest hour. {"chosen", "printer", "why",
    "lacks", "materials", "tools", "candidates" [{id, name, ok, score, why, lacks}], "needs"}."""
    pdir = getattr(design, "project_dir", "") or ""
    cands = candidates if candidates is not None else your_printers(pdir)
    if not cands:
        p = default_printer(pdir)
        cands = {p["id"]: p}
    need = board_needs(design)
    rows = []
    for pid, p in cands.items():
        r = rate(p, need, design.cfg, pdir)
        rows.append(dict(r, id=pid, name=p.get("name", pid), printer=p))
    good = [r for r in rows if r["ok"]]

    def key(r):
        hr = (r["printer"].get("costs") or {}).get("hour_rate")
        return (-r["score"], int(r["printer"].get("tools", 1)), float(hr) if hr is not None else 1e9, r["id"])
    good.sort(key=key)
    best = good[0] if good else None
    out = {"chosen": best["id"] if best else "", "printer": best["printer"] if best else default_printer(pdir),
           "why": best["why"] if best else [], "lacks": best["lacks"] if best else
           ["none of your printers can make this board's jigs"], "materials": best["materials"] if best else {},
           "tools": best["tools"] if best else {}, "needs": need,
           "candidates": [{k: r[k] for k in ("id", "name", "ok", "score", "why", "lacks")}
                          for r in sorted(rows, key=lambda r: (not r["ok"], key(r)))]}
    if best and len(good) > 1:
        nxt = good[1]
        if nxt["score"] == best["score"]:
            out["why"] = out["why"] + ["%s does as much with fewer tools or a cheaper hour" % best["name"]]
    return out


def report(design) -> Dict[str, Any]:
    """The printer of a run for the jig's JSON and the guide: {"id", "name", "summary", "how" (how it was picked),
    "why", "lacks", "materials", "tools", "candidates"}."""
    prof = for_design(design)
    want = design.cfg.get("printer")
    ch = getattr(design, "_printer_choice", None)
    yours = your_printers(getattr(design, "project_dir", "") or "")
    if ch and ch.get("chosen") == prof.get("id"):
        how = "the best of your %d printers for this board" % len(yours)
        r = ch
    else:
        if want and want != "auto":
            how = "set for this board"
        elif prof.get("catalog"):
            how = "your printer" if len(yours) == 1 else "your default printer"
        else:
            how = "the default setup (no printers in your catalog yet: Printers... in the KiCad window)"
        r = rate(prof, board_needs(design), design.cfg, getattr(design, "project_dir", "") or "")
    out = {"id": prof.get("id"), "name": prof.get("name"), "summary": describe(prof), "how": how,
           "why": list(r.get("why") or []), "lacks": list(r.get("lacks") or []),
           "materials": dict(r.get("materials") or {}), "tools": dict(r.get("tools") or {}),
           "inventory": list(prof.get("inventory") or [])}
    if ch and ch.get("candidates"):
        out["candidates"] = [{k: c[k] for k in ("id", "name", "ok", "score", "lacks")} for c in ch["candidates"]]
    return out


def plan_text(ch: Dict[str, Any]) -> List[str]:
    """The choice in words, for the guide and the CLI."""
    out = ["%s for the jigs" % ch["printer"].get("name", ch.get("chosen"))]
    out += ["- " + w for w in ch.get("why") or []]
    out += ["- not possible: " + w for w in ch.get("lacks") or []]
    if ch.get("tools"):
        out.append("- tools: " + ", ".join("%s %s" % (t, m) for m, t in sorted(ch["tools"].items(),
                                                                             key=lambda kv: kv[1])))
    return out


# --------------------------------------------------------------------------------------------------------------- #
# The data check (pcbtestkit printers validate)
# --------------------------------------------------------------------------------------------------------------- #
def _run_test(vec: Dict[str, Any], recs: Dict[str, Dict[str, Any]]) -> str:
    pid = str(vec.get("printer"))
    if pid not in recs:
        return "unknown printer %r" % pid
    p, errs = compose(pid, list(vec.get("addons") or []), vec.get("set"), "", recs)
    if vec.get("check") == "compose":
        got: Any = not errs
    elif errs:
        return "; ".join(errs)
    elif vec.get("check") == "can_print":
        m = M.get(str(vec.get("material")))
        if m is None:
            return "unknown material %r" % vec.get("material")
        got = can_print(p, m)[0]
    elif vec.get("check") == "multi":
        got = multi_material(p)
    elif vec.get("check") == "tools":
        got = p["tools"]
    elif vec.get("check") == "bed":
        got = p["bed_mm"]
    elif vec.get("check") == "assign":
        mats = [M.get(str(x)) for x in vec.get("materials") or []]
        if any(m is None for m in mats):
            return "unknown material in %r" % vec.get("materials")
        got = sorted(assign(p, mats)["dropped"])  # type: ignore[arg-type]
    else:
        return "unknown check %r" % vec.get("check")
    want = vec.get("expect")
    if isinstance(want, list) and isinstance(got, list) and all(isinstance(x, (int, float)) for x in want):
        return "" if [float(x) for x in got] == [float(x) for x in want] else "got %r, expected %r" % (got, want)
    return "" if got == want else "got %r, expected %r" % (got, want)


def _extra(rec: Dict[str, Any]) -> List[str]:
    errs = []
    if rec.get("type", "printer") == "addon":
        if not rec.get("fits"):
            errs.append("an add-on names the models it fits (fits)")
        if not (rec.get("set") or rec.get("each_head")):
            errs.append("an add-on changes something (set, each_head)")
        return errs
    for k in ("brand", "model"):
        if not rec.get(k) and not str(rec.get("_file", "")).startswith("generic"):
            errs.append("a preset names its %s" % k)
    p = expand(rec)
    errs += _check_params(p)
    if rec.get("heads") is None and "bed_mm" not in rec:
        errs.append("bed_mm must be [x, y] or [x, y, z] in mm")
    for mid in rec.get("inventory") or []:
        if M.get(str(mid)) is None:
            errs.append("inventory names an unknown material %r" % mid)
    if rec.get("tool_type") == "single" and int(rec.get("tools", 1)) != 1:
        errs.append("a single-nozzle printer has one tool")
    return errs


def validate(paths: Optional[List[str]] = None, project_dir: str = "") -> Dict[str, Any]:
    r = DL.validate_kind("printers", SCHEMA, _run_test, paths, project_dir, _extra)
    if not paths:
        lib = load(project_dir)[0]
        for aid, a in lib.items():
            if a.get("type") != "addon":
                continue
            for pid in a.get("fits") or []:
                if pid not in lib:
                    r["errors"].append("%s: fits an unknown printer %r" % (aid, pid))
            for x in list(a.get("excludes") or []) + list(a.get("requires") or []):
                if x not in lib:
                    r["errors"].append("%s: names an unknown add-on %r" % (aid, x))
        r["ok"] = not r["errors"]
    return r
