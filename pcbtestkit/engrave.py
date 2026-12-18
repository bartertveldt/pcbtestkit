"""Engraving on the jigs (A3): the board's name, revision and the jig's role (H = holding, P = placement, N = paste
nest; "-B" for the bottom side's set), batch slot numbers, and pin-1 or polarity marks beside the holding jig's
pockets, recessed ``jig.engrave_mm`` (0.3 mm) into the frame so jigs of different boards are not mixed up on the
shelf. The lettering is the same vector font as the PCB TestKit mark (:mod:`pcbtestkit.badge`), drawn onto the jig's
grid and cut where the frame is flat (never into a pocket, a stop, the lip or a pin); the text reads normally on the
printed jig seen from above. With E5's ``label`` need and a contrasting material
on hand the letters are filled in that material."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

Q = 100
_FONT = {
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110", "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "01110 00100 00100 00100 00100 00100 01110", "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 10001 11001 10101 10011 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 10101 01010", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 01010 00100 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00010 00100 01000 11111", "3": "11111 00010 00100 00010 00001 10001 01110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    "-": "00000 00000 00000 11111 00000 00000 00000", "+": "00000 00100 00100 11111 00100 00100 00000",
    ".": "00000 00000 00000 00000 00000 01100 01100", "_": "00000 00000 00000 00000 00000 00000 11111",
    "/": "00001 00010 00010 00100 01000 01000 10000", " ": "00000 00000 00000 00000 00000 00000 00000",
    "*": "00000 01110 11111 11111 11111 01110 00000",
}


def clean(text: str) -> str:
    return re.sub(r"[^A-Z0-9+\-./_ *]", "-", text.upper())


def bitmap(text: str) -> List[List[int]]:
    """Rows (top first) of 0/1 pixels, one pixel column between characters."""
    rows = [[] for _ in range(7)]
    for k, ch in enumerate(clean(text)):
        g = _FONT.get(ch, _FONT["-"]).split()
        for r in range(7):
            rows[r] += [int(c) for c in g[r]] + ([0] if k < len(text) - 1 else [])
    return rows


def label_text(design: Any, role: str, side: str = "top") -> str:
    """"SAMPLE_SENSOR R1.0 H" (and "-B" for a bottom-side set), at most 24 characters."""
    b = design.board
    name = clean(b.name)[:14]
    rev = clean(str(b.title_block.get("rev") or ""))[:4]
    s = "%s%s %s%s" % (name, (" R" + rev) if rev else "", role, "-B" if side == "bottom" else "")
    return s[:24]


def _sat(H: List[List[int]], nx: int, ny: int, level: int) -> List[List[int]]:
    """Summed-area table of the cells NOT at ``level`` (a rectangle is flat when its sum is 0)."""
    T = [[0] * (nx + 1) for _ in range(ny + 1)]
    for j in range(ny):
        row, acc, Tj, Tn = H[j], 0, T[j], T[j + 1]
        for i in range(nx):
            acc += row[i] != level
            Tn[i + 1] = Tj[i + 1] + acc
    return T


def _flat(T, i0: int, j0: int, i1: int, j1: int) -> bool:
    return T[j1][i1] - T[j0][i1] - T[j1][i0] + T[j0][i0] == 0


def stamp(H: List[List[int]], nx: int, ny: int, res: float, text: str, height_mm: float, depth_q: int,
          levels: Optional[Sequence[int]] = None, avoid: Optional[Tuple[int, int, int, int]] = None,
          within: Optional[Tuple[int, int, int, int]] = None) -> Optional[Dict[str, Any]]:
    """Cut ``text`` into the heightmap where every pixel (and a margin) lands on flat frame at one of ``levels``
    (default: the highest level), outside ``avoid`` (i0, j0, i1, j1: the board's cells). Positions near the grid's
    edge come first (a label sits along an edge). Returns where it went, or None when it fits nowhere."""
    from . import badge as BG
    unit = height_mm / 10.0
    sw = max(BG.STROKE, 0.5 / unit)                  # strokes 0.5 mm or wider: narrower grooves close up
    lines, bw, bh = BG.strokes((clean(text),), sw, frame=False)
    pix = BG._raster(lines, unit, 0.0, 0.0, sw * unit, res)
    w = max([ci for ci, _ in pix] or [0]) + 1
    h = max([cj for _, cj in pix] or [0]) + 1
    px = max(1, int(round(1.0 / res)))               # the search steps 1 mm
    m = 2
    for level in (levels or [max(max(r) for r in H)]):
        T = _sat(H, nx, ny, level)
        best = None
        cands = []
        wi0, wj0, wi1, wj1 = within or (0, 0, nx, ny)
        for j in range(max(m, wj0 + m), min(ny, wj1) - h - m, max(1, px)):
            for i in range(max(m, wi0 + m), min(nx, wi1) - w - m, max(1, px)):
                if avoid and not (i + w < avoid[0] or i > avoid[2] or j + h < avoid[1] or j > avoid[3]):
                    continue
                edge = min(i - wi0, j - wj0, wi1 - (i + w), wj1 - (j + h))
                cands.append((edge, j, i))
        for _e, j, i in sorted(cands):
            if _flat(T, i - m, j - m, i + w + m, j + h + m):
                best = (i, j)
                break
        if best is None:
            continue
        i, j = best
        cut = 0
        for ci, cj in pix:                                # the letters' tops at the larger Y: read from above
            if 0 <= i + ci < nx and 0 <= j + cj < ny:
                H[j + cj][i + ci] = level - depth_q
                cut += 1
        return {"text": text, "at_cells": [i, j], "size_mm": [round(w * res, 2), round(h * res, 2)], "cells": cut,
                "level_mm": round(level / float(Q), 2)}
    return None


def marks(design: Any, held: Sequence[Any], H: List[List[int]], nx: int, ny: int, res: float, ox: float, oy: float,
          S: int, depth_q: int, owner: Dict[int, int], owners: List[Tuple[str, str]]) -> List[Dict[str, Any]]:
    """A polarity or pin-1 mark beside each held polarised part, IC and connector: "+" by a capacitor's pin 1, "K" by
    a diode's (KiCad's pin 1 is the cathode), a dot by pin 1 of anything else; cut into the support plane (S) next to
    its pocket, where the board's face rests (never into a pocket)."""
    from . import classify as C
    out = []
    for fp in held:
        pin1 = next((p for p in fp.pads if str(p.number) in ("1", "A", "+")), None)
        if pin1 is None:
            continue
        if C.is_capacitor(fp) and C.is_polarized(fp):
            sym = "+"
        elif C.is_diode(fp):
            sym = "K"
        elif C.is_ic(fp) or C.is_connector(fp):
            sym = "*"
        else:
            continue
        bm = bitmap(sym)
        px = max(1, int(round(2.2 / 7.0 / res)))
        w, h = len(bm[0]) * px, 7 * px
        ci, cj = int((pin1.x - ox) / res), int((pin1.y - oy) / res)
        # from the middle of its pads towards pin 1 (a footprint's origin is often pin 1 itself)
        mx = sum(p.x for p in fp.pads) / len(fp.pads)
        my = sum(p.y for p in fp.pads) / len(fp.pads)
        dx, dy = (pin1.x - mx) / res, (pin1.y - my) / res
        if abs(dx) + abs(dy) < 1e-6:
            dx, dy = 1.0, 0.0
        n = max(1e-6, (dx * dx + dy * dy) ** 0.5)
        placed = None
        ux, uy = dx / n, dy / n
        # walk outward from pin 1 until the support plane is flat: away from the part first, then turning
        for ax, ay in ((ux, uy), (uy, -ux), (-uy, ux), ((ux + uy) * 0.7, (uy - ux) * 0.7),
                       ((ux - uy) * 0.7, (uy + ux) * 0.7), (-ux, -uy)):
            for k in range(2, 60):
                i = int(ci + ax * k) - w // 2
                j = int(cj + ay * k) - h // 2
                if i < 1 or j < 1 or i + w >= nx - 1 or j + h >= ny - 1:
                    break
                if all(H[jj][ii] == S for jj in range(j - 1, j + h + 1) for ii in range(i - 1, i + w + 1)):
                    placed = (i, j)
                    break
            if placed:
                break
        if placed is None:
            continue
        i, j = placed
        for r, bits in enumerate(bm):
            for c, on in enumerate(bits):
                if on:
                    for dj in range(px):
                        for di in range(px):
                            H[j + (6 - r) * px + dj][i + c * px + di] = S - depth_q
        out.append({"ref": fp.ref, "mark": sym})
    return out
