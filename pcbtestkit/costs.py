"""What every build costs (E6 F6.1, F6.2): one board's kit (jigs, fixture board, pogo pins, nest and clamp, what the
tester needs), the cost per tested board at a production volume, and the purchase list.

Every price is a triple ``[low, typical, high]`` and totals are ranges. Prices come from tables that are data
(``pcbtestkit/pricing/*.json``: fab price curves per fab style, bought parts and rates), with your own on top:
``costs`` in pcbtestkit.json or in settings.json (for every project)::

    "costs": {"currency": "EUR", "fab_table": "budget", "labour": true,
              "items": {"pogo_P75": [0.8, 0.8, 0.8]}, "rates": {"labour_per_h": [35, 35, 35]}}
    "production": {"volume": 500, "years": 2}

Nothing goes to the network; no exchange rates. Prices are rough and say so.
"""
from __future__ import annotations

import csv
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import datalib as DL

Range = List[float]
FAB_SCHEMA: DL.Schema = {"id": ("str", True, None), "name": ("str", True, None), "kind": ("str", True, ("fab", "parts")),
                         "currency": ("str", True, None), "source": ("str", False, None),
                         "verified": ("str|null", False, None)}


def rng(x: Any) -> Range:
    """A price as [low, typical, high]: a number is the same three times."""
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return [float(x)] * 3
    if isinstance(x, (list, tuple)) and len(x) == 3 and all(isinstance(v, (int, float)) for v in x):
        return [float(v) for v in x]
    raise ValueError("a price is a number or [low, typical, high]")


def add(*rs: Sequence[float]) -> Range:
    return [round(sum(r[k] for r in rs), 4) for k in range(3)]


def mul(r: Sequence[float], k: float) -> Range:
    return [round(v * k, 4) for v in r]


def _ordered(r: Sequence[float]) -> bool:
    return r[0] <= r[1] <= r[2]


# ----------------------------------------------------------------------------------------------------------- #
# Tables
# ----------------------------------------------------------------------------------------------------------- #
def tables(cfg: Optional[Dict[str, Any]] = None, project_dir: str = "") -> Dict[str, Any]:
    """{"fab": {id: table}, "parts": table, "currency", "labour", "fab_table", "verified": [dates], "own": bool}."""
    from . import settings
    lib, _w = DL.load("pricing", project_dir)
    fab = {k: v for k, v in lib.items() if v.get("kind") == "fab"}
    parts = dict(next((v for v in lib.values() if v.get("kind") == "parts"), {"items": {}, "rates": {}}))
    parts["items"] = dict(parts.get("items") or {})
    parts["rates"] = dict(parts.get("rates") or {})
    own = False
    for src in ((settings.load().get("costs") or {}), ((cfg or {}).get("costs") or {})):
        if not isinstance(src, dict):
            continue
        for k in ("items", "rates", "labour", "print"):
            if isinstance(src.get(k), dict):
                parts[k] = dict(parts.get(k) or {}, **src[k])
                own = True
    merged = {}
    for src in ((settings.load().get("costs") or {}), ((cfg or {}).get("costs") or {})):
        if isinstance(src, dict):
            merged.update({k: v for k, v in src.items() if k not in ("items", "rates")})
    currency = str(merged.get("currency") or parts.get("currency") or "EUR")
    return {"fab": fab, "parts": parts, "currency": currency, "labour": bool(merged.get("labour", False)),
            "fab_table": str(merged.get("fab_table") or "pool"), "own": own,
            "verified": sorted({str(t.get("verified")) for t in list(fab.values()) + [parts] if t.get("verified")}),
            "source": parts.get("source", "")}


def item_price(T: Dict[str, Any], key: str, default: Sequence[float] = (0.0, 0.0, 0.0)) -> Range:
    v = (T["parts"].get("items") or {}).get(key)
    return rng(v) if v is not None else list(default)


def rate(T: Dict[str, Any], key: str) -> Range:
    return rng((T["parts"].get("rates") or {}).get(key, [0.0, 0.0, 0.0]))


def fab_price(T: Dict[str, Any], area_cm2: float, layers: int = 2, cls: str = "standard", qty: int = 1,
              table: Optional[str] = None) -> Range:
    """One board's price from a fab table: (setup + area x rate per layer count x class factor), spread over the
    minimum order (you get min_qty boards for the setup)."""
    tb = T["fab"].get(table or T["fab_table"]) or next(iter(T["fab"].values()))
    per = tb.get("per_cm2") or {}
    keys = sorted(int(k) for k in per)
    lk = next((k for k in keys if k >= layers), keys[-1] if keys else 2)
    r = rng(per.get(str(lk), [0.05, 0.1, 0.2]))
    f = float((tb.get("class_factor") or {}).get(cls, 1.0))
    order = max(int(tb.get("min_qty", 1)), int(qty))
    total = add(rng(tb.get("setup", 0.0)), mul(r, area_cm2 * f * order))
    return mul(total, float(qty) / order)


# ----------------------------------------------------------------------------------------------------------- #
# Items
# ----------------------------------------------------------------------------------------------------------- #
def _item(name: str, group: str, qty: float, unit: Range, how: str, **extra) -> Dict[str, Any]:
    d = {"item": name, "group": group, "qty": qty, "unit": [round(v, 2) for v in unit],
         "total": [round(v * qty, 2) for v in unit], "how": how}
    d.update(extra)
    return d


def printed(T: Dict[str, Any], name: str, volume_mm3: float, mat: Dict[str, Any], qty: int = 1) -> Dict[str, Any]:
    """A 3D-printed part: grams from its volume (times the fill of walls and infill) and the material's density,
    plus machine time (volume over the material's flow, with an overhead)."""
    pr = T["parts"].get("print") or {}
    fill = rng(pr.get("fill", [0.35, 0.5, 0.8]))
    over = rng(pr.get("overhead_h", [0.05, 0.15, 0.3]))
    ff = rng(pr.get("flow_factor", [1.2, 1.6, 2.2]))
    dens = float(mat.get("density_g_cm3", 1.25))
    kg = float(mat.get("price_per_kg", 22.0))
    flow = float(((mat.get("print") or {}).get("max_flow_mm3_s")) or 10.0) * 0.6
    grams = [volume_mm3 / 1000.0 * dens * f for f in fill]
    hours = [volume_mm3 * f / flow / 3600.0 * k + o for f, k, o in zip(fill, ff, over)]
    mr = rate(T, "machine_per_h")
    unit = [g / 1000.0 * kg + h * m for g, h, m in zip(grams, hours, mr)]
    return _item(name, "printed", qty, unit, "%.0f cm3, %s, about %.0f g and %.1f h to print" % (
        volume_mm3 / 1000.0, mat.get("name", "PLA"), grams[1], hours[1]), grams=[round(g, 1) for g in grams],
        print_h=[round(h, 2) for h in hours], material=mat.get("id"))


def _nest_bom_price(T: Dict[str, Any], part: str) -> Tuple[Optional[str], Range]:
    p = part.lower()
    for word, key in (("toggle clamp", "toggle_clamp"), ("standoff", "standoff_m3"), ("spring", "spring"),
                      ("m4", "screw_m4"), ("screw", "screw_m3"), ("magnet", "magnet_6x3")):
        if word in p:
            return key, item_price(T, key)
    return None, [0.0, 0.0, 0.0]


def board_kit(design, plan: Optional[Dict[str, Any]], fixture: Optional[Dict[str, Any]], jig: Optional[Dict[str, Any]],
              on_environment: bool = False, nests: Optional[Dict[str, Any]] = None,
              smd: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Every item of one board's test and assembly kit, its one-off total and the cost per tested board."""
    from . import material as M
    from . import printer as PR
    T = tables(design.cfg, getattr(design, "project_dir", "") or "")
    prof = PR.resolve(design.cfg, getattr(design, "project_dir", "") or "", getattr(design, "user_config", None))
    rid = str(((design.cfg.get("jig") or {}).get("materials") or {}).get("rigid") or
              (prof.get("inventory") or ["pla"])[0])
    mat = M.get(rid) or M.get("pla") or {"id": "pla", "name": "PLA", "density_g_cm3": 1.24, "price_per_kg": 20}
    items: List[Dict[str, Any]] = []
    # printed: every jig of every pass, paste nests, the fixture's nest, press plate and clamp adapter
    if jig:
        def jig_items(j: Dict[str, Any], label: str):
            v = (j.get("mesh") or {}).get("volume_mm3")
            if v:
                items.append(printed(T, "%s holding jig" % label, float(v), mat))
            pj = j.get("placement") or {}
            pv = (pj.get("mesh") or {}).get("volume_mm3")
            if pv:
                items.append(printed(T, "%s placement jig" % label, float(pv), mat))
        jig_items(jig, (jig.get("side") or "top").capitalize() + " side")
        for key, ej in sorted((jig.get("extra") or {}).items()):
            if key.startswith("nest_"):
                v = (ej.get("mesh") or {}).get("volume_mm3")
                if v:
                    items.append(printed(T, "Paste-print nest, %s side" % key[5:], float(v), mat))
            else:
                jig_items(ej, key.split("_", 1)[-1].capitalize() + " side")
        inserts = [r for r, x in (jig.get("room") or {}).items() if (x.get("heat") or {}).get("method") == "insert"]
        if inserts:
            items.append(_item("Heat-resistant inserts (%s)" % ", ".join(inserts), "bought", len(inserts),
                               item_price(T, "heat_insert"), "silicone, PTFE or FR-4 sheet cut to the pocket"))
    for key, ej in sorted(((nests or {}).get("extra") or {}).items()):
        v = (ej.get("mesh") or {}).get("volume_mm3")
        if v:
            items.append(printed(T, "Paste-print nest, %s side" % key.split("_", 1)[-1], float(v), mat))
    mx = (plan or {}).get("mux")
    if mx:                                       # A4: the multiplexer boards on the fixture, one per site
        sites = int(((plan or {}).get("batch") or {}).get("count") or 1)
        items.append(_item("Analog multiplexer boards (%s)" % mx["part"], "fixture", int(mx["boards"]) * sites,
                           item_price(T, "mux_16" if int(mx["ratio"]) == 16 else "mux_8"),
                           "%d channels through %d ADC inputs per board" % (len(mx["map"]), int(mx["boards"]))))
    for pl in getattr(design, "placers", None) or []:              # E10: tray, gate, slide block per placer
        for part, v in sorted(((pl.get("mesh") or {}) and {k: (x or {}).get("volume_mm3") for k, x in
                                                          (pl.get("mesh") or {}).items()}).items()):
            if v:
                items.append(printed(T, "Drop-in placer %s, %s %s" % (part, pl.get("kind", "").upper(),
                                                                       pl.get("side", "")), float(v), mat))
    for ph in smd or []:
        if ph.get("by") == "house":
            items.append(_item("Stencil, %s side (%.2f mm)" % (ph["side"], ph["stencil"]["thickness_mm"]), "smd", 1,
                               item_price(T, "stencil", (5.0, 15.0, 40.0)), "laser-cut, from the fab with the boards"))
    sites = 1
    if fixture:
        sites = max(1, len(fixture.get("sites") or []) or int((fixture.get("batch") or {}).get("count", 1)))
        ol = fixture.get("outline") or {}
        area = float(ol.get("width", 0.0)) * float(ol.get("height", 0.0)) / 100.0
        if area > 0:
            items.append(_item("Fixture board (%.0f x %.0f mm, 2 layers)" % (ol["width"], ol["height"]), "fixture", 1,
                               fab_price(T, area, 2), "%s price curve, %.0f cm2, shared setup over the minimum order"
                               % (T["fab_table"], area)))
        pins = int(fixture.get("pogo_count") or 0)
        fam = str((plan or {}).get("pogo", {}).get("family") if isinstance((plan or {}).get("pogo"), dict) else
                  design.cfg["testplan"].get("pogo", "P75"))
        if pins:
            items.append(_item("Pogo pins %s" % fam, "fixture", pins, item_price(T, "pogo_%s" % fam), "one per probe"))
            if design.cfg["testplan"].get("pogo_mount", "receptacle") == "receptacle":
                items.append(_item("Pogo receptacles %s" % fam, "fixture", pins, item_price(T, "receptacle_%s" % fam),
                                   "pins are swapped without soldering"))
            items.append(_item("Wiring", "fixture", pins, item_price(T, "wire_per_connection"), "per connection"))
        nest = fixture.get("nest_meta") or fixture.get("nest") or {}
        if nest.get("enabled"):
            meshes = nest.get("mesh") or {}
            for part, label in (("nest", "Nest"), ("press", "Press plate"), ("adapter", "Clamp adapter")):
                v = (meshes.get(part) or {}).get("volume_mm3")
                if v:
                    items.append(printed(T, "%s (fixture)" % label, float(v), mat, sites))
            for b in nest.get("bom") or []:
                key, pr_ = _nest_bom_price(T, str(b.get("part", "")))
                if key:
                    items.append(_item(str(b["part"])[:60], "fixture", int(b.get("qty", 1)) * sites, pr_,
                                       "nest and clamp"))
        heads = [s.get("program") for s in fixture.get("sites") or [] if s.get("program")]
        if heads:
            items.append(_item("Programming connectors", "fixture", len(heads), item_price(T, "program_connector"),
                               "one per board of the batch"))
        if not on_environment:
            items.append(_item("Connector to the tester", "fixture", 1, item_price(T, "connector"), "fixture header"))
    if not on_environment and plan:
        ch = len([p for p in plan.get("probes") or [] if p.get("channel")]) or len(plan.get("probes") or [])
        groups = int(math.ceil(ch / 4.0)) if ch else 0
        if groups:
            items.append(_item("ADC boards (4 channels)", "tester", groups, item_price(T, "adc_board_4ch"),
                               "%d analog channels" % ch))
        items.append(_item("Runner computer (Raspberry Pi or similar)", "tester", 1, item_price(T, "runner_computer"),
                           "runs the test; one per tester"))
        items.append(_item("SD card", "tester", 1, item_price(T, "sd_card"), "for the runner"))
        if (plan.get("supply") or {}).get("net"):
            items.append(_item("Bench supply or adapter", "tester", 1, item_price(T, "power_supply"), "DUT power"))
        progs = (plan.get("program") or {}).get("headers") or []
        if progs:
            items.append(_item("Programmer", "tester", sites, item_price(T, "programmer"),
                               "one per board programmed at the same time"))
    if T["labour"]:
        lab = T["parts"].get("labour") or {}
        lr = rate(T, "labour_per_h")
        pins = int((fixture or {}).get("pogo_count") or 0)
        h = add(rng(lab.get("fixture_base_h", [0.5, 1.0, 2.0])), mul(rng(lab.get("fixture_per_pin_h", [0.02, 0.035, 0.06])), pins))
        items.append(_item("Fixture assembly", "labour", 1, [a * b for a, b in zip(h, lr)], "%.1f h" % h[1]))
        nprint = sum(1 for i in items if i["group"] == "printed")
        if nprint:
            hp = mul(rng(lab.get("jig_post_h", [0.05, 0.15, 0.3])), nprint)
            items.append(_item("Post-processing printed parts", "labour", 1, [a * b for a, b in zip(hp, lr)],
                               "%d part(s)" % nprint))
    one_off = add(*[i["total"] for i in items]) if items else [0.0, 0.0, 0.0]
    prod = design.cfg.get("production") or {}
    vol = int(prod.get("volume") or 0)
    test_s = float((((plan or {}).get("timing") or {}).get("test") or {}).get("per_board_s") or 0.0)
    asm_s = float((((plan or {}).get("timing") or {}).get("assembly") or {}).get("per_board_s") or 0.0)
    op = rate(T, "operator_per_h")
    cons = item_price(T, "consumables_per_board")
    running = add(mul(op, (test_s + asm_s) / 3600.0), cons)

    def per_board(n: int) -> Range:
        return [round(o / max(1, n) + r, 2) for o, r in zip(one_off, running)]
    per = {"volume": vol, "per_board": per_board(vol) if vol else None,
           "examples": {str(n): per_board(n) for n in (10, 100, 1000)},
           "running": [round(v, 2) for v in running],
           "how": "one-off costs over the volume, plus %.0f s of assembly and test at the operator rate, plus "
                  "consumables" % (test_s + asm_s)}
    groups: Dict[str, Range] = {}
    for i in items:
        groups[i["group"]] = add(groups.get(i["group"], [0.0, 0.0, 0.0]), i["total"])
    return {"currency": T["currency"], "one_off": [round(v, 2) for v in one_off], "groups": groups, "items": items,
            "per_tested_board": per, "on_environment": on_environment,
            "prices": {"source": T["source"], "verified": T["verified"] or None, "own_prices": T["own"],
                       "fab_table": T["fab_table"], "labour": T["labour"],
                       "note": "rough list prices: set your own in pcbtestkit.json costs or settings.json"}}


def money(r: Sequence[float], cur: str = "EUR") -> str:
    sym = {"EUR": "€", "USD": "$", "GBP": "£"}.get(cur, cur + " ")

    def f(v: float) -> str:
        return ("%.0f" % v) if v >= 100 else ("%.2f" % v if v < 10 else "%.1f" % v)
    if abs(r[0] - r[2]) < 1e-9:
        return sym + f(r[1])
    return "%s%s (%s to %s)" % (sym, f(r[1]), f(r[0]), f(r[2]))


def write_files(kit: Dict[str, Any], out_dir: str, name: str) -> Dict[str, str]:
    """``<name>-costs.json`` and ``<name>-costs.csv`` (the purchase list)."""
    import json
    pj = os.path.join(out_dir, "%s-costs.json" % name)
    with open(pj, "w", encoding="utf-8") as fh:
        json.dump(kit, fh, indent=1)
        fh.write("\n")
    pc = os.path.join(out_dir, "%s-costs.csv" % name)
    with open(pc, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["group", "item", "qty", "unit_low", "unit_typical", "unit_high", "total_typical", "currency", "how"])
        for i in kit["items"]:
            w.writerow([i["group"], i["item"], i["qty"]] + i["unit"] + [i["total"][1], kit["currency"], i["how"]])
    return {"costs_json": pj, "costs_csv": pc}


def card_html(kit: Dict[str, Any], esc) -> str:
    """The "What it costs" card for the guide and the report (static, no script)."""
    cur = kit["currency"]
    per = kit["per_tested_board"]
    g = kit["groups"]
    head = ("<div class='cards'><div class='card'><span class='muted'>One-off</span><b>%s</b><span class='muted'>%s"
            "</span></div>" % (esc(money(kit["one_off"], cur)), esc("the kit for this board" + (
                ", what is new on the test environment" if kit.get("on_environment") else ""))))
    if per.get("per_board"):
        head += ("<div class='card'><span class='muted'>Per tested board</span><b>%s</b><span class='muted'>at %d boards"
                 "</span></div>" % (esc(money(per["per_board"], cur)), per["volume"]))
    else:
        head += ("<div class='card'><span class='muted'>Per tested board</span><b>%s</b><span class='muted'>at 100 boards "
                 "(set production.volume)</span></div>" % esc(money(per["examples"]["100"], cur)))
    for k in ("printed", "smd", "fixture", "tester", "labour", "bought"):
        if k in g:
            head += "<div class='card'><span class='muted'>%s</span><b>%s</b></div>" % (esc(k.capitalize()),
                                                                                       esc(money(g[k], cur)))
    head += "</div>"
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class='small'>%s</td></tr>" % (
        esc(i["group"]), esc(i["item"]), esc("%g" % i["qty"]), esc(money(i["total"], cur)), esc(i["how"]))
        for i in kit["items"])
    pr = kit["prices"]
    return ("<h3>What it costs</h3>%s<table class='sortable'><tr><th>Group</th><th>Item</th><th>Qty</th><th>Total</th>"
            "<th>How</th></tr>%s</table><p class='small muted'>Ranges are low to high around a typical price, in %s. %s "
            "%s</p>" % (head, rows, esc(cur), esc(pr["note"].capitalize() + "."),
                        esc(("Price tables checked: %s." % ", ".join(pr["verified"])) if pr.get("verified") else
                            "The built-in price tables are rough and not checked against a quote.")))


# ----------------------------------------------------------------------------------------------------------- #
# Validation (pcbtestkit data validate)
# ----------------------------------------------------------------------------------------------------------- #
def _extra(rec: Dict[str, Any]) -> List[str]:
    errs = []
    if rec.get("kind") == "fab":
        try:
            if not _ordered(rng(rec.get("setup"))):
                errs.append("setup must be [low, typical, high] in that order")
        except ValueError as e:
            errs.append("setup: %s" % e)
        per = rec.get("per_cm2")
        if not isinstance(per, dict) or not per:
            errs.append("per_cm2 must be {layers: [low, typical, high]}")
        else:
            for k, v in per.items():
                try:
                    if not k.isdigit() or not _ordered(rng(v)):
                        errs.append("per_cm2[%s] must be ordered [low, typical, high] for a layer count" % k)
                except ValueError as e:
                    errs.append("per_cm2[%s]: %s" % (k, e))
    if rec.get("kind") == "parts":
        for sec in ("items", "rates"):
            for k, v in (rec.get(sec) or {}).items():
                try:
                    if not _ordered(rng(v)) or rng(v)[0] < 0:
                        errs.append("%s.%s must be [low, typical, high], low >= 0, in that order" % (sec, k))
                except ValueError as e:
                    errs.append("%s.%s: %s" % (sec, k, e))
    return errs


def _run_test(vec: Dict[str, Any], recs: Dict[str, Dict[str, Any]]) -> str:
    T = {"fab": {k: v for k, v in recs.items() if v.get("kind") == "fab"},
         "parts": next((v for v in recs.values() if v.get("kind") == "parts"), {"items": {}, "rates": {}}),
         "fab_table": "pool"}
    c = vec.get("check")
    if c == "fab":
        got: Any = [round(v, 2) for v in fab_price(T, float(vec["area_cm2"]), int(vec.get("layers", 2)),
                                                    table=vec.get("table"))]
        want = [round(float(v), 2) for v in vec["expect"]]
        return "" if all(abs(a - b) < 0.02 for a, b in zip(got, want)) else "got %r, expected %r" % (got, want)
    if c == "cheaper":
        a = fab_price(T, float(vec["area_cm2"]), int(vec.get("layers", 2)), table=vec["a"])[1]
        b = fab_price(T, float(vec["area_cm2"]), int(vec.get("layers", 2)), table=vec["b"])[1]
        return "" if (a < b) == vec["expect"] else "%s %.2f vs %s %.2f" % (vec["a"], a, vec["b"], b)
    if c == "item":
        got = [round(v * int(vec["qty"]), 2) for v in item_price(T, vec["item"])]
        return "" if got == [float(v) for v in vec["expect"]] else "got %r, expected %r" % (got, vec["expect"])
    if c == "ordered":
        bad = [k for sec in ("items", "rates") for k, v in (T["parts"].get(sec) or {}).items() if not _ordered(rng(v))]
        return "" if (not bad) == vec["expect"] else "not ordered: %s" % ", ".join(bad)
    return "unknown check %r" % c


def validate(paths: Optional[List[str]] = None, project_dir: str = "") -> Dict[str, Any]:
    return DL.validate_kind("pricing", FAB_SCHEMA, _run_test, paths, project_dir, _extra)


# ----------------------------------------------------------------------------------------------------------- #
# A board on its own (without writing anything), and a whole test environment
# ----------------------------------------------------------------------------------------------------------- #
def kit_for_board(design) -> Dict[str, Any]:
    """The kit of one board, worked out in memory: analysis, test plan, fixture and jigs (no files written)."""
    from .fixture import build_fixture
    from .jig import build_jigs
    from .pipeline import analyze
    from .timing import production_timing
    _f, plan = analyze(design, include_kicad=False)
    mode = (design.cfg.get("fixture") or {}).get("mode", "generate")
    fixture = build_fixture(design, plan) if mode == "generate" else None
    if fixture and (fixture.get("nest") or {}).get("enabled"):
        from .nest import part_meshes_volumes
        fixture["nest_meta"] = dict(enabled=True, mesh=part_meshes_volumes(fixture["nest"]),
                                    bom=(fixture.get("nest") or {}).get("bom") or [])
    jig = build_jigs(design, check=False)
    plan["timing"] = production_timing(design, plan, jig)
    return board_kit(design, plan, fixture, jig, on_environment=bool(getattr(design, "environment", None)))


def at_volume(kit: Dict[str, Any], volume: int) -> Range:
    return [round(o / max(1, volume) + r, 2) for o, r in zip(kit["one_off"], kit["per_tested_board"]["running"])]


SPREAD = (0.8, 1.0, 1.4)   # an environment's prices are single list prices (spec costs): shown -20 % / +40 %


def environment_costs(env: Dict[str, Any], env_dir: str = "") -> Dict[str, Any]:
    """The whole catalog: stations, programmers, every board type's fixture (the environment's own cost model,
    upgrades.environment_cost) plus every board's printed jigs (from its costs.json where the build wrote one)."""
    import glob
    import json
    from . import upgrades as U
    ctx = U.Context(env)
    w = ctx.where(ctx.models, ctx.spec)
    c = U.environment_cost(ctx.models, ctx.spec, w, ctx.profs)
    cur = U.costs(ctx.spec).get("currency", "EUR")
    jigs = [0.0, 0.0, 0.0]
    found = 0
    per_board: Dict[str, Range] = {}
    if env_dir:
        for f in glob.glob(os.path.join(env_dir, "**", "*-costs.json"), recursive=True):
            try:
                with open(f, encoding="utf-8") as fh:
                    k = json.load(fh)
            except (OSError, ValueError):
                continue
            pr = (k.get("groups") or {}).get("printed")
            if pr:
                jigs = add(jigs, pr)
                found += 1
                per_board[os.path.basename(f)[:-len("-costs.json")]] = pr
    fit = [f for f, (s, n) in w.items() if s and n >= 1]
    missing = max(0, len(fit) - found)
    est = mul([4.0, 8.0, 20.0], missing)                     # two jigs per board, typical PLA prints
    hw = [round(c["total"] * k, 2) for k in SPREAD]
    total = add(hw, jigs, est)
    return {"currency": cur, "total": total, "hardware": hw, "stations": c["stations"], "programmers": c["programmers"],
            "fixtures": c["fixtures"], "jigs": add(jigs, est), "jigs_from_builds": found, "jigs_estimated": missing,
            "boards": len(ctx.boards), "boards_fit": len(fit),
            "per_board_type": [round(v / max(1, len(fit)), 2) for v in total],
            "note": "stations, programmers and fixtures from the environment's own prices (spec costs, shown -20 % / "
                    "+40 %); jigs from each board's build, or estimated where none was written"}
