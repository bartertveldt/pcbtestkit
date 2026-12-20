"""Per-board visual usage guide (self-contained HTML): how to build and use the fixture and the jig."""
from __future__ import annotations

import base64
import html
import math
import os
from collections import Counter
from typing import Any, Dict, List, Optional

from . import classify as C
from . import cutview as CV
from . import htmlkit as K
from .report import CSS, SEV_COLOR, board_svg

_e = html.escape


def _img(path: Optional[str], alt: str, cls: str = "shot") -> str:
    if not path or not os.path.exists(path):
        return ""
    with open(path, "rb") as fh:
        data = base64.b64encode(fh.read()).decode()
    return "<img class='%s' alt='%s' src='data:image/png;base64,%s'>" % (cls, _e(alt), data)


# --------------------------------------------------------------------------- #
# Diagrams
# --------------------------------------------------------------------------- #
def pocket_map_svg(jig: Dict[str, Any]) -> str:
    """Top view of the jig (Y up, as printed) with every pocket labelled."""
    W_, L_ = jig["jig_size_mm"][0], jig["jig_size_mm"][1]
    pad = 2.0
    out = ["<svg xmlns='http://www.w3.org/2000/svg' viewBox='%.2f %.2f %.2f %.2f' width='100%%' style='max-height:560px' "
           "role='img' aria-label='Jig pocket map'>" % (-pad, -pad, W_ + 2 * pad, L_ + 2 * pad)]
    out.append("<rect x='0' y='0' width='%.2f' height='%.2f' rx='1.5' fill='var(--jig)' stroke='var(--edge)' stroke-width='0.3'/>" % (W_, L_))
    bx0, by0, bx1, by1 = jig["board_bbox_in_jig_mm"]
    out.append("<rect x='%.2f' y='%.2f' width='%.2f' height='%.2f' fill='none' stroke='var(--edge)' stroke-dasharray='1 0.8' "
               "stroke-width='0.25'/>" % (bx0, L_ - by1, bx1 - bx0, by1 - by0))
    for post in jig.get("posts", []):
        cx, cy = post["center"]
        out.append("<circle cx='%.2f' cy='%.2f' r='%.2f' fill='var(--post)'/>" % (cx, L_ - cy, post["diameter_mm"] / 2))
    for kind in ("relief", "lead", "hold"):
        for p in jig["pockets"]:
            if p["type"] != kind:
                continue
            cx, cy = p["center"]
            y = L_ - cy
            fill = "var(--hold)" if kind == "hold" else "var(--relief)"
            if "diameter_mm" in p:
                out.append("<circle cx='%.2f' cy='%.2f' r='%.2f' fill='%s' stroke='var(--edge)' stroke-width='0.15'/>" %
                           (cx, y, p["diameter_mm"] / 2, fill))
            else:
                w, h = p["size_mm"]
                out.append("<rect x='%.2f' y='%.2f' width='%.2f' height='%.2f' fill='%s' stroke='var(--edge)' stroke-width='0.15' "
                           "transform='rotate(%.1f %.2f %.2f)'/>" % (cx - w / 2, y - h / 2, w, h, fill, p.get("rotation_deg", 0.0), cx, y))
            if kind == "hold":
                fs = max(1.4, min(3.0, (p.get("diameter_mm") or min(p.get("size_mm", [3, 3]))) * 0.45))
                out.append("<text x='%.2f' y='%.2f' font-size='%.2f' text-anchor='middle' dominant-baseline='central' "
                           "font-weight='700' fill='var(--holdtxt)'>%s</text>" % (cx, y, fs, _e(p["ref"])))
    out.append("</svg>")
    return "".join(out)


def _mmss(sec: float) -> str:
    m, s = divmod(int(round(sec)), 60)
    return "%d min %02d s" % (m, s) if m else "%d s" % s


def timing_section(t: Dict[str, Any]) -> str:
    """Production timing: the batch flow as a timeline per board, and the time per board by batch size."""
    test, asm = t["test"], t["assembly"]
    n = t["batch"]
    out = ["<h3>Production timing</h3>"]
    line = ("A batch of <b>%d</b> takes about <b>%s</b> to test (%s per board)" % (n, _mmss(test["batch_s"]), _mmss(test["per_board_s"])))
    if n > 1 and test.get("saved_s", 0) > 0:
        line += ", %s less than one board after the other" % _mmss(test["saved_s"])
    if asm.get("hand_batch_s", asm.get("batch_s")) and asm.get("parts"):
        line += ", and about <b>%s</b> to hand-solder with the jigs (%d parts, %d joints per board, %d jig load%s)" % (
            _mmss(asm.get("hand_batch_s", asm["batch_s"])), asm["parts"], asm["joints"], asm["jig_loads"],
            "" if asm["jig_loads"] == 1 else "s")
    if asm.get("smd_batch_s"):
        line += ", and about <b>%s</b> to solder the SMD parts (paste, placement, reflow, inspection)" % _mmss(
            asm["smd_batch_s"])
    out.append("<p>%s. Per board, everything together: <b>%s</b>.</p>" % (line, _mmss(t["per_board_s"])))
    # timeline (the runner's batch flow)
    lanes = test.get("timeline") or []
    total = max([sg["end"] for ln in lanes for sg in ln["segments"]] or [1.0])
    colors = {"load, check, power up": "#e8a33a", "programming": "#c548c5", "checks while programming": "#3fb950",
              "checks with firmware": "#d4b106", "checks": "#3fb950"}
    W, rowh, left = 760, 22, 70
    svg = ["<svg viewBox='0 0 %d %d' width='100%%' xmlns='http://www.w3.org/2000/svg' font-size='11'>" % (W, 30 + rowh * len(lanes) + 30)]
    for i, ln in enumerate(lanes):
        y = 20 + i * rowh
        svg.append("<text x='4' y='%d'>Board %d</text>" % (y + 14, ln["site"]))
        for sg in ln["segments"]:
            x0 = left + (W - left - 10) * sg["start"] / total
            x1 = left + (W - left - 10) * sg["end"] / total
            svg.append("<rect x='%.1f' y='%d' width='%.1f' height='%d' rx='3' fill='%s'><title>%s: %.0f-%.0f s</title></rect>" % (
                x0, y + 3, max(1.0, x1 - x0), rowh - 6, colors.get(sg["phase"], "#888"), _e(sg["phase"]), sg["start"], sg["end"]))
    y = 24 + rowh * len(lanes)
    for k in range(0, int(total) + 1, max(10, int(total / 8) // 10 * 10 or 10)):
        x = left + (W - left - 10) * k / total
        svg.append("<line x1='%.1f' y1='14' x2='%.1f' y2='%d' stroke='#ccc' stroke-width='0.5'/><text x='%.1f' y='%d' "
                   "text-anchor='middle' fill='#888'>%d s</text>" % (x, x, y, x, y + 14, k))
    svg.append("</svg>")
    legend = "".join("<span style='background:%s'></span>%s" % (c, _e(p)) for p, c in colors.items() if
                     any(sg["phase"] == p for ln in lanes for sg in ln["segments"]))
    out.append("<div class='svgbox'>%s<div class='legend small'>%s</div></div>" % ("".join(svg), legend))
    rows = "".join("<tr%s><td>%d</td><td>%s</td><td>%s</td><td><b>%s</b></td></tr>" % (
        " style='background:#eef7ee'" if r["boards"] == n else "", r["boards"], _mmss(r["test_per_board_s"]),
        _mmss(r["assembly_per_board_s"]), _mmss(r["per_board_s"])) for r in t["by_batch_size"])
    out.append("<table><tr><th>Boards per batch</th><th>Test per board</th><th>Assembly per board</th><th>Per board</th></tr>"
               "%s</table><p class='small'>Past <b>%d</b> boards per batch a bigger batch saves less than 5%% per board. "
               "Estimates (programming %s per board, set your own durations in <code>timing</code> in "
               "<code>pcbtestkit.json</code>); the runner records the real ones in every result file.</p>" % (
                   rows, t["suggested_batch"], _mmss(t["assumptions"]["program_s"])))
    return "".join(out)


def central_pin_table(plan: Dict[str, Any], fixture: Dict[str, Any]) -> str:
    """The batch's one connector: pin, board, signal and the board net it measures, in pin order, two columns."""
    net_of = {p["channel"]: p["net"] for p in plan.get("probes") or [] if p.get("channel")}
    net_of["VIN"] = (plan.get("supply") or {}).get("net") or ""
    for h in (plan.get("program") or {}).get("headers") or []:
        for pin in h.get("pins") or []:
            net_of.setdefault(str(pin.get("signal") or pin.get("pad")), pin.get("net", ""))
    rows = ["<tr><td>%d</td><td>%s</td><td>%s</td><td class='small'>%s</td></tr>" % (
        q["pin"], "S%d" % q["site"] if q["site"] else "-", _e(q["signal"]),
        _e(C.base_net(net_of.get(q["signal"], "")) if q["site"] else "")) for q in fixture["central_header"]["pins"]]
    half = (len(rows) + 1) // 2
    head = "<tr><th>Pin</th><th>Board</th><th>Signal</th><th>Net</th></tr>"
    return ("<div class='grid2'><div><table>%s%s</table></div><div><table>%s%s</table></div></div>" % (
        head, "".join(rows[:half]), head, "".join(rows[half:])))


def facility_pin_table(plan: Dict[str, Any]) -> str:
    """The test facility's connector pins: function, what the fixture puts on it, the board net (site 1)."""
    fac = plan.get("facility") or {}
    net_of = {p["channel"]: p["net"] for p in plan.get("probes") or [] if p.get("channel")}
    for b in fac.get("bus_checks") or []:
        if b.get("via") == "fixture":
            net_of.update(b["signals"])
    net_of["VIN"] = (plan.get("supply") or {}).get("net") or ""
    out = []
    for c in fac.get("connectors") or []:
        rows = "".join("<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            q["pin"], _e(q["function"]), _e(q["signal"] if q["signal"] != "NC" else "-"), _e(net_of.get(q["signal"], "")))
            for q in c["pins"] if q["signal"] != "NC" or q["function"] != "NC")
        out.append("<p class='small'>%s%s</p><table><tr><th>Pin</th><th>Facility</th><th>Fixture</th><th>Board net</th></tr>%s"
                   "</table>" % (_e(c["name"]), " (site %d)" % c["site"] if len(fac.get("connectors") or []) > 1 else "", rows))
    return "".join(out)


def wiring_svg(plan: Dict[str, Any]) -> str:
    """Fixture header -> ADS1115 boards -> Raspberry Pi, plus the supply path."""
    chans = [h for h in plan["header"] if h["signal"].startswith("CH")]
    n_adc = max(1, int(math.ceil(len(chans) / 4.0)))
    row = 18
    hdr_h = 66 + row * len(plan["header"])
    adc_h = 150
    h = max(hdr_h, n_adc * (adc_h + 16)) + 150
    o = ["<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 980 %d' width='100%%' role='img' aria-label='Wiring diagram' "
         "font-family='-apple-system,Segoe UI,sans-serif' font-size='13'>" % h]

    def box(x, y, w, hh, title, sub=""):
        o.append("<rect x='%d' y='%d' width='%d' height='%d' rx='8' fill='var(--card)' stroke='var(--edge)'/>" % (x, y, w, hh))
        o.append("<text x='%d' y='%d' font-weight='700' fill='var(--fg)'>%s</text>" % (x + 10, y + 20, _e(title)))
        if sub:
            o.append("<text x='%d' y='%d' fill='var(--muted)' font-size='11'>%s</text>" % (x + 10, y + 36, _e(sub)))

    box(20, 20, 260, hdr_h, "Fixture header", "2 x %d, 2.54 mm (pin: signal, DUT net)" % (len(plan["header"]) // 2))
    pin_y = {}
    for i, hd in enumerate(plan["header"]):
        y = 20 + 62 + i * row
        label = hd["signal"] + (("  " + C.base_net(hd.get("net", ""))) if hd.get("net") else "")
        o.append("<text x='34' y='%d' fill='var(--muted)' font-size='11'>%2d</text><text x='60' y='%d' fill='var(--fg)' "
                 "font-size='11'>%s</text>" % (y, hd["pin"], y, _e(label[:30])))
        o.append("<circle cx='272' cy='%d' r='3' fill='var(--edge)'/>" % (y - 4))
        pin_y[hd["signal"]] = y - 4
    for k in range(n_adc):
        y0 = 20 + k * (adc_h + 16)
        box(420, y0, 200, adc_h, "ADS1115 #%d" % (k + 1), "I2C address 0x%02X, 3V3 + GND" % (0x48 + k))
        for j in range(4):
            idx = k * 4 + j
            yy = y0 + 62 + j * 22
            o.append("<circle cx='428' cy='%d' r='3' fill='var(--edge)'/><text x='438' y='%d' fill='var(--fg)' font-size='11'>A%d</text>" %
                     (yy - 4, yy, j))
            if idx < len(chans):
                ch = chans[idx]["signal"]
                py_ = pin_y.get(ch, yy - 4)
                o.append("<path d='M272 %d C 350 %d, 350 %d, 428 %d' fill='none' stroke='var(--wire)' stroke-width='1.6'/>" %
                         (py_, py_, yy - 4, yy - 4))
                o.append("<text x='470' y='%d' fill='var(--muted)' font-size='11'>%s</text>" % (yy, _e(ch)))
        o.append("<path d='M620 %d L 700 %d' stroke='var(--i2c)' stroke-width='2'/>" % (y0 + 40, min(y0 + 40, 130)))
    box(700, 20, 260, 120, "Raspberry Pi", "I2C: GPIO2 SDA, GPIO3 SCL")
    o.append("<text x='710' y='76' fill='var(--fg)' font-size='11'>3V3 + GND to every ADS1115</text>")
    o.append("<text x='710' y='94' fill='var(--fg)' font-size='11'>GPIO17 -> relay / MOSFET (DUT power)</text>")
    o.append("<text x='710' y='112' fill='var(--fg)' font-size='11'>optional INA219 (I2C 0x40) current</text>")
    sup = plan.get("supply") or {}
    if sup.get("net"):
        y = h - 100
        box(20, y, 260, 70, "Power terminal (fixture)", "+ = %s, - = GND" % sup["net"])
        box(420, y, 200, 70, "Relay / MOSFET", "switched by GPIO17")
        box(700, y, 260, 70, "Bench supply", "%s V, current limit %s A" % (sup.get("voltage"), sup.get("current_limit_a")))
        o.append("<path d='M280 %d L418 %d M620 %d L698 %d' stroke='var(--pwr)' stroke-width='2.5'/>" % (y + 35, y + 35, y + 35, y + 35))
    o.append("</svg>")
    return "".join(o)


# --------------------------------------------------------------------------- #
GUIDE_CSS = """
:root{--jig:#f6b24b;--hold:#d9480f;--holdtxt:#fff;--relief:#c99a52;--post:#8a6a33;--wire:#2f7d4f;--i2c:#3a6ea5;--pwr:#d13438}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--jig:#b27a26;--relief:#8a6a3a}}
.fitok,.fitbad{border-radius:var(--radius);padding:12px 16px;margin:14px 0;border:1px solid transparent}
.fitok{background:var(--ok-soft)}.fitbad{background:var(--bad-soft)}
.fitok ul,.fitbad ul{margin:6px 0 0 18px;padding:0}
"""


def _png(path: Optional[str], cap: str) -> str:
    cell = _png_cell(path, cap)
    return "<div class='grid2'>%s</div>" % cell if cell else ""


def _png_cell(path: Optional[str], cap: str) -> str:
    """One picture with its caption, for a ``grid2`` that may hold several."""
    if not path or not os.path.exists(path):
        return ""
    import base64
    with open(path, "rb") as fh:
        return ("<div><img alt='%s' style='max-width:100%%;border-radius:8px' src='data:image/png;base64,%s'>"
                "<div class='cap'>%s</div></div>" % (_e(cap), base64.b64encode(fh.read()).decode(), _e(cap)))


def _prog_title(kind: str, plan: Dict[str, Any]) -> str:
    from .program import STANDARD
    if kind == "same":
        return "copy of the board's programming header"
    if kind == "pins":
        return "1 x N pin header 2.54 mm"
    return STANDARD[kind]["title"]


def _program_section(plan: Dict[str, Any], fixture: Optional[Dict[str, Any]]) -> str:
    """The programming connectors: which header they serve, their pinout and how the boards are programmed."""
    heads = (plan.get("program") or {}).get("headers") or []
    if not heads:
        return ""
    sites = (fixture or {}).get("sites") or []
    out = ["<h3>Programming</h3>"]
    for hd in heads:
        conns = [pc for st in sites for pc in st.get("program") or [] if pc["header"] == hd["ref"]]
        kind = hd.get("connector", "same")
        out.append("<p><b>%s</b> (%s, %s): the pogo pins reach every pin of it, and the fixture has %s per board, %s. "
                   "Plug your programmer into it while the board sits on the pins: it programs the board as if it were "
                   "plugged into %s.</p>" % (
                       _e(hd["ref"]), _e(hd["protocol"].upper().replace("_", " ")), _e(hd.get("value") or hd["footprint"]),
                       "a %s" % _e(_prog_title(kind, plan)), ", ".join(_e(pc["ref"]) for pc in conns) or "-", _e(hd["ref"])))
        if conns:
            rows = []
            for q in conns[0]["pins"]:
                board = ("%s pin %s" % (hd["ref"], q["dut_pad"])) if q.get("dut_pad") else (
                    "GND" if q["net"] == "GND" else "not connected")
                rows.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (_e(q["pin"]), _e(q["signal"] or "-"), _e(board)))
            out.append("<table><tr><th>Connector pin</th><th>Signal</th><th>Board</th></tr>%s</table>" % "".join(rows))
        if hd.get("missing"):
            out.append("<p class='small muted'>No probe fits pin(s) %s: program through test points on those nets, or "
                       "probe the other side.</p>" % _e(", ".join(hd["missing"])))
    return "".join(out)


def _part_img(path: Optional[str], cap: str) -> str:
    if not path or not os.path.exists(path):
        return ""
    with open(path, "rb") as fh:
        return ("<div><img alt='%s' style='max-width:100%%;max-height:260px;border-radius:8px;background:#222' "
                "src='data:image/png;base64,%s'><div class='cap'>%s</div></div>" % (_e(cap), base64.b64encode(fh.read()).decode(), _e(cap)))


def nest_section(fixture: Optional[Dict[str, Any]], paths: Dict[str, str], nsite: int) -> str:
    """How every board is held on the fixture: its nest on sprung standoffs and its toggle clamp."""
    nest = (fixture or {}).get("nest") or {}
    if not nest.get("enabled"):
        return ""
    H = nest["heights"]
    slide = nest.get("style") == "slide"
    toggle = nest.get("clamp") == "toggle"
    h = ["<h3 id='nest'>Board nest and clamp (one per board%s)</h3>" % (", %d in all" % nsite if nsite > 1 else "")]
    h.append("<p>%s rests on two ledges along its edges, %.1f mm above the pogo tips, between two rails%s. %s The nest floats "
             "on four sprung standoffs: closing the clamp pushes board and nest down %.1f mm, the pins come up through the "
             "open middle of the nest and are compressed %.1f mm.</p>" % (
                 "The board slides in from the %s: it" % _e(nest.get("entry", "front")) if slide else "The board drops in: it",
                 H["gap"], " up to the end stop" if slide else " and two end walls",
                 ("Lay it on the rails' lead-in in front of its place and slide it back to the stop." if slide else
                  "Its underside parts would brush over the pogo pins if it slid in, so it is lowered straight in."),
                 H["travel"], H["tips"] - H["work"]))
    if nest.get("gap_reason"):
        h.append("<p class='small muted'>The gap above the tips clears %s on the board's underside while it slides in.</p>" %
                 _e(nest["gap_reason"]))
    imgs = [_part_img(paths.get("nest_preview"), "Nest (print with the flat side down)")]
    if toggle:
        imgs += [_part_img(paths.get("nest_press_preview"), "Press plate (print fingers up)"),
                 _part_img(paths.get("nest_adapter_preview"), "Clamp adapter (print upside down)")]
    h.append("<div class='grid3' style='display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px'>%s</div>"
             % "".join(imgs))
    steps = ["Print the parts below (PETG holds its shape under the spring and clamp load), %s of each." % (
                 "%d" % nsite if nsite > 1 else "one"),
             "Screw the %d mm M3 standoffs onto the fixture board from below (the four NEST holes of every board). Slip a "
             "spring over each standoff." % H["standoff"],
             "Lay the nest on the springs with its bosses over the standoffs and screw a large washer on top of each: the "
             "springs lift the nest against the washers, %.1f mm above the fixture." % H["bottom_rest"]]
    if toggle:
        steps += ["Put the M4 nuts in the channels under the clamp adapter, bolt the toggle clamp onto it (the cross slots "
                  "take base patterns within 4 mm of %g x %g mm; set <code>fixture.nest.clamp_holes_mm</code> for yours and "
                  "reprint only the adapter), and screw the adapter to the fixture from below (the CLAMP holes)." %
                  tuple(nest.get("clamp_holes_mm") or (20, 16)),
                  "Take the rubber tip off the clamp's spindle and fix the press plate in its slot with a nut on each side, "
                  "fingers down, centred over the board.",
                  "Adjust the spindle: with a board in the nest, the clamp should lock just as the nest reaches the bottom of "
                  "its travel (%.1f mm down). The fingers then press the board %.1f mm onto the pins." % (
                      H["travel"], H["tips"] - H["work"])]
    h.append("".join("<div class='step'><div class='num'>%s</div><div>%s</div></div>" % (chr(97 + i), t)
                     for i, t in enumerate(steps)))
    rows = [("Board underside, clamped", H["work"]), ("Pogo tips, free", H["tips"]), ("Board underside, loading", H["rest"]),
            ("Nest travel", H["travel"]), ("Standoff length", H["standoff"]), ("Push-finger length", H["finger"]),
            ("Clamp adapter height", H["adapter"])]
    h.append("<table><tr><th>Height above the fixture board</th><th>mm</th></tr>%s</table>" % "".join(
        "<tr><td>%s</td><td>%.1f</td></tr>" % (_e(a), b_) for a, b_ in (rows if toggle else rows[:5])))
    for w in nest.get("warnings") or []:
        h.append("<p class='warn'>%s</p>" % _e(w))
    return "".join(h)


def _step_html(n: int, text: str, img: Optional[str] = None, cap: str = "") -> str:
    pic = _img(img, cap) if img else ""
    if pic:
        pic = "<div style='margin-top:8px;max-width:760px'>%s<div class='cap'>%s</div></div>" % (pic, _e(cap))
    return "<div class='step'><div class='num'>%d</div><div style='flex:1'>%s%s</div></div>" % (n, text, pic)


def _fit_box(jig: Dict[str, Any], paths: Dict[str, str]) -> str:
    """The fit check of every jig set (cut to the parts' 3D shapes), as a short box."""
    rows = []
    sets = [("%s side" % jig.get("side", "top"), jig)] + [(k.replace("hand_", "").replace("nest_", "paste nest, ") +
                                                           (" side" if k.startswith("hand_") else ""), e)
                                                          for k, e in sorted((jig.get("extra") or {}).items())]
    for label, j in sets:
        f = j.get("fit")
        if not f:
            continue
        rows.append("<li><b>%s:</b> %s</li>" % (_e(label), _e(f["summary"])))
    if not rows:
        return ""
    ok = all((j.get("fit") or {}).get("ok", True) for _, j in sets)
    more = (" <code>jig-fit-check/</code> has the board and every jig in its working position, in KiCad's 3D coordinates: "
            "open them together in any STL viewer." if paths.get("jig_fit_check") else "")
    return ("<div class='%s'><b>%s</b> The jigs are cut to every part's 3D shape (KiCad's 3D export); the check compares "
            "each part with each jig.%s<ul class='small'>%s</ul></div>" % (
                "fitok" if ok else "fitbad", "Fit check passed." if ok else "Fit check FAILED.", more, "".join(rows)))


def _hand_steps(design, jig: Dict[str, Any], side: str, stl: str, place_stl: str, im: Optional[Dict[str, str]] = None) -> str:
    """Numbered steps for one hand-solder pass (two-jig or single-jig workflow) on ``side``. ``im``: the step
    renders (jig2_*) of this jig, shown under the step they illustrate."""
    im = im or {}
    holds = [p for p in jig["pockets"] if p["type"] == "hold"]
    refs = ", ".join("%s (%s)" % (p["ref"], _e(design.board.by_ref[p["ref"]].value) if p["ref"] in design.board.by_ref else "")
                     for p in holds)
    leads = any(p["type"] == "lead" for p in jig["pockets"])
    pj = jig.get("placement")
    out = []
    if pj:
        steps = [("Print both jigs as they are (no supports): <code>%s</code> (placement jig) and <code>%s</code> "
                  "(holding jig)." % (_e(os.path.basename(place_stl)), _e(os.path.basename(stl))),
                  im.get("jig2_print"), "The two printed jigs: placement jig (left) and holding jig (right)"),
                 ("Put the PCB <b>%s side up</b> into the placement jig; the stops around the edge locate it%s." % (
                     _e(side), "; the parts already on the other side sit in its pockets" if pj.get("bottom_pockets") and side != "top" else ""),
                  None, ""),
                 ("Fit the hand-soldered parts from above, the normal way: %s. Mind polarity marks. The leads go through "
                  "their holes into the wells under the board; trim leads longer than %.0f mm." % (
                      refs or "none", max(1.0, pj["lead_clearance_mm"] - 0.5)),
                  im.get("jig2_fit"), "PCB top side up in the placement jig; each part goes straight down into its holes"),
                 ("Put the holding jig on top, <b>pockets down</b>: its posts go through the mounting holes and every "
                  "part sits in its pocket.", im.get("jig2_cover"), "The holding jig comes down over the parts, pockets first"),
                 ("Hold both jigs together and turn the stack over. Lift off the placement jig: every lead now points up.",
                  im.get("jig2_unload"), "Stack turned over, placement jig lifted off: the board lies in the holding jig, leads up"),
                 ("Solder all leads from above, clip them, lift the board out with the finger notches.",
                  im.get("jig2_solder") or im.get("jig_assembled"), "Solder from above; the jig holds every part flush and square")]
        hp = jig.get("hinge") or {}
        if hp.get("hinge", "none") != "none":
            # E4: the pair folds on its hinge and latches; turning it over can no longer shift anything
            fl = hp.get("files") or {}
            bc = hp.get("briefcase") or {}
            latch = {"briefcase": "Close the briefcase latch%s: hook the bail's crossbar into the notch at the edge of "
                                  "the " + _e({"holding": "placement", "placement": "holding"}.get(
                                      bc.get("base", "holding"), "placement")) + " jig's far face and press the "
                                  "lever flat; it goes over centre and holds the stack shut" + (
                                      " with %.0f N" % bc["clamp_n"] if bc.get("clamp_n") else ""),
                     "snap": "Press the stack shut until the snap latch%s clicks",
                     "magnet": "The magnets%s hold the stack shut",
                     "screw": "Tighten the thumb screw%s"}.get(hp.get("latch"), "Hold the stack shut%s") % (
                         "es" if len(hp.get("latches") or []) > 1 and hp.get("latch") == "briefcase" else
                         ("s" if len(hp.get("latches") or []) > 1 else ""))
            way = "slide" if fl.get("one_piece") or hp.get("one_piece") else "slot"
            fold = ("%s over on its hinge (%s edge)%s: every part goes into its pocket." % (
                "Open the latch lever and tip its bail out, then fold the holding jig" if hp.get("latch") == "briefcase"
                else "Fold the holding jig", _e(hp.get("edge_word", "")),
                (" until it stops, then let it come straight down the last %.1f mm on its %s" % (hp["slot_mm"], way))
                if hp.get("slot_mm") else ""))
            swing = "%s and swing the placement jig open%s: every lead now points up." % (
                "Pull the latch lever's lip out, lift the bail off" if hp.get("latch") == "briefcase" else "Unlatch",
                (" (it lifts straight up its %s first, clear of the leads)" % way) if hp.get("slot_mm") else "")
            if fl.get("one_piece"):
                steps[0] = (("Print the pair in one piece: <code>%s</code>, lying flat as it is, no supports. The "
                             "hinge%s come%s off the printer working; fold %s a few times to free %s." % (
                                 _e(fl["one_piece"]), " and the latch" if hp.get("latch") == "briefcase" else "",
                                 "" if hp.get("latch") == "briefcase" else "s",
                                 "them" if hp.get("latch") == "briefcase" else "it",
                                 "them" if hp.get("latch") == "briefcase" else "it")),
                            steps[0][1], steps[0][2])
            else:
                steps[0] = (("Print the pair: <code>%s</code> (placement jig) and <code>%s</code> (holding jig)%s, then "
                             "join them with the hinge pin (a %.1f mm steel rod or filament%s)." % (
                                 _e(os.path.basename(place_stl)), _e(os.path.basename(stl)),
                                 " (the latch is printed in place on them)" if hp.get("latch") == "briefcase" else "",
                                 hp.get("pin_d", 3.0), (", or the printed pin <code>%s</code>" % _e(fl["pin"]))
                                 if fl.get("pin") else "")), steps[0][1], steps[0][2])
            steps[3] = (fold, steps[3][1], steps[3][2])
            steps[4] = ("%s. Turn the closed pair over." % latch, steps[4][1], steps[4][2])
            steps.insert(5, (swing, None, ""))
            steps[-1] = ("Solder all leads from above, clip them, let hot parts cool, unlatch and lift the board out.",
                         steps[-1][1], steps[-1][2])
        if leads:
            steps.insert(0, ("Clip the soldered leads of the earlier pass short (the holding jig has shallow reliefs for them).", None, ""))
        ins = _insert_step(jig)
        if ins:
            steps.insert(len(steps) - 3, (ins, None, ""))
        out.append("".join(_step_html(i + 1, t, p, c) for i, (t, p, c) in enumerate(steps)))
        out.append(_png(pj.get("preview_png"), "Placement jig (%s x %s x %s mm): lead wells, post holes and locating stops" %
                        tuple(pj["jig_size_mm"])))
    else:
        steps = ["Drop the parts upside down into their orange pockets: %s. Mind polarity marks." % (refs or "none"),
                 "Lower the PCB %s-side down onto the alignment posts; the leads slide through their holes." % _e(side),
                 "Solder all leads from above, clip them, lift the board out with the finger notches."]
        ins = _insert_step(jig)
        if ins:
            steps.insert(0, ins)
        out.append("".join("<div class='step'><div class='num'>%d</div><div>%s</div></div>" % (i + 1, t) for i, t in enumerate(steps)))
    return "".join(out)


def _insert_step(jig: Dict[str, Any]) -> str:
    """The step that lines the pockets with room (heat-resistant inserts, jig.room), or ""."""
    room = jig.get("room") or {}
    if not room:
        return ""
    hot = [r for r, v in room.items() if v.get("why") == "heat insert"]
    own = [r for r, v in room.items() if v.get("why") == "jig.room"]
    bits = []
    hz = [r for r, v in room.items() if v.get("why") == "heat"]
    if hz:
        pl = room[hz[0]].get("heat") or {}
        bits.append("<b>Heat:</b> %s get hot while soldered: their pockets touch them on %s only; let them cool %d s "
                    "before you lift the board out." % (_e(", ".join(hz)), _e(pl.get("contact", "ribs")),
                                                        int(pl.get("cooldown_s", 0))))
    if hot:
        bits.append("<b>Heat:</b> %s get hot all over while soldered (%s). Line their pockets in the holding jig with "
                    "%.1f mm of heat-resistant material (silicone sheet, PTFE or FR-4) so the hot part never touches the "
                    "print." % (_e(", ".join(hot)), _e(room[hot[0]]["hot"][0] if room[hot[0]].get("hot") else "heavy pins"),
                                room[hot[0]]["mm"]))
    if own:
        from .jig import _room_text
        bits.append("The pockets of %s have extra room (%s) for what you put in them." % (
            _e(", ".join(own)), _e(", ".join("%s %s" % (r, _room_text(
                [min(room[r].get("x_mm", room[r]["mm"]), room[r].get("y_mm", room[r]["mm"])), room[r]["mm"]],
                room[r].get("z_mm", 0.0))) for r in own))))
    return " ".join(bits)


def heat_cards(jig: Dict[str, Any]) -> str:
    """A card per hot part: why it is hot, its heat settings, the material or insert, and the cool-down."""
    room = jig.get("room") or {}
    plans = [(r, v["heat"]) for r, v in sorted(room.items()) if isinstance(v.get("heat"), dict)]
    if not plans:
        return ""
    contact = {"full": "its whole face", "ribs": "thin ribs (%d%% of its face)", "points": "a few points",
               "none": "nothing (the board holds it)"}
    cards = []
    for r, pl in plans:
        how = {"insert": "a %.1f mm %s insert (%s) lines the pocket" % (pl["insert_thickness_mm"], pl.get("insert") or
                                                                     "silicone", pl.get("insert_retention") or "lip"),
               "material": "the pocket is %s (HDT at least %.0f C)" % (pl.get("material_name") or "heat-resistant",
                                                                       pl["min_hdt_c"]),
               "gap": "an air gap with ribs", "sink": "a pocket for a metal block"}.get(pl["method"], pl["method"])
        c = contact.get(pl["contact"], pl["contact"])
        if "%d" in c:
            c = c % pl["contact_area_pct"]
        rows = [("Why", "; ".join(pl.get("why") or []) or "set as hot"),
                ("Temperature", "up to %.0f C next to it (%s, %s: about %d C at the joint, %d s per pass)" % (
                    pl["max_temp_c"], pl["process"].replace("_", " "), pl["solder"], pl["working_c"], pl["duration_s"])),
                ("Jig", "%s; touches it on %s%s; %.1f mm extra room around%s" % (
                    how, c, (", %.1f mm air gap elsewhere" % pl["standoff_mm"]) if pl["standoff_mm"] else "",
                    pl["room_xy_mm"], (", %.1f mm deeper" % pl["room_z_mm"]) if pl["room_z_mm"] else "")),
                ("Cool-down", "wait %d s before lifting the board out" % pl["cooldown_s"])]
        if pl.get("keepout_mm"):
            rows.insert(3, ("Keep-out", "no jig material within %.1f mm of its hot pins" % pl["keepout_mm"]))
        if pl.get("vent"):
            rows.insert(3, ("Vents", "openings through the floor let air past it"))
        if pl.get("warning"):
            rows.append(("Warning", pl["warning"]))
        cards.append("<div class='card'><b>%s</b><table class='small'>%s</table></div>" % (
            _e(r), "".join("<tr><td class='muted'>%s</td><td>%s</td></tr>" % (_e(k), _e(v)) for k, v in rows)))
    return "<h3>Hot parts</h3><div class='cards'>%s</div>" % "".join(cards)


def where_card(env: Optional[Dict[str, Any]]) -> str:
    """"Where to test it" (E1): the environment and station, the batch and what limits it, and the other candidates
    with the reason each lost; one line per environment that cannot take the board."""
    if not env:
        return ""
    rows = env.get("candidates") or []
    head = ""
    if env.get("ok"):
        head = ("<div class='cards'><div class='card'><span class='muted'>Test environment</span><b>%s</b><span class='muted'>"
                "station %s</span></div><div class='card'><span class='muted'>Boards per load</span><b>%s</b><span "
                "class='muted'>limited by %s</span></div></div>" % (
                    _e(env.get("environment") or ""), _e(env.get("station") or ""), _e(str(env.get("batch"))),
                    _e(env.get("limit") or "-")))
    elif env.get("reason"):
        head = "<div class='callout warn'><p>%s</p></div>" % _e(env["reason"])
    body = ""
    if rows:
        body = ("<table class='sortable'><tr><th>Environment</th><th>Station</th><th>Batch</th><th>Limit / why not</th>"
                "<th>s per board</th><th>New hardware</th></tr>%s</table>" % "".join(
                    "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                        _e(r[0]), _e(r[1]), _e(r[2]), _e(r[3] or ""), _e("-" if r[4] is None else r[4]),
                        _e("-" if r[5] is None else r[5])) for r in rows))
    for sk in env.get("skipped") or []:
        body += "<p class='small muted'>%s: %s</p>" % (_e(sk.get("env")), _e(sk.get("reason")))
    if not head and not body:
        return ""
    return ("<section id='where'><h2>Where to test it</h2>%s%s%s</section>" % (
        head, ("<p class='small'>Chosen automatically (objective: %s) from every registered test environment.</p>"
               % _e(env.get("objective"))) if env.get("objective") else "", body))


def snug_section(jig: Dict[str, Any], paths: Dict[str, str]) -> str:
    """How snug every part sits (E3 F3.4, A7): the gap field as top views with the legend, and a table per part."""
    from . import fitmap as FM
    sn = (jig.get("fit") or {}).get("snug") or {}
    st = sn.get("holding") or {}
    if not st:
        return ""
    b = sn.get("bands") or list(FM.DEFAULT_BANDS)
    sch = "fixed"                                     # the colours: the gap above the parts (fitmap's bands)
    tol = sn.get("tolerance") or {}
    key = jig.get("key") or "hand_top"
    imgs = []
    for which, cap in (("holding", "Holding jig: the gap above every held part"),
                       ("placement", "Placement jig: the gap under the board")):
        p = paths.get("jig_fit_%s_%s_png" % (key, which))
        if p:
            imgs.append(_png(p, cap))
    labels = FM.band_labels(b, sch)
    rows = []
    chances = bool(tol)
    near = sn.get("distance") or {}                   # V1.2: the room beside each part, measured in 3D
    for ref, x in sorted(st.items()):
        share = ", ".join("%s %.0f%%" % (labels[k].split(" (")[0], v) for k, v in enumerate(x["share_pct"]) if v > 0)
        odds = ("<td>%s</td><td>%s</td>" % tuple("-" if x.get(k) is None else "%.0f%%" % x[k]
                                                   for k in ("bind_pct", "rattle_pct"))) if chances else ""
        side = "-" if x.get("side_play_min_mm") is None else "%.2f" % x["side_play_min_mm"]
        if x.get("side_band"):
            side += " (%s)" % x["side_band"]
        nb = (near.get(ref) or {}).get("beside_mm")
        n3 = ("<td>%s</td>" % ("-" if nb is None else "%.2f" % nb)) if near else ""
        rows.append("<tr><td>%s</td><td>%.2f</td><td>%.2f</td><td>%s</td>%s<td>%s</td>%s<td>%s</td></tr>" % (
            _e(ref), x["min_gap_mm"], x["max_gap_mm"], _e(side), n3, _e(share), odds, _e(x["verdict"])))
    shots = []                                        # V1.2: the worst-fitting parts in 3D
    for ref in (sn.get("stills") or {}):
        nb = near.get(ref) or {}
        p = paths.get("jig_fit_%s_3d_%s" % (key, ref))
        if p and nb:
            said = ["%.2f mm into the jig" % -nb["min_mm"] if nb["min_mm"] < 0 else
                    "%.2f mm %s it" % (nb["min_mm"], "beside" if nb.get("where") == "beside" else "above")]
            if nb.get("beside_mm") is not None and nb.get("where") != "beside":
                said.append("%.2f mm beside it" % nb["beside_mm"])
            shots.append(_png_cell(p, "%s (%s), nearest: %s" % (ref, (st.get(ref) or {}).get("verdict", ""),
                                                                 ", ".join(said))))
    pl = sn.get("placement")
    extra = ("<p class='small'>Under the board in the placement jig: %.2f to %.2f mm where it rests (the lead wells "
             "and reliefs are intentional room).</p>" % (pl["min_gap_mm"], pl["max_gap_mm"])) if pl else ""
    if shots:
        extra += ("<p class='small'>The parts that fit worst, in 3D: each coloured on its own surface by how far the "
                  "holding jig is (the colours above), the pocket see-through over it.</p><div class='grid2'>%s</div>"
                  % "".join(shots))
    secs = sn.get("sections") or []
    if secs:                                          # V1.1: true cuts through the closed jigs, with their gaps
        extra += ("<h4>Cut through the closed jigs</h4><p class='small'>True to scale: the holding jig hatched, the "
                  "parts dark, the board green, the room above each part in its colour. Under every cut, each "
                  "part's smallest gap in it: above the part, and beside it on the left and on the right (at any "
                  "height, to the pocket wall).</p>")
        for sec in secs:
            extra += ("<figure>%s<figcaption class='small'>At y = %.2f mm, %s.</figcaption></figure>"
                      "<table><tr><th>Part</th><th>Above (mm)</th><th>Left (mm)</th><th>Right (mm)</th></tr>%s"
                      "</table>" % (FM.section_svg(sec, b, _e), sec["y_mm"], _e(sec.get("why") or ""),
                                    FM.section_rows_html(sec, _e)))
    cv = paths.get("cut_view")
    if cv and os.path.exists(cv) and jig.get("cut_view"):    # 1.4.0, V1.6: cut it yourself, anywhere
        with open(cv, encoding="utf-8") as fh:
            extra += ("<h4 id='cut-viewer'>Cut it yourself</h4><p class='small'>The board, its parts and the jigs as "
                      "they are printed (<code>%s</code>), closed: cut them along X, Y or Z anywhere, see the section "
                      "true to scale and click a part for its gaps.</p>" % _e(os.path.basename(cv)))
            extra += CV.block(fh.read(), _e)
    if tol:
        sb = sn.get("side_bands") or []
        judged = ("<p class='small'>The side play is judged against the printer that prints the jig (%s, in %s): %s. "
                  "Tight (up to %.2f mm) may bind on this printer, snug to %.2f, close to %.2f, loose beyond; the "
                  "chances come from 200 prints with the printer's errors. <code>jig.fit_bands</code> \"fixed\" "
                  "judges by fixed numbers instead.</p>" % (
                      _e(tol.get("printer") or "?"), _e(tol.get("material") or "?"), _e("; ".join(tol.get("why") or [])),
                      *(list(sb) + [0.0, 0.0, 0.0])[:3]))
    else:
        judged = ""
    return ("<h3>How snug every part sits</h3><p class='small'>The gap between each part and its jig, as if clear "
            "clay had been squeezed between them: dark blue where the fit is snug, orange to red where it is "
            "loose. A loose part "
            "can get a flexible liner (part needs). Numbers for agents: <code>%s</code>.</p>%s%s%s"
            "<table class='sortable'><tr><th>Part</th><th>Smallest gap (mm)</th><th>Largest gap (mm)</th>"
            "<th>Side play (mm)</th>%s<th>Share of its face</th>%s<th>Verdict</th></tr>%s</table>%s" % (
                _e(os.path.basename(paths.get("jig_fit", "jig-fit.json"))), judged,
                "".join(imgs), FM.legend_html(b, _e, sch) + (
                    "<p class='small'><em>Beside it, 3D</em>: the nearest the holding jig's walls come to the part, at "
                    "any height, measured on the part's 3D shape (not the pocket's ceiling, which rests on it). The "
                    "cut viewer below colours every part by this distance.</p>" if near else ""),
                "<th>Beside it, 3D (mm)</th>" if near else "",
                "<th>Binds</th><th>Rattles</th>" if chances else "", "".join(rows), extra))


def needs_table(jig: Dict[str, Any]) -> str:
    """The part needs: accepted, suggested and switched off, with the reason (jig.needs)."""
    rows = [r for r in jig.get("needs") or [] if r.get("state") in ("accepted", "suggested", "off")]
    if not rows:
        return ""
    state = {"accepted": "used", "suggested": "suggested", "off": "switched off"}
    body = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class='small'>%s</td></tr>" % (
        _e(r["ref"]), _e(r["need"]), _e(state[r["state"]]), _e(r.get("preset") or "-"), _e(r.get("reason") or ""))
        for r in rows)
    sug = sum(1 for r in rows if r["state"] == "suggested")
    return ("<h3>What each part needs from the jig</h3><p class='small'>%s</p><table class='sortable'><tr><th>Part</th>"
            "<th>Need</th><th>State</th><th>Preset</th><th>Why</th></tr>%s</table>" % (
                ("%d suggestion(s) are not used until you accept them: <code>pcbtestkit jig needs BOARD --accept-all</code>, "
                 "the KiCad dialog or the MCP tool <code>set_jig_needs</code>." % sug) if sug else
                "Every need below is in use.", body))


def printer_section(jig: Dict[str, Any]) -> str:
    """1.4.0 (P4): the printer the jigs are made for, how it was picked, what it does for this board and what not."""
    pr = jig.get("printer") or {}
    if not pr:
        return ""
    h = ["<h3>Printer</h3>", "<p>Made for the <b>%s</b> (%s): %s.</p>" % (_e(pr.get("name") or pr.get("id")),
                                                                          _e(pr.get("how") or ""), _e(pr.get("summary")))]
    if pr.get("why") or pr.get("lacks"):
        h.append("<ul>%s%s</ul>" % ("".join("<li>%s</li>" % _e(w) for w in pr.get("why") or []),
                                    "".join("<li class='warn'>%s</li>" % _e(w) for w in pr.get("lacks") or [])))
    if pr.get("tools"):
        h.append("<p class='small'>Tools: %s.</p>" % _e(", ".join("%s %s" % (t, m) for m, t in sorted(
            pr["tools"].items(), key=lambda kv: kv[1]))))
    if len(pr.get("candidates") or []) > 1:
        h.append("<p class='small'>Your other printers: %s.</p>" % _e("; ".join(
            "%s (%s)" % (c["name"], ", ".join(c["lacks"][:1]) or "as good, more tools or a dearer hour")
            if c["ok"] else "%s (%s)" % (c["name"], ", ".join(c["lacks"][:1])) for c in pr["candidates"][1:])))
    return "\n".join(h)


def materials_section(jig: Dict[str, Any]) -> str:
    """E5 F5.8: the jig's materials (what each body is, grams, cost, tool), how to print and put it together, why
    it holds together (the interlocks and the checks), and what a single-material printer loses."""
    m = jig.get("materials") or {}
    if not m:
        return ""
    strat = m.get("strategy", "single")
    names = {"multi_tool": "one print with every material", "inserts": "liners printed separately and pressed in",
             "cast": "cast silicone liners", "cut": "pads cut from sheet", "single": "one material"}
    h = ["<h3>Materials</h3>"]
    if m.get("errors"):
        h.append("<p class='warn'>The multi-material jig failed a check (%s), so it is printed in one material.</p>" %
                 _e("; ".join(m["errors"][:3])))
    bodies = m.get("bodies") or []
    if bodies:
        rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%.1f</td><td>%s</td><td class='small'>%s</td></tr>" % (
            _e(b["name"]), _e({"print": "printed", "separate": "printed apart", "cast": "cast", "cut": "cut from sheet"}
                              .get(b["how"], b["how"])), ("tool %d" % b["tool"]) if b.get("tool") else "-", b["grams"],
            _e(b.get("stl") or "-"), _e(b.get("hints") or "")) for b in bodies)
        h.append("<p>This jig is <b>%s</b>.</p><table class='sortable'><tr><th>Material</th><th>How</th><th>Tool</th>"
                 "<th>Grams</th><th>File</th><th>Print hints</th></tr>%s</table>" % (_e(names.get(strat, strat)), rows))
        files = m.get("files") or {}
        if files.get("3mf"):
            h.append("<p class='small'>One file for the slicer: <code>%s</code> (every body in place, its material "
                     "and tool in its name); <code>%s</code> lists the bodies for agents.</p>" % (
                         _e(files["3mf"]), _e(files.get("materials_json", ""))))
    elif strat == "single":
        h.append("<p>This jig is <b>one material</b>.</p>")
    if m.get("steps"):
        h.append("<ol>%s</ol>" % "".join("<li>%s</li>" % _e(x) for x in m["steps"]))
    parts = m.get("parts") or {}
    if parts:
        h.append("<table class='sortable'><tr><th>Part</th><th>Needs</th><th>What the jig does</th><th>Not done"
                 "</th></tr>%s</table>" % "".join(
                     "<tr><td>%s</td><td>%s</td><td class='small'>%s</td><td class='small'>%s</td></tr>" % (
                         _e(r), _e(", ".join(v.get("needs") or [])), _e("; ".join(v.get("done") or []) or "-"),
                         _e("; ".join(v.get("lost") or []) or "-")) for r, v in sorted(parts.items())))
    il = m.get("interlocks") or []
    if il:
        h.append("<h4>Why it holds together</h4><p class='small'>Where two printed materials meet and there is room, "
                 "they are woven into each other: beams of one pass over and under beams of the other, so they hold by "
                 "their shape, not by adhesion alone. Across a wall the beams can be dovetailed: a beam is wider on "
                 "the far side of the interface than where it crosses it, so it cannot be pulled back out even once "
                 "the bond breaks. Each weave (how wide each material's beams are, how many layers make a group, how "
                 "deep it reaches, how far its dovetails flare) is chosen from every weave the printer can make in the "
                 "room "
                 "measured there, by a finite-element model of the weave with these two materials' strengths: strong "
                 "with the bond intact, and still holding by its shape if the bond is weaker than rated. A zone that "
                 "must stay whole (a heat zone, an ESD skin) reaches out into the body and is never entered. Every "
                 "build checks that the bodies keep their volume, never overlap, "
                 "each reach across the interface, stay in one piece, have no beam thinner than its width and "
                 "nothing the printer cannot print: each material's beams at least two lines of the nozzle that prints "
                 "it, no piece narrower than one line, the layer groups whole layers. The "
                 "strengths are first-failure estimates from typical material data: they compare weaves, the pull "
                 "coupon (<code>pcbtestkit jig coupons --kinds interlock</code>) calibrates them.</p>")
        rows = []
        for x in il:
            what = "%s %s (%s in %s, bond %s)" % (x["ref"], x.get("need", "liner"), x["with"], x.get("body", "-"),
                                                  x.get("bond", "?"))
            pr = x.get("printer") or {}
            if pr.get("body") and pr.get("zone"):
                # what the printer can make: each material's narrowest beam with the nozzle of its own tool
                limit = "; the narrowest this printer prints: %s, %s mm layers" % (" / ".join(
                    "%g mm (%s%g mm nozzle)" % (t["beam_mm"], (t["tool"] + ", ") if t.get("tool") else "",
                                                t["nozzle_mm"]) for t in (pr["body"], pr["zone"])), pr["layer_mm"])
            else:
                limit = ""
            if x.get("beams"):
                bm = x["beam_mm"] if isinstance(x["beam_mm"], list) else [x["beam_mm"], x["beam_mm"]]
                dt = (", dovetailed %g mm each side (%d dovetails)" % (x["shoulder_mm"], x.get("dovetails", 0))
                      if x.get("shoulder_mm") and x.get("dovetails") else "")
                tr = (x.get("strength") or {}).get("transition_mm")
                weave = "beams %g / %g mm, %g mm groups, %s deep%s, %s%s%s%s" % (
                    bm[0], bm[1], x.get("group_mm", 0.4), x.get("depth", 2),
                    " (a %g mm transition)" % tr if tr else "", x["orientation"],
                    ", one-sided" if x.get("one_sided") else "", dt, limit)
                sg = x.get("strength") or {}
                if sg:
                    from .interlock_opt import LOAD_TEXT
                    plain = ("%.1f MPa" % sg["plain_mpa"]) if sg.get("plain_mpa") else "nothing once the bond breaks"
                    held = sg.get("loads") or {}
                    if sg["mpa"] <= 0 and any(v > 0 for v in held.values()):
                        # one load finds nothing to hold it (no room for a deep enough weave there): say which,
                        # and what the weave holds against the others
                        zero = [LOAD_TEXT.get(k, k) for k, v in sorted(held.items()) if v <= 0]
                        k2, v2 = min(((k, v) for k, v in held.items() if v > 0), key=lambda kv: kv[1])
                        hold = "nothing when %s (no room for a weave deep enough there; plain contact: %s); " \
                               "%.1f MPa or more against the other loads (the weakest: %s)" % (
                                   " or ".join(zero), plain, v2, LOAD_TEXT.get(k2, k2))
                    else:
                        hold = "%.1f MPa (plain contact: %s), %.1f MPa by its shape once the bond breaks; weakest " \
                               "when %s" % (sg["mpa"], plain, sg.get("held_mpa", 0.0), sg.get("governs", "?"))
                        if sg.get("upper_mpa"):
                            hold += "; the most any interlock of these two can carry is %.1f MPa: this weave " \
                                    "reaches %.0f %% of it with the bond, %.0f %% by its shape alone" % (
                                        sg["upper_mpa"], 100.0 * sg["mpa"] / sg["upper_mpa"],
                                        100.0 * sg.get("held_mpa", 0.0) / sg["upper_mpa"])
                        tf = sg.get("to_failure") or {}
                        parts = []
                        for kind, label in (("floor", "off the floor"), ("wall", "off the walls")):
                            bo, de = tf.get(kind + ".pull.bonded"), tf.get(kind + ".pull.debonded")
                            if bo:
                                parts.append("pulled %s it first gives at %.1f MPa and carries up to %.1f MPa "
                                             "(%.2f kJ/m2 to pull apart)%s" % (
                                                 label, bo["first_mpa"], bo["ultimate_mpa"], bo["work_kj_m2"],
                                                 ", %.1f MPa by its shape alone" % de["ultimate_mpa"] if de else ""))
                        if parts:
                            hold += ". Loaded to failure: " + "; ".join(parts)
                else:
                    hold = "-"
            else:
                weave = x.get("note") or "plain contact"
                hold = "-"
            rows.append("<tr><td>%s</td><td class='small'>%s</td><td class='small'>%s</td></tr>" % (
                _e(what), _e(weave), _e(hold)))
        h.append("<table class='sortable'><tr><th>Interface</th><th>Weave</th><th>Holds</th></tr>%s</table>" %
                 "".join(rows))
    if m.get("suggestion"):
        h.append("<p class='small'>%s.</p>" % _e(m["suggestion"][0].upper() + m["suggestion"][1:]))
    lost = list(m.get("lost") or [])
    if lost:
        h.append("<p class='small'>Not done: %s.</p>" % _e("; ".join(lost)))
    return "".join(h)


def placer_section(design, kind: str, side: str, n_boards: int, im: Optional[Dict[str, str]] = None) -> str:
    """E10 F10.6: "Load and drop" for one pass: the loading map, the steps, the parts left to place by hand and why,
    the lead forming for through-hole parts, the time it saves, the files."""
    pl = next((x for x in getattr(design, "placers", None) or [] if x.get("kind") == kind and x.get("side") == side),
              None)
    if not pl:
        return ""
    if not pl.get("slid"):
        why = pl.get("note") or "no part of this pass can slide"
        return "<h3>Drop-in placer (%s side)</h3><p class='small'>%s.</p>" % (_e(side), _e(why[:1].upper() + why[1:]))
    from .slides import timing as ST
    g = pl.get("gate") or {}
    n = len(pl["slid"])
    steps = int(g.get("steps") or 1)
    h = ["<h3>Load and drop (%s side)</h3>" % _e(side)]
    h.append("<p>The drop-in placer places <b>%d part%s</b> of every board%s at once: load every slot of the tray, then "
             "%s. Each part slides down its own chute and lands on its %s.</p>" % (
                 n, "" if n == 1 else "s", (" (%d boards)" % pl["boards"]) if pl.get("boards", 1) > 1 else "",
                 "pull the gate" if g.get("kind") in ("pull", "lever") else (
                     "pull the gate one detent at a time (%d steps: one part of every board per step, in the "
                     "order of the numbers on the map)" % steps if g.get("kind") == "sequential" else
                     "drop the parts one by one"), "pads" if kind == "smd" else "holes"))
    mg = pl.get("magazine")
    if mg:
        h[-1] = ("<p>The magazine placer places <b>%d part%s</b> on one board per press: every part position has a "
                 "magazine holding a stack of that part (%d, one for every board of the batch), and one press of the "
                 "%s moves a shuttle that carries the bottom part of every stack over its chute; the whole board's set "
                 "drops into place together. Let go and %s.</p>" % (
                     n, "" if n == 1 else "s", mg["boards"], "button" if mg.get("actuator") == "button" else "slider",
                     "the spring brings the shuttle back: the next part of every stack drops into its pocket"
                     if mg.get("actuator") == "button" else "pull the slider back"))
        h.append("<ol><li>Load: drop the parts of each value into their magazine (the map), flat side down; the slit "
                 "along each magazine shows how many are left.</li><li>Put the placer on the first board: its two pins "
                 "go into the board's mounting holes (%s).</li><li>Press once, let go. Every part slides onto its "
                 "pads.</li><li>Lift the placer straight up, put it on the next board, press again.</li><li>Unload: "
                 "lift off the magazine plate and tip out what is left, or push the parts out through the slit."
                 "</li></ol><p class='small'>Each shuttle pocket is a little shallower than its part (whole %.2f mm "
                 "layers: print the placer with that layer height), so the part above it rests on the shuttle, never in "
                 "the pocket, and the tube's exit wall holds it back while the bottom part leaves: nothing can wedge. "
                 "The magazines are the part's outline plus less than half its thickness, so a part cannot turn over "
                 "in the stack. Shuttle travel %.1f mm; %s.</p>" % (
                     _e(", ".join(mg.get("pins") or [])), float(mg.get("layer_mm") or 0.1), mg["travel_mm"],
                     _e(mg["spring"])))
    elif pl.get("per_board"):
        h.append("<p class='small'>One board at a time: each detent of the gate releases the parts of one board, so a "
                 "single board can be loaded and dropped again without touching the others.</p>")
    if pl.get("video"):                              # the placer video: cut-aways of its own printed parts
        h.append(K.video(pl["video"], "How the placer works", "cut-aways rendered from its own printed parts: "
                         "the %s, the parts falling down their chutes" % (
                             "shuttle, the spring, the magazines" if mg else "gate, the tray")))
    if pl.get("map_html"):
        h.append("<div class='grid2'><div class='svgbox'>%s<div class='cap'>Loading map: the tray seen from above; one "
                 "colour per value (one reel or bag fills a colour); &#9650; marks a polarised part whose slot does not "
                 "key it: check its mark.</div></div><div>%s</div></div>" % (
                     pl["map_html"], _img((im or {}).get("placer_%s_%s" % (kind, side)), "Drop-in placer")))
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class='r'>%s</td></tr>" % (
        _e(x["ref"]), _e(x["value"]), _e(x["package"]), _e(x["layout"]), x["step"]) for x in pl["slid"])
    h.append("<table class='sortable'><tr><th>Part</th><th>Value</th><th>Package</th><th>Chute</th>"
             "<th class='r' data-num>Step</th></tr>%s</table>" % rows)
    prep = [x for x in pl["slid"] if x.get("prep")]
    if prep:
        t = float(design.board.thickness)
        h.append("<p class='small'><b>Before loading:</b> %s.</p>" % _e("; ".join(
            "%s: %s (leads %.1f mm below the body, the board's %.1f mm plus 1.5 mm)" % (
                x["ref"], x["prep"], t + 1.5, t) for x in prep)))
    if pl.get("left"):
        h.append("<p class='small'><b>Placed by hand</b> (as before): %s.</p>" % _e("; ".join(
            "%s (%s)" % (x["ref"], x["why"]) for x in pl["left"][:24])))
    tm = ST(getattr(design, "placers", None) and [pl] or [], max(1, n_boards))
    ck = pl.get("checks") or {}
    files = pl.get("files") or {}
    h.append("<p class='small'>A batch of %d: about %.0f s to load and drop instead of %.0f s placing by hand. Checked: "
             "chutes apart, every slide at least its minimum angle (flattest %s), every exit on its spot within its "
             "allowance, %.2f mm above the paste, the gate opens each step's slots only, every chute can be cleared, "
             "it fits the printer bed%s. Print %s in %s (about %d g).</p>" % (
                 max(1, n_boards), tm["with_placer_s"], tm["by_hand_s"],
                 ("%s at %.0f&deg;" % (_e(ck["angle"]["flattest"][0]), ck["angle"]["flattest"][1]))
                 if (ck.get("angle") or {}).get("flattest") else "-", (ck.get("clearance") or {}).get("gap_mm", 0),
                 "" if ck.get("ok") else " (<b>a check failed: see the jig JSON</b>)",
                 ", ".join("<code>%s</code>" % _e(files[k]) for k in ("slides", "tray", "gate", "shuttle", "magazines",
                                                                       "rod") if files.get(k)),
                 _e(pl.get("material", "PETG")), int(pl.get("grams") or 0)))
    h.append(stuck_card(pl))
    return "".join(h)


def stuck_card(pl: Dict[str, Any]) -> str:
    """A10: what to do when a part sticks in the placer, chute by chute."""
    co = pl.get("clean_out") or {}
    if not co.get("parts"):
        return ""
    mg = bool(pl.get("magazine"))
    rod = co.get("rod_mm") or [1.6, 0.8, 50]
    files = pl.get("files") or {}
    where = "pads" if pl.get("kind") == "smd" else "holes"
    steps = ["Lift the placer straight off the board. It comes off as one: the %s stay in it, nothing spills." % (
                 "magazines and the shuttle" if mg else "tray, its parts and the gate"),
             "Hold it over your hand and push the clearing strip (<code>%s</code>, %.1f &times; %.1f mm, printed flat) "
             "up the chute from the funnel's exit underneath: straight up a straight chute; up an angled one it "
             "bends onto the slide. The part comes free and drops out of the exit." % (
                 _e(files.get("rod", "the clearing strip")), float(rod[0]), float(rod[1])),
             "Put the placer back on the board and put that part on its %s by hand (%s)." % (
                 where, "a second press on this board would drop the next part of every magazine" if mg else
                 "its slot is empty now")]
    if mg:
        steps.append("A part caught at the shuttle (the button does not come back): push the stacks up out of their "
                     "magazines through the slit, lift off the magazine plate, lift out the shuttle and its spring, "
                     "take the part out, and load the magazines again.")
    rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
        _e(x["ref"]), _e({"straight": "straight", "bend": "angled (%.0f&deg; bend)" % float(x.get("bend_deg") or 0)}
                         .get(x.get("access"), x.get("access", ""))).replace("&amp;deg;", "&deg;"),
        _e(x.get("how", ""))) for x in co["parts"])
    return ("<div class='callout'><h4>If a part gets stuck</h4><ol>%s</ol>%s<table class='sortable'><tr><th>Part</th>"
            "<th>Chute</th><th>How to clear it</th></tr>%s</table></div>" % (
                "".join("<li>%s</li>" % st for st in steps),
                "" if co.get("ok", True) else "<p class='small'><b>Some chutes bend more than the strip follows:</b> "
                                              "see the table; tap the placer upside down over your hand.</p>", rows))


def build_guide(design, spec: Dict[str, Any], plan: Dict[str, Any], fixture: Optional[Dict[str, Any]],
                jig: Optional[Dict[str, Any]], visuals: Dict[str, Any], paths: Dict[str, str]) -> str:
    b = spec["board"]
    im = (visuals or {}).get("images", {})
    tech = spec.get("technology") or {}
    s = spec["summary"]
    title = b["title"] or b["name"]
    mode = (design.cfg.get("fixture") or {}).get("mode", "generate")
    fix_title = {"generate": "Build the fixture", "own": "Your test fixture", "none": "Test points"}.get(mode, "Build the fixture")
    req = (tech.get("required") or {})
    nb = int((plan.get("batch") or {}).get("count") or 1)
    ap0 = getattr(design, "assembly_plan", None) or {"hand": bool(jig), "smd": False}
    hand = list((jig or {}).get("parts_to_place") or []) if ap0.get("hand", True) else []
    verbs = ["order"] + (["solder its SMD parts"] if ap0.get("smd") else []) + \
        (["hand-solder"] if ap0.get("hand", bool(jig)) else []) + ["test it"]
    howto = ", ".join(verbs[:-1]) + " and " + verbs[-1]
    lead = "%s%s · %.1f x %.1f mm, %d copper layers · how to %s" % (
        ("rev %s · " % b["revision"]) if b["revision"] else "", b["name"], b["outline_mm"]["width"], b["outline_mm"]["height"],
        b["copper_layers"], howto)
    cov = plan["coverage"]["percent"]
    pills = [(s["verdict"], K.tone_of_score(s["score"])),
             ("class %s" % req["class"] if req.get("class") else "finer than %s" % tech.get("name", "the class system"),
              "info" if req.get("class") else "warn"),
             ("%s%% of nets tested" % cov, "ok" if float(cov or 0) >= 90 else "warn")]
    if nb > 1:
        pills.append(("batch of %d boards" % nb, "info"))
    stats = [("%d/100" % s["score"], "readiness score", K.tone_of_score(s["score"])),
             ("%s%%" % cov, "test coverage", ""), (len(plan["probes"]), "probes", "")]
    if nb > 1:
        stats.append((nb, "boards per fixture", ""))
    if jig and hand:
        stats.append((len(hand), "hand-soldered parts", ""))
    if plan.get("timing"):
        stats.append((_mmss(plan["timing"]["per_board_s"]), "per board, all steps", ""))
    have_video = bool(paths.get("video") and os.path.exists(paths["video"]))
    actions = [("#video" if have_video else "", "Watch the explainer", True),
               (os.path.basename(paths["report"]) if paths.get("report") else "", "Full findings report", False),
               ("datasheets/index.html" if (getattr(design, "datasheets", None) or {}).get("items") else "",
                "Datasheets", False),
               ("datasheets/" + os.path.basename(paths["datasheets_pdf"]) if paths.get("datasheets_pdf") else "",
                "Datasheets (PDF)", False),
               ("#files", "Files", False)]
    show_jig = bool(jig) and ap0.get("hand", True)
    smd_nav = bool(getattr(design, "smd_info", None))
    cut_js = [CV.CUT_JS] if (show_jig and paths.get("cut_view") and os.path.exists(paths["cut_view"])) else []
    h: List[str] = [K.head("%s - production guide" % title, "How to %s: %s" % (howto, title), css=GUIDE_CSS,
                           scripts=cut_js),
                    K.hero("Production guide", title, lead, pills, stats, actions),
                    K.nav([("video", "Video") if have_video or paths.get("video_error") else ("", ""),
                           ("order", "Before you order"), ("fixture", "1 · " + fix_title), ("test", "2 · Run a test"),
                           ("smd", "3 · SMD parts") if smd_nav else ("", ""),
                           ("jig", "%d · Solder with the jigs" % (4 if smd_nav else 3)) if show_jig else ("", ""),
                           ("costs", "Costs") if getattr(design, "kit_costs", None) else ("", ""), ("files", "Files")]),
                    "<main id='content'>"]
    if have_video:
        here = os.path.dirname(paths["guide"]) if paths.get("guide") else os.path.dirname(paths["video"])
        poster = im.get("dut_iso")
        h.append("<section id='video'>%s</section>" % K.video(
            os.path.basename(paths["video"]), "Explainer video",
            "%sthe fixture and the test, rendered by KiCad" % ("assembly, the jigs, " if show_jig else
                                                                ("assembly, " if smd_nav else "")),
            poster=K.rel(poster, here) if poster and os.path.exists(poster) else ""))
    elif paths.get("video_error"):
        why = next((w[len("video not made: "):] for w in design.warnings if w.startswith("video not made: ")), "")
        h.append("<section id='video'><h2>Explainer video</h2><div class='callout warn'><p>The video could not be made: %s</p>"
                 "<p class='small muted'>The whole error is in <code>%s</code>; the frames rendered so far are kept in "
                 "<code>visuals/scenes/</code> and are reused when you generate again with the same settings.</p></div>"
                 "</section>" % (_e(why), _e(os.path.basename(paths["video_error"]))))
    h.append("<div class='grid2'><div>%s<div class='cap'>The board (KiCad 3D render)</div></div><div>%s<div class='cap'>Bottom side</div></div></div>" %
             (_img(im.get("dut_iso"), "Board, 3D view"), _img(im.get("dut_bottom"), "Board bottom")))

    # ---- before you order -------------------------------------------------------------------
    h.append(where_card(spec.get("environment")))
    h.append("<section id='order'><h2>Before you order the boards</h2>")
    h.append("<div class='cards'><div class='card'><span class='muted'>Readiness</span><b>%s</b><span class='muted'>score %d/100</span></div>"
             "<div class='card'><span class='muted'>Technology class needed</span><b>%s</b><span class='muted'>%s</span></div>"
             "<div class='card'><span class='muted'>Class ordered</span><b>%s</b><span class='muted'>%s</span></div>"
             "<div class='card'><span class='muted'>Test coverage</span><b>%s%%</b><span class='muted'>%d probes</span></div></div>" % (
                 _e(s["verdict"]), s["score"], _e(req.get("class") or "finer than %s" % tech.get("name", "the system")),
                 _e(", ".join(req.get("services") or []) or tech.get("name", "")),
                 _e(tech.get("ordered") or "not set"), _e(tech.get("name", "")), plan["coverage"]["percent"], len(plan["probes"])))
    fabs = [r for r in tech.get("overview") or [] if r.get("kind") != "standard"]
    fits = [r for r in fabs if r["fits"] and r["class"]]
    if fits:
        h.append("<div class='muted small'>Fab class systems this board fits as drawn: %s.</div>" % _e(
            ", ".join("%s %s" % (r["name"], r["class"]) for r in fits)))
    elif fabs:
        h.append("<div class='muted small'>None of the %d built-in fab class systems accepts the board as drawn; "
                 "the report's class overview lists what blocks each one.</div>" % len(fabs))
    top = [f for f in spec["findings"] if f["severity"] in ("critical", "major") and not f.get("waived")][:8]
    if top:
        h.append("<table><tr><th>Severity</th><th>Fix before ordering</th><th>What to do</th></tr>")
        for f in top:
            h.append("<tr><td><span class='sev' style='background:%s'>%s</span></td><td><b>%s</b><br><span class='muted small'>%s</span></td>"
                     "<td class='small'>%s</td></tr>" % (SEV_COLOR[f["severity"]], f["severity"], _e(f["title"]),
                                                       _e(", ".join(f.get("refs", [])[:10])), _e(f.get("recommendation", ""))))
        h.append("</table>")
    h.append("</section>")

    # ---- fixture ------------------------------------------------------------------------------
    points_cap = "<div class='cap'>Probe points on the board (red = supply, dark = GND, green = measured)</div>"
    if mode == "none":
        h.append("<section id='fixture'><h2>1 &middot; Test points (no fixture)</h2>")
        h.append("<div class='svgbox'>%s%s</div>" % (board_svg(design, [], plan, 700), points_cap))
        h.append("<p>No fixture is made for this board. Power it from a bench supply and measure the marked points with a "
                 "multimeter, following the steps and limits in section 2.</p></section>")
    elif mode == "own":
        h.append("<section id='fixture'><h2>1 &middot; Your test fixture</h2>")
        h.append("<div class='svgbox'>%s%s</div>" % (board_svg(design, [], plan, 700), points_cap))
        steps = ["Design the fixture with one probe at every point in <code>%s</code>: KiCad board coordinates of this board "
                 "(mm, seen from the top; mirror x when the fixture probes the bottom side), net, role, suggested tip and the "
                 "expected voltage." % _e(os.path.basename(paths.get("probe_points", "probe-points.csv"))),
                 "Probe side: <b>%s</b>. Pogo family %s, drill %.2f mm." % (_e(plan["probe_side"]), _e(plan["pogo"]["family"]),
                                                                             plan["pogo"]["drill_mm"]),
                 "Wire the probes to the measurement hardware as shown below (channel and header pin per probe are in the CSV)."]
        h.append("".join("<div class='step'><div class='num'>%d</div><div>%s</div></div>" % (i + 1, t) for i, t in enumerate(steps)))
        h.append("<h3>Wiring</h3><div class='svgbox'>%s</div></section>" % wiring_svg(plan))
    else:
        h.append("<section id='fixture'><h2>1 &middot; Build the test fixture</h2>")
        h.append("<div class='grid2'><div>%s<div class='cap'>Fixture PCB with pogo pins (render of the generated .kicad_pcb)</div></div>"
                 "<div class='svgbox'>%s%s</div></div>" % (_img(im.get("fixture_iso"), "Fixture"), board_svg(design, [], plan, 700), points_cap))
        nsite = len((fixture or {}).get("sites") or []) or int((plan.get("batch") or {}).get("count") or 1)
        mx = plan.get("mux")
        if mx:                                   # A4: the multiplexer boards between the header and the ADC
            rows = "".join("<tr><td>MUX%d</td><td>%s</td><td>%s</td></tr>" % (
                w["mux"], _e("%s .. %s (%d)" % (w["channels"][0], w["channels"][-1], len(w["channels"]))),
                _e(w["output"])) for w in mx["wiring"])
            h.append("<h3>Multiplexers</h3><p>%d channels go through %d %s board%s per fixture site: each board takes "
                     "%d header channels on its inputs (in order) and puts the selected one on one ADC input. The "
                     "runner selects each channel on GPIO %s (bit 0 first) and waits %.0f ms before it reads.</p>"
                     "<table><tr><th>Board</th><th>Channels on its inputs 0..%d</th><th>Output to</th></tr>%s</table>" % (
                         len(mx["map"]), mx["boards"], _e(mx["part"]), "" if mx["boards"] == 1 else "s", mx["ratio"],
                         _e(", ".join(str(g) for g in mx["select_gpio"])), mx["settle_ms"], mx["ratio"] - 1, rows))
        pogo = plan["pogo"]
        holes_g = [] if not fixture else None
        fams = Counter((p.get("pogo") or {}).get("family") or pogo["family"] for p in plan["probes"])
        bom = []
        for fam, n in sorted(fams.items()):
            tips = Counter(p["tip"] for p in plan["probes"] if ((p.get("pogo") or {}).get("family") or pogo["family"]) == fam)
            bom.append("%d x pogo pin %s (%s)" % (n * nsite, fam, ", ".join("%d %s tip" % (v * nsite, k) for k, v in tips.items())))
            fine = next((p["pogo"] for p in plan["probes"] if p.get("pogo") and p["pogo"]["family"] == fam), None)
            mount, drill = (fine["mount"], fine["drill_mm"]) if fine else (pogo["mount"], pogo["drill_mm"])
            if mount == "receptacle":
                bom.append("%d x receptacle R%s (fixture drill %.2f mm)" % (n * nsite, fam[1:], drill))
        divs = Counter()
        for p in plan["probes"]:
            if p.get("divider"):
                divs["%g" % p["divider"]["r_top_ohm"]] += nsite
                divs["%g" % p["divider"]["r_bottom_ohm"]] += nsite
        if divs:
            bom.append("0805 resistors: " + ", ".join("%d x %s ohm" % (v, k) for k, v in sorted(divs.items(), key=lambda kv: float(kv[0]))))
        plates = list((fixture or {}).get("plates") or {})
        fac = plan.get("facility") or {}
        fconns = fac.get("connectors") or []
        if fconns:                                  # the test facility's own connector instead of header + terminal
            bom.append("%d x %s connector: the interface of %s (footprint and pin map from the facility)" % (
                len(fconns), ", ".join(sorted({c["name"] for c in fconns})), fac.get("name", fac.get("id", ""))))
        elif plates:
            for sd in plates:
                bom.append("%s plate: 1 x 2 x %d pin header 2.54 mm" % (sd, len((plan.get("headers") or {}).get(sd, plan["header"])) // 2))
            bom.append("1 x 2-pin 5.08 mm terminal block (on the plate with the supply probes)")
        elif (fixture or {}).get("central_header"):
            ch = fixture["central_header"]
            bom.append("1 x pin header 2 x %d, 2.54 mm: the one connector for all %d boards (supply, channels and "
                       "programming lines of each)" % (len(ch["pins"]) // 2, nsite))
        else:
            bom.append("%d x pin header 2 x %d, 2.54 mm; %d x 2-pin 5.08 mm terminal block" % (nsite, len(plan["header"]) // 2, nsite))
        progs = [pc for st in (fixture or {}).get("sites") or [] for pc in st.get("program") or []]
        if progs:
            kinds = Counter(pc["connector"] for pc in progs)
            bom.append("programming connector: " + ", ".join("%d x %s" % (v, _prog_title(k, plan)) for k, v in sorted(kinds.items())))
        nest = (fixture or {}).get("nest") or {}
        if nest.get("enabled"):
            bom += ["%d x %s" % (it["qty"] * nsite, it["part"]) for it in nest.get("bom") or []]
            bom.append("4 x M3 standoffs under the fixture board")
        else:
            bom.append("guide pins matching the board's mounting holes; 4 x M3 standoffs")
        h.append("<h3>Parts</h3><ul>%s</ul>" % "".join("<li>%s</li>" % _e(x) for x in bom))
        files_ = ", ".join("<code>%s</code>" % _e(os.path.basename(paths.get("fixture_" + sd, sd))) for sd in plates) if plates else \
            "<code>%s</code>" % _e(os.path.basename(paths.get("fixture", "fixture")))
        from .report import routing_note
        steps = ["%s: %s" % (files_, _e(routing_note((fixture or {}).get("routing")))),
                 "Press the receptacles into the plated holes and solder them; insert the pogo pins (crown tips on through-hole leads, spear tips on flat pads - see the probes CSV).",
                 ("Build a nest and a clamp for every board (section below): standoffs, springs, the printed nest, the "
                  "clamp on its adapter and the press plate. Mount the fixture on M3 standoffs."
                  if ((fixture or {}).get("nest") or {}).get("enabled") else
                  "Fit the guide pins in the GUIDE holes; they locate the board through its mounting holes. Mount the fixture on M3 standoffs."),
                 "Solder the divider resistors, header and power terminal. Wire the header to the measurement hardware as shown below."
                 if not fconns else
                 "Solder the divider resistors and the %s connector. The fixture is made for <b>%s</b>%s: it plugs straight in, "
                 "the pin map is below." % (_e(", ".join(sorted({c["name"] for c in fconns}))), _e(fac.get("name", fac.get("id", ""))),
                                           " (fixed %g x %g mm plate, its mounting holes and connector position)" % tuple(fac["plate_mm"])
                                           if fac.get("plate_mm") else "")]
        if plates:
            steps.append("Two plates (clamshell): the board lies on the bottom plate's guide pins; the top plate is mirrored, "
                         "comes down from above on the same guide pins and presses its probes onto the top side. Wire both "
                         "headers to the measurement hardware (channel numbers are shared).")
        if nsite > 1:
            b_ = plan.get("batch") or {}
            if (fixture or {}).get("central_header"):
                steps.append("The fixture takes a batch of <b>%d boards</b> (%d x %d sites, numbered row by row from the top "
                             "left, S1..S%d on the silkscreen) with <b>one connector</b> in the middle: every board's dividers sit "
                             "on its edge facing it, so the traces run about as far for every board. Each board has its own "
                             "supply pin (<code>S1 VIN</code>, ...) for its own power switch, its channels and its programming "
                             "lines; the pin map is below and <code>runner/hardware.json</code> has one power switch per site." % (
                                 nsite, b_.get("cols", nsite), b_.get("rows", 1), nsite))
            else:
                steps.append("The fixture takes a batch of <b>%d boards</b> (%d x %d sites, numbered row by row from the top left, "
                             "S1..S%d on the silkscreen). Every site has its own header and power terminal; wire them as "
                             "<code>runner/hardware.json</code> describes (one power switch per site)." % (
                                 nsite, b_.get("cols", nsite), b_.get("rows", 1), nsite))
        h.append("".join("<div class='step'><div class='num'>%d</div><div>%s</div></div>" % (i + 1, t) for i, t in enumerate(steps)))
        if fconns:
            h.append("<h3>%s pin map</h3>%s" % (_e(fac.get("name", fac.get("id", ""))), facility_pin_table(plan)))
        elif (fixture or {}).get("central_header"):
            h.append("<h3>Batch connector pin map</h3>%s" % central_pin_table(plan, fixture))
        else:
            h.append("<h3>Wiring</h3><div class='svgbox'>%s</div>" % wiring_svg(plan))
        h.append(_program_section(plan, fixture))
        h.append(nest_section(fixture, paths, nsite))
        h.append("</section>")

    stacks = [st for st in plan.get("stack") or [] if st.get("valid")]
    if stacks:
        rows = []
        for st in stacks:
            how = ("fitted during the test: no probe under it%s" % (
                       ", the fixture plate has a window for it" if any(k.get("kind") == "stack" and k["ref"] == st["name"]
                                                                       for k in plan.get("fixture_keepouts") or []) else "")
                   if st["fitted_at_test"] else "fitted after the test: the board is tested without it")
            rows.append("<li><b>%s</b> on %s (%s side, %.0f mm high): %s.</li>" % (
                _e(st["name"]), _e(", ".join(st["refs"]) or "-"), _e(st["side"]), st["height_mm"], _e(how)))
        h.append("<section><h3>Stacked boards</h3><ul>%s</ul></section>" % "".join(rows))

    # ---- test ----------------------------------------------------------------------------------------
    h.append("<section id='test'><h2>2 &middot; Run a production test</h2>")
    nest_on = bool(((fixture or {}).get("nest") or {}).get("enabled"))
    if mode == "generate" and nest_on:
        slide = (fixture["nest"].get("style") == "slide")
        h.append("<div class='grid2'><div>%s<div class='cap'>%s</div></div><div>%s<div class='cap'>"
                 "...and close its clamp: the board and nest go down, every pogo pin touches its test point</div></div></div>" %
                 (_img(im.get("fixture_dut_loaded") or im.get("fixture_dut_exploded"), "Board in its nest"),
                  "Slide the board in along the rails to the stop: it rides above the pogo tips..." if slide else
                  "Drop the board into its nest: it rests above the pogo tips...",
                  _img(im.get("fixture_dut_seated"), "Board clamped on the fixture")))
    elif mode == "generate":
        h.append("<div class='grid2'><div>%s<div class='cap'>Lower the board onto the guide pins: a pogo pin stands under "
                 "every test point...</div></div><div>%s<div class='cap'>"
                 "...and press it down: every pogo pin touches its test point</div></div></div>" %
                 (_img(im.get("fixture_dut_exploded"), "Board above the fixture"), _img(im.get("fixture_dut_seated"), "Board on the fixture")))
    sup = plan["supply"]
    steps = ["Power the board from a bench supply: %s at %s V, current limit %s A." % (
                 _e(sup.get("net") or "the supply input"), _e(str(sup.get("voltage") if sup.get("voltage") is not None else "?")),
                 _e(str(sup.get("current_limit_a") or 0.5))),
             "Measure every step below at the marked test points (section 1) and compare with the limits.",
             "Record pass/fail per board; any value outside its limits is a fail."] if mode == "none" else [
             ("Copy the <code>runner</code> folder to the Raspberry Pi and describe your wiring in <code>hardware.json</code>."
              if not (plan.get("facility") or {}).get("driver") else
              "Copy the <code>runner</code> folder to the computer that drives <b>%s</b> and set how to reach it in "
              "<code>hardware.json</code>; its driver (<code>facility_driver.py</code>) measures, switches the supply and "
              "runs the bus checks." % _e((plan.get("facility") or {}).get("name", ""))),
             "Once, with known-good boards: <code>python3 pcbtest_runner.py learn --units 3</code> to fill in signal limits.",
             ("For every board: slide it into its nest up to the stop, close the clamp, run <code>python3 pcbtest_runner.py "
              "test --loop</code> and enter the serial number." if nest_on else
              "For every board: place it, press down, run <code>python3 pcbtest_runner.py test --loop</code> and enter the serial number."),
             "Green PASS: next board. Red FAIL: the failed checks are listed and stored in <code>results/results.csv</code>."]
    nsites = int((plan.get("batch") or {}).get("count") or 1)
    phased = any(st.get("phase") == "program" for st in plan.get("sequence") or [])
    if mode == "generate" and nsites > 1:
        load = "slide a board into each of the %d nests and close its clamp" if nest_on else "put a board in each of the %d sites, press down"
        steps[2] = (("For every batch: " + load + ", run <code>python3 pcbtest_runner.py test "
                     "--loop</code>. The runner tests site 1 to %d in turn, asks the serial number of each board and gives a "
                     "verdict per board (<code>--site 2</code> retests one board).") % (nsites, nsites)) if not phased else ((
                    "For every batch: " + load + ", run <code>python3 pcbtest_runner.py test "
                    "--loop</code> and enter the serial numbers. The runner checks every board unpowered and powers it up, "
                    "then programs all %d at the same time and, while the programmers run, measures what needs no "
                    "firmware; the checks that need the firmware follow. A verdict per board (<code>--site 2</code> retests "
                    "one board, <code>--sequential</code> tests one board after the other).") % (nsites, nsites))
    if mode == "generate" and (plan.get("program") or {}).get("headers"):
        cmd = (plan["program"] or {}).get("command")
        steps.insert(3, ("Programming (step SP): the runner flashes each board with <code>%s</code> through its PROG connector "
                         "(start it with <code>--allow-commands</code>)." % _e(" ".join(cmd))) if cmd else
                     ("Programming (step SP): when the runner asks, program the board through the fixture's PROG connector of "
                      "that site with your programmer, then answer y. Set <code>program.command</code> to let the runner do it."))
    for a in plan.get("after_test") or []:
        steps.append("After a PASS, fit the stacked board <b>%s</b>%s." % (_e(a["fit"]), (" on " + _e(", ".join(a["refs"]))) if a["refs"] else ""))
    h.append("".join("<div class='step'><div class='num'>%d</div><div>%s</div></div>" % (i + 1, t) for i, t in enumerate(steps)))
    h.append("<table><tr><th>Step</th><th>What is checked</th></tr>")
    for st in plan["sequence"]:
        checks = st.get("checks") or st.get("items") or []
        desc = ", ".join("%s %s..%s" % (C.base_net(c.get("net", "")), c.get("min_v", c.get("min_ohm", "")), c.get("max_v", ""))
                         if c.get("net") else c.get("check", "") for c in checks[:6])
        h.append("<tr><td><b>%s</b> %s</td><td class='small'>%s</td></tr>" % (_e(st["id"]), _e(st["name"]), _e(desc)))
    h.append("</table>")
    if (plan.get("firmware") or {}).get("programmed"):
        fwn = plan["firmware"]["firmware_nets"]
        h.append("<p class='small'>What needs the firmware: the nets of <b>%s</b>, the programmed part%s (%d nets, e.g. %s). "
                 "Their checks run after programming; everything else runs while the boards are programmed. A check can "
                 "force it with <code>needs_firmware</code> in the plan.</p>" % (
                     _e(", ".join(plan["firmware"]["programmed"])), "s" if len(plan["firmware"]["programmed"]) > 1 else "",
                     len(fwn), _e(", ".join("%s (%s)" % (C.base_net(x["net"]), x["why"]) for x in fwn[:3]))))
    if plan.get("timing"):
        h.append(timing_section(plan["timing"]))
    h.append("</section>")

    # ---- assembly: the phases this board needs (E9), and nothing else ------------------------------
    ap = getattr(design, "assembly_plan", None) or {"phases": [], "smd": False, "hand": bool(jig)}
    smd_info = list(getattr(design, "smd_info", None) or [])
    num = 3
    if len(ap["phases"]) > 1:
        rows = []
        for ph in ap["phases"]:
            if ph["kind"] == "smd":
                what = ("the fab assembles the %d SMD part(s) on the %s side" % (len(ph["parts"]), ph["side"])
                        if ph.get("by") == "fab" else
                        "SMD parts on the %s side (%d): paste, place, reflow, inspect" % (ph["side"], len(ph["parts"])))
            else:
                what = "hand-solder %s (%s side)" % (", ".join(ph["parts"]), ph["side"])
            rows.append("<tr><td><b>%d</b></td><td>%s</td></tr>" % (ph["pass"], _e(what)))
        h.append("<section id='order-of-build'><h2>Build order</h2><table><tr><th>Pass</th><th>What</th></tr>%s</table>"
                 "</section>" % "".join(rows))
    if smd_info:
        from .assembly import smd_html
        house = any(x["by"] == "house" for x in smd_info)
        h.append("<section id='smd'><h2>%d &middot; %s</h2>" % (num, "Solder the SMD parts" if house else "SMD parts"))
        for info in smd_info:
            h.append(smd_html(design, info, _e))
            stn = next((x for x in getattr(design, "stencils", None) or [] if x.get("side") == info["side"]), None)
            if stn:
                f_ = stn["files"]
                h.append("<p><b>Printed paste stencil:</b> <code>%s</code>, %.2f mm, %d openings from the board's own "
                         "paste layer (on %d board%s). Put it over the nest's two pins, lay a bead of paste along one "
                         "edge, pull it across once with a card held at 45 degrees and lift the stencil straight up. "
                         "Below 0.65 mm pitch a steel stencil prints better: order one from <code>%s</code>%s.</p>" % (
                             _e(f_.get("stl", "")), stn["thickness_mm"], stn["openings"], stn["boards"],
                             "" if stn["boards"] == 1 else "s", _e(f_.get("gerber") or f_.get("svg", "")),
                             (" (the openings 1:1: <code>%s</code>)" % _e(f_["svg"])) if f_.get("gerber") else ""))
            if info["by"] == "house":
                h.append(placer_section(design, "smd", info["side"], nb, im))
            nest = (getattr(design, "nests", None) or {}).get("extra") or (jig or {}).get("extra") or {}
            ej = nest.get("nest_%s" % info["side"])
            if info["by"] == "house" and ej and info["print_with"] == "paste-print nest":
                stl = paths.get("nest_%s_stl" % info["side"]) or paths.get("jig_nest_%s_stl" % info["side"]) or ""
                h.append("<p class='small'>The paste-print nest: <code>%s</code>. Print it in PLA or PETG; it does not go "
                         "through the reflow, only the board does.</p>" % _e(os.path.basename(stl) or "paste-nest.stl"))
                h.append(_png(ej.get("preview_png"), "Paste-print nest (%s x %s x %s mm)" % tuple(ej["jig_size_mm"])))
        for k in ("pos_top", "pos_bottom"):
            if paths.get(k) and any(x["placement"] == "machine" for x in smd_info):
                h.append("<p class='small'>Position file: <code>%s</code>.</p>" % _e(os.path.basename(paths[k])))
        h.append("</section>")
        num += 1

    # ---- jig ---------------------------------------------------------------------------------------
    if jig and ap.get("hand", True):
        from .jig import jig_of
        passes = jig.get("passes") or []
        sides_ = [p["side"] for p in passes if p["process"] == "hand"]
        h.append("<section id='jig'><h2>%d &middot; Hand-solder with the %s</h2>" % (
            num, "jigs" if jig.get("placement") or len(sides_) > 1 else "jig"))
        jb = jig.get("batch") or {}
        if jb.get("boards_per_jig", 1) > 1 or jb.get("batch_count", 1) > 1:
            h.append("<p><b>Batch:</b> every jig holds %d board(s) (%d x %d)%s.</p>" % (
                jb["boards_per_jig"], jb["cols"], jb["rows"],
                "; print %d sets for a batch of %d (one set for all of them does not fit the %.0f x %.0f mm printer bed)" % (
                    jb["sets"], jb["batch_count"], jb["bed_mm"][0], jb["bed_mm"][1]) if jb["sets"] > 1 else ""))
        side0 = jig.get("side", "top")
        if len(sides_) > 1:
            h.append("<h3>%s-side parts</h3>" % _e(side0.capitalize()))
        h.append("<div class='grid2'><div>%s<div class='cap'>3D-printed jig (%s x %s x %s mm)</div></div><div class='svgbox'>%s"
                 "<div class='legend small'><span style='background:var(--hold)'></span>place part here"
                 "<span style='background:var(--relief)'></span>clearance for assembled parts"
                 "<span style='background:var(--post)'></span>alignment post</div></div></div>" % (
                     _img(im.get("jig_iso"), "Solder jig"), jig["jig_size_mm"][0], jig["jig_size_mm"][1], jig["jig_size_mm"][2],
                     pocket_map_svg(jig)))
        h.append("<p class='small muted'>Print <code>%s</code> as it is (pockets face up, no supports): PLA or PETG, 0.2 mm layers, "
                 "3 walls. The pocket map is the jig as it lies on your desk.</p>" % _e(os.path.basename(paths.get("jig_stl", "jig.stl"))))
        h.append(_fit_box(jig, paths))
        pr = jig.get("pair") or {}
        if pr.get("mode") == "matched":
            h.append("<p><b>One size, slotting together:</b> both jigs are %.1f x %.1f mm. The holding jig's lip slides "
                     "over the placement jig's frame%s, so the stack closes in one position only and the placement jig "
                     "lifts straight off. Pockets and clearances are exactly as they would be on their own.</p>" % (
                         pr["outline_mm"][0], pr["outline_mm"][1],
                         " and two tapered pins find their sockets (one round, one slot along the diagonal, so they "
                         "never bind)" if pr.get("pins") else ""))
        h.append(snug_section(jig, paths))
        h.append(heat_cards(jig))
        h.append(needs_table(jig))
        h.append(printer_section(jig))
        h.append(materials_section(jig))
        h.append(placer_section(design, "tht", side0, nb, im))
        h.append(_hand_steps(design, jig, side0, paths.get("jig_stl", "jig.stl"), paths.get("jig_place_stl", "jig-placement.stl"), im))
        if not jig.get("placement"):        # single-jig workflow: parts in the pockets, PCB lowered onto them
            h.append("<div class='grid2'><div>%s<div class='cap'>Parts in their pockets, PCB coming down (top side facing the jig)</div></div>"
                     "<div>%s<div class='cap'>PCB seated: solder from above</div></div></div>" %
                     (_img(im.get("jig_exploded"), "Exploded jig"), _img(im.get("jig_assembled"), "Assembled jig")))
        for p in passes:
            ej = jig_of(jig, p.get("jig"))
            if ej is None or ej is jig or (p.get("jig") or "").startswith("nest_"):
                continue
            key = p["jig"]
            if key.startswith("hand_"):
                h.append("<h3>%s-side parts (pass %d)</h3>" % (_e(p["side"].capitalize()), p["pass"]))
                h.append(placer_section(design, "tht", p["side"], nb, im))
                h.append("<div class='grid2'><div class='svgbox'>%s<div class='cap'>Holding jig for the %s-side parts (%s x %s x %s mm), "
                         "as it lies on your desk. Small circles: reliefs for the soldered leads of pass %s.</div></div></div>" % (
                             pocket_map_svg(ej), _e(p["side"]), ej["jig_size_mm"][0], ej["jig_size_mm"][1], ej["jig_size_mm"][2],
                             ", ".join(str(q["pass"]) for q in passes if q["process"] == "hand" and q["pass"] < p["pass"]) or "-"))
                h.append(_hand_steps(design, ej, p["side"], paths.get("jig_%s_stl" % key, "jig-%s.stl" % p["side"]),
                                     paths.get("jig_%s_place_stl" % key, "jig-%s-placement.stl" % p["side"])))
        h.append("</section>")
    kit = getattr(design, "kit_costs", None)
    if kit:
        from .costs import card_html
        h.append("<section id='costs'>%s</section>" % card_html(kit, _e).replace("<h3>What it costs</h3>",
                                                                                 "<h2>What it costs</h2>", 1))
    if getattr(design, "beds", None):
        from .beds import guide_html
        h.append(guide_html(design.beds, _e))
    ds = (getattr(design, "datasheets", None) or {}).get("by_file") or {}

    def _file(k: str, v: str) -> str:
        b = os.path.basename(v)
        sheet = ds.get(b)
        return "<li>%s: <code>%s</code>%s</li>" % (_e(k), _e(b), (" &middot; <a href='%s'>datasheet</a>" % _e(sheet))
                                                   if sheet else "")
    h.append("<section id='files'><h2>Files</h2>%s<ul>%s</ul></section>" % (
        ("<p>Every board and printed part has a datasheet (its specifications, how it is made and checked): "
         "<a href='datasheets/index.html'>all datasheets</a>%s; every file with its size and SHA-256: "
         "<code>MANIFEST.json</code>.</p>" % (
             (", <a href='datasheets/%s'>all of them in one PDF</a> (in your datasheet style: <code>python3 -m "
              "pcbtestkit datasheet-style init</code>)" % _e(os.path.basename(paths["datasheets_pdf"])))
             if paths.get("datasheets_pdf") else "")) if ds else "", "".join(_file(k, v) for k, v in paths.items()
                                                                          if isinstance(v, str))))
    h.append(K.footer(spec["generator"]))
    return "\n".join(h)
