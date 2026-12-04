"""Test environments described by their connections (E8): an interface sheet per environment and station.

First what you can connect (analog and digital lines, supplies, CAN, Ethernet and every other bus, programmers, with
counts and limits), then everything needed to build for it (connector pinouts, the plate with its locating pins,
holes and slots, the height budget, the supplies, the computer and network). Schema ``pcbtestkit-interfaces/1``::

    "interfaces": {"analog_in": {"count": 16, "max_v": 10, "resolution_bits": 16, "group": 4, "via": "fixture"},
                   "can": {"count": 2, "fd": true, "via": "fixture"}, "usb": {"count": 1, "via": "cable"}, ...},
    "mechanics": {"plate_mm": [300, 220], "thickness_mm": 1.6, "locating": [{"id": "P1", "at_mm": [5, 5],
                  "d_mm": 3.0, "kind": "round"}, {"id": "P2", "at_mm": [295, 215], "d_mm": 3.0, "kind": "slot"}],
                  "fixings": [...], "connectors": [...], "height": {...}}

It lives in ``facility.json`` (a tester or a station) and ``environment.json``. A facility or environment built by
1.2.0 has none: it is **derived** from the facility (its connector's pin names, its plate and holes) and marked
``derived`` until confirmed; nothing about its fixtures changes.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCHEMA = "pcbtestkit-interfaces/1"
GROUPS: Dict[str, Dict[str, Any]] = {
    "analog_in": {"label": "Analog inputs", "fields": ["max_v", "resolution_bits", "sample_rate_hz", "differential",
                                                         "group", "impedance_ohm"]},
    "analog_out": {"label": "Analog outputs", "fields": ["range_v"]},
    "digital_io": {"label": "Digital I/O", "fields": ["direction", "level_v", "max_ma", "pull_ups", "open_drain"]},
    "counters": {"label": "Frequency inputs and PWM outputs", "fields": ["max_hz"]},
    "supplies": {"label": "Supplies", "fields": ["max_v", "max_a", "current_sense", "programmable", "isolated"]},
    "can": {"label": "CAN", "fields": ["fd", "bitrates", "termination", "isolated"]},
    "ethernet": {"label": "Ethernet", "fields": ["speed_mbit", "poe"]},
    "usb": {"label": "USB", "fields": ["role", "speed"]},
    "uart": {"label": "UART", "fields": ["level"]},
    "rs485": {"label": "RS-485", "fields": ["termination"]},
    "rs422": {"label": "RS-422", "fields": ["termination"]},
    "i2c": {"label": "I2C", "fields": ["speed_hz", "level_v"]},
    "spi": {"label": "SPI", "fields": ["speed_hz", "level_v", "chip_selects"]},
    "lin": {"label": "LIN", "fields": ["speed_hz"]},
    "onewire": {"label": "1-Wire", "fields": []},
    "other": {"label": "Other buses", "fields": ["name", "pins"]},
    "programmers": {"label": "Programmers", "fields": ["protocol", "v_range", "tool"]},
    "switching": {"label": "Relays and switch matrix", "fields": ["rating"]},
    "measurement": {"label": "Measurement", "fields": ["dmm", "current_ranges", "scope_inputs"]},
    "safety": {"label": "Safety", "fields": ["max_v", "isolation", "lid_interlock"]},
}
VIA = ("fixture", "cable", "both")
SUMMARY_ORDER = [("analog_in", "analog in"), ("digital_io", "digital I/O"), ("supplies", "supplies"), ("can", "CAN"),
                 ("ethernet", "Ethernet"), ("usb", "USB"), ("uart", "UART"), ("rs485", "RS-485"), ("i2c", "I2C"),
                 ("spi", "SPI"), ("lin", "LIN"), ("programmers", "programmers")]


# ----------------------------------------------------------------------------------------------------------- #
# Validation
# ----------------------------------------------------------------------------------------------------------- #
def validate(obj: Dict[str, Any]) -> List[str]:
    """Errors in an interfaces + mechanics object."""
    errs: List[str] = []
    ifc = obj.get("interfaces")
    if not isinstance(ifc, dict):
        return ["'interfaces' must be an object of groups (%s)" % ", ".join(GROUPS)]
    for g, v in ifc.items():
        if g not in GROUPS:
            errs.append("unknown interface group %r (%s)" % (g, ", ".join(GROUPS)))
            continue
        entries = v if isinstance(v, list) else [v]
        for e in entries:
            if not isinstance(e, dict):
                errs.append("%s: each entry is an object with a count" % g)
                continue
            c = e.get("count")
            if not isinstance(c, int) or isinstance(c, bool) or c < 0:
                errs.append("%s: count must be a whole number >= 0" % g)
            if e.get("via", "fixture") not in VIA:
                errs.append("%s: via must be fixture, cable or both" % g)
            for k in ("max_v", "max_a"):
                if k in e and e[k] is not None and (not isinstance(e[k], (int, float)) or e[k] < 0):
                    errs.append("%s: %s must be a number >= 0" % (g, k))
    mech = obj.get("mechanics")
    if mech is not None:
        if not isinstance(mech, dict):
            errs.append("'mechanics' must be an object")
        else:
            pl = mech.get("plate_mm")
            if pl is not None and not (isinstance(pl, list) and len(pl) == 2 and all(isinstance(x, (int, float)) and x > 0
                                                                                      for x in pl)):
                errs.append("mechanics.plate_mm must be [width, length] in mm")
            for kind in ("locating", "fixings"):
                for h in mech.get(kind) or []:
                    at = h.get("at_mm")
                    if not (isinstance(at, list) and len(at) == 2):
                        errs.append("mechanics.%s %s: at_mm must be [x, y]" % (kind, h.get("id", "?")))
                    if not isinstance(h.get("d_mm"), (int, float)) or h["d_mm"] <= 0:
                        errs.append("mechanics.%s %s: d_mm must be > 0" % (kind, h.get("id", "?")))
                    if kind == "locating" and h.get("kind", "round") not in ("round", "slot", "diamond"):
                        errs.append("mechanics.locating %s: kind must be round, slot or diamond" % h.get("id", "?"))
            if len(mech.get("locating") or []) == 1:
                errs.append("mechanics.locating: two pins are needed (one round, one slot or diamond)")
    return errs


def _run_vectors(path: str) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    run = passed = 0
    errors = []
    for t in data.get("tests") or []:
        run += 1
        got = validate(t["object"])
        ok = (not got) if t.get("expect") == "ok" else any(t.get("expect", "") in e for e in got)
        if ok:
            passed += 1
        else:
            errors.append("%s: test %s failed: %s" % (os.path.basename(path), t.get("name", "?"), "; ".join(got) or "no error"))
    return {"run": run, "passed": passed, "errors": errors}


def validate_files(paths: Optional[List[str]] = None) -> Dict[str, Any]:
    """``pcbtestkit data validate``: the built-in vectors (interfaces/_tests.json), or files of your own."""
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "interfaces")
    files = list(paths or [os.path.join(here, n) for n in sorted(os.listdir(here)) if n.endswith(".json")])
    errors: List[str] = []
    run = passed = 0
    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as e:
            errors.append("%s: %s" % (os.path.basename(f), e))
            continue
        if "tests" in data:
            r = _run_vectors(f)
            run, passed, errors = run + r["run"], passed + r["passed"], errors + r["errors"]
        else:
            errors += ["%s: %s" % (os.path.basename(f), e) for e in validate(data)]
    return {"ok": not errors, "files": len(files), "records": 0, "errors": errors, "tests": {"run": run, "passed": passed}}


validate_kind = validate_files


# ----------------------------------------------------------------------------------------------------------- #
# Derived from a facility (1.2.0 environments, the built-in testers)
# ----------------------------------------------------------------------------------------------------------- #
def derive(fac: Dict[str, Any], spec: Optional[Dict[str, Any]] = None, station_pcb: str = "") -> Dict[str, Any]:
    """Interfaces and mechanics read from a facility: its connector pins (AIN, VOUT, DIO, CAN1_H, ...), its buses,
    its plate and holes. Marked ``derived``."""
    from . import facility as F
    spec = spec or {}
    cap = F.capacity(fac)
    conns = F.connectors(fac)
    fns = [str(f) for c in conns for f in (c.get("pins") or {}).values()]
    n_ain = cap.get("inputs") if cap.get("shared") else ((fac.get("analog") or {}).get("inputs") or
                                                         sum(1 for f in fns if f.startswith("AIN")))
    an = fac.get("analog") or {}
    pw = fac.get("power") or {}
    sup = spec.get("supplies") or {}
    ifc: Dict[str, Any] = {}
    if n_ain:
        ifc["analog_in"] = {"count": int(n_ain), "max_v": an.get("max_v", (spec.get("analog") or {}).get("max_v")),
                            "resolution_bits": an.get("resolution_bits"), "group": spec.get("ain_group"),
                            "via": "fixture"}
    n_sup = cap.get("supplies") if cap.get("shared") else pw.get("outputs")
    if n_sup:
        ifc["supplies"] = {"count": int(n_sup), "max_v": pw.get("max_v", sup.get("max_v")),
                           "max_a": pw.get("max_a", sup.get("max_current_a")), "current_sense": pw.get("current_sense"),
                           "programmable": True if pw.get("switched") else None, "via": "fixture"}
    dio = cap.get("dio") or sum(1 for f in fns if f.startswith("DIO"))
    if dio:
        ifc["digital_io"] = {"count": int(dio), "direction": "bidir", "level_v": 3.3, "via": "fixture"}
    for bus, v in sorted((fac.get("buses") or {}).items()):
        via = (v or {}).get("via", "fixture")
        n = (cap.get("buses") or {}).get(bus) if via == "fixture" and cap.get("shared") else 1
        n = int(((v or {}).get("instances")) or n or 1)
        ifc[bus if bus in GROUPS else "other"] = dict({"count": n, "via": via}, **({"name": bus} if bus not in GROUPS else {}))
    mech = mechanics_of(fac, station_pcb)
    return {"schema": SCHEMA, "derived": True, "interfaces": ifc, "mechanics": mech}


def mechanics_of(fac: Dict[str, Any], station_pcb: str = "") -> Dict[str, Any]:
    """The plate, its locating pins (the two holes farthest apart: one round, one slot along the line between them,
    so the plate never binds), its fixings (the other holes), its connectors and the keying."""
    fx = fac.get("fixture") or {}
    holes = [h for h in fx.get("holes") or [] if isinstance(h.get("at_mm"), list)]
    plate = fx.get("plate_mm")
    loc: List[Dict[str, Any]] = []
    fix: List[Dict[str, Any]] = []
    declared = (fac.get("mechanics") or {}).get("locating")
    if declared:
        loc = [dict(h) for h in declared]
        fix = [dict(h) for h in (fac.get("mechanics") or {}).get("fixings") or []]
    elif len(holes) >= 2:
        best = max(((a, b) for a in range(len(holes)) for b in range(a + 1, len(holes))),
                   key=lambda ab: math.hypot(holes[ab[0]]["at_mm"][0] - holes[ab[1]]["at_mm"][0],
                                             holes[ab[0]]["at_mm"][1] - holes[ab[1]]["at_mm"][1]))
        for k, idx in enumerate(best):
            h = holes[idx]
            loc.append({"id": "P%d" % (k + 1), "at_mm": list(h["at_mm"]), "d_mm": round(float(h.get("d_mm", 3.2)) - 0.2, 2),
                        "hole_d_mm": float(h.get("d_mm", 3.2)), "kind": "round" if k == 0 else "slot",
                        "height_mm": 6.0})
        dx = loc[1]["at_mm"][0] - loc[0]["at_mm"][0]
        dy = loc[1]["at_mm"][1] - loc[0]["at_mm"][1]
        L = math.hypot(dx, dy) or 1.0
        loc[1]["slot_dir"] = [round(dx / L, 4), round(dy / L, 4)]
        loc[1]["slot_len_mm"] = 1.0
        fix = [{"id": "F%d" % (k + 1), "at_mm": list(h["at_mm"]), "d_mm": float(h.get("d_mm", 3.2)),
                "label": h.get("label", "M3")} for k, h in enumerate(holes) if k not in best]
    sym = False
    if plate and holes:
        cx, cy = plate[0] / 2.0, plate[1] / 2.0
        pts = {(round(h["at_mm"][0], 1), round(h["at_mm"][1], 1)) for h in holes}
        sym = all((round(2 * cx - x, 1), round(2 * cy - y, 1)) in pts for x, y in pts)
    conns = []
    for c in fx.get("connectors") or []:
        conns.append({"name": c.get("name", "TESTER"), "at_mm": c.get("at_mm"), "angle": c.get("angle", 0),
                      "pins": int(c.get("pins_across", 2)) * int(c.get("pins_along", 0)), "pitch_mm": c.get("pitch_mm"),
                      "footprint": c.get("footprint"), "pinout": c.get("pins") or {}})
    thick = None
    if station_pcb and os.path.exists(station_pcb):
        try:
            from .pcb import load_board
            thick = float(load_board(station_pcb).thickness)
        except Exception:  # noqa: BLE001 - a thickness is not worth an error
            thick = None
    return {"plate_mm": plate, "thickness_mm": thick, "locating": loc, "fixings": fix, "connectors": conns,
            "keying": ("symmetric hole pattern: the round and slotted pins key the plate only if they are not "
                       "mirror images; check the fixture's orientation mark") if sym else "the hole pattern fits one way",
            "height": dict((fac.get("mechanics") or {}).get("height") or {})}


def of_facility(fac: Dict[str, Any], spec: Optional[Dict[str, Any]] = None, station_pcb: str = "") -> Dict[str, Any]:
    """The facility's own interfaces when it declares them, else derived ones."""
    if isinstance(fac.get("interfaces"), dict):
        out = {"schema": SCHEMA, "derived": False, "interfaces": fac["interfaces"],
               "mechanics": mechanics_of(fac, station_pcb)}
        return out
    return derive(fac, spec, station_pcb)


def summary_line(ifc: Dict[str, Any]) -> str:
    """"16 analog in, 8 digital I/O, 2 CAN, 1 Ethernet, 4 UART, 4 SWD"."""
    out = []
    for g, word in SUMMARY_ORDER:
        v = ifc.get(g)
        if not v:
            continue
        if g == "programmers":
            for p in (v if isinstance(v, list) else [v]):
                if p.get("count"):
                    out.append("%d %s" % (p["count"], str(p.get("protocol", "programmer")).upper()))
            continue
        n = sum(int(e.get("count", 0)) for e in (v if isinstance(v, list) else [v]))
        if n:
            out.append("%d %s" % (n, word))
    return ", ".join(out) or "no connections described"


# ----------------------------------------------------------------------------------------------------------- #
# A whole environment: every station, what its boards use, what is free
# ----------------------------------------------------------------------------------------------------------- #
def _station_facility(env_dir: str, st: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    from . import facility as F
    d = os.path.join(env_dir, os.path.dirname(st.get("board") or os.path.join("stations", st["name"], "x")))
    fj = os.path.join(d, "facility.json")
    if os.path.exists(fj):
        try:
            return F.read_facility(fj)
        except Exception:  # noqa: BLE001
            pass
    pcb = os.path.join(env_dir, st.get("board") or "")
    if pcb and os.path.exists(pcb):
        try:
            return F.facility_from_pcb(pcb)[0]
        except Exception:  # noqa: BLE001
            return None
    return None


def station_sheet(env: Dict[str, Any], st: Dict[str, Any], env_dir: str, shareable: bool = True,
                  fac: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """One station's interface sheet: groups with count, used (the most any board type on it uses at once), free and
    via; connectors; mechanics; the board types by the interfaces they use."""
    spec = env.get("spec") or {}
    fac = fac if fac is not None else _station_facility(env_dir, st)
    pcb = os.path.join(env_dir, st.get("board") or "")
    if fac is not None:
        sheet = of_facility(fac, spec, pcb)
    else:                                       # no station board: from the environment's resources
        res = st.get("resources") or {}
        ifc = {"analog_in": {"count": int(res.get("ain", 0)), "max_v": (spec.get("analog") or {}).get("max_v"),
                             "group": spec.get("ain_group"), "via": "fixture"},
               "supplies": {"count": int(res.get("vout", 0)), "max_v": (spec.get("supplies") or {}).get("max_v"),
                            "max_a": (spec.get("supplies") or {}).get("max_current_a"), "via": "fixture"},
               "digital_io": {"count": int(res.get("dio", 0)), "direction": "bidir", "level_v": 3.3, "via": "fixture"}}
        for b, n in (res.get("buses") or {}).items():
            ifc[b if b in GROUPS else "other"] = {"count": int(n), "via": "fixture"}
        sheet = {"schema": SCHEMA, "derived": True, "interfaces": ifc,
                 "mechanics": {"plate_mm": st.get("plate_mm"), "locating": [], "fixings": [], "connectors": [],
                               "height": {}}}
    boards = [b for b in env.get("boards") or [] if b.get("station") == st["name"] and b.get("status") == "compatible"]
    used: Dict[str, int] = {}
    progs: Dict[str, int] = {}
    matrix = []
    for b in boards:
        n = int(b.get("batch") or 1)
        u = {"analog_in": int(b.get("channels") or 0) * n,
             "supplies": n if (b.get("supply") or {}).get("needed") else 0}
        for bus in b.get("buses") or []:
            u[bus if bus in GROUPS else "other"] = u.get(bus, 0) + n
        for p in b.get("programming") or []:
            progs[p] = max(progs.get(p, 0), n)
        for g, v in u.items():
            used[g] = max(used.get(g, 0), v)
        matrix.append({"board": b["name"], "batch": n, "uses": {g: v for g, v in u.items() if v},
                       "programming": list(b.get("programming") or [])})
    ifc = sheet["interfaces"]
    if progs and "programmers" not in ifc:
        ifc["programmers"] = [{"protocol": p, "count": n, "via": "fixture", "note": "one per board programmed at once"}
                              for p, n in sorted(progs.items())]
    rows = []
    for g in GROUPS:
        v = ifc.get(g)
        if not v:
            continue
        for e in (v if isinstance(v, list) else [v]):
            cnt = int(e.get("count", 0))
            u_ = progs.get(e.get("protocol"), 0) if g == "programmers" else used.get(g, 0)
            limits = {k: e[k] for k in GROUPS[g]["fields"] if e.get(k) not in (None, "", [])}
            rows.append({"group": g, "label": GROUPS[g]["label"] + (" (%s)" % str(e.get("protocol")).upper()
                                                                     if g == "programmers" else ""),
                         "count": cnt, "used": u_, "free": cnt - u_, "via": e.get("via", "fixture"), "limits": limits})
    host = None
    if fac and not shareable:
        conn = ((fac.get("runner") or {}).get("hardware") or {}).get("connection")
        host = conn if isinstance(conn, dict) else None
    return {"station": st["name"], "title": st.get("title", st["name"]), "derived": sheet.get("derived", True),
            "summary": summary_line(ifc), "rows": rows, "interfaces": ifc, "mechanics": sheet["mechanics"],
            "matrix": matrix, "runner": {"driver": bool((fac or {}).get("runner", {}).get("driver")),
                                         "connection": host}}


def sheet_from_station(st: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The interface sheet of a station run (``station plan`` / ``run``): its facility and the board types on it."""
    fac = st.get("_facility")
    if not fac:
        return None
    env = {"spec": {}, "stations": [{"name": (st.get("station") or {}).get("id", "station"),
                                     "title": (st.get("station") or {}).get("name", "station")}],
           "boards": [{"name": b["name"], "station": (st.get("station") or {}).get("id", "station"),
                       "status": "compatible", "batch": int(b.get("batch") or 0),
                       "channels": int((b.get("needs") or {}).get("channels") or 0),
                       "supply": {"needed": bool((b.get("needs") or {}).get("supply"))},
                       "buses": list((b.get("needs") or {}).get("buses") or []),
                       "programming": [h.get("protocol") for h in (b.get("program") or [])
                                       if isinstance(h, dict) and h.get("protocol")]}
                      for b in st.get("boards") or [] if b.get("status") == "ok"]}

    return station_sheet(env, env["stations"][0], "", shareable=True, fac=fac)


def describe(env: Dict[str, Any], env_dir: str, station: Optional[str] = None, shareable: bool = True) -> Dict[str, Any]:
    """The interface sheet of a test environment (or one station)."""
    sts = [s for s in env.get("stations") or [] if station in (None, s["name"])]
    sheets = [station_sheet(env, s, env_dir, shareable) for s in sts]
    total: Dict[str, Any] = {}
    for sh in sheets:
        for g, v in sh["interfaces"].items():
            for e in (v if isinstance(v, list) else [v]):
                key = g if g != "programmers" else "programmers"
                if g == "programmers":
                    lst = total.setdefault(key, [])
                    hit = next((x for x in lst if x["protocol"] == e.get("protocol")), None)
                    if hit:
                        hit["count"] += int(e.get("count", 0))
                    else:
                        lst.append({"protocol": e.get("protocol"), "count": int(e.get("count", 0))})
                else:
                    total.setdefault(key, {"count": 0})["count"] += int(e.get("count", 0))
    return {"schema": SCHEMA, "environment": env.get("name"), "summary": summary_line(total), "stations": sheets,
            "derived": any(s["derived"] for s in sheets)}


def rows(desc: Dict[str, Any]) -> List[List[Any]]:
    """Compact rows [station, group, count, used, free, via] for agents."""
    return [[s["station"], r["label"], r["count"], r["used"], r["free"], r["via"]] for s in desc["stations"]
            for r in s["rows"]]


# ----------------------------------------------------------------------------------------------------------- #
# Fixture plates against their station's mechanics
# ----------------------------------------------------------------------------------------------------------- #
def fixture_holes(pcb_path: str) -> Tuple[List[Dict[str, Any]], Tuple[float, float]]:
    """The holes of a fixture board (NPTH and mounting holes) relative to its outline's top-left corner."""
    from .pcb import load_board
    b = load_board(pcb_path)
    bb = b.outline_bbox()
    out = []
    for fp in b.footprints:
        for p in fp.pads:
            if p.drill_w >= 1.5 and (p.is_npth or not p.net):
                out.append({"at_mm": [round(p.x - bb.x0, 3), round(p.y - bb.y0, 3)], "d_mm": round(p.drill_w, 3),
                            "d2_mm": round(getattr(p, "drill_h", p.drill_w) or p.drill_w, 3), "ref": fp.ref})
    return out, (bb.w, bb.h)


def check_fixture_holes(holes: Sequence[Dict[str, Any]], mech: Dict[str, Any], tol: float = 0.1) -> List[str]:
    """Errors when a fixture plate's holes do not match its station: every locating pin and fixing needs a hole
    within ``tol`` mm of its place, big enough for it. Each error names the hole."""
    errs = []
    for kind in ("locating", "fixings"):
        for h in mech.get(kind) or []:
            x, y = h["at_mm"]
            need = float(h.get("d_mm", 3.0))
            best = None
            for f in holes:
                d = math.hypot(f["at_mm"][0] - x, f["at_mm"][1] - y)
                if best is None or d < best[0]:
                    best = (d, f)
            if best is None:
                errs.append("%s %s at (%.2f, %.2f) mm: the fixture plate has no hole for it" % (
                    "locating pin" if kind == "locating" else "fixing", h.get("id", "?"), x, y))
            elif best[0] > tol:
                errs.append("%s %s at (%.2f, %.2f) mm: the nearest fixture hole is %.2f mm off" % (
                    "locating pin" if kind == "locating" else "fixing", h.get("id", "?"), x, y, best[0]))
            elif float(best[1]["d_mm"]) + 1e-6 < need:
                errs.append("%s %s: the fixture hole (%.2f mm) is smaller than the %.2f mm pin" % (
                    "locating pin" if kind == "locating" else "fixing", h.get("id", "?"), best[1]["d_mm"], need))
    return errs


# ----------------------------------------------------------------------------------------------------------- #
# The page (environment-interfaces.html; a section per station on station.html)
# ----------------------------------------------------------------------------------------------------------- #
def plate_svg(mech: Dict[str, Any], esc) -> str:
    """A dimensioned top view of the plate: locating pins (round, slot), fixings, connectors. Static SVG."""
    pl = mech.get("plate_mm")
    if not pl:
        return ""
    W, L = float(pl[0]), float(pl[1])
    s = min(560.0 / W, 360.0 / L)
    pad = 30.0
    w, h = W * s + 2 * pad, L * s + 2 * pad
    o = ["<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 %.0f %.0f' width='%.0f' height='%.0f' role='img' "
         "aria-label='%s'>" % (w, h, w, h, esc("plate %.0f x %.0f mm" % (W, L))),
         "<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' fill='none' stroke='currentColor' stroke-width='1.5'/>"
         % (pad, pad, W * s, L * s),
         "<text x='%.1f' y='%.1f' font-size='11' text-anchor='middle' fill='currentColor'>%.1f mm</text>"
         % (pad + W * s / 2, pad - 10, W),
         "<text x='%.1f' y='%.1f' font-size='11' text-anchor='middle' fill='currentColor' transform='rotate(-90 %.1f %.1f)'>"
         "%.1f mm</text>" % (pad - 12, pad + L * s / 2, pad - 12, pad + L * s / 2, L)]
    for c in mech.get("connectors") or []:
        if not c.get("at_mm"):
            continue
        n = max(2, int(c.get("pins") or 2))
        ln = n / 2.0 * float(c.get("pitch_mm") or 2.54) * s
        cx, cy = pad + float(c["at_mm"][0]) * s, pad + float(c["at_mm"][1]) * s
        vert = int(c.get("angle", 0)) % 180 == 0
        rw, rh = (5.08 * s, ln) if vert else (ln, 5.08 * s)
        o.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' fill='#E69F00' fill-opacity='.35' stroke='#E69F00'/>"
                 "<text x='%.1f' y='%.1f' font-size='10' fill='currentColor'>%s (%d)</text>" % (
                     cx - rw / 2, cy - rh / 2, rw, rh, cx + rw / 2 + 3, cy, esc(c["name"]), n))
    for h_ in mech.get("fixings") or []:
        x, y = pad + h_["at_mm"][0] * s, pad + h_["at_mm"][1] * s
        o.append("<circle cx='%.1f' cy='%.1f' r='%.1f' fill='none' stroke='currentColor'/><text x='%.1f' y='%.1f' "
                 "font-size='9' fill='currentColor'>%s</text>" % (x, y, max(2.0, h_["d_mm"] / 2 * s), x + 5, y - 5,
                                                                   esc(h_.get("id", ""))))
    for p in mech.get("locating") or []:
        x, y = pad + p["at_mm"][0] * s, pad + p["at_mm"][1] * s
        r = max(2.5, float(p.get("d_mm", 3.0)) / 2 * s)
        if p.get("kind") == "slot":
            u = p.get("slot_dir") or [1, 0]
            Ls = float(p.get("slot_len_mm", 1.0)) * s
            o.append("<line x1='%.1f' y1='%.1f' x2='%.1f' y2='%.1f' stroke='#0072B2' stroke-width='%.1f' "
                     "stroke-linecap='round'/>" % (x - u[0] * Ls, y - u[1] * Ls, x + u[0] * Ls, y + u[1] * Ls, 2 * r))
        else:
            o.append("<circle cx='%.1f' cy='%.1f' r='%.1f' fill='#0072B2'/>" % (x, y, r))
        o.append("<text x='%.1f' y='%.1f' font-size='10' fill='currentColor'>%s %s (%.1f, %.1f)</text>" % (
            x + r + 3, y + 12, esc(p.get("id", "")), esc(p.get("kind", "round")), p["at_mm"][0], p["at_mm"][1]))
    o.append("</svg>")
    return "".join(o)


def sheet_html(sh: Dict[str, Any], esc) -> str:
    """One station's interface sheet as HTML (no script)."""
    out = ["<h3>%s</h3><p><b>%s</b>%s</p>" % (esc(sh["title"]), esc(sh["summary"]),
                                              " <span class='pill'>derived from the station board</span>"
                                              if sh["derived"] else "")]
    out.append("<table class='sortable'><tr><th>Connection</th><th>Count</th><th>Used</th><th>Free</th><th>Via</th>"
               "<th>Limits</th></tr>%s</table>" % "".join(
                   "<tr><td>%s</td><td>%d</td><td>%d</td><td>%d</td><td>%s</td><td class='small'>%s</td></tr>" % (
                       esc(r["label"]), r["count"], r["used"], r["free"], esc(r["via"]),
                       esc(", ".join("%s %s" % (k, v) for k, v in r["limits"].items()))) for r in sh["rows"]))
    m = sh["mechanics"]
    if m.get("plate_mm"):
        out.append("<h4>Plate and where fixtures slot on</h4><div class='svgbox'>%s</div>" % plate_svg(m, esc))
        loc = m.get("locating") or []
        if loc:
            out.append("<p class='small'>Locating pins: %s. A fixture plate gets a %s.</p>" % (
                esc("; ".join("%s %s %.1f mm at (%.1f, %.1f)" % (p["id"], p.get("kind", "round"), p["d_mm"], p["at_mm"][0],
                                                                   p["at_mm"][1]) for p in loc)),
                esc("round hole for P1 and a slot along the line to P2 (it takes the tolerance, so the plate never binds)")))
        if m.get("keying"):
            out.append("<p class='small muted'>Keying: %s.</p>" % esc(m["keying"]))
    for c in m.get("connectors") or []:
        pins = c.get("pinout") or {}
        if pins:
            cells = "".join("<tr><td>%s</td><td>%s</td></tr>" % (esc(k), esc(v)) for k, v in
                            sorted(pins.items(), key=lambda kv: int(kv[0]) if str(kv[0]).isdigit() else 0))
            out.append("<details><summary>%s pinout (%d pins)</summary><table><tr><th>Pin</th><th>Function</th></tr>%s"
                       "</table></details>" % (esc(c["name"]), len(pins), cells))
    if sh["matrix"]:
        groups = sorted({g for b in sh["matrix"] for g in b["uses"]})
        out.append("<h4>Board types by what they use</h4><table class='sortable'><tr><th>Board</th><th>Batch</th>%s"
                   "<th>Programming</th></tr>%s</table>" % (
                       "".join("<th>%s</th>" % esc(GROUPS[g]["label"] if g in GROUPS else g) for g in groups),
                       "".join("<tr><td>%s</td><td>%d</td>%s<td>%s</td></tr>" % (
                           esc(b["board"]), b["batch"], "".join("<td>%s</td>" % (b["uses"].get(g) or "") for g in groups),
                           esc(", ".join(b["programming"]))) for b in sh["matrix"])))
    rn = sh.get("runner") or {}
    if rn.get("connection"):
        out.append("<p class='small'>Runner connection: %s</p>" % esc(json.dumps(rn["connection"])))
    return "".join(out)


def page(desc: Dict[str, Any]) -> str:
    from . import htmlkit as K
    esc = K.esc
    h = [K.head("%s - interfaces" % (desc.get("environment") or "Test environment"),
                "What every station of the test environment connects to", script=True),
         K.hero("Interface sheet", desc.get("environment") or "Test environment", desc["summary"]),
         "<main id='content'>"]
    for sh in desc["stations"]:
        h.append("<section>%s</section>" % sheet_html(sh, esc))
    from . import __version__
    h.append(K.footer("PCB TestKit %s" % __version__, script=True))
    return "\n".join(h)
