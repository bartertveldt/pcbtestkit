"""Part needs: what a part asks of the jig (a flexible liner, heat resistance, a cushion, ...).

Every need has a short name, a plain description, presets for people who want one choice and parameters for people
who want to tune everything; every parameter has a default that suits most parts, and ``"auto"`` means "derived
from the part". They are written in pcbtestkit.json under ``jig.needs``, keyed by references, values or footprint
names with wildcards (the most specific key wins, then the later one)::

    "jig": {"needs": {"J1": {"flex": "medium", "heat": "hot"}, "C1*": {"flex": {"tolerance_mm": 0.6}},
                      "Y1": {"cushion": "gentle"}, "*": {"polarity_key": "auto"}},
            "needs_auto": "suggest"}

A need's value is a preset name, ``true`` (the default preset), ``false`` / ``"off"`` (switched off even when
suggested) or an object of parameters (``"preset"`` may name the preset they start from).

The toolkit suggests needs (``rules.json``, data with test vectors). ``jig.needs_auto``: ``suggest`` (default: shown,
the jig unchanged until accepted), ``apply`` (used unless switched off) or ``off``. One exception keeps 1.2.0 jigs as
they were: the ``heat`` need of a part that :mod:`pcbtestkit.heat` finds hot is applied (``jig.hot_parts``
"auto"), as the heat-insert room always was.

The jig builder asks :func:`for_parts` for every held part's needs and :func:`room` for the room they add.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
STATES = ("accepted", "suggested", "off")

# --------------------------------------------------------------------------------------------------------------- #
# The catalogue. Parameter spec: {"type", "default", "desc", optional "range", "choices", "unit"}.
# Types: num, int, bool, enum, list (of choices), str, rects ([[x0, y0, x1, y1], ...] in part coordinates),
# size3 ([w, l, h] mm), "num|auto", "enum|auto".
# --------------------------------------------------------------------------------------------------------------- #
_ZONES = ["all", "ends", "pins"]
CATALOGUE: Dict[str, Dict[str, Any]] = {
    "flex": {
        "title": "Flexible liner",
        "desc": "A flexible liner forms around the part, for parts whose size varies or that stick out further "
                "than their 3D model (a ground pin, an electrolytic's diameter).",
        "default_preset": "medium",
        "presets": {"soft": {"shore": "85A", "pattern": "gyroid:30%"}, "medium": {"shore": "95A", "pattern": "solid"},
                    "firm": {"shore": "95A", "pattern": "ribs:1.2/2.0"}},
        "params": {
            "tolerance_mm": {"type": "num|auto", "default": "auto", "range": [0, 3], "unit": "mm",
                             "desc": "How much the part's size varies (auto: from the package tolerance table)."},
            "squeeze_mm": {"type": "num", "default": 0.15, "range": [0, 1], "unit": "mm",
                           "desc": "How much the liner presses on a part of nominal size."},
            "shore": {"type": "enum", "default": "95A", "choices": ["70A", "85A", "90A", "95A"],
                      "desc": "Softness of the liner."},
            "thickness_mm": {"type": "num|auto", "default": "auto", "range": [0.8, 5], "unit": "mm",
                             "desc": "Liner thickness (auto: 3 x (tolerance + squeeze), 1.2..3.0)."},
            "coverage": {"type": "list", "default": ["floor", "walls"], "choices": ["floor", "walls", "top", "pins"],
                         "desc": "Which faces of the pocket the liner covers."},
            "zones": {"type": "enum|rects", "default": "all", "choices": _ZONES,
                      "desc": "Where along the part: all, ends, pins, or rectangles in part coordinates."},
            "pattern": {"type": "str", "default": "solid",
                        "desc": "solid, gyroid:N%, ribs:W/G or honeycomb:N% (softer at lower density)."},
            "pin_tolerance_mm": {"type": "num|auto", "default": "auto", "range": [0, 2], "unit": "mm",
                                 "desc": "Extra soft column under single pins that stick out (auto: shell pins)."},
            "retain": {"type": "enum", "default": "none", "choices": ["none", "light", "firm"],
                       "desc": "An undercut lip in the liner that keeps the part in."},
        },
    },
    "heat": {
        "title": "Heat",
        "desc": "The jig survives soldering heat at this part: extra room, a heat-resistant zone or an insert, and "
                "a cool-down before the board is lifted out.",
        "default_preset": "hot",
        "presets": {"warm": {"max_temp_c": 100}, "hot": {"max_temp_c": 150},
                    "very_hot": {"max_temp_c": 230, "vent": True}},
        "params": {
            "max_temp_c": {"type": "num", "default": 150, "range": [40, 400], "unit": "C",
                           "desc": "The highest temperature the jig may see next to the part."},
            "process": {"type": "enum", "default": "iron", "choices": ["iron", "hot_air", "selective", "reflow"],
                        "desc": "How the part is soldered: sets the typical temperature and time."},
            "solder": {"type": "enum|num", "default": "sac305", "choices": ["sac305", "sn63pb37", "snbi"],
                       "desc": "Solder alloy (or its melting point in C), for the working temperature."},
            "duration_s": {"type": "num|auto", "default": "auto", "range": [1, 3600], "unit": "s",
                           "desc": "Time the part is heated per pass (auto: joints x 4 s)."},
            "room_xy_mm": {"type": "num", "default": 1.0, "range": [0, 10], "unit": "mm",
                           "desc": "Extra room around the part's walls (horizontal only)."},
            "room_z_mm": {"type": "num|auto", "default": "auto", "range": [0, 10], "unit": "mm",
                          "desc": "Extra depth under the part (auto: the insert's thickness with method insert, else 0)."},
            "contact": {"type": "enum", "default": "ribs", "choices": ["full", "ribs", "points", "none"],
                        "desc": "How the jig touches the part (ribs and points: a small heat path)."},
            "contact_area_pct": {"type": "num", "default": 30, "range": [5, 100], "unit": "%",
                                 "desc": "For ribs and points: the share of the part's face touched."},
            "standoff_mm": {"type": "num", "default": 0.5, "range": [0, 5], "unit": "mm",
                            "desc": "Air gap to the hot faces away from the contacts."},
            "keepout_mm": {"type": "num", "default": 1.5, "range": [0, 10], "unit": "mm",
                           "desc": "No jig material this close to a hot pin, tab or shield lug."},
            "method": {"type": "enum", "default": "auto", "choices": ["auto", "material", "insert", "gap", "sink"],
                       "desc": "material (heat-resistant zone), insert (room for a sheet), gap (air gap with ribs), "
                               "sink (a metal block); auto: the first the printer and materials allow."},
            "material": {"type": "str", "default": "auto",
                         "desc": "The heat zone's material (auto: the first on hand that is hot enough)."},
            "min_hdt_c": {"type": "num|auto", "default": "auto", "range": [40, 450], "unit": "C",
                          "desc": "The HDT a heat material must reach (auto: max_temp_c + 20)."},
            "zone_mm": {"type": "num", "default": 3.0, "range": [0, 20], "unit": "mm",
                        "desc": "How far around the hot faces the heat material or insert reaches."},
            "insert": {"type": "enum", "default": "silicone",
                       "choices": ["silicone", "ptfe", "fr4", "ceramic_paper", "aluminium"],
                       "desc": "The insert's material (method insert)."},
            "insert_thickness_mm": {"type": "num", "default": 1.0, "range": [0, 5], "unit": "mm",
                                    "desc": "The insert's thickness."},
            "insert_retention": {"type": "enum", "default": "lip", "choices": ["lip", "press_fit", "glue"],
                                 "desc": "How the insert stays in."},
            "wall_min_mm": {"type": "num", "default": 1.6, "range": [0.4, 10], "unit": "mm",
                            "desc": "Thinnest jig wall next to the hot part (stays stiff while warm)."},
            "strength": {"type": "enum", "default": "strong", "choices": ["normal", "strong", "very_strong"],
                         "desc": "The sturdy need around the pocket."},
            "vent": {"type": "bool|auto", "default": "auto",
                     "desc": "Openings so air flows past the part (auto: on for very_hot)."},
            "sink_mm": {"type": "size3|off", "default": "off", "unit": "mm",
                        "desc": "[w, l, h] of the metal block for method sink."},
            "cooldown_s": {"type": "num|auto", "default": "auto", "range": [0, 3600], "unit": "s",
                           "desc": "Wait this long before lifting the board out (auto: 30 s per 100 C above 60 C)."},
            "max_cycles": {"type": "int|auto", "default": "auto", "range": [1, 1000000],
                           "desc": "Expected life of the zone, for wear counters (auto: from the material)."},
        },
    },
    "sturdy": {
        "title": "Sturdy",
        "desc": "This area takes load or wear: a stiffer material or more walls.",
        "default_preset": "strong",
        "presets": {"normal": {"walls": 3, "infill_pct": 25}, "strong": {"walls": 5, "infill_pct": 50},
                    "very_strong": {"walls": 8, "infill_pct": 100}},
        "params": {
            "zone": {"type": "enum", "default": "pocket", "choices": ["hinge", "latch", "posts", "frame", "pocket"],
                     "desc": "Which area."},
            "material": {"type": "str", "default": "auto", "desc": "auto: the stiffest on hand (PA-CF, PETG-CF)."},
            "walls": {"type": "int", "default": 5, "range": [1, 20], "desc": "Perimeters in the slicer."},
            "infill_pct": {"type": "num", "default": 50, "range": [0, 100], "unit": "%", "desc": "Infill."},
        },
    },
    "esd": {
        "title": "ESD safe",
        "desc": "The surfaces that touch the part dissipate static.",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "resistivity_ohm": {"type": "list", "default": [1e6, 1e9], "desc": "Surface resistivity range."},
            "ground_stud": {"type": "bool", "default": False, "desc": "A pocket for a ground lead."},
            "zones": {"type": "enum", "default": "contact", "choices": ["contact", "all"],
                      "desc": "Contact surfaces only, or the whole pocket."},
        },
    },
    "cushion": {
        "title": "Cushion",
        "desc": "A fragile part (glass diode, crystal, ceramic, display, optics, large MLCC) is held gently.",
        "default_preset": "gentle",
        "presets": {"gentle": {"max_pressure_kpa": 50}, "very_gentle": {"max_pressure_kpa": 20}},
        "params": {
            "max_pressure_kpa": {"type": "num", "default": 50, "range": [1, 1000], "unit": "kPa",
                                 "desc": "Highest pressure on the part."},
            "material": {"type": "str", "default": "auto", "desc": "auto: the softest on hand."},
            "thickness_mm": {"type": "num", "default": 1.5, "range": [0.5, 5], "unit": "mm", "desc": "Cushion thickness."},
        },
    },
    "retain": {
        "title": "Retain",
        "desc": "The part must not fall out when the stack is turned over.",
        "default_preset": "light",
        "presets": {"light": {"force_n": 1.0}, "firm": {"force_n": 3.0}},
        "params": {
            "method": {"type": "enum", "default": "lip", "choices": ["lip", "friction", "clip"],
                       "desc": "lip (an undercut), friction (a slight interference in a flexible liner), clip."},
            "force_n": {"type": "num", "default": 1.0, "range": [0.1, 50], "unit": "N", "desc": "Holding force."},
        },
    },
    "support_leads": {
        "title": "Support leads",
        "desc": "Long or thin leads that bend get a comb that keeps them straight.",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "pitch_mm": {"type": "num|auto", "default": "auto", "range": [0.5, 20], "unit": "mm",
                         "desc": "Comb pitch (auto: from the footprint)."},
            "depth_mm": {"type": "num", "default": 2.0, "range": [0.5, 10], "unit": "mm", "desc": "Comb depth."},
        },
    },
    "keepout": {
        "title": "Keep out",
        "desc": "Surfaces nothing may touch (optical windows, buttons, labels, membranes).",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "faces": {"type": "list|rects", "default": ["top"], "choices": ["top", "sides"],
                      "desc": "top, sides, or rectangles in part coordinates."},
            "margin_mm": {"type": "num", "default": 0.5, "range": [0, 5], "unit": "mm", "desc": "Margin around them."},
        },
    },
    "polarity_key": {
        "title": "Polarity key",
        "desc": "The pocket fits one orientation only (poka-yoke).",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "feature": {"type": "enum", "default": "pin1_post", "choices": ["notch", "chamfer", "pin1_post"],
                        "desc": "How the pocket is keyed."},
        },
    },
    "standoff": {
        "title": "Standoff",
        "desc": "The part sits at a set height above the board (LEDs, displays, some sensors).",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "height_mm": {"type": "num", "default": 3.0, "range": [0, 50], "unit": "mm", "desc": "Height above the board."},
            "tolerance_mm": {"type": "num", "default": 0.2, "range": [0, 5], "unit": "mm", "desc": "Allowed deviation."},
        },
    },
    "see_through": {
        "title": "See through",
        "desc": "A window to check that the part is seated.",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "material": {"type": "str", "default": "petg", "desc": "A clear material, or an opening when none is on hand."},
            "size_mm": {"type": "num", "default": 4.0, "range": [1, 30], "unit": "mm", "desc": "Window size."},
        },
    },
    "label": {
        "title": "Label",
        "desc": "Embossed reference, polarity or pin-1 mark, in a contrasting material when one is on hand.",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "text": {"type": "str", "default": "auto", "desc": "auto: the reference."},
            "height_mm": {"type": "num", "default": 0.4, "range": [0.1, 2], "unit": "mm", "desc": "Relief height."},
        },
    },
    "insert": {
        "title": "Bought insert",
        "desc": "A bought insert: a heat-set nut, a magnet, a steel pin or a weight.",
        "default_preset": "nut_m3",
        "presets": {"nut_m3": {"size_mm": [4.0, 4.0, 5.0]}, "magnet_6x3": {"size_mm": [6.0, 6.0, 3.0]},
                    "pin_3mm": {"size_mm": [3.0, 3.0, 10.0]}, "weight": {"size_mm": [10.0, 10.0, 5.0]}},
        "params": {
            "position": {"type": "list", "default": [0.0, 0.0], "desc": "[x, y] in part coordinates (mm)."},
            "size_mm": {"type": "size3", "default": [4.0, 4.0, 5.0], "unit": "mm", "desc": "[w, l, h]."},
        },
    },
    "chemical": {
        "title": "Chemical",
        "desc": "Resists flux and IPA at this part (cleaning in place).",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {"agents": {"type": "list", "default": ["flux", "ipa"], "choices": ["flux", "ipa"],
                              "desc": "What it must resist."}},
    },
    "vent": {
        "title": "Vent",
        "desc": "Air can flow past a hot part.",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {"open_area_pct": {"type": "num", "default": 30, "range": [5, 80], "unit": "%",
                                     "desc": "Share of the pocket floor that is open."}},
    },
    "custom": {
        "title": "Custom",
        "desc": "A region of your own in a material of your own.",
        "default_preset": "on",
        "presets": {"on": {}},
        "params": {
            "region": {"type": "rects", "default": [], "desc": "Rectangles in part coordinates, or empty: the part."},
            "material": {"type": "str", "default": "auto", "desc": "The material."},
            "z_range_mm": {"type": "list", "default": [0.0, 1.0], "desc": "[from, to] mm into the pocket."},
        },
    },
}
ORDER = list(CATALOGUE)
# when two needs ask different materials for the same cells, the earlier wins (F5.4)
PRECEDENCE = ["keepout", "heat", "cushion", "flex", "retain", "esd", "sturdy", "label"]

SOLDER_C = {"sac305": 217.0, "sn63pb37": 183.0, "snbi": 138.0}
PROCESS_ADD_C = {"iron": 130.0, "hot_air": 150.0, "selective": 50.0, "reflow": 30.0}


def schema() -> Dict[str, Any]:
    """Every need with its presets, parameters, ranges and defaults (``get_schema('jig_needs')``)."""
    return {"needs": copy.deepcopy(CATALOGUE), "precedence": PRECEDENCE, "states": list(STATES),
            "value_forms": ["preset name", "true (default preset)", "false or 'off'", "{parameters}"],
            "needs_auto": ["suggest", "apply", "off"]}


# --------------------------------------------------------------------------------------------------------------- #
# Values
# --------------------------------------------------------------------------------------------------------------- #
def defaults(need: str) -> Dict[str, Any]:
    return {k: copy.deepcopy(p["default"]) for k, p in CATALOGUE[need]["params"].items()}


def _check_param(need: str, key: str, v: Any) -> str:
    spec = CATALOGUE[need]["params"].get(key)
    if spec is None:
        return "%s has no parameter %r (%s)" % (need, key, ", ".join(CATALOGUE[need]["params"]))
    typ = spec["type"]
    if v == "auto" and "auto" in typ:
        return ""
    if v in ("off", None) and "off" in typ:
        return ""
    kinds = typ.split("|")
    if isinstance(v, bool):
        return "" if "bool" in kinds else "%s.%s must not be true/false" % (need, key)
    if isinstance(v, (int, float)):
        if not any(k in ("num", "int") for k in kinds):
            return "%s.%s must be one of %s" % (need, key, ", ".join(spec.get("choices") or []))
        lo, hi = (spec.get("range") or [-math.inf, math.inf])
        if not (lo <= v <= hi):
            return "%s.%s = %s is outside %s..%s" % (need, key, v, lo, hi)
        return ""
    if isinstance(v, str):
        if "enum" in kinds and spec.get("choices") and v not in spec["choices"]:
            return "%s.%s = %r is not one of %s" % (need, key, v, ", ".join(spec["choices"]))
        if "str" in kinds or "enum" in kinds:
            return ""
        return "%s.%s must be %s" % (need, key, typ)
    if isinstance(v, list):
        if "size3" in kinds:
            return "" if len(v) == 3 and all(isinstance(x, (int, float)) and x > 0 for x in v) else \
                "%s.%s must be [w, l, h] in mm" % (need, key)
        if "rects" in kinds and all(isinstance(r, list) and len(r) == 4 for r in v):
            return ""
        if "list" in kinds:
            ch = spec.get("choices")
            bad = [x for x in v if ch and isinstance(x, str) and x not in ch]
            return "%s.%s has unknown values %s" % (need, key, ", ".join(bad)) if bad else ""
        return "%s.%s must be %s" % (need, key, typ)
    return "%s.%s has a value of the wrong kind" % (need, key)


def normalise(need: str, value: Any) -> Tuple[Optional[Dict[str, Any]], str]:
    """(entry, error) for one need's value as written: entry {"state": "accepted"|"off", "preset", "params"}
    (params: only the ones set, on top of the preset)."""
    if need not in CATALOGUE:
        return None, "unknown need %r (%s)" % (need, ", ".join(ORDER))
    cat = CATALOGUE[need]
    if value is False or value == "off" or value is None:
        return {"state": "off", "preset": "", "params": {}}, ""
    if value is True or value == "on" or value == "auto":
        return {"state": "accepted", "preset": cat["default_preset"], "params": {}}, ""
    if isinstance(value, str):
        if value not in cat["presets"]:
            return None, "%s has no preset %r (%s)" % (need, value, ", ".join(cat["presets"]))
        return {"state": "accepted", "preset": value, "params": {}}, ""
    if isinstance(value, dict):
        v = dict(value)
        preset = str(v.pop("preset", cat["default_preset"]))
        if preset not in cat["presets"]:
            return None, "%s has no preset %r (%s)" % (need, preset, ", ".join(cat["presets"]))
        for k, x in v.items():
            err = _check_param(need, k, x)
            if err:
                return None, err
        return {"state": "accepted", "preset": preset, "params": v}, ""
    return None, "%s: a preset name, true, false or an object of parameters" % need


def resolved(need: str, entry: Dict[str, Any]) -> Dict[str, Any]:
    """Every parameter of a need: defaults, then the preset, then what was set."""
    p = defaults(need)
    p.update(copy.deepcopy(CATALOGUE[need]["presets"].get(entry.get("preset") or "", {})))
    p.update(copy.deepcopy(entry.get("params") or {}))
    return p


def validate_needs(needs: Any) -> List[str]:
    """Errors in a ``jig.needs`` object."""
    if needs in (None, {}):
        return []
    if not isinstance(needs, dict):
        return ["jig.needs must be {ref, value or footprint pattern: {need: value}}"]
    errs = []
    for key, nd in needs.items():
        if not isinstance(nd, dict):
            errs.append("jig.needs[%s] must be {need: value}" % key)
            continue
        for n, v in nd.items():
            _e, err = normalise(n, v)
            if err:
                errs.append("jig.needs[%s]: %s" % (key, err))
    return errs


# --------------------------------------------------------------------------------------------------------------- #
# Matching keys to parts
# --------------------------------------------------------------------------------------------------------------- #
def _keys(fp) -> List[str]:
    return [k.lower() for k in (fp.ref, fp.value, fp.lib_id, fp.lib_id.rpartition(":")[2]) if k]


def _specificity(pat: str) -> Tuple[int, int]:
    wild = sum(pat.count(c) for c in "*?[")
    return (0 if wild else 1, len(pat) - wild)


def matching(fp, patterns: List[str]) -> List[str]:
    """The patterns that match ``fp`` (reference, value or footprint name), least specific first, then in order."""
    keys = _keys(fp)
    hits = [(i, p) for i, p in enumerate(patterns) if any(fnmatch.fnmatchcase(k, str(p).lower()) for k in keys)]
    hits.sort(key=lambda ip: (_specificity(str(ip[1]).lower()), ip[0]))
    return [p for _i, p in hits]


def _stated(design, fp) -> Dict[str, Tuple[Dict[str, Any], str]]:
    """{need: (entry, key)} that jig.needs (and the 1.2.0 settings it replaces) set for this part."""
    jc = design.cfg["jig"]
    out: Dict[str, Tuple[Dict[str, Any], str]] = {}
    # 1.2.0: jig.hot_parts as a list marks parts hot; "none" switches heat off
    hp = jc.get("hot_parts", "auto")
    if isinstance(hp, list) and any(fnmatch.fnmatchcase(fp.ref.lower(), str(p).lower()) for p in hp):
        out["heat"] = ({"state": "accepted", "preset": "hot", "params": {}}, "jig.hot_parts")
    elif hp == "none":
        out["heat"] = ({"state": "off", "preset": "", "params": {}}, "jig.hot_parts")
    needs = jc.get("needs") or {}
    if isinstance(needs, dict):
        for pat in matching(fp, list(needs)):
            nd = needs[pat]
            if not isinstance(nd, dict):
                continue
            for n, v in nd.items():
                e, err = normalise(n, v)
                if e is None:
                    continue
                prev = out.get(n)
                if prev and prev[0]["state"] == "accepted" and e["state"] == "accepted" and isinstance(v, dict) \
                        and "preset" not in v:
                    # an object of parameters refines what a less specific key chose
                    merged = {"state": "accepted", "preset": prev[0]["preset"],
                              "params": dict(prev[0]["params"], **e["params"])}
                    out[n] = (merged, pat)
                else:
                    out[n] = (e, pat)
    return out


# --------------------------------------------------------------------------------------------------------------- #
# Suggestions (rules.json) and package tolerances (tolerances.json)
# --------------------------------------------------------------------------------------------------------------- #
_DATA: Dict[str, Any] = {}


def _data(name: str) -> Dict[str, Any]:
    if name not in _DATA:
        with open(os.path.join(HERE, name), encoding="utf-8") as fh:
            _DATA[name] = json.load(fh)
    return _DATA[name]


def rules() -> List[Dict[str, Any]]:
    return list(_data("rules.json").get("rules") or [])


def tolerance_for(fp) -> Optional[Dict[str, Any]]:
    """The package tolerance entry {family, d_mm, h_mm, pin_mm, verified} whose patterns match the part."""
    keys = _keys(fp)
    for ent in _data("tolerances.json").get("families") or []:
        if any(fnmatch.fnmatchcase(k, p.lower()) for p in ent.get("match") or [] for k in keys):
            return ent
    return None


def _facts(design, fp, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What a rule can match on, for one part."""
    from .. import classify as C
    from .. import heat as Ht
    orig = getattr(fp, "_orig", fp)
    lib, _, name = fp.lib_id.lower().rpartition(":")
    tags = [t for t, fn in (("capacitor", C.is_capacitor), ("electrolytic", C.is_electrolytic),
                            ("tantalum", C.is_tantalum), ("mlcc", C.is_mlcc), ("resistor", C.is_resistor),
                            ("inductor", C.is_inductor), ("diode", C.is_diode), ("ic", C.is_ic),
                            ("connector", C.is_connector), ("external_connector", C.is_external_connector),
                            ("polarized", C.is_polarized), ("esd_device", C.is_esd_device)) if fn(orig)]
    h = None
    try:
        h = design.height_of(orig)
    except Exception:  # noqa: BLE001
        h = None
    height = float(h[0]) if isinstance(h, tuple) else (float(h) if isinstance(h, (int, float)) else 0.0)
    bb = fp.pads_local_bbox() if fp.pads else None
    size = max(bb.w, bb.h) if bb is not None else 0.0
    shell = any(Ht.SHELL_PAD.match(p.number or "") for p in fp.pads)
    f = {"ref": fp.ref, "value": fp.value.lower(), "lib": lib, "name": name, "category": tags, "tht": bool(fp.is_tht),
         "height_mm": height, "size_mm": size, "shell_pins": shell, "pins": len(fp.pads),
         "mpn": (fp.get_field("MPN", "Manufacturer_Part_Number", "PartNumber") or "").lower()}
    f.update(extra or {})
    return f


def _rule_matches(rule: Dict[str, Any], f: Dict[str, Any]) -> bool:
    m = rule.get("match") or {}
    for key, want in m.items():
        if key in ("lib", "name", "value", "mpn", "category", "any_name"):
            vals = [f.get(key, "")] if key not in ("any_name", "category") else (
                f.get("category") or [] if key == "category" else [f.get("lib", ""), f.get("name", ""), f.get("value", "")])
            pats = want if isinstance(want, list) else [want]
            if not any(fnmatch.fnmatchcase(str(v), str(p).lower()) for p in pats for v in vals):
                return False
        elif key in ("tht", "shell_pins", "hot", "box_model", "loose"):
            if bool(f.get(key)) != bool(want):
                return False
        elif key.endswith("_min"):
            if float(f.get(key[:-4], 0.0)) < float(want):
                return False
        elif key.endswith("_max"):
            if float(f.get(key[:-4], 0.0)) > float(want):
                return False
        elif key == "esd_auto":
            if bool(want) and str(f.get("needs_esd", "off")) != "auto":
                return False
        else:
            return False
    return True


def suggest_from_facts(f: Dict[str, Any], tol: Optional[Dict[str, Any]] = None,
                       rule_list: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Dict[str, Any]]:
    """{need: {"value", "confidence", "reason", "rule"}} the rules give for a part's facts (the first rule that gives
    a need wins). ``tol``: the part's package tolerance (a flexible liner gets its tolerance from it)."""
    out: Dict[str, Dict[str, Any]] = {}
    for r in rule_list if rule_list is not None else rules():
        if not _rule_matches(r, f):
            continue
        for n, v in (r.get("suggest") or {}).items():
            if n in out or n not in CATALOGUE:
                continue
            val = copy.deepcopy(v)
            if n == "flex" and tol:
                if isinstance(val, (str, bool)):
                    val = {"preset": val if isinstance(val, str) else CATALOGUE["flex"]["default_preset"]}
                val.setdefault("tolerance_mm", float(tol.get("d_mm") or tol.get("h_mm") or 0.3))
            out[n] = {"value": val, "confidence": float(r.get("confidence", 0.6)), "reason": r.get("why", ""),
                      "rule": r.get("id", "")}
    return out


def suggest(design, fp, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """The rules' suggestions for one part (:func:`suggest_from_facts`)."""
    jc = design.cfg["jig"]
    f = _facts(design, fp, dict({"needs_esd": jc.get("needs_esd", "off")}, **(extra or {})))
    return suggest_from_facts(f, tolerance_for(fp))


def validate(paths: Optional[List[str]] = None) -> Dict[str, Any]:
    """Check rules.json and tolerances.json (or the files given): every rule's fields and needs, and the test
    vectors (a part's facts -> the needs suggested; ``null`` = not suggested)."""
    errors: List[str] = []
    files = list(paths or [os.path.join(HERE, "rules.json"), os.path.join(HERE, "tolerances.json")])
    run = passed = 0
    for path in files:
        name = os.path.basename(path)
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as e:
            errors.append("%s: %s" % (name, e))
            continue
        if "rules" in data:
            ids = set()
            for r in data["rules"]:
                where = "%s/%s" % (name, r.get("id", "?"))
                if not r.get("id") or r["id"] in ids:
                    errors.append("%s: every rule needs a unique id" % where)
                ids.add(r.get("id"))
                if not isinstance(r.get("match"), dict) or not r["match"]:
                    errors.append("%s: 'match' must be a non-empty object" % where)
                for k in r.get("match") or {}:
                    if k not in ("lib", "name", "value", "mpn", "category", "any_name", "tht", "shell_pins", "hot",
                                 "box_model", "loose", "esd_auto") and not k.endswith(("_min", "_max")):
                        errors.append("%s: unknown match key %r" % (where, k))
                for n, v in (r.get("suggest") or {}).items():
                    _e, err = normalise(n, v)
                    if err:
                        errors.append("%s: %s" % (where, err))
                c = r.get("confidence", 0.6)
                if not isinstance(c, (int, float)) or not 0 <= c <= 1:
                    errors.append("%s: confidence must be 0..1" % where)
                if not r.get("why"):
                    errors.append("%s: 'why' (the reason the guide shows) is missing" % where)
            for t in data.get("tests") or []:
                run += 1
                f = {"value": "", "lib": "", "name": "", "category": [], "tht": False, "height_mm": 0.0, "size_mm": 0.0}
                f.update(t.get("part") or {})
                got = suggest_from_facts(f, None, data["rules"])
                bad = []
                for n, want in (t.get("expect") or {}).items():
                    g = got.get(n)
                    gv = None if g is None else (g["value"] if not isinstance(g["value"], dict)
                                                 else g["value"].get("preset", CATALOGUE[n]["default_preset"]))
                    if gv != want:
                        bad.append("%s: got %r, expected %r" % (n, gv, want))
                if bad:
                    errors.append("%s: test %s failed: %s" % (name, t.get("name", "?"), "; ".join(bad)))
                else:
                    passed += 1
        elif "families" in data:
            for ent in data["families"]:
                where = "%s/%s" % (name, ent.get("family", "?"))
                if not ent.get("match"):
                    errors.append("%s: 'match' patterns are missing" % where)
                for k in ("d_mm", "h_mm", "pin_mm"):
                    v = ent.get(k)
                    if not isinstance(v, (int, float)) or not 0 <= v <= 5:
                        errors.append("%s: %s must be 0..5 mm" % (where, k))
        else:
            errors.append("%s: neither rules nor families" % name)
    return {"ok": not errors, "files": len(files), "errors": errors, "tests": {"run": run, "passed": passed}}


# --------------------------------------------------------------------------------------------------------------- #
# Per part: stated, suggested, applied
# --------------------------------------------------------------------------------------------------------------- #
def for_part(design, fp, hot_why: Optional[List[str]] = None, extra: Optional[Dict[str, Any]] = None
             ) -> Dict[str, Dict[str, Any]]:
    """{need: {"state", "preset", "params" (every parameter), "source", "confidence", "reason", "applied"}} for one
    held part. ``hot_why``: why :mod:`pcbtestkit.heat` finds it hot (None: not hot)."""
    jc = design.cfg["jig"]
    mode = str(jc.get("needs_auto", "suggest")).lower()
    stated = _stated(design, fp)
    sug = suggest(design, fp, dict(extra or {}, hot=bool(hot_why))) if mode != "off" else {}
    if hot_why and jc.get("hot_parts", "auto") == "auto":       # detected hot (pcbtestkit.heat): applied, as in 1.2.0
        sug["heat"] = {"value": "hot", "confidence": 0.9, "reason": "; ".join(hot_why[:2]), "rule": "heat.py"}
    out: Dict[str, Dict[str, Any]] = {}
    for n in ORDER:
        st = stated.get(n)
        sg = sug.get(n)
        if st is not None:
            e, src = st
            row = {"state": e["state"], "preset": e["preset"], "source": src,
                   "confidence": sg["confidence"] if sg else None, "reason": sg["reason"] if sg else "set by you"}
            if e["state"] == "accepted":
                row["params"] = resolved(n, e)
                row["set"] = sorted(e["params"])
            out[n] = row
        elif sg is not None:
            e, _err = normalise(n, sg["value"])
            if e is None:
                continue
            auto_heat = n == "heat" and sg["rule"] == "heat.py"
            applied = mode == "apply" or auto_heat
            out[n] = {"state": "accepted" if applied else "suggested", "preset": e["preset"],
                      "params": resolved(n, e), "set": sorted(e["params"]),
                      "source": ("auto (%s)" % sg["rule"]) if applied else "suggested (%s)" % sg["rule"],
                      "confidence": sg["confidence"], "reason": sg["reason"]}
    for n, row in out.items():
        row["applied"] = row["state"] == "accepted"
    return out


def heat_plan(design, fp, params: Dict[str, Any], hot_why: Optional[List[str]] = None,
              set_keys: Optional[List[str]] = None) -> Dict[str, Any]:
    """Everything the jig, the checks and the guide need for one hot part, with every "auto" worked out.
    ``set_keys``: the parameters set by hand (the rest are defaults or the preset's)."""
    from .. import material as M
    from .. import printer as PR
    jc = design.cfg["jig"]
    p = dict(params)
    mt = float(p["max_temp_c"])
    min_hdt = float(p["min_hdt_c"]) if p.get("min_hdt_c") not in (None, "auto") else mt + 20.0
    solder = p.get("solder", "sac305")
    liq = float(solder) if isinstance(solder, (int, float)) else SOLDER_C.get(str(solder), 217.0)
    work_c = liq + PROCESS_ADD_C.get(str(p.get("process", "iron")), 130.0)
    joints = sum(1 for pd in fp.pads if pd.is_tht) or len(fp.pads)
    dur = float(p["duration_s"]) if p.get("duration_s") not in (None, "auto") else 4.0 * max(1, joints)
    cool = float(p["cooldown_s"]) if p.get("cooldown_s") not in (None, "auto") else \
        max(0.0, round(30.0 * (mt - 60.0) / 100.0))
    prof = PR.resolve(design.cfg, getattr(design, "project_dir", "") or "", getattr(design, "user_config", None))
    rigid_id = str(((jc.get("materials") or {}).get("rigid")) or (prof.get("inventory") or ["pla"])[0])
    rigid = M.get(rigid_id) or M.get("pla")
    allow_mm = bool(((jc.get("multi_material") or {}).get("allow")))
    hand = PR.on_hand(prof)
    want_mat = str(p.get("material") or "auto")
    heat_mat = None
    if want_mat != "auto":
        heat_mat = M.get(want_mat)
    else:
        for mid in ("petg", "asa", "pc", "pa-cf", "pei-1010"):
            m = M.get(mid)
            if m and any(h["id"] == mid for h in hand) and float(m.get("hdt_c") or 0) >= min_hdt:
                heat_mat = m
                break
    rigid_ok = bool(rigid) and float(rigid.get("hdt_c") or 0) >= min_hdt
    method = str(p.get("method", "auto"))
    notes: List[str] = []
    if method == "auto":
        if rigid_ok:
            method = "material"
        elif heat_mat and allow_mm and PR.multi_material(prof):
            method = "material"
        else:
            method = "insert"
    if method == "material" and not rigid_ok and not (heat_mat and allow_mm and PR.multi_material(prof)):
        if heat_mat:
            notes.append("%s: print the whole jig in %s (hot enough), or allow multi-material jigs "
                         "(jig.multi_material.allow) for a %s zone only" % (fp.ref, heat_mat["name"], heat_mat["name"]))
        else:
            notes.append("%s: no material on hand is hot enough for %.0f C; using an insert instead" % (fp.ref, mt))
            method = "insert"
    zone_mat = rigid if rigid_ok else (heat_mat if method == "material" else None)
    set_keys = list(set_keys or [])
    # 1.2.0's jig.heat_insert_mm is the insert's thickness unless the heat need sets one
    ins_t = float(p["insert_thickness_mm"]) if "insert_thickness_mm" in set_keys else \
        float(jc.get("heat_insert_mm", p.get("insert_thickness_mm", 1.0)) or 0.0)
    room_xy = float(p.get("room_xy_mm", 1.0))
    if method == "insert" and "room_xy_mm" not in set_keys:
        room_xy = ins_t                       # the insert lines the walls: as much room as it is thick
    rz = p.get("room_z_mm", "auto")
    room_z = float(rz) if rz not in (None, "auto") else (ins_t if method == "insert" else 0.0)
    if method == "sink" and isinstance(p.get("sink_mm"), list):
        room_z = max(room_z, float(p["sink_mm"][2]))
    contact = str(p.get("contact", "ribs")) if method != "insert" else "full"
    vent = p.get("vent", "auto")
    vent = (mt >= 200.0) if vent in (None, "auto") else bool(vent)
    warn = ""
    if rigid and not rigid_ok and method != "insert":
        warn = "%s: the jig's %s softens at %.0f C (HDT), below the %.0f C this part asks for" % (
            fp.ref, rigid["name"], float(rigid.get("hdt_c") or 0), min_hdt)
    if rigid and rigid["family"] == "pla" and mt >= 150 and method != "material":
        warn = warn or ("%s: a %s jig next to a part this hot (%.0f C) needs the %s: the guide lists it" % (
            fp.ref, rigid["name"], mt, "insert" if method == "insert" else method))
    life_mat = zone_mat or rigid or {}
    cyc = p.get("max_cycles", "auto")
    if cyc in (None, "auto"):
        margin = float(life_mat.get("hdt_c") or life_mat.get("max_service_c") or 0) - mt
        cyc = 5000 if method == "insert" else (2000 if margin >= 40 else (500 if margin >= 20 else 100))
    return {"ref": fp.ref, "max_temp_c": mt, "min_hdt_c": min_hdt, "working_c": round(work_c), "duration_s": round(dur),
            "cooldown_s": cool, "method": method, "material": (zone_mat or {}).get("id"),
            "material_name": (zone_mat or {}).get("name"), "rigid": (rigid or {}).get("id"),
            "insert": p.get("insert") if method == "insert" else None, "insert_thickness_mm": ins_t if method == "insert"
            else 0.0, "insert_retention": p.get("insert_retention") if method == "insert" else None,
            "room_xy_mm": round(room_xy, 3), "room_z_mm": round(room_z, 3), "contact": contact,
            "contact_area_pct": float(p.get("contact_area_pct", 30)), "standoff_mm": float(p.get("standoff_mm", 0.5))
            if contact != "full" else 0.0, "keepout_mm": float(p.get("keepout_mm", 1.5)) if method != "insert" else 0.0,
            "zone_mm": float(p.get("zone_mm", 3.0)), "wall_min_mm": float(p.get("wall_min_mm", 1.6)),
            "strength": p.get("strength", "strong"), "vent": vent, "max_cycles": int(cyc),
            "why": list(hot_why or []), "warning": warn, "notes": notes, "process": p.get("process", "iron"),
            "solder": solder}


def room_of(value: Any) -> Optional[Dict[str, float]]:
    """A ``jig.room`` value as {"x_mm", "y_mm", "z_mm"} (x, y in the part's own frame). A number is horizontal
    room all round (1.3.0: it no longer makes the pocket deeper); an object sets each direction."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        return {"x_mm": v, "y_mm": v, "z_mm": 0.0}
    if isinstance(value, dict):
        xy = value.get("xy_mm")
        x = float(value.get("x_mm", xy if xy is not None else 0.0) or 0.0)
        y = float(value.get("y_mm", xy if xy is not None else 0.0) or 0.0)
        z = float(value.get("z_mm", 0.0) or 0.0)
        return {"x_mm": x, "y_mm": y, "z_mm": z}
    return None


def room_error(value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float, dict)):
        return "room must be mm (horizontal, all round) or {x_mm, y_mm, xy_mm, z_mm}"
    if isinstance(value, dict):
        bad = [k for k in value if k not in ("x_mm", "y_mm", "xy_mm", "z_mm")]
        if bad:
            return "room has unknown keys %s (x_mm, y_mm, xy_mm, z_mm)" % ", ".join(bad)
        for k, v in value.items():
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 10:
                return "room %s must be 0..10 mm" % k
    elif not 0 <= value <= 10:
        return "room must be 0..10 mm"
    return ""


# --------------------------------------------------------------------------------------------------------------- #
# Tables and edits (CLI, MCP, the KiCad dialog)
# --------------------------------------------------------------------------------------------------------------- #
def held_parts(design) -> List[Any]:
    """Every hand-soldered part the jigs hold, both sides (real board footprints)."""
    from ..jig import hand_parts
    from .. import classify as C
    out = [fp for _side, fps in sorted(hand_parts(design).items()) for fp in fps]
    return sorted(out, key=lambda f: C.natural_key(f.ref))


def table(design, suggested_only: bool = False, ref: Optional[str] = None, loose: Optional[set] = None
          ) -> List[Dict[str, Any]]:
    """One row per (held part, need) that is suggested, accepted or switched off: {ref, value, need, state, preset,
    source, confidence, reason, params, set}. ``loose``: parts the fit check finds loose all round (E3)."""
    from .. import heat as Ht
    parts = held_parts(design)
    hot = Ht.hot_parts(design, parts)
    rows = []
    for fp in parts:
        if ref and fp.ref != ref:
            continue
        for n, row in for_part(design, fp, hot.get(fp.ref), {"loose": fp.ref in (loose or set())}).items():
            if suggested_only and row["state"] != "suggested":
                continue
            rows.append(dict(row, ref=fp.ref, value=fp.value, need=n))
    return rows


def value_of(row: Dict[str, Any]) -> Any:
    """What to write into jig.needs to accept a row as it is (its preset and the parameters set)."""
    params = {k: row["params"][k] for k in row.get("set") or [] if k in row.get("params", {})}
    if not params:
        return row["preset"] or True
    return dict(params, preset=row["preset"]) if row["preset"] else params


def apply_updates(needs_cfg: Dict[str, Any], updates: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[str]]:
    """jig.needs after ``updates`` [{"ref": pattern, "need": name, "value": ...}], where value None clears the need
    for that key (back to suggestions) and "off" switches it off. Returns (new jig.needs, errors)."""
    out = copy.deepcopy(needs_cfg or {})
    errs = []
    for u in updates:
        key, n = str(u.get("ref") or "").strip(), str(u.get("need") or "").strip()
        if not key or not n:
            errs.append("each update needs ref and need")
            continue
        if "value" not in u or u["value"] is None:
            ent = out.get(key) or {}
            ent.pop(n, None)
            if ent:
                out[key] = ent
            else:
                out.pop(key, None)
            continue
        e, err = normalise(n, u["value"])
        if err:
            errs.append("%s: %s" % (key, err))
            continue
        out.setdefault(key, {})[n] = "off" if e["state"] == "off" else u["value"]
    return out, errs


def parse_assignments(items: List[str]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """CLI ``flex=medium heat=hot flex.tolerance_mm=0.6 cushion=off`` into need values."""
    vals: Dict[str, Any] = {}
    errs = []
    for it in items:
        if "=" not in it:
            errs.append("%r: write need=preset, need=off or need.parameter=value" % it)
            continue
        k, v = it.split("=", 1)
        k, v = k.strip(), v.strip()
        x: Any = v
        if v.lower() in ("true", "on", "yes"):
            x = True
        elif v.lower() in ("false", "off", "no"):
            x = "off"
        else:
            try:
                x = json.loads(v)
            except ValueError:
                x = v
        if "." in k:
            n, p = k.split(".", 1)
            cur = vals.get(n)
            if not isinstance(cur, dict):
                cur = {"preset": cur} if isinstance(cur, str) and cur in CATALOGUE.get(n, {}).get("presets", {}) else {}
            cur[p] = x
            vals[n] = cur
        else:
            if isinstance(vals.get(k), dict) and isinstance(x, str):
                vals[k]["preset"] = x
            else:
                vals[k] = x
    return [{"need": n, "value": v} for n, v in vals.items()], errs


# --------------------------------------------------------------------------------------------------------------- #
# The KiCad dialog's HOT column (no wx here: the dialog calls these)
# --------------------------------------------------------------------------------------------------------------- #
def heat_state(design, fp, needs_cfg: Optional[Dict[str, Any]] = None, hot_why: Optional[List[str]] = None
               ) -> Dict[str, Any]:
    """How the dialog shows a part's heat: {"hot": bool, "how": "auto"|"set"|"off"|"", "preset", "params" (set by
    hand), "why"}. ``needs_cfg``: the dialog's edited jig.needs (None: the project's)."""
    jc = design.cfg["jig"]
    d2 = design
    if needs_cfg is not None:
        class _V:                                       # the design with the dialog's edits
            pass
        d2 = _V()
        d2.cfg = dict(design.cfg, jig=dict(jc, needs=needs_cfg))
    st = _stated(d2, fp).get("heat")
    if st is not None:
        e, _src = st
        if e["state"] == "off":
            return {"hot": False, "how": "off", "preset": "", "params": {}, "why": list(hot_why or [])}
        return {"hot": True, "how": "set", "preset": e["preset"], "params": dict(e["params"]), "why": list(hot_why or [])}
    if hot_why and jc.get("hot_parts", "auto") == "auto":
        return {"hot": True, "how": "auto", "preset": "hot", "params": {}, "why": list(hot_why)}
    return {"hot": False, "how": "", "preset": "", "params": {}, "why": []}


def dialog_heat_value(hot: bool, preset: str = "hot", params: Optional[Dict[str, Any]] = None,
                      detected: bool = False) -> Any:
    """What the dialog writes into jig.needs[ref]["heat"]: the same entry the CLI (--hot / --not-hot) and MCP write.
    None: nothing to store (the part is as detected)."""
    params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
    if not hot:
        return "off" if detected else None
    if not params:
        return preset or "hot"
    return dict(params, preset=preset) if preset and preset != CATALOGUE["heat"]["default_preset"] else dict(params)


def set_heat(needs_cfg: Dict[str, Any], ref: str, value: Any) -> Dict[str, Any]:
    """jig.needs with ref's heat set to ``value`` (None removes it)."""
    out, _errs = apply_updates(needs_cfg, [{"ref": ref, "need": "heat", "value": value}])
    return out


def parse_param(need: str, key: str, text: str) -> Tuple[Any, str]:
    """A parameter typed in the dialog's Advanced editor: (value, error). Empty text = the default (None)."""
    t = (text or "").strip()
    if not t:
        return None, ""
    spec = CATALOGUE[need]["params"][key]
    v: Any
    if t.lower() in ("true", "yes", "on"):
        v = True
    elif t.lower() in ("false", "no"):
        v = False
    else:
        try:
            v = json.loads(t)
        except ValueError:
            try:
                v = float(t.replace(",", "."))
            except ValueError:
                v = t
    if isinstance(v, float) and v.is_integer() and "int" in spec["type"]:
        v = int(v)
    err = _check_param(need, key, v)
    return (None, err) if err else (v, "")


class _Edited:
    """The design with the dialog's edited pcbtestkit.json in place of its own (everything else delegated)."""

    def __init__(self, design, cfg: Dict[str, Any]):
        self._d = design
        self.cfg = cfg

    def __getattr__(self, k):
        return getattr(self._d, k)


def dialog_rows(design, fp, needs_cfg: Optional[Dict[str, Any]] = None, hot_why: Optional[List[str]] = None,
                needs_auto: Optional[str] = None) -> Dict[str, Dict[str, Any]]:
    """:func:`for_part` with the dialog's edited jig.needs (and needs_auto) instead of the project's."""
    jc = dict(design.cfg["jig"])
    if needs_cfg is not None:
        jc["needs"] = needs_cfg
    if needs_auto:
        jc["needs_auto"] = needs_auto
    return for_part(_Edited(design, dict(design.cfg, jig=jc)), fp, hot_why)


def chips(rows: Dict[str, Dict[str, Any]]) -> str:
    """"flex? cushion+ esd-": the part's needs in a list line (? suggested, + used, - switched off)."""
    mark = {"suggested": "?", "accepted": "+", "off": "-"}
    return " ".join("%s%s" % (n, mark.get(r["state"], "")) for n, r in rows.items())


def accept_all(design, needs_cfg: Dict[str, Any], hot: Optional[Dict[str, List[str]]] = None
               ) -> Tuple[Dict[str, Any], int]:
    """jig.needs with every suggestion of every held part accepted as suggested; (new needs, how many)."""
    ups = []
    for fp in held_parts(design):
        for n, r in dialog_rows(design, fp, needs_cfg, (hot or {}).get(fp.ref)).items():
            if r["state"] == "suggested":
                ups.append({"ref": fp.ref, "need": n, "value": value_of(r)})
    out, _errs = apply_updates(needs_cfg, ups)
    return out, len(ups)
