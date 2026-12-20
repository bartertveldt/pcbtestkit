"""CLI commands for the 1.3.0 data and choices: part needs (``jig needs``), materials, printers and the data check
(``data validate``). Registered by :func:`register` from :mod:`pcbtestkit.cli`."""
from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, List


def parse_room(text: str) -> Dict[str, Any]:
    """``J1=1.5,C*=xy0.4+z0.5,U3=x0.5`` -> jig.room. A plain number is horizontal room all round."""
    room: Dict[str, Any] = {}
    for item in text.split(","):
        if "=" not in item:
            continue
        k, v = item.split("=", 1)
        v = v.strip().lower()
        try:
            room[k.strip()] = float(v)
            continue
        except ValueError:
            pass
        ent: Dict[str, float] = {}
        for part in v.split("+"):
            m = re.match(r"^(xy|x|y|z)\s*:?\s*([0-9.]+)$", part.strip())
            if not m:
                raise SystemExit("error: --jig-room %s: write mm, or xy0.4+z0.5 / x0.5 / z0.5" % item)
            ent[m.group(1) + "_mm"] = float(m.group(2))
        room[k.strip()] = ent
    return room


def needs_overrides(args, overrides: Dict[str, Any]) -> None:
    """--hot, --not-hot, --printer, --needs-auto on ``run``."""
    hot = [r.strip() for r in (getattr(args, "hot", None) or "").split(",") if r.strip()]
    cold = [r.strip() for r in (getattr(args, "not_hot", None) or "").split(",") if r.strip()]
    if hot or cold:
        nd = overrides.setdefault("jig", {}).setdefault("needs", {})
        for r in hot:
            nd.setdefault(r, {})["heat"] = "hot"
        for r in cold:
            nd.setdefault(r, {})["heat"] = "off"
    if getattr(args, "printer", None):
        overrides["printer"] = args.printer
    if getattr(args, "needs_auto", None):
        overrides.setdefault("jig", {})["needs_auto"] = args.needs_auto
    if getattr(args, "router_effort", None):
        overrides.setdefault("fixture", {})["router"] = {"effort": args.router_effort}
    if getattr(args, "gnd_plane", None):
        overrides.setdefault("fixture", {})["planes"] = {} if args.gnd_plane == "off" else {"GND": args.gnd_plane}
    if getattr(args, "smd", None):
        overrides.setdefault("assembly", {})["smd"] = args.smd
    if getattr(args, "placement", None):
        overrides.setdefault("assembly", {})["placement"] = args.placement
    if getattr(args, "stencil", None):
        overrides.setdefault("assembly", {})["printed_stencil"] = {"on": True, "off": False}.get(args.stencil, "auto")
    if getattr(args, "slide_kinds", None):
        overrides.setdefault("slide", {})["kinds"] = args.slide_kinds
    if getattr(args, "hinge", None):
        overrides.setdefault("jig", {})["hinge"] = args.hinge
    if getattr(args, "latch", None):
        overrides.setdefault("jig", {})["latch"] = args.latch
    if getattr(args, "renderer", None):
        overrides.setdefault("visuals", {})["renderer"] = args.renderer
    if getattr(args, "datasheet_style", None):
        import os
        overrides.setdefault("datasheets", {})["style"] = os.path.abspath(args.datasheet_style)
    if getattr(args, "no_datasheet_pdf", False):
        overrides.setdefault("datasheets", {})["pdf"] = False
    if getattr(args, "slide", None):
        sl = overrides.setdefault("slide", {})
        sl["enabled"] = True
        if args.slide in ("pull", "lever", "sequential", "none"):
            sl["gate"] = args.slide
        elif args.slide in ("per_board", "magazine"):
            sl["tray"] = args.slide


def add_run_options(p) -> None:
    p.add_argument("--hot", help="mark parts hot (the heat need, preset 'hot'), comma separated refs or wildcards")
    p.add_argument("--not-hot", help="parts that are not hot even when detected, comma separated")
    p.add_argument("--printer", help="printer profile (pcbtestkit printers list)")
    p.add_argument("--router-effort", choices=["fast", "balanced", "thorough"], help="how hard the fixture router tries")
    p.add_argument("--gnd-plane", choices=["auto", "on", "F.Cu", "B.Cu", "off"],
                   help="a GND copper plane on the fixture: auto (only when tracks alone leave connections unrouted)")
    p.add_argument("--smd", choices=["auto", "fab", "none"], help="SMD parts: auto (soldered in house: paste, place, "
                                                                     "reflow), fab (the fab assembles them), none")
    p.add_argument("--placement", choices=["hand", "machine"], help="SMD placement by hand, or by machine from KiCad's "
                                                                    "position file")
    p.add_argument("--needs-auto", choices=["suggest", "apply", "off"],
                   help="part needs the toolkit suggests: suggest (default: shown only), apply, off")
    p.add_argument("--stencil", nargs="?", const="on", choices=["on", "off", "auto"],
                   help="a printed paste stencil per SMD side from the board's paste layer, on pins on the paste-print "
                        "nest (and the paste layer as Gerber and SVG to order a steel one); auto (the default): with an "
                        "SMD drop-in placer")
    p.add_argument("--slide", nargs="?", const="on",
                   choices=["on", "pull", "lever", "sequential", "none", "per_board", "magazine"],
                   help="make the drop-in placer (E10): on (a pull gate), or the gate (sequential: one part at a "
                        "time), per_board (one board at a time), or magazine (a stack of every part, one press of a "
                        "button per board)")
    p.add_argument("--slide-kinds", choices=["both", "smd", "tht"],
                   help="which passes get a drop-in placer: both (default), smd (the SMD parts, on their paste: the "
                        "printed stencil comes with it) or tht (the through-hole parts, in their holes)")
    p.add_argument("--hinge", choices=["none", "pin", "print_in_place", "lift_off", "slotted", "living"],
                   help="the solder jigs as one hinged pair (default print_in_place: both jigs and the hinge in one "
                        "print that cannot come apart; pin: two pieces joined by a pin; a closed slot is added by "
                        "itself when a part is in the swing or the leads are long; lift_off means slotted) or none "
                        "(two separate jigs)")
    p.add_argument("--latch", choices=["auto", "briefcase", "snap", "magnet", "screw", "none"],
                   help="what holds the folded pair shut (default auto: a snap under 60 mm, else a briefcase latch: "
                        "a draw latch printed in place)")
    p.add_argument("--renderer", choices=["auto", "kicad", "builtin"],
                   help="who draws the pictures and video frames: auto (PCB TestKit's own renderer on the graphics "
                        "card where there is one, else KiCad), kicad, builtin (PCB TestKit's own: the graphics card, "
                        "else the processor; no KiCad 3D viewer needed)")
    p.add_argument("--datasheet-style", metavar="JSON",
                   help="the style of the PDF datasheets (page, fonts, colours, logo, letterhead, header and footer): "
                        "a file from 'pcbtestkit datasheet-style init'")
    p.add_argument("--no-datasheet-pdf", action="store_true", help="the datasheets as pages and JSON only, no PDF")


def cmd_jig(args) -> int:
    from . import needs as N
    from .agent import Workspace
    if args.action == "coupons":
        from . import coupons as CP
        from . import printer as PR
        prof = PR.resolve({"printer": args.printer} if args.printer else {})
        kinds = [k.strip() for k in (args.kinds or ",".join(CP.KINDS)).split(",") if k.strip()]
        rep = CP.make(args.out or "jig-coupons", prof, kinds)
        if args.json:
            print(json.dumps(rep, indent=1))
            return 0
        print("coupons for %s written to %s:" % (rep["printer"], args.out or "jig-coupons"))
        for i in rep["instructions"]:
            print("  %-10s %s" % (i["coupon"], i["try"]))
        print("\nrecord what you find: %s" % rep["record_with"])
        return 0
    if args.action != "needs":
        print("error: unknown jig action %r" % args.action, file=sys.stderr)
        return 2
    ws = Workspace(args.project, persist=not args.no_save, actor="cli")
    updates: List[Dict[str, Any]] = []
    if args.set:
        ref, items = args.set[0], args.set[1:]
        vals, errs = N.parse_assignments(items)
        if errs or not vals:
            print("error: %s" % ("; ".join(errs) or "--set REF need=preset ..."), file=sys.stderr)
            return 2
        updates += [dict(v, ref=ref) for v in vals]
    if args.clear:
        ref, names = args.clear[0], args.clear[1:] or list(N.ORDER)
        updates += [{"ref": ref, "need": n, "value": None} for n in names]
    for r in [x.strip() for x in (args.hot or "").split(",") if x.strip()]:
        updates.append({"ref": r, "need": "heat", "value": "hot"})
    for r in [x.strip() for x in (args.not_hot or "").split(",") if x.strip()]:
        updates.append({"ref": r, "need": "heat", "value": "off"})
    if updates or args.accept_all:
        res = ws.call("set_jig_needs", {"updates": updates, "accept_all": bool(args.accept_all)})
        if not res.get("ok"):
            print("error: %s" % res["error"]["message"], file=sys.stderr)
            return 1
        if not args.json:
            print("saved: %s" % res.get("what", "jig needs"))
    res = ws.call("get_jig_needs", {"suggested_only": bool(args.suggested), "with_params": bool(args.json)})
    if not res.get("ok"):
        print("error: %s" % res["error"]["message"], file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(res, indent=1, default=str))
        return 0
    if not res["rows"]:
        print("No part needs%s." % (" suggested" if args.suggested else ""))
        return 0
    print("%-8s %-14s %-10s %-9s %s" % ("part", "need", "state", "preset", "why"))
    for ref, need, state, preset, _conf, why in res["rows"]:
        print("%-8s %-14s %-10s %-9s %s" % (ref, need, state, preset or "-", why))
    if any(r[2] == "suggested" for r in res["rows"]):
        print("\naccept one: pcbtestkit jig needs %s --set REF need=preset   all: --accept-all" % args.project)
    return 0


def cmd_materials(args) -> int:
    from . import material as M
    if args.action == "validate":
        r = M.validate(args.target or None)
        return _report("materials", r, args.json)
    lib = M.library()
    if args.action == "show":
        if not args.target or args.target[0].lower() not in lib:
            print("error: give a material id (pcbtestkit materials list)", file=sys.stderr)
            return 2
        from .datalib import public
        print(json.dumps(public(lib[args.target[0].lower()]), indent=1))
        return 0
    rows = M.rows(lib)
    if args.json:
        print(json.dumps({"columns": ["id", "name", "kind", "shore", "hdt_c", "price_per_kg", "printed"], "rows": rows}))
        return 0
    print("%-18s %-28s %-15s %-6s %-6s %s" % ("id", "name", "kind", "shore", "HDT C", "price/kg"))
    for mid, name, kind, shore, hdt, price, _p in rows:
        print("%-18s %-28s %-15s %-6s %-6s %s" % (mid, name, kind, shore or "-", hdt if hdt is not None else "-", price))
    print("\nValues are rough typical datasheet values: check your own material's (your own file in ~/.pcbtestkit/materials/).")
    return 0


def cmd_printers(args) -> int:
    from . import printer as PR
    from .datalib import public
    act, tgt = args.action, list(args.target or [])
    if act == "calibrate":
        from . import coupons as CP
        if not tgt:
            print("error: pcbtestkit printers calibrate ID --set key=value ...", file=sys.stderr)
            return 2
        try:
            cal = CP.calibrate(tgt[0], args.cal_set)
        except ValueError as e:
            print("error: %s" % e, file=sys.stderr)
            return 2
        print("%s calibrated: %s" % (tgt[0], json.dumps(cal)))
        return 0
    if act == "validate":
        return _report("printers", PR.validate(tgt or None), args.json)
    if act == "params":
        if args.json:
            print(json.dumps([{"path": p, "type": t, "unit": u, "allowed": list(x) if isinstance(x, tuple) else x,
                               "what": w} for p, t, u, x, w in PR.PARAMS], indent=1))
            return 0
        for p, t, u, x, w in PR.PARAMS:
            print("%-28s %-9s %s%s" % (p, t + ((" " + u) if u else ""), w, (" [%s]" % ", ".join(map(str, x)))
                                       if isinstance(x, tuple) and x and isinstance(x[0], str) else ""))
        return 0
    if act == "presets":
        lib = PR.load()[0]
        out = []
        for brand, ids in PR.brands().items():
            if tgt and not any(t.lower() in brand.lower() for t in tgt):
                continue
            for pid in ids:
                adds = [a["id"] for a in PR.addons_for(pid)]
                out.append({"brand": brand, "id": pid, "model": lib[pid].get("model"), "addons": adds,
                            "summary": PR.describe(PR.expand(lib[pid]))})
        if args.json:
            print(json.dumps(out, indent=1))
            return 0
        brand = None
        for r in out:
            if r["brand"] != brand:
                brand = r["brand"]
                print("\n" + brand)
            print("  %-30s %s" % (r["id"], r["summary"]))
            for a in r["addons"]:
                print("  %-30s   + %s (%s)" % ("", a, lib[a].get("name")))
        return 0
    if act in ("list", "catalog"):
        yours = PR.your_printers()
        dflt = PR.catalog().get("default")
        if args.json:
            print(json.dumps({"default": dflt, "printers": [public(p) for p in yours.values()],
                              "default_setup": PR.DEFAULT_SETUP}, indent=1))
            return 0
        if not yours:
            p = PR.default_printer()
            print("No printers in your catalog yet: the jigs are made for the default setup,\n  %s\n  %s" % (
                p["name"], PR.describe(p)))
            print("Add yours: pcbtestkit printers add --preset ID [--addons A,B] --id my-printer "
                  "(pcbtestkit printers presets lists them)")
            return 0
        for pid, p in yours.items():
            print("%s %-22s %s\n%26s%s; on hand: %s" % ("*" if pid == dflt else " ", pid, p["name"], "",
                                                       PR.describe(p), ", ".join(p.get("inventory") or [])))
        return 0
    if act == "show":
        if not tgt:
            print("error: give a printer id (pcbtestkit printers list, pcbtestkit printers presets)", file=sys.stderr)
            return 2
        p = PR._lookup(tgt[0], "")
        if p is None:
            print("error: no printer %r" % tgt[0], file=sys.stderr)
            return 2
        print(json.dumps(public(p), indent=1))
        return 0
    if act in ("add", "check"):
        if args.file:
            recs, _t, err = __import__("pcbtestkit.datalib", fromlist=["read_file"]).read_file(args.file)
            if err or not recs:
                print("error: %s" % (err or "no printer in %s" % args.file), file=sys.stderr)
                return 2
            entry = public(recs[0])
        elif args.preset:
            entry = {"id": args.id or args.preset, "preset": args.preset,
                     "addons": [a.strip() for a in (args.addons or "").split(",") if a.strip()]}
        else:
            print("error: --preset ID (pcbtestkit printers presets) or --file printer.json", file=sys.stderr)
            return 2
        if args.id:
            entry["id"] = args.id
        if args.name:
            entry["name"] = args.name
        if args.inventory:
            entry["inventory"] = [x.strip().lower() for x in args.inventory.split(",") if x.strip()]
        try:
            for item in args.param or []:
                k, _, v = item.partition("=")
                entry = PR.edit_entry(entry, k.strip(), v)
        except ValueError as e:
            print("error: %s" % e, file=sys.stderr)
            return 2
        if act == "check":
            r = PR.check(entry)
            r.pop("printer", None)
            if args.json:
                print(json.dumps(r, indent=1))
            else:
                print("%s %s\n  %s\n  prints: %s" % ("OK  " if r["ok"] else "FAIL", entry.get("id"), r.get("summary", ""),
                                                    ", ".join(r.get("prints") or [])))
                for e in r["errors"]:
                    print("  error: " + e)
                for w in r["warnings"]:
                    print("  note: " + w)
            return 0 if r["ok"] else 1
        r = PR.add(entry, replace=args.replace, make_default=args.make_default)
        if args.json:
            print(json.dumps(r, indent=1))
        elif r["ok"]:
            print("%s %s to your catalog (%s)%s\n  %s" % ("Replaced" if r.get("replaced") else "Added", r["id"],
                                                         PR.catalog_path(), ", your default" if r.get("default") ==
                                                         r["id"] else "", r.get("summary", "")))
            for w in r["warnings"]:
                print("  note: " + w)
        else:
            for e in r["errors"]:
                print("error: " + e, file=sys.stderr)
        return 0 if r["ok"] else 1
    if act in ("remove", "default"):
        if not tgt:
            print("error: give the id of one of your printers", file=sys.stderr)
            return 2
        ok = PR.remove(tgt[0]) if act == "remove" else PR.set_default(tgt[0])
        print(("%s %s" % ("Removed" if act == "remove" else "Default:", tgt[0])) if ok else
              "error: you have no printer %r" % tgt[0])
        return 0 if ok else 1
    if act == "import":
        if not tgt:
            print("error: pcbtestkit printers import FILE", file=sys.stderr)
            return 2
        r = PR.import_file(tgt[0], replace=args.replace)
        print(json.dumps(r, indent=1) if args.json else "Added: %s%s" % (", ".join(r["added"]) or "nothing",
                                                                         "".join("\n  error: " + e for e in r["errors"])))
        return 0 if r["ok"] else 1
    if act == "export":
        if not tgt:
            print("error: pcbtestkit printers export FILE [--ids a,b]", file=sys.stderr)
            return 2
        n = PR.export(tgt[0], [x for x in (args.ids or "").split(",") if x] or None)
        print("%d printer(s) written to %s" % (n, tgt[0]))
        return 0
    if act == "choose":
        from .project import Design
        if not tgt:
            print("error: pcbtestkit printers choose BOARD", file=sys.stderr)
            return 2
        ch = PR.choose(Design.load(tgt[0]))
        if args.json:
            print(json.dumps({k: v for k, v in ch.items() if k != "printer"}, indent=1, default=str))
            return 0
        print("\n".join(PR.plan_text(ch)))
        if len(ch["candidates"]) > 1:
            print("\nYour printers, best first:")
            for c in ch["candidates"]:
                print("  %-22s %-5s %s" % (c["id"], c["score"] if c["ok"] else "no", "; ".join(c["lacks"][:2]) or "everything"))
        return 0
    return 2


def _report(kind: str, r: Dict[str, Any], as_json: bool) -> int:
    if as_json:
        print(json.dumps(r, indent=1))
    else:
        print("%s %s: %d file(s), %d record(s), %d/%d test vector(s) passed" % (
            "OK  " if r["ok"] else "FAIL", kind, r["files"], r.get("records", 0), r["tests"]["passed"], r["tests"]["run"]))
        for e in r["errors"]:
            print("  " + e)
    return 0 if r["ok"] else 1


def validate_all() -> List[Any]:
    """Every built-in data kind's check, as (kind, result)."""
    from . import material as M
    from . import needs as N
    from . import printer as PR
    out = [("materials", M.validate()), ("printers", PR.validate()), ("part needs", N.validate())]
    for kind, mod, fn in (("prices", "costs", "validate"), ("slide packages", "slides", "validate"),
                          ("interfaces", "interfaces", "validate_files")):
        try:
            m = __import__("pcbtestkit." + mod, fromlist=[fn])
        except ImportError:
            continue
        if hasattr(m, fn):
            out.append((kind, getattr(m, fn)()))
    return out


def cmd_data(args) -> int:
    bad = 0
    res = validate_all()
    if args.json:
        print(json.dumps({k: r for k, r in res}, indent=1))
        return 0 if all(r["ok"] for _k, r in res) else 1
    for kind, r in res:
        bad += _report(kind, r, False)
    return 1 if bad else 0


def cmd_costs(args) -> int:
    from . import costs as K
    import os
    target = args.target
    envj = os.path.join(target, "environment.json") if os.path.isdir(target) else ""
    if envj and os.path.exists(envj):
        with open(envj, encoding="utf-8") as fh:
            env = json.load(fh)
        r = K.environment_costs(env, target)
        if args.json:
            print(json.dumps(r, indent=1))
            return 0
        cur = r["currency"]
        print("Test environment %s: %d of %d board types fit" % (env.get("name", target), r["boards_fit"], r["boards"]))
        print("  stations, programmers, fixtures  %s" % K.money(r["hardware"], cur))
        print("  printed jigs                     %s  (%d from builds, %d estimated)" % (
            K.money(r["jigs"], cur), r["jigs_from_builds"], r["jigs_estimated"]))
        print("  total                            %s" % K.money(r["total"], cur))
        print("  per board type                   %s" % K.money(r["per_board_type"], cur))
        print(r["note"])
        return 0
    from .project import Design
    d = Design.load(target)
    kit = K.kit_for_board(d)
    vol = args.volume or kit["per_tested_board"]["volume"] or 100
    if args.json:
        kit["per_tested_board"]["at"] = {"volume": vol, "range": K.at_volume(kit, vol)}
        print(json.dumps(kit, indent=1))
        return 0
    cur = kit["currency"]
    print("%-10s %-58s %5s  %s" % ("group", "item", "qty", "total"))
    for i in kit["items"]:
        print("%-10s %-58s %5g  %s" % (i["group"], i["item"][:58], i["qty"], K.money(i["total"], cur)))
    print("\none-off: %s" % K.money(kit["one_off"], cur))
    print("per tested board at %d boards: %s" % (vol, K.money(K.at_volume(kit, vol), cur)))
    print(kit["prices"]["note"])
    return 0


ENV_ACTIONS = ("describe", "register", "list", "discover", "inventory", "doctor", "downgrade", "match")


def add_environment_options(p) -> None:
    p.add_argument("--shareable", action="store_true", help="describe: leave out host names and addresses")
    p.add_argument("--describe-station", dest="describe_station", help="describe: only this station")
    p.add_argument("--set", dest="inv_set", action="append", default=[],
                   help="inventory: what the environment owns, e.g. swd=4 isp=2 fixture_plates=6 P75=400")
    p.add_argument("--no-register", action="store_true", help="build/add: don't add the result to the registry")
    p.add_argument("--keep", help="downgrade: 'all', or boards that must stay (comma separated)")
    p.add_argument("--drop-unprofitable", action="store_true", help="downgrade: leave out boards worth less than they cost")
    p.add_argument("--objective", choices=["batch", "throughput", "cost", "coverage", "reuse"], default="batch",
                   help="match: what the best environment is best at (default batch)")
    p.add_argument("--exact", type=int, default=3, help="match: check the best N candidates with their real fixture layout")


def _load_env(target: str):
    import os
    envj = os.path.join(target, "environment.json")
    if not os.path.exists(envj):
        raise SystemExit("error: %s is not a built test environment (no environment.json)" % target)
    with open(envj, encoding="utf-8") as fh:
        return json.load(fh)


def cmd_environment_more(args) -> int:
    act = args.action
    if act == "describe":
        from . import interfaces as IF
        if not args.boards:
            print("error: pcbtestkit environment describe FOLDER [--station NAME]", file=sys.stderr)
            return 2
        target = args.boards[0]
        env = _load_env(target)
        desc = IF.describe(env, target, getattr(args, "describe_station", None) or (args.station[0] if args.station else None),
                           shareable=bool(args.shareable))
        if args.json:
            print(json.dumps(desc, indent=1, default=str))
            return 0
        print("%s: %s%s" % (desc.get("environment") or target, desc["summary"],
                            "  (derived from the station boards)" if desc["derived"] else ""))
        for sh in desc["stations"]:
            print("\n%s: %s" % (sh["station"], sh["summary"]))
            print("  %-28s %6s %6s %6s  %s" % ("connection", "count", "used", "free", "via"))
            for r in sh["rows"]:
                print("  %-28s %6d %6d %6d  %s" % (r["label"][:28], r["count"], r["used"], r["free"], r["via"]))
            m = sh["mechanics"]
            if m.get("plate_mm"):
                print("  plate %.0f x %.0f mm; locating pins: %s" % (m["plate_mm"][0], m["plate_mm"][1], ", ".join(
                    "%s %s at (%.1f, %.1f)" % (p["id"], p.get("kind"), p["at_mm"][0], p["at_mm"][1])
                    for p in m.get("locating") or []) or "none"))
        return 0
    from . import registry as RG
    return RG.cli(args)


def cmd_datasheet_style(args) -> int:
    """``datasheet-style init | check | render | use``: your own look for the PDF datasheets."""
    import os
    from . import datasheet_pdf as DP
    from . import settings as S
    if args.action == "init":
        path = args.target or DP.STYLE_FILE
        if os.path.isdir(path):
            path = os.path.join(path, DP.STYLE_FILE)
        if os.path.exists(path) and not args.force:
            print("error: %s exists (--force overwrites it)" % path, file=sys.stderr)
            return 1
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(DP.starter_style(), fh, indent=2)
            fh.write("\n")
        print("Wrote %s: every key with its default; \"_help\" says what each does. Put it next to your board (or "
              "set datasheets.style in pcbtestkit.json, or 'datasheet-style use %s' for every project), then run the "
              "board or 'datasheet-style render <output folder>'." % (path, path))
        return 0
    if args.action == "use":
        d = S.load()
        if args.forget or not args.target:
            d.pop("datasheet_style", None)
            S.save(d)
            print("No datasheet style for every project any more (a board's own still counts).")
            return 0
        path = os.path.abspath(args.target)
        if not os.path.isfile(path):
            print("error: %s not found" % path, file=sys.stderr)
            return 1
        _st, warns = DP.load_style(path)
        d["datasheet_style"] = path
        S.save(d)
        print("Every project's PDF datasheets now use %s%s" % (path, "".join("\n  ! %s" % w for w in warns)))
        return 0
    if args.action == "check":
        if not args.target:
            print("error: check needs the style file", file=sys.stderr)
            return 2
        _st, warns = DP.load_style(args.target)
        if args.json:
            print(json.dumps({"ok": not warns, "warnings": warns}, indent=2))
        else:
            print("%s: %s" % (args.target, "fine" if not warns else "%d problem(s)" % len(warns)))
            for w in warns:
                print("  ! %s" % w)
        return 0 if not warns else 1
    # render: the PDFs of an output folder again, from its datasheets' JSON
    out = args.target or "production_test"
    style = args.style or ""
    if not style:
        parent = os.path.dirname(os.path.abspath(out.rstrip("/\\")))
        if os.path.basename(os.path.abspath(out.rstrip("/\\"))) == "datasheets":
            parent = os.path.dirname(parent)
        cfg: Dict[str, Any] = {}
        try:
            with open(os.path.join(parent, "pcbtestkit.json"), encoding="utf-8") as fh:
                cfg = json.load(fh)
        except (OSError, ValueError):
            pass
        style = DP.find_style(cfg if isinstance(cfg, dict) else {}, parent)[0]
    res = DP.render_folder(out, style)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print("%d PDF datasheet(s)%s in %s, style %s" % (len(res.get("pdfs") or {}), " and the book " + res["book"]
                                                          if res.get("book") else "", res.get("dir", out),
                                                          style or "default"))
        for w in res.get("warnings") or []:
            print("  ! %s" % w)
        for e in res.get("errors") or []:
            print("  error: %s" % e)
    return 0 if not res.get("errors") else 1


def register(sub) -> None:
    p = sub.add_parser("costs", help="what a board's kit or a whole test environment costs (ranges, rough prices)")
    p.add_argument("target", help="a board (.kicad_pcb, .kicad_pro or folder) or a test environment folder")
    p.add_argument("--volume", type=int, help="boards to test, for the cost per tested board")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_costs)

    p = sub.add_parser("jig", help="solder-jig choices: part needs (flexible liners, heat, cushions, ...)")
    p.add_argument("action", choices=["needs", "coupons"])
    p.add_argument("project", nargs="?", default="", help="needs: the board")
    p.add_argument("--out", help="coupons: the folder (default jig-coupons)")
    p.add_argument("--kinds", help="coupons: fit,hinge,squeeze,interlock,snap,shore,slide (default all)")
    p.add_argument("--printer", help="coupons: the printer profile they are for")
    p.add_argument("--suggested", action="store_true", help="only what is suggested and not yet decided")
    p.add_argument("--set", nargs="+", metavar="ARG", help="REF need=preset need.parameter=value ... (need=off switches "
                                                           "it off), e.g. --set J1 flex=medium heat=hot")
    p.add_argument("--clear", nargs="+", metavar="ARG", help="REF [need ...]: back to the suggestions")
    p.add_argument("--accept-all", action="store_true", help="take every suggestion as it is")
    p.add_argument("--hot", help="mark parts hot, comma separated")
    p.add_argument("--not-hot", help="parts that are not hot, comma separated")
    p.add_argument("--no-save", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_jig)

    p = sub.add_parser("materials", help="jig materials (filaments, sheets, cast silicone): list, show, validate")
    p.add_argument("action", choices=["list", "show", "validate"])
    p.add_argument("target", nargs="*", help="material id (show) or JSON files (validate)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_materials)

    p = sub.add_parser("printers", help="printers: your catalog (list, add, remove, default, import, export), presets "
                                        "by brand, the parameters, check, choose the best for a board, calibrate")
    p.add_argument("action", choices=["list", "catalog", "presets", "params", "show", "add", "check", "remove", "default",
                                      "import", "export", "choose", "validate", "calibrate"])
    p.add_argument("--set", dest="cal_set", nargs="+", default=[],
                   help="calibrate: measured values, e.g. mate_clearance_mm=0.2 hinge_clearance_mm=0.3 squeeze_mm=0.15")
    p.add_argument("target", nargs="*", help="a printer id (show, remove, default), a brand (presets), a file "
                                             "(import, export, validate) or a board (choose)")
    p.add_argument("--preset", help="add/check: the preset (pcbtestkit printers presets)")
    p.add_argument("--addons", help="add/check: add-on ids, comma separated (e.g. prusa-indx-4,indx-hardened-nozzles)")
    p.add_argument("--id", help="add/check: your id for it (my-core-one)")
    p.add_argument("--name", help="add/check: your name for it")
    p.add_argument("--inventory", help="add/check: material ids on hand, comma separated")
    p.add_argument("--param", nargs="+", help="add/check: parameters, e.g. chamber.max_c=60 heads[].nozzle=hardened "
                                              "(pcbtestkit printers params)")
    p.add_argument("--file", help="add/check: a printer's whole parameter set (JSON)")
    p.add_argument("--replace", action="store_true", help="add/import: replace a printer with the same id")
    p.add_argument("--default", dest="make_default", action="store_true", help="add: make it your default")
    p.add_argument("--ids", help="export: only these ids, comma separated")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_printers)

    p = sub.add_parser("doctor", help="check this computer: renders (kicad-cli, 3D models, ffmpeg, KiCad's Python)")
    p.add_argument("what", choices=["renders"])
    p.add_argument("--keep", action="store_true", help="keep the test boards and pictures")
    p.add_argument("--out", help="write render-doctor.json and the pictures here")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=lambda a: __import__("pcbtestkit.renderdoc", fromlist=["cli"]).cli(a))

    p = sub.add_parser("datasheet-style", help="your own look for the PDF datasheets: init (a starter style), check, "
                                                "render (an output folder's PDFs again), use (for every project)")
    p.add_argument("action", choices=["init", "check", "render", "use"])
    p.add_argument("target", nargs="?", default="",
                   help="init: the file to write (default datasheet-style.json); check / use: the style file; render: "
                        "the output folder (default production_test)")
    p.add_argument("--style", help="render: this style instead of the board's")
    p.add_argument("--force", action="store_true", help="init: overwrite the file")
    p.add_argument("--forget", action="store_true", help="use: no style for every project any more")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_datasheet_style)

    p = sub.add_parser("data", help="check every built-in data file (materials, printers, part needs, prices, ...)")
    p.add_argument("action", choices=["validate"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_data)
