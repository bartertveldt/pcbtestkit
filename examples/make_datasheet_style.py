#!/usr/bin/env python3
"""Writes examples/datasheet-style/: an example of your own look for the PDF datasheets (docs/DATASHEETS.md), used by
the tiny_tapeout example (tools/regen_examples.py). A fictional company, "Example Test Lab":

- ``datasheet-style.json``: the style (Times, a blue accent, the title on a band, headings with a line, a grid,
  a watermark, a letterhead, the logo, the header and footer texts, a closing notice);
- ``letterhead.pdf``: a two-page letterhead (a tall band on a datasheet's first page, a slim one on the others), made
  with PCB TestKit's own PDF writer, the way a company's letterhead PDF is used;
- ``logo.png``: a small logo with a transparent background.

The same bytes every time: python3 examples/make_datasheet_style.py [OUT_DIR]
"""
import json
import os
import struct
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbtestkit import pdfdoc as P  # noqa: E402

OUT = os.path.join(ROOT, "examples", "datasheet-style")
NAVY, BLUE = "#14365d", "#2f6fb2"

STYLE = {
    "schema": "pcbtestkit-datasheet-style/1",
    "_about": "An example of your own look for the PDF datasheets (docs/DATASHEETS.md): a fictional company.",
    "page": {"size": "A4", "margins_mm": [34, 18, 22, 18]},
    "fonts": {"body": "times"},
    "sizes": {"body": 9.5, "table": 8.5},
    "colors": {"accent": BLUE, "band": NAVY, "heading": NAVY, "title": NAVY, "link": BLUE, "stripe": "#f3f6fa"},
    "company": "Example Test Lab",
    "logo": {"file": "logo.png", "height_mm": 7, "position": "left"},
    "header": {"left": "", "center": "", "right": "{title}"},
    "footer": {"left": "{company} - {board}", "center": "{file}", "right": "Page {page} of {pages}"},
    "letterhead": {"file": "letterhead.pdf", "first_page": 1, "other_pages": 2},
    "watermark": {"text": "EXAMPLE", "opacity": 0.12},
    "title_block": {"style": "band", "label": "{company} - datasheet - {kind}"},
    "headings": {"style": "rule"},
    "tables": {"lines": "grid", "key_width": 0.32},
    "notice": "Made for {company} by {generator} from the board's own files. An example of a datasheet style: "
              "see docs/DATASHEETS.md.",
    "book": {"subtitle": "Datasheets - Example Test Lab"},
}


def letterhead(path: str) -> None:
    w, h = 595.28, 841.89
    d = P.Doc(title="Example Test Lab letterhead", creator="examples/make_datasheet_style.py")
    serif = d.font(P.load_font("times", bold=True))
    sans = d.font(P.load_font("helvetica"))
    for band in (74.0, 26.0):
        pg = d.page(w, h)
        pg.rect(0, 0, w, band, fill=NAVY)
        pg.rect(0, band, w, 3.0, fill=BLUE)
        if band > 40:
            pg.text(51, 44, "Example Test Lab", serif, 22, "#ffffff")
            pg.text(51, 62, "Production test and assembly tooling", sans, 9, "#c9d6e6")
        else:
            pg.text(51, 17, "Example Test Lab", serif, 11, "#ffffff")
        pg.rect(0, h - 4.0, w, 4.0, fill=BLUE)
        pg.text(51, h - 14, "Example Test Lab - 1 Example Street - 1234 AB Example Town - an example, not a real "
                            "company", sans, 6.5, "#59636e")
    d.save(path)


def logo(path: str, size: int = 96) -> None:
    """A rounded square with four test points: RGBA, transparent around it."""
    rows = []
    r = size * 0.22
    for y in range(size):
        row = bytearray()
        for x in range(size):
            cx, cy = min(max(x + 0.5, r), size - r), min(max(y + 0.5, r), size - r)
            inside = (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r
            dot = any((x - px) ** 2 + (y - py) ** 2 <= (size * 0.09) ** 2
                      for px in (size * 0.32, size * 0.68) for py in (size * 0.32, size * 0.68))
            if not inside:
                row += bytes((0, 0, 0, 0))
            elif dot:
                row += bytes((0xe8, 0xb0, 0x4a, 255))
            else:
                row += bytes((0x14, 0x36, 0x5d, 255))
        rows.append(bytes(row))
    raw = b"".join(b"\x00" + row for row in rows)

    def chunk(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) +
                 chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main(out: str = OUT) -> str:
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "datasheet-style.json"), "w", encoding="utf-8") as fh:
        json.dump(STYLE, fh, indent=2)
        fh.write("\n")
    letterhead(os.path.join(out, "letterhead.pdf"))
    logo(os.path.join(out, "logo.png"))
    return out


if __name__ == "__main__":
    print("wrote", main(sys.argv[1] if len(sys.argv) > 1 else OUT))
