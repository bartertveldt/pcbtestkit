"""The paste stencil from the board's own paste layer (E9 with E10: paste, then the parts dropped onto it).

Every SMD pad on the paste layer of the side (F.Paste or B.Paste) gets its opening as KiCad computes it: the pad's
shape grown by the solder-paste margin and ratio (the pad's own, else its footprint's, else the board's setup).
Three outputs per SMD side soldered in house (``assembly.printed_stencil``: true, or "auto", the default: with an
SMD drop-in placer):

- ``<board>-stencil-<side>.stl``: a printed stencil (``assembly.stencil_print_mm``, 0.2 mm by default: printed
  stencils are thicker than steel ones, so the openings are shrunk by ``assembly.stencil_shrink_mm``) with a stiff
  frame round the boards, two holes that drop over two pins on the paste-print nest, and an opening per pad on every
  board of the batch. Spread the paste along one edge, pull it across with a card, lift straight up.
- ``<board>-paste-<side>.svg``: the openings 1:1 (for checking, or a cutter).
- ``<board>-paste-<side>.gbr``: KiCad's own paste layer (kicad-cli), to order a steel stencil, which is the better
  choice below 0.65 mm pitch.

The paste-print nest gets the two pins (beside the first board, on its flush frame), and the drop-in placer pockets
over them, so the stencil, the paste and the parts line up on the same nest.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

Q = 100
PIN_D = 3.0


def wanted(cfg) -> bool:
    """Whether the printed stencil is made: ``assembly.printed_stencil`` true, or "auto" (the default) and an SMD
    drop-in placer is made (``slide.enabled`` with ``slide.kinds`` both or smd): the paste goes on before the parts
    land on it, on the same nest pins."""
    v = ((cfg or {}).get("assembly") or {}).get("printed_stencil", "auto")
    if isinstance(v, str):
        if v.lower() != "auto":
            return v.lower() in ("true", "on", "yes", "1")
        sl = (cfg or {}).get("slide") or {}
        return bool(sl.get("enabled")) and str(sl.get("kinds", "both")).lower() in ("both", "smd")
    return bool(v)
PIN_H = 2.0
FRAME_T = 1.2


def openings(view, refs: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """Every paste opening on the view's top side (board coordinates): {"ref", "x", "y", "w", "h", "angle",
    "shape", "r"} with the paste margin applied (KiCad: margin + ratio x the smaller side, per side)."""
    b = view.board
    want = set(refs) if refs is not None else None
    out = []
    for fp in view.components():
        if fp.side != "top" or fp.dnp or (want is not None and fp.ref not in want):
            continue
        for pd in fp.pads:
            if pd.is_tht or pd.is_npth or not any(l in ("F.Paste", "*.Paste") for l in pd.layers):
                continue
            m = pd.paste_margin if pd.paste_margin is not None else (
                fp.paste_margin if getattr(fp, "paste_margin", None) is not None else b.paste_margin)
            r = pd.paste_ratio if pd.paste_ratio is not None else (
                fp.paste_ratio if getattr(fp, "paste_ratio", None) is not None else b.paste_ratio)
            grow = float(m or 0.0) + float(r or 0.0) * min(pd.w, pd.h)
            w, h = pd.w + 2 * grow, pd.h + 2 * grow
            if w <= 0.05 or h <= 0.05:
                continue
            out.append({"ref": fp.ref, "pad": pd.number, "x": pd.x, "y": pd.y, "w": w, "h": h, "angle": pd.angle,
                        "shape": pd.shape, "r": (min(w, h) * (pd.rratio or 0.25)) if pd.shape == "roundrect" else
                        (min(w, h) / 2.0 if pd.shape in ("circle", "oval") else 0.0)})
    return out


def _inside(o: Dict[str, Any], x: float, y: float, shrink: float) -> bool:
    """Whether (x, y) lies in an opening (shrunk by ``shrink`` all round)."""
    a = math.radians(-float(o["angle"] or 0.0))
    dx, dy = x - o["x"], y - o["y"]
    u = dx * math.cos(a) - dy * math.sin(a)
    v = dx * math.sin(a) + dy * math.cos(a)
    hw, hh = o["w"] / 2.0 - shrink, o["h"] / 2.0 - shrink
    if hw <= 0 or hh <= 0 or abs(u) > hw or abs(v) > hh:
        return False
    r = min(max(0.0, o["r"] - shrink), hw, hh)
    if r <= 0:
        return True
    cu, cv = max(abs(u) - (hw - r), 0.0), max(abs(v) - (hh - r), 0.0)
    return cu * cu + cv * cv <= r * r


def pins_for(nest_g: Dict[str, Any], view) -> List[Tuple[float, float]]:
    """The two locating pins beside the first board, on the nest's flush frame (board coordinates): two opposite
    corners of the board, 6 mm out."""
    bb = view.board.outline_bbox()
    return [(bb.x0 - 6.0, bb.y0 - 6.0), (bb.x1 + 6.0, bb.y1 + 6.0)]


def add_pins(g: Dict[str, Any], pins: Sequence[Tuple[float, float]]) -> None:
    """Raise the pins on a nest heightmap (y_up grid of :func:`pcbtestkit.jig.build_placement_jig`), in place."""
    H, nx, ny, res = g["H"], g["nx"], g["ny"], g["res"]
    top = max(max(r) for r in H)
    for px, py in pins:
        ci, cj = (px - g["ax0"]) / res, (g["ay1"] - py) / res
        r = PIN_D / 2.0 / res
        for j in range(int(cj - r) - 1, int(cj + r) + 2):
            for i in range(int(ci - r) - 1, int(ci + r) + 2):
                if 0 <= i < nx and 0 <= j < ny and math.hypot(i + 0.5 - ci, j + 0.5 - cj) <= r:
                    H[j][i] = top + int(round(PIN_H * Q))
    g["stencil_pins"] = [list(p) for p in pins]


def build(view, nest_g: Dict[str, Any], refs: Sequence[str], cfg: Dict[str, Any]) -> Dict[str, Any]:
    """The printed stencil's heightmap over the whole nest (every board of the batch), as used and as printed
    (flat face down on the board): {"H", "nx", "ny", "res", "openings", "thickness_mm", ...}."""
    a = (cfg or {}).get("assembly") or {}
    t_s = float(a.get("stencil_print_mm", 0.2) or 0.2)
    shrink = float(a.get("stencil_shrink_mm", 0.02) or 0.0)
    W, Hh = nest_g["nx"] * nest_g["res"], nest_g["ny"] * nest_g["res"]
    res = 0.05 if W * Hh <= 15000 else 0.1
    nx, ny = int(math.ceil(W / res)), int(math.ceil(Hh / res))
    ax0, ay1 = float(nest_g["ax0"]), float(nest_g["ay1"])
    ops = openings(view, refs)
    offs = nest_g.get("boards") or [(0.0, 0.0)]
    bb = view.board.outline_bbox()
    tq, fq = int(round(t_s * Q)), int(round((t_s + FRAME_T) * Q))
    H = [[fq] * nx for _ in range(ny)]
    for dx, dy in offs:                              # the thin sheet over every board, 3 mm beyond its outline
        i0 = max(0, int((bb.x0 - 3.0 + dx - ax0) / res))
        i1 = min(nx, int(math.ceil((bb.x1 + 3.0 + dx - ax0) / res)))
        j0 = max(0, int((ay1 - (bb.y1 + 3.0 + dy)) / res))
        j1 = min(ny, int(math.ceil((ay1 - (bb.y0 - 3.0 + dy)) / res)))
        for j in range(j0, j1):
            row = H[j]
            for i in range(i0, i1):
                row[i] = tq
    n_open = 0
    for dx, dy in offs:
        for o in ops:
            ext = max(o["w"], o["h"]) / 2.0 + res
            cx, cy = o["x"] + dx, o["y"] + dy
            for j in range(max(0, int((ay1 - cy - ext) / res)), min(ny, int((ay1 - cy + ext) / res) + 2)):
                y = ay1 - (j + 0.5) * res
                for i in range(max(0, int((cx - ext - ax0) / res)), min(nx, int((cx + ext - ax0) / res) + 2)):
                    if _inside(dict(o, x=cx, y=cy), ax0 + (i + 0.5) * res, y, shrink):
                        H[j][i] = 0
            n_open += 1
    for px, py in nest_g.get("stencil_pins") or pins_for(nest_g, view):   # holes over the nest's pins
        for dx, dy in offs:                          # the nest has the pins beside every board of the batch
            ci, cj = (px + dx - ax0) / res, (ay1 - py - dy) / res
            r = (PIN_D + 0.3) / 2.0 / res
            for j in range(int(cj - r) - 1, int(cj + r) + 2):
                for i in range(int(ci - r) - 1, int(ci + r) + 2):
                    if 0 <= i < nx and 0 <= j < ny and math.hypot(i + 0.5 - ci, j + 0.5 - cj) <= r:
                        H[j][i] = 0
    return {"H": H, "nx": nx, "ny": ny, "res": res, "openings": n_open, "pads": len(ops), "thickness_mm": t_s,
            "shrink_mm": shrink, "boards": len(offs), "ax0": ax0, "ay1": ay1}


def write(view, st: Dict[str, Any], ops: List[Dict[str, Any]], out_dir: str, name: str, side: str,
          board_path: str) -> Dict[str, Any]:
    """The stencil's STL, the openings as a 1:1 SVG and KiCad's paste layer as a Gerber (when kicad-cli is there)."""
    from .jig import heightmap_mesh, mesh_check, write_stl
    files = {}
    stl = os.path.join(out_dir, "%s-stencil-%s.stl" % (name, side))
    tris = heightmap_mesh(st["H"], st["nx"], st["ny"], st["res"])
    write_stl(stl, tris, "PCB TestKit paste stencil %s %s" % (name, side))
    files["stl"] = os.path.basename(stl)
    mesh = mesh_check(tris) if len(tris) < 600000 else {"triangles": len(tris)}
    bb = view.board.outline_bbox()
    svg = os.path.join(out_dir, "%s-paste-%s.svg" % (name, side))
    parts = []
    for o in ops:
        x, y = o["x"] - bb.x0 + 5.0, o["y"] - bb.y0 + 5.0
        parts.append("<rect x='%.4f' y='%.4f' width='%.4f' height='%.4f' rx='%.4f' transform='rotate(%.2f %.4f %.4f)'/>"
                     % (x - o["w"] / 2, y - o["h"] / 2, o["w"], o["h"], o["r"], -float(o["angle"] or 0.0), x, y))
    with open(svg, "w", encoding="utf-8") as fh:
        fh.write("<svg xmlns='http://www.w3.org/2000/svg' width='%.2fmm' height='%.2fmm' viewBox='0 0 %.2f %.2f'>"
                 "<rect x='5' y='5' width='%.2f' height='%.2f' fill='none' stroke='#999' stroke-width='0.1'/>"
                 "<g fill='black'>%s</g></svg>\n" % (bb.w + 10, bb.h + 10, bb.w + 10, bb.h + 10, bb.w, bb.h,
                                                     "".join(parts)))
    files["svg"] = os.path.basename(svg)
    gbr = _gerber(board_path, side, out_dir, name)
    if gbr:
        files["gerber"] = gbr
    return {"files": files, "mesh": mesh, "openings": st["openings"], "pads": st["pads"],
            "thickness_mm": st["thickness_mm"], "boards": st["boards"]}


def _gerber(board_path: str, side: str, out_dir: str, name: str) -> Optional[str]:
    """KiCad's own paste layer, to order a steel stencil (None without kicad-cli)."""
    import shutil
    import subprocess
    import tempfile
    from .kicad_cli import QUIET, find_kicad_cli
    cli = find_kicad_cli()
    if not cli or not board_path or not os.path.exists(board_path):
        return None
    lay = "F.Paste" if side == "top" else "B.Paste"
    tmp = tempfile.mkdtemp(prefix="pcbtk_paste_")
    try:
        r = subprocess.run([cli, "pcb", "export", "gerbers", "--layers", lay, "-o", tmp + os.sep, board_path],
                           capture_output=True, timeout=300, **QUIET)
        got = [f for f in os.listdir(tmp) if f.lower().endswith((".gbr", ".gtp", ".gbp"))]
        if r.returncode != 0 or not got:
            return None
        dst = "%s-paste-%s.gbr" % (name, side)
        shutil.copy2(os.path.join(tmp, got[0]), os.path.join(out_dir, dst))
        return dst
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
