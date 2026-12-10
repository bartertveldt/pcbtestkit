"""The assembly phases a board needs (E9): an SMD phase per side whose SMD parts are soldered in house, a hand phase
per side with hand-soldered parts, in build order. Every page, video shot, timing row and cost line is made from
this plan, and nothing mentions a phase that is not in it.

The SMD phase: the paste (stencil thickness from the finest pitch, the alloy, how the paste is printed: a printed
stencil frame for the first side, the paste-print nest for the second), the placement (by hand, smallest and lowest
first, with a placement map per group of parts; or by machine from KiCad's position file), the reflow (a profile from
the paste, limited by the board's most heat-sensitive part; for the second side, the parts that would fall off upside
down and need glue), and the inspection and cleaning (from the analysis: fine pitch, tombstoning, thermal pads).

Settings (pcbtestkit.json ``assembly``)::

    "assembly": {"smd": "auto",            # auto (soldered in house) | fab (the fab assembles them) | none
                 "placement": "hand",       # hand | machine (KiCad's position file)
                 "reflow": {"process": "auto", "paste": "sac305", "stencil_mm": "auto", "peak_c": "auto",
                            "flux": "no_clean"}}
"""
from __future__ import annotations

import math
import os
import re
import subprocess
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import classify as C

PASTES: Dict[str, Dict[str, Any]] = {
    "sac305": {"name": "SAC305 (lead-free)", "liquidus_c": 217, "peak_c": (235, 245), "soak_c": (150, 200),
               "soak_s": (60, 120), "tal_s": (45, 90), "ramp_c_s": 2.0},
    "sn63pb37": {"name": "Sn63Pb37 (leaded)", "liquidus_c": 183, "peak_c": (210, 225), "soak_c": (140, 170),
                 "soak_s": (60, 120), "tal_s": (45, 75), "ramp_c_s": 2.0},
    "snbi": {"name": "SnBi / SnBiAg (low temperature)", "liquidus_c": 138, "peak_c": (165, 185), "soak_c": (100, 130),
             "soak_s": (60, 90), "tal_s": (30, 60), "ramp_c_s": 1.5},
}
PROCESSES = {"oven": "a reflow oven", "hot_plate": "a hot plate", "hot_air": "a hot-air station",
             "vapour_phase": "a vapour-phase oven"}
# the most heat a part takes in reflow, by kind (data sheets usually say 260 C for 10 s)
PART_LIMITS: List[Tuple[str, int, str]] = [
    (r"supercap|edlc|gold.?cap", 230, "supercapacitor"),
    (r"battery|cr20\d\d|coin.?cell", 200, "battery holder or cell"),
    (r"buzzer|speaker|mic", 245, "buzzer or microphone"),
    (r"humidity|sht\d|hdc\d|bme\d|bmp\d", 245, "environmental sensor"),
    (r"cp_elec|elec_|electrolytic|alu.*cap", 245, "aluminium electrolytic"),
    (r"led", 255, "LED"),
]


def settings(cfg: Dict[str, Any]) -> Dict[str, Any]:
    a = dict(cfg.get("assembly") or {})
    r = dict(a.get("reflow") or {})
    return {"smd": str(a.get("smd", "auto")).lower(), "placement": str(a.get("placement", "hand")).lower(),
            "process": str(r.get("process", "auto")).lower(), "paste": str(r.get("paste", "sac305")).lower(),
            "stencil_mm": r.get("stencil_mm", "auto"), "peak_c": r.get("peak_c", "auto"),
            "flux": str(r.get("flux", "no_clean")).lower()}


# ----------------------------------------------------------------------------------------------------------- #
# The plan
# ----------------------------------------------------------------------------------------------------------- #
def phase_plan(design: Any) -> Dict[str, Any]:
    """{"phases": [{"kind": "smd" | "hand", "side", "pass", "parts", "nest", "by"}], "smd", "hand", "smd_by"}."""
    from .jig import assembly_passes
    st = settings(design.cfg)
    passes, _notes = assembly_passes(design)
    phases = []
    smd_by = None
    for p in passes:
        if p["process"] == "smt":
            if st["smd"] == "none" or not p["parts"]:
                continue
            smd_by = "fab" if st["smd"] == "fab" else "house"
            phases.append({"kind": "smd", "side": p["side"], "pass": p["pass"], "parts": list(p["parts"]),
                           "nest": bool(p.get("nest")), "by": smd_by})
        elif p["process"] == "hand" and p["parts"]:
            phases.append({"kind": "hand", "side": p["side"], "pass": p["pass"], "parts": list(p["parts"])})
    smd = [ph for ph in phases if ph["kind"] == "smd"]
    for k, ph in enumerate(smd):
        ph["first"] = k == 0
        ph["second_side"] = k == 1
    return {"phases": phases, "smd": any(ph["kind"] == "smd" and ph["by"] == "house" for ph in phases),
            "smd_fab": any(ph["kind"] == "smd" and ph["by"] == "fab" for ph in phases),
            "hand": any(ph["kind"] == "hand" for ph in phases), "smd_by": smd_by,
            "settings": st}


# ----------------------------------------------------------------------------------------------------------- #
# The SMD phase
# ----------------------------------------------------------------------------------------------------------- #
def _pitch(fp) -> float:
    """The finest pitch between two pads of one SMD part (mm; 99 when it has fewer than two)."""
    pads = [p for p in fp.pads if not p.is_tht]
    best = 99.0
    for i in range(len(pads)):
        for j in range(i + 1, len(pads)):
            d = math.hypot(pads[i].x - pads[j].x, pads[i].y - pads[j].y)
            if 0.05 < d < best:
                best = d
    return best


def stencil(design: Any, parts: Sequence[Any]) -> Dict[str, Any]:
    """Stencil thickness from the finest pitch and the smallest chips: 0.10 mm for 0.5 mm pitch or 0402 and below,
    0.12 mm to 0.65 mm pitch, else 0.15 mm."""
    st = settings(design.cfg)
    fine = min([_pitch(fp) for fp in parts] + [99.0])
    small = [fp.ref for fp in parts if C.passive_size(fp) in ("01005", "0201", "0402")]
    if st["stencil_mm"] not in (None, "auto"):
        t, why = float(st["stencil_mm"]), "set in assembly.reflow.stencil_mm"
    elif fine <= 0.5 + 1e-6 or small:
        t, why = 0.10, ("%.2f mm pitch" % fine) if fine <= 0.5 + 1e-6 else "0402 and smaller chips (%s)" % ", ".join(small[:4])
    elif fine <= 0.65 + 1e-6:
        t, why = 0.12, "%.2f mm pitch" % fine
    else:
        t, why = 0.15, "no fine pitch (finest %.2f mm)" % fine if fine < 99 else "no fine pitch"
    return {"thickness_mm": t, "why": why, "finest_pitch_mm": round(fine, 3) if fine < 99 else None}


def part_limit(fp) -> Tuple[int, str]:
    text = " ".join((fp.lib_id, fp.value, fp.name)).lower()
    for rx, lim, what in PART_LIMITS:
        if re.search(rx, text):
            return lim, what
    return 260, ""


def reflow_profile(design: Any, parts: Sequence[Any], process: str) -> Dict[str, Any]:
    """Preheat, soak, peak and time above liquidus from the paste, the peak never above the lowest maximum of the
    board's parts (less 5 C)."""
    st = settings(design.cfg)
    paste = PASTES.get(st["paste"], PASTES["sac305"])
    lows = sorted(((part_limit(fp)[0], fp.ref, part_limit(fp)[1]) for fp in parts), key=lambda t: t[0])
    limit = lows[0] if lows and lows[0][0] < 260 else None
    lo, hi = paste["peak_c"]
    peak = hi
    note = ""
    if st["peak_c"] not in (None, "auto"):
        peak = float(st["peak_c"])
        note = "set in assembly.reflow.peak_c"
    if limit is not None and peak > limit[0] - 5:
        peak = limit[0] - 5
        note = "limited by %s (%s, at most %d C)" % (limit[1], limit[2], limit[0])
    warn = ""
    if peak < lo:
        warn = ("the peak this board allows (%d C) is below what %s needs (%d C): use a low-temperature paste "
                "(SnBi) or solder %s by hand" % (peak, paste["name"], lo, limit[1] if limit else "that part"))
    return {"paste": st["paste"], "paste_name": paste["name"], "process": process, "liquidus_c": paste["liquidus_c"],
            "preheat_c": [25, paste["soak_c"][0]], "ramp_c_s": paste["ramp_c_s"], "soak_c": list(paste["soak_c"]),
            "soak_s": list(paste["soak_s"]), "peak_c": int(peak), "tal_s": list(paste["tal_s"]), "note": note,
            "warning": warn, "lowest_part": {"ref": limit[1], "kind": limit[2], "max_c": limit[0]} if limit else None}


def _mass_g(design: Any, fp) -> float:
    try:
        h = float(design.height_of(getattr(fp, "_orig", fp))[0])
    except Exception:  # noqa: BLE001
        h = 1.0
    bb = fp.pads_local_bbox()
    return max(0.001, bb.w * bb.h * h * 1.8 / 1000.0)            # body volume x about 1.8 g/cm3


def falls_off(design: Any, parts: Sequence[Any]) -> List[Dict[str, Any]]:
    """Parts of the first side that would drop when it hangs upside down in the second reflow: heavier than about
    0.03 g per mm2 of their pads (the molten solder's hold)."""
    out = []
    for fp in parts:
        area = sum(p.w * p.h for p in fp.pads if not p.is_tht) or 1.0
        m = _mass_g(design, fp)
        if m / area > 0.03:
            out.append({"ref": fp.ref, "value": fp.value, "mass_g": round(m, 2), "pad_mm2": round(area, 1)})
    return out


def placement_groups(design: Any, parts: Sequence[Any]) -> List[Dict[str, Any]]:
    """Groups of the same value and footprint, smallest and lowest first (the order to place them by hand)."""
    groups: Dict[Tuple[str, str], List[Any]] = {}
    for fp in parts:
        groups.setdefault((fp.value, fp.name), []).append(fp)

    def size(fps):
        fp = fps[0]
        try:
            h = float(design.height_of(fp)[0])
        except Exception:  # noqa: BLE001
            h = 1.0
        bb = fp.pads_local_bbox()
        return (round(h, 1), round(bb.w * bb.h, 1))
    out = []
    for (val, name), fps in sorted(groups.items(), key=lambda kv: size(kv[1])):
        out.append({"value": val, "footprint": name, "refs": sorted((f.ref for f in fps), key=C.natural_key),
                    "count": len(fps), "polarized": C.is_polarized(fps[0])})
    return out


def inspection(design: Any, parts: Sequence[Any]) -> List[str]:
    """What to check after reflow, from the parts and the analysis."""
    out = []
    fine = [fp.ref for fp in parts if _pitch(fp) <= 0.5 + 1e-6]
    if fine:
        out.append("bridges between the pins of %s (0.5 mm pitch or finer): a magnifier, then wick" % ", ".join(fine[:8]))
    chips = [fp.ref for fp in parts if C.passive_size(fp) in ("0201", "0402", "0603")]
    if chips:
        out.append("tombstoned or shifted small chips (%s): both ends wetted" % ", ".join(chips[:10]))
    ep = [fp.ref for fp in parts if any(re.match(r"^(EP|0|PAD|TAB)$", str(p.number or ""), re.I) or
                                        (p.w * p.h > 9.0 and not p.is_tht) for p in fp.pads)]
    if ep:
        out.append("thermal pads under %s: the part sits flat and its edges are wetted (voids show only on X-ray)"
                   % ", ".join(ep[:8]))
    pol = [fp.ref for fp in parts if C.is_polarized(fp)]
    if pol:
        out.append("orientation of the polarised parts: %s" % ", ".join(pol[:12]))
    out.append("no solder balls, no missing parts; compare with the placement map")
    return out


def cleaning(flux: str) -> str:
    return {"no_clean": "No-clean flux: cleaning is optional; IPA and a soft brush where the residue is in the way "
                        "(test pads, connectors).",
            "water_soluble": "Water-soluble flux: wash the board soon after reflow (warm deionised water, then dry), "
                             "the residue is corrosive.",
            "rosin": "Rosin flux: clean with IPA or a flux remover; required on high-impedance or RF circuits."}.get(
        flux, "Clean the flux residue as its data sheet says.")


def smd_phase(design: Any, phase: Dict[str, Any], plan: Dict[str, Any]) -> Dict[str, Any]:
    """Everything the guide, the timing and the video need for one SMD phase."""
    st = settings(design.cfg)
    by = {fp.ref: fp for fp in design.components()}
    parts = [by[r] for r in phase["parts"] if r in by]
    nsmd = len([ph for ph in plan["phases"] if ph["kind"] == "smd"])
    process = st["process"]
    if process not in PROCESSES:
        process = "oven" if nsmd > 1 else "hot_plate"
    out = {"side": phase["side"], "pass": phase["pass"], "parts": len(parts), "by": phase["by"],
           "stencil": stencil(design, parts), "paste": PASTES.get(st["paste"], PASTES["sac305"])["name"],
           "print_with": "paste-print nest" if phase.get("nest") else "stencil frame",
           "placement": st["placement"], "groups": placement_groups(design, parts),
           "profile": reflow_profile(design, parts, process), "process": process, "inspection": inspection(design, parts),
           "cleaning": cleaning(st["flux"])}
    if phase.get("second_side"):
        first = next(ph for ph in plan["phases"] if ph["kind"] == "smd" and ph.get("first"))
        out["glue"] = falls_off(design, [by[r] for r in first["parts"] if r in by])
        out["first_side"] = first["side"]
    return out


def export_positions(design: Any, out_dir: str, name: str) -> Dict[str, str]:
    """KiCad's position file per side with SMD parts (``kicad-cli pcb export pos``), for a placement machine."""
    from .kicad_cli import QUIET, find_kicad_cli
    cli = find_kicad_cli()
    out: Dict[str, str] = {}
    if not cli:
        return out
    for side in ("top", "bottom"):
        if not any(fp.is_smd and fp.side == side for fp in design.components()):
            continue
        p = os.path.join(out_dir, "%s-pos-%s.csv" % (name, side))
        args = [cli, "pcb", "export", "pos", "--side", "front" if side == "top" else "back", "--format", "csv",
                "--units", "mm", "--smd-only", "-o", p, design.board.path]
        try:
            r = subprocess.run(args, capture_output=True, timeout=120, **QUIET)
            if r.returncode == 0 and os.path.exists(p):
                out["pos_%s" % side] = p
        except (OSError, subprocess.SubprocessError):
            pass
    return out


def placement_map_svg(design: Any, side: str, refs: Sequence[str], esc) -> str:
    """A top view of one side with one group of parts highlighted (static SVG)."""
    b = design.board
    bb = b.outline_bbox()
    s = min(360.0 / max(1.0, bb.w), 220.0 / max(1.0, bb.h))
    w, h = bb.w * s + 10, bb.h * s + 10
    mirror = side == "bottom"

    def X(x):
        return 5 + ((bb.x1 - x) if mirror else (x - bb.x0)) * s

    def Y(y):
        return 5 + (y - bb.y0) * s
    out = ["<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 %.0f %.0f' width='%.0f' height='%.0f' role='img' "
           "aria-label='%s'>" % (w, h, w, h, esc("placement map: " + ", ".join(refs[:8]))),
           "<rect x='5' y='5' width='%.1f' height='%.1f' rx='3' fill='#2E5E3E' fill-opacity='.15' stroke='currentColor'/>"
           % (bb.w * s, bb.h * s)]
    keep = set(refs)
    for fp in b.footprints:
        if fp.side != side or not fp.pads:
            continue
        pb = fp.pads_local_bbox()
        xs = [fp.to_board(px, py)[0] for px in (pb.x0, pb.x1) for py in (pb.y0, pb.y1)]
        ys = [fp.to_board(px, py)[1] for px in (pb.x0, pb.x1) for py in (pb.y0, pb.y1)]
        x0, x1 = sorted((X(min(xs)), X(max(xs))))
        hit = fp.ref in keep
        out.append("<rect x='%.1f' y='%.1f' width='%.1f' height='%.1f' fill='%s' fill-opacity='%s' stroke='%s'/>" % (
            x0, Y(min(ys)), max(1.0, x1 - x0), max(1.0, Y(max(ys)) - Y(min(ys))), "#E69F00" if hit else "#999999",
            ".9" if hit else ".25", "#D55E00" if hit else "none"))
        if hit:
            out.append("<text x='%.1f' y='%.1f' font-size='8' fill='currentColor'>%s</text>" % (
                x1 + 1, Y(min(ys)) + 6, esc(fp.ref)))
    out.append("</svg>")
    return "".join(out)


def smd_html(design: Any, ph: Dict[str, Any], esc, number: str = "") -> str:
    """The guide's section for one SMD phase (or one line when the fab assembles them)."""
    side = ph["side"]
    if ph["by"] == "fab":
        return ("<h3>%sSMD parts, %s side</h3><p>The fab assembles the %d SMD part(s) on the %s side "
                "(assembly.smd: fab): order the boards assembled.</p>" % (number, esc(side), ph["parts"], esc(side)))
    pr = ph["profile"]
    st = ph["stencil"]
    h = ["<h3>%sSMD parts, %s side (%d parts)</h3>" % (number, esc(side), ph["parts"])]
    h.append("<div class='step'><div class='num'>1</div><div><b>Paste.</b> A %.2f mm stencil (%s), %s solder paste. %s"
             "</div></div>" % (st["thickness_mm"], esc(st["why"]), esc(ph["paste"]), esc(
                 "Put the board in the paste-print nest (its first side's parts sit in pockets, the board lies flat) "
                 "and print the paste through the stencil." if ph["print_with"] == "paste-print nest" else
                 "Hold the bare board in a stencil frame (two pieces of scrap board of the same thickness, taped down, "
                 "work well), align the stencil and print the paste in one stroke.")))
    if ph["placement"] == "machine":
        h.append("<div class='step'><div class='num'>2</div><div><b>Placement</b> by machine, from KiCad's position "
                 "file for this side (written next to this guide).</div></div>")
    else:
        rows = "".join("<tr><td>%d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            k + 1, esc(g["value"]), esc(g["footprint"]), esc(", ".join(g["refs"])), "yes" if g["polarized"] else "")
            for k, g in enumerate(ph["groups"]))
        h.append("<div class='step'><div class='num'>2</div><div><b>Placement</b> by hand (tweezers or a vacuum pen), "
                 "one group at a time, smallest and lowest first, so nothing is in the way of the next part."
                 "<table class='sortable'><tr><th>#</th><th>Value</th><th>Footprint</th><th>Parts</th><th>Polarised"
                 "</th></tr>%s</table></div></div>" % rows)
        maps = ["<figure>%s<figcaption class='small'>%d: %s</figcaption></figure>" % (
            placement_map_svg(design, side, g["refs"], esc), k + 1, esc(g["value"]))
            for k, g in enumerate(ph["groups"][:12])]
        h.append("<details><summary>Placement map per group</summary><div class='grid2'>%s</div></details>"
                 % "".join(maps))
    prof = ("preheat to %d C at about %.1f C/s, soak %d-%d C for %d-%d s, peak %d C, %d-%d s above %d C" % (
        pr["soak_c"][0], pr["ramp_c_s"], pr["soak_c"][0], pr["soak_c"][1], pr["soak_s"][0], pr["soak_s"][1],
        pr["peak_c"], pr["tal_s"][0], pr["tal_s"][1], pr["liquidus_c"]))
    h.append("<div class='step'><div class='num'>3</div><div><b>Reflow</b> with %s: %s%s.%s%s</div></div>" % (
        esc(PROCESSES.get(ph["process"], ph["process"])), esc(prof),
        (" (%s)" % esc(pr["note"])) if pr.get("note") else "",
        (" <b>%s.</b>" % esc(pr["warning"])) if pr.get("warning") else "",
        (" The %s side's parts hang upside down now: glue %s first (a dot of SMD adhesive under each)." % (
            esc(ph["first_side"]), esc(", ".join(g["ref"] for g in ph["glue"]))) if ph.get("glue") else
         (" The %s side's parts hang upside down now; the molten solder holds every one of them." % esc(ph["first_side"])
          if ph.get("first_side") else ""))))
    h.append("<div class='step'><div class='num'>4</div><div><b>Inspection and cleaning.</b> Check: %s. %s</div></div>"
             % (esc("; ".join(ph["inspection"])), esc(ph["cleaning"])))
    return "".join(h)


def smd_times(info: List[Dict[str, Any]], n: int) -> Dict[str, Any]:
    """Seconds for the SMD phases of a batch of ``n`` boards: printing the paste, placing every part, the reflow
    cycle (all boards at once in an oven, one at a time on a hot plate) and the inspection."""
    per_board = 0.0
    batch = 0.0
    for ph in info:
        if ph["by"] == "fab":
            continue
        place = ph["parts"] * (6.0 if ph["placement"] == "hand" else 0.5) + (0.0 if ph["placement"] == "hand" else 300.0 / max(1, n))
        paste = 45.0
        inspect = 20.0 + 2.0 * ph["parts"]
        cycle = 420.0 if ph["process"] in ("oven", "vapour_phase") else 300.0
        reflow_batch = cycle if ph["process"] in ("oven", "vapour_phase") else cycle * n
        b = n * (place + paste + inspect) + reflow_batch
        batch += b
        per_board += b / max(1, n)
    return {"per_board_s": round(per_board, 1), "batch_s": round(batch, 1)}
