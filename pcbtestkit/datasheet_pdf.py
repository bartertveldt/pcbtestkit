"""PDF datasheets in your own style (A9): every datasheet as ``datasheets/<file>.pdf`` and all of them in one book,
``datasheets/<board>-datasheets.pdf`` (cover, contents with links, a bookmark per datasheet).

The look comes from a style file (JSON) you give: page size and margins, fonts (the standard ones or your own
TrueType files), sizes, colours, your logo and company name, the header and footer texts (with placeholders), a
letterhead (a page of your own PDF, or an image, under every page), a watermark, the title block, how headings and
tables look, which sections are shown and in what order, the book's cover and contents. What you leave out keeps
its default (:data:`DEFAULT_STYLE`); ``python3 -m pcbtestkit datasheet-style init`` writes a starter file with every
key and what it does, ``datasheet-style render`` re-renders the PDFs of an output folder in seconds.

Where the style comes from (the first found): ``datasheets.style`` in pcbtestkit.json (relative to the project),
``datasheet-style.json`` next to the board, the style remembered for every project (``datasheet-style use``,
~/.pcbtestkit/settings.json), the default. Files the style names (logo, letterhead, fonts) are relative to the style
file. A style never stops a run: what is wrong in it is reported and its default used.
"""
from __future__ import annotations

import copy
import fnmatch
import json
import math
import os
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import pdfdoc as P

STYLE_FILE = "datasheet-style.json"
STYLE_SCHEMA = "pcbtestkit-datasheet-style/1"

DEFAULT_STYLE: Dict[str, Any] = {
    "page": {"size": "A4", "orientation": "portrait", "margins_mm": [16, 16, 14, 16]},
    "fonts": {"body": "helvetica", "bold": "", "mono": "courier"},
    "sizes": {"body": 9.0, "small": 7.5, "table": 8.0, "heading": 11.5, "title": 19.0},
    "line_height": 1.32,
    "colors": {"text": "#15171b", "muted": "#5d6470", "accent": "#14845a", "rule": "#d3d8df", "heading": "#15171b",
               "key": "#5d6470", "title": "#15171b", "table_head_bg": "#eef1f4", "table_head_text": "#15171b",
               "stripe": "#f7f8fa", "band": "#14845a", "band_text": "#ffffff", "link": "#14845a"},
    "company": "",
    "logo": {"file": "", "height_mm": 9.0, "position": "right"},
    "header": {"left": "{company}", "center": "", "right": "{board} - datasheets", "rule": True},
    "footer": {"left": "{title}", "center": "", "right": "Page {page} of {pages}", "rule": True},
    "letterhead": {"file": "", "first_page": 1, "other_pages": 1, "fit": "keep"},
    "watermark": {"text": "", "color": "#9aa3ae", "opacity": 0.18, "size": 64.0, "angle": 45.0},
    "title_block": {"style": "rule", "label": "Datasheet - {kind}", "summary": True, "files": True},
    "headings": {"style": "bar", "uppercase": False},
    "tables": {"stripes": True, "lines": "rows", "key_width": 0.36, "padding_mm": 1.1},
    "image": {"show": True, "max_height_mm": 80.0},
    "sections": {"hide": [], "order": [], "page_break_before": [], "files": True},
    "notice": "",
    "book": {"enabled": True, "cover": True, "cover_image": True, "contents": True, "title": "{board}",
             "subtitle": "Datasheets",
             "text": "A datasheet for every board and printed part of the production test kit: what it is, its "
                     "specifications, how it is made and checked."},
}

# what every key does (the starter file carries it as "_help")
HELP: Dict[str, str] = {
    "page.size": "A4, A3, A5, Letter, Legal, Tabloid, or [width_mm, height_mm]",
    "page.orientation": "portrait | landscape",
    "page.margins_mm": "[top, right, bottom, left] (or one number for all); the header and footer sit inside them",
    "fonts.body": "helvetica | times | courier (built into every PDF reader), or the path of a TrueType .ttf file "
                  "(embedded, only the characters used)",
    "fonts.bold": "headings, keys and titles: '' = the bold of the body font (a .ttf body gets a drawn bold), or a "
                  "font as above",
    "fonts.mono": "file names and commands: courier or a .ttf",
    "sizes": "font sizes in points: body text, small (header, footer, notes), table, heading, title",
    "line_height": "line spacing as a multiple of the font size",
    "colors": "'#rrggbb'; '' = none (e.g. no stripes, no band). text, muted, accent (label, heading bar, rule under "
              "the title), rule (table lines), heading, key (the left column of key/value tables), title, "
              "table_head_bg/_text, stripe, band/band_text (the title band and band headings), link",
    "company": "your company name: {company} in the header, footer and on the cover",
    "logo.file": "PNG or JPEG (transparency kept); in the header of every page and on the cover",
    "logo.position": "left | right (of the header)",
    "header": "left / center / right texts; placeholders {company} {board} {revision} {title} {kind} {file} "
              "{generator} {version} {page} {pages}; rule: a line under it",
    "footer": "as the header",
    "letterhead.file": "your letterhead under every page: a PDF (its page first_page on a datasheet's first page, "
                       "other_pages on the others; 0 = none there) or a PNG / JPEG; set the margins to its free area",
    "letterhead.fit": "keep (its proportions, centred) | page (stretched to the page: for a letterhead made for "
                      "another paper size)",
    "watermark": "a large rotated text over every page (e.g. DRAFT, CONFIDENTIAL): text, color, opacity (0-1), size, "
                 "angle",
    "title_block.style": "rule (the title, a line in the accent colour) | band (the title on a coloured band) | plain",
    "title_block.label": "the small line above the title ({kind}: KiCad project, printed part, ...)",
    "headings.style": "bar (an accent bar before the heading) | rule (a line under it) | band (on a band) | plain",
    "tables.lines": "rows (a line under every row) | grid (every cell boxed) | none",
    "tables.key_width": "the left column of key/value tables as a fraction of the width",
    "image.show": "the part's or board's picture under the title",
    "sections.hide": "section titles to leave out; wildcards allowed, e.g. [\"Life and care\", \"Bill of materials*\"]",
    "sections.order": "section titles to put first, in this order (the others follow as they come)",
    "sections.page_break_before": "section titles that start on a new page",
    "sections.files": "the list of the item's files at the end",
    "notice": "a closing line on every datasheet (a disclaimer, your address, ...)",
    "book": "the one PDF with every datasheet: enabled, cover, cover_image (the board's 3D picture on the cover), "
            "contents (with links), title, subtitle, text (on the cover)",
}

KIND_LABEL = {"pcb": "KiCad project", "printed": "printed part", "stencil": "paste stencil", "bed": "printer bed"}
KIND_GROUP = [("pcb", "KiCad projects"), ("printed", "Printed parts"), ("stencil", "Paste stencils"),
              ("bed", "Printer beds")]
ENUMS = {"page.orientation": ("portrait", "landscape"), "logo.position": ("left", "right"),
         "letterhead.fit": ("keep", "page"),
         "title_block.style": ("rule", "band", "plain"), "headings.style": ("bar", "rule", "band", "plain"),
         "tables.lines": ("rows", "grid", "none")}
COVER_IMAGES = ("dut_iso.png", "dut_top.png", "station.png")
FILE_KEYS = ("logo.file", "letterhead.file", "fonts.body", "fonts.bold", "fonts.mono")


# --------------------------------------------------------------------------------------------------------------- #
# the style
# --------------------------------------------------------------------------------------------------------------- #
def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _merge(over: Dict[str, Any], base: Dict[str, Any], path: str, warns: List[str]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if str(k).startswith("_") or k == "schema":
            continue
        key = path + k
        if k not in base:
            warns.append("style: unknown key %s (ignored)" % key)
            continue
        b = base[k]
        if isinstance(b, dict):
            if isinstance(v, dict):
                out[k] = _merge(v, b, key + ".", warns)
            else:
                warns.append("style: %s must be an object" % key)
        elif key == "page.size":
            if isinstance(v, str) and v.upper() in P.PAGE_SIZES_MM:
                out[k] = v
            elif isinstance(v, list) and len(v) == 2 and all(_is_num(x) and 50 <= x <= 2000 for x in v):
                out[k] = [float(x) for x in v]
            else:
                warns.append("style: page.size %r: use A4, A3, A5, Letter, Legal, Tabloid or [w_mm, h_mm]" % (v,))
        elif key == "page.margins_mm":
            vals = [v] if _is_num(v) else v if isinstance(v, list) else None
            if vals and all(_is_num(x) and 0 <= x <= 120 for x in vals) and len(vals) in (1, 2, 4):
                out[k] = [float(x) for x in (vals * 4 if len(vals) == 1 else vals * 2 if len(vals) == 2 else vals)]
            else:
                warns.append("style: page.margins_mm must be a number or [top, right, bottom, left] (0-120)")
        elif isinstance(b, list):
            if isinstance(v, list) and all(isinstance(x, str) for x in v):
                out[k] = list(v)
            elif isinstance(v, str):
                out[k] = [v]
            else:
                warns.append("style: %s must be a list of texts" % key)
        elif isinstance(b, bool):
            if isinstance(v, bool):
                out[k] = v
            else:
                warns.append("style: %s must be true or false" % key)
        elif _is_num(b):
            if not _is_num(v):
                warns.append("style: %s must be a number" % key)
            elif key.startswith("sizes.") and not 3 <= v <= 72:
                warns.append("style: %s %s pt is outside 3-72" % (key, v))
            elif key == "line_height" and not 0.9 <= v <= 3:
                warns.append("style: line_height %s is outside 0.9-3" % v)
            elif key == "tables.key_width" and not 0.1 <= v <= 0.8:
                warns.append("style: tables.key_width %s is outside 0.1-0.8" % v)
            elif key == "watermark.opacity" and not 0 <= v <= 1:
                warns.append("style: watermark.opacity %s is outside 0-1" % v)
            elif key in ("letterhead.first_page", "letterhead.other_pages") and (v < 0 or v != int(v)):
                warns.append("style: %s must be a page number (0 = none)" % key)
            elif v < 0 and key != "watermark.angle":
                warns.append("style: %s must not be negative" % key)
            else:
                out[k] = int(v) if key.startswith("letterhead.") else float(v)
        elif isinstance(b, str):
            if not isinstance(v, str):
                warns.append("style: %s must be a text" % key)
            elif key.startswith("colors.") or key == "watermark.color":
                if P.is_color(v):
                    out[k] = v
                else:
                    warns.append("style: %s %r is not a colour ('#rrggbb' or '')" % (key, v))
            elif key in ENUMS and v.lower() not in ENUMS[key]:
                warns.append("style: %s %r: one of %s" % (key, v, ", ".join(ENUMS[key])))
            else:
                out[k] = v.lower() if key in ENUMS else v
    return out


def _get(d: Dict[str, Any], dotted: str) -> Any:
    for p in dotted.split("."):
        d = d.get(p) if isinstance(d, dict) else None
    return d


def _set(d: Dict[str, Any], dotted: str, v: Any) -> None:
    ps = dotted.split(".")
    for p in ps[:-1]:
        d = d[p]
    d[ps[-1]] = v


def load_style(path: str = "", data: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], List[str]]:
    """The style of a file (or ``data``) over the default, its file names made absolute; and what was wrong in it."""
    warns: List[str] = []
    over: Dict[str, Any] = {}
    base_dir = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
    if data is not None:
        over = data
    elif path:
        try:
            with open(path, encoding="utf-8") as fh:
                over = json.load(fh)
            if not isinstance(over, dict):
                raise ValueError("the file must hold one JSON object")
        except (OSError, ValueError) as e:
            warns.append("style %s not used: %s" % (os.path.basename(path), e))
            over = {}
    st = _merge(over, DEFAULT_STYLE, "", warns)
    for k in FILE_KEYS:
        v = _get(st, k)
        if not v or (k.startswith("fonts.") and (str(v).lower() in P.STD_FAMILIES or v in P._METRICS)):
            continue
        fp = os.path.expanduser(str(v))
        fp = fp if os.path.isabs(fp) else os.path.join(base_dir, fp)
        if not os.path.isfile(fp):
            warns.append("style: %s %s not found" % (k, v))
            _set(st, k, _get(DEFAULT_STYLE, k))
            continue
        _set(st, k, fp)
    st["_source"] = os.path.abspath(path) if path else ""
    return st, warns


def find_style(cfg: Dict[str, Any], project_dir: str) -> Tuple[str, str]:
    """(style file, where it was set): pcbtestkit.json, next to the board, every project, or ('', 'default')."""
    p = str((cfg.get("datasheets") or {}).get("style") or "").strip()
    if p:
        fp = os.path.expanduser(p)
        return (fp if os.path.isabs(fp) else os.path.join(project_dir or "", fp)), "pcbtestkit.json"
    here = os.path.join(project_dir or "", STYLE_FILE)
    if project_dir and os.path.isfile(here):
        return here, "next to the board"
    from . import settings as S
    g = str(S.load().get("datasheet_style") or "")
    if g:
        return g, "every project (settings)"
    return "", "default"


def starter_style() -> Dict[str, Any]:
    """The style file ``datasheet-style init`` writes: every key with its default, and what it does."""
    st = copy.deepcopy(DEFAULT_STYLE)
    return dict({"schema": STYLE_SCHEMA, "_help": HELP}, **st)


# --------------------------------------------------------------------------------------------------------------- #
# laying it out
# --------------------------------------------------------------------------------------------------------------- #
_PH = re.compile(r"\{(company|board|revision|title|kind|file|generator|version|page|pages)\}")


def wrap(text: Any, font: Any, size: float, width: float) -> List[str]:
    """Lines of at most ``width`` points (very long words are broken, after / _ - . where possible)."""
    out: List[str] = []
    sp = font.width(" ", size)
    for para in str(text if text is not None else "").split("\n"):
        words = para.split()
        if not words:
            out.append("")
            continue
        line, lw = "", 0.0
        for wd in words:
            ww = font.width(wd, size)
            if line and lw + sp + ww <= width:
                line, lw = line + " " + wd, lw + sp + ww
                continue
            if line:
                out.append(line)
            while ww > width and len(wd) > 1:
                cut = _fit(wd, font, size, width)
                out.append(wd[:cut])
                wd = wd[cut:]
                ww = font.width(wd, size)
            line, lw = wd, ww
        out.append(line)
    return out


def _fit(word: str, font: Any, size: float, width: float) -> int:
    lo, hi = 1, len(word)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.width(word[:mid], size) <= width:
            lo = mid
        else:
            hi = mid - 1
    for k in range(lo, max(1, lo - 14), -1):
        if word[k - 1] in "/_-.,;:=+":
            return k
    return max(1, lo)


def _ellipsis(s: str, font: Any, size: float, width: float) -> str:
    if font.width(s, size) <= width:
        return s
    while s and font.width(s + "...", size) > width:
        s = s[:-1]
    return s + "..." if s else ""


_NUMERIC = re.compile(r"^[-+]?\d[\d.,]*(\s?[A-Za-z%\xb0\xb5]{0,4}\d?)?$")


class Sheet:
    """Datasheets laid out on the pages of one PDF document in a style."""

    def __init__(self, style: Dict[str, Any], meta: Dict[str, str], warns: List[str]):
        self.st, self.meta, self.warns = style, dict(meta), warns
        st = style
        self.doc = P.Doc(title=meta.get("doc_title", ""), author=st.get("company") or "",
                         subject=meta.get("subject", ""), creator=meta.get("generator", "PCB TestKit"))
        size = st["page"]["size"]
        w, h = (P.PAGE_SIZES_MM[size.upper()] if isinstance(size, str) else size)
        if (st["page"]["orientation"] == "landscape") != (w > h):
            w, h = h, w
        self.pw, self.ph = w * P.MM, h * P.MM
        mt, mr, mb, ml = [m * P.MM for m in st["page"]["margins_mm"]]
        if ml + mr > self.pw * 0.7 or mt + mb > self.ph * 0.7:
            warns.append("style: the margins leave too little of the page; default margins used")
            mt, mr, mb, ml = [m * P.MM for m in DEFAULT_STYLE["page"]["margins_mm"]]
        self.mt, self.mr, self.mb, self.ml = mt, mr, mb, ml
        self.fb = self._font(st["fonts"]["body"], False)
        bold = st["fonts"]["bold"]
        if bold:
            self.fB = self._font(bold, True)
        elif getattr(self.fb.font, "std", False):
            fam = next((v for v in P.STD_FAMILIES.values() if v[0] == self.fb.font.base), ("Helvetica",
                                                                                            "Helvetica-Bold"))
            self.fB = self.doc.font(P.StdFont(fam[1]))
        else:
            self.fB = self.doc.font(self.fb.font, fake_bold=True)
        self.fm = self._font(st["fonts"]["mono"], False)
        sz = st["sizes"]
        self.s_body, self.s_small, self.s_table = sz["body"], sz["small"], sz["table"]
        self.s_head, self.s_title = sz["heading"], sz["title"]
        self.lhf = st["line_height"]
        self.col = st["colors"]
        self.logo = None
        lf = st["logo"]["file"]
        if lf:
            try:
                self.logo = self.doc.image(lf)
            except (OSError, ValueError) as e:
                warns.append("style: logo not used: %s" % e)
        self.logo_h = st["logo"]["height_mm"] * P.MM if self.logo else 0.0
        hd, ft = st["header"], st["footer"]
        self.has_head = bool(self.logo or any(hd.get(k) for k in ("left", "center", "right")))
        self.has_foot = bool(any(ft.get(k) for k in ("left", "center", "right")))
        band = self.s_small * 1.3
        self.head_h = max(self.logo_h, band) if self.has_head else 0.0
        self.foot_h = band if self.has_foot else 0.0
        gap = 4.0 * P.MM
        self.top = self.mt + (self.head_h + gap if self.has_head else 0.0)
        self.bottom = self.ph - self.mb - (self.foot_h + gap if self.has_foot else 0.0)
        self.x0, self.x1 = self.ml, self.pw - self.mr
        self.width = self.x1 - self.x0
        self.page: Optional[P.Page] = None
        self.y = 0.0
        self.ctx: Dict[str, str] = {}
        self.page_ctx: List[Dict[str, Any]] = []
        self.no_chrome: set = set()
        self._letterhead_ok = True

    # ----------------------------------------------------------------------------------------------------------- #
    def _font(self, spec: str, bold: bool) -> P.DocFont:
        try:
            return self.doc.font(P.load_font(spec or "helvetica", bold))
        except (OSError, ValueError, KeyError) as e:
            self.warns.append("style: font %s not used (%s); Helvetica instead" % (os.path.basename(str(spec)), e))
            return self.doc.font(P.load_font("helvetica", bold))

    def fmt(self, tmpl: str, page: int = 0, pages: int = 0, ctx: Optional[Dict[str, str]] = None) -> str:
        vals = dict(self.meta, **(ctx if ctx is not None else self.ctx))
        vals.update(page=str(page or ""), pages=str(pages or ""), company=self.st.get("company") or "")
        return _PH.sub(lambda m: str(vals.get(m.group(1), "")), str(tmpl or "")).strip()

    def lh(self, size: float) -> float:
        return size * self.lhf

    def baseline(self, top: float, size: float, font: P.DocFont) -> float:
        lh = self.lh(size)
        return top + (lh + size * (font.ascent + font.descent) / 1000.0) / 2.0

    # ----------------------------------------------------------------------------------------------------------- #
    def new_page(self, first: bool = False, chrome: bool = True) -> P.Page:
        self.page = self.doc.page(self.pw, self.ph)
        idx = len(self.doc.pages) - 1
        self.page_ctx.append(dict(self.ctx, _first=first))
        if not chrome:
            self.no_chrome.add(idx)
        self._letterhead(first)
        self.y = self.top
        return self.page

    def _letterhead(self, first: bool) -> None:
        lh = self.st["letterhead"]
        f = lh["file"]
        if not f or not self._letterhead_ok or self.page is None:
            return
        n = lh["first_page"] if first else lh["other_pages"]
        if n <= 0:
            return
        try:
            if f.lower().endswith(".pdf"):
                key, bbox = self.doc.pdf_page(f, n - 1)
                bw, bh = bbox[2] - bbox[0], bbox[3] - bbox[1]
            else:
                key, bw, bh = self.doc.image(f)
            if lh["fit"] == "page":
                x, y, w, h = 0.0, 0.0, self.pw, self.ph
            else:
                s = min(self.pw / bw, self.ph / bh)
                x, y, w, h = (self.pw - bw * s) / 2.0, (self.ph - bh * s) / 2.0, bw * s, bh * s
            if f.lower().endswith(".pdf"):
                self.page.form(key, bbox, x, y, w, h)
            else:
                self.page.image(key, x, y, w, h)
        except Exception as e:  # noqa: BLE001 - a letterhead that cannot be read leaves the page plain
            self._letterhead_ok = False
            self.warns.append("style: letterhead %s not used: %s" % (os.path.basename(f), e))

    def at_top(self) -> bool:
        return self.y <= self.top + 0.5

    def need(self, h: float) -> None:
        if self.page is None or (self.y + h > self.bottom and not self.at_top()):
            self.new_page()

    # ----------------------------------------------------------------------------------------------------------- #
    def lines(self, lines: Sequence[str], font: P.DocFont, size: float, color: Any, x: float = 0.0,
              align: str = "left", width: float = 0.0) -> None:
        lh = self.lh(size)
        x = x or self.x0
        width = width or (self.x1 - x)
        for ln in lines:
            self.need(lh)
            tx = x
            if align == "right":
                tx = x + width - font.width(ln, size)
            elif align == "center":
                tx = x + (width - font.width(ln, size)) / 2.0
            self.page.text(tx, self.baseline(self.y, size, font), ln, font, size, color)
            self.y += lh

    def para(self, text: str, font: Optional[P.DocFont] = None, size: float = 0.0, color: Any = None,
             indent: float = 0.0, after: float = 2.0) -> None:
        font, size = font or self.fb, size or self.s_body
        x = self.x0 + indent
        self.lines(wrap(text, font, size, self.x1 - x), font, size, color or self.col["text"], x=x)
        self.y += after * P.MM

    def heading(self, title: str) -> None:
        hs = self.st["headings"]
        t = title.upper() if hs["uppercase"] else title
        size = self.s_head
        style = hs["style"]
        pad = 1.6 * P.MM if style == "band" else 0.0
        lines = wrap(t, self.fB, size, self.width - (6.0 if style == "bar" else 0.0) - 2 * pad)
        h = len(lines) * self.lh(size) + 2 * pad
        if not self.at_top():
            self.y += 4.5 * P.MM
        self.need(h + min(14 * P.MM, (self.bottom - self.top) * 0.25))
        y0 = self.y
        if style == "band":
            self.page.rect(self.x0, y0, self.width, h, fill=self.col["table_head_bg"])
        elif style == "bar":
            self.page.rect(self.x0, y0 + self.lh(size) * 0.15, 2.4, h - self.lh(size) * 0.3, fill=self.col["accent"])
        self.y += pad
        self.lines(lines, self.fB, size, self.col["heading"], x=self.x0 + (6.0 if style == "bar" else pad))
        self.y += pad
        if style == "rule":
            self.page.line(self.x0, self.y + 0.8, self.x1, self.y + 0.8, self.col["rule"], 0.7)
            self.y += 1.6
        self.y += 2.2 * P.MM

    # ----------------------------------------------------------------------------------------------------------- #
    def _row(self, cells: Sequence[List[str]], xs: Sequence[float], ws: Sequence[float], fonts: Sequence[P.DocFont],
             colors: Sequence[Any], aligns: Sequence[str], size: float, fill: Any, pad: float,
             on_new_page: Optional[Callable[[], None]] = None) -> None:
        """One table row; a row taller than what is left goes to the next page (split if it is taller than one)."""
        lh = self.lh(size)
        left = [list(c) or [""] for c in cells]
        while True:
            n = max(len(c) for c in left)
            room = int((self.bottom - self.y - 2 * pad) // lh)
            if n > room and not self.at_top() and (n <= int((self.bottom - self.top - 2 * pad) // lh) or room < 2):
                self.new_page()
                if on_new_page:
                    on_new_page()
                continue
            take = min(n, max(1, room))
            h = take * lh + 2 * pad
            if fill:
                self.page.rect(xs[0], self.y, sum(ws), h, fill=fill)
            for c, x, w, f, col, al in zip(left, xs, ws, fonts, colors, aligns):
                for k, ln in enumerate(c[:take]):
                    tx = x + pad
                    if al == "right":
                        tx = x + w - pad - f.width(ln, size)
                    self.page.text(tx, self.baseline(self.y + pad + k * lh, size, f), ln, f, size, col)
            lines = self.st["tables"]["lines"]
            if lines in ("rows", "grid"):
                self.page.line(xs[0], self.y + h, xs[0] + sum(ws), self.y + h, self.col["rule"], 0.4)
            if lines == "grid":
                for x in list(xs) + [xs[0] + sum(ws)]:
                    self.page.line(x, self.y, x, self.y + h, self.col["rule"], 0.4)
                self.page.line(xs[0], self.y, xs[0] + sum(ws), self.y, self.col["rule"], 0.4)
            self.y += h
            left = [c[take:] for c in left]
            if not any(left):
                return
            self.new_page()
            if on_new_page:
                on_new_page()

    def kv(self, rows: Sequence[Sequence[Any]]) -> None:
        ts = self.st["tables"]
        size, pad = self.s_table, ts["padding_mm"] * P.MM
        kw = self.width * ts["key_width"]
        ws = [kw, self.width - kw]
        xs = [self.x0, self.x0 + kw]
        for i, r in enumerate(rows):
            k, v = (list(r) + ["", ""])[:2]
            cells = [wrap(k, self.fb, size, ws[0] - 2 * pad), wrap(v, self.fb, size, ws[1] - 2 * pad)]
            fill = self.col["stripe"] if ts["stripes"] and i % 2 == 0 else None
            self._row(cells, xs, ws, [self.fb, self.fb], [self.col["key"], self.col["text"]], ["left", "left"], size,
                      fill, pad)
        self.y += 2.0 * P.MM

    def table(self, head: Sequence[Any], rows: Sequence[Sequence[Any]]) -> None:
        ts = self.st["tables"]
        size, pad = self.s_table, ts["padding_mm"] * P.MM
        n = max([len(head)] + [len(r) for r in rows])
        head = [str(h) for h in head] + [""] * (n - len(head))
        rows = [[str(c if c is not None else "") for c in r] + [""] * (n - len(r)) for r in rows]
        nat, mn = [], []
        for c in range(n):
            col = [r[c] for r in rows]
            nat.append(max([self.fB.width(head[c], size)] + [self.fb.width(x, size) for x in col]) + 2 * pad)
            longest = max([self.fB.width(w, size) for w in head[c].split()] +
                          [self.fb.width(w, size) for x in col for w in x.split()] + [0.0])
            mn.append(min(longest + 2 * pad, self.width * 0.34))
        if sum(nat) <= self.width:
            ws = [w + (self.width - sum(nat)) * w / sum(nat) for w in nat]
        elif sum(mn) >= self.width:
            ws = [w * self.width / sum(mn) for w in mn]
        else:
            extra = self.width - sum(mn)
            slack = [a - b for a, b in zip(nat, mn)]
            ws = [m + extra * s / (sum(slack) or 1.0) for m, s in zip(mn, slack)]
        xs = [self.x0 + sum(ws[:i]) for i in range(n)]
        aligns = ["right" if all(_NUMERIC.match(r[c]) for r in rows if r[c]) and any(r[c] for r in rows) else "left"
                  for c in range(n)]
        hcells = [wrap(head[c], self.fB, size, ws[c] - 2 * pad) for c in range(n)]

        def draw_head() -> None:
            self._row(hcells, xs, ws, [self.fB] * n, [self.col["table_head_text"]] * n, aligns, size,
                      self.col["table_head_bg"], pad)

        self.need(self.lh(size) * 3 + 4 * pad)
        draw_head()
        for i, r in enumerate(rows):
            cells = [wrap(r[c], self.fb, size, ws[c] - 2 * pad) for c in range(n)]
            fill = self.col["stripe"] if ts["stripes"] and i % 2 == 1 else None
            self._row(cells, xs, ws, [self.fb] * n, [self.col["text"]] * n, aligns, size, fill, pad,
                      on_new_page=draw_head)
        self.y += 2.0 * P.MM

    def olist(self, items: Sequence[Any]) -> None:
        size = self.s_body
        ind = 6.0 * P.MM
        for i, it in enumerate(items):
            lines = wrap(it, self.fb, size, self.width - ind)
            self.need(self.lh(size))
            self.page.text(self.x0, self.baseline(self.y, size, self.fb), "%d." % (i + 1), self.fb, size,
                           self.col["muted"])
            self.lines(lines, self.fb, size, self.col["text"], x=self.x0 + ind)
            self.y += 0.8 * P.MM
        self.y += 1.5 * P.MM

    def picture(self, path: str) -> None:
        try:
            key, iw, ih = self.doc.image(path)
        except (OSError, ValueError) as e:
            self.warns.append("picture %s not used: %s" % (os.path.basename(path), e))
            return
        mh = self.st["image"]["max_height_mm"] * P.MM
        s = min(self.width / iw, mh / ih)
        w, h = iw * s, ih * s
        if self.y + h > self.bottom and not self.at_top():
            self.new_page()
        if h > self.bottom - self.y:
            s = (self.bottom - self.y) / ih
            w, h = iw * s, ih * s
        self.page.image(key, self.x0 + (self.width - w) / 2.0, self.y, w, h)
        self.y += h + 3.0 * P.MM

    # ----------------------------------------------------------------------------------------------------------- #
    def title_block(self, item: Dict[str, Any]) -> None:
        tb = self.st["title_block"]
        label = self.fmt(tb["label"])
        style = tb["style"]
        tl = wrap(item.get("title", ""), self.fB, self.s_title, self.width - (8.0 if style == "band" else 0.0))
        if style == "band":
            pad = 3.2 * P.MM
            h = (self.lh(self.s_small) if label else 0.0) + len(tl) * self.lh(self.s_title) * 0.95 + 2 * pad
            self.page.rect(self.x0, self.y, self.width, h, fill=self.col["band"])
            self.y += pad
            if label:
                self.lines([label], self.fB, self.s_small, self.col["band_text"], x=self.x0 + 4.0)
            self.lines(tl, self.fB, self.s_title, self.col["band_text"], x=self.x0 + 4.0)
            self.y += pad + 2.5 * P.MM
        else:
            if label:
                self.lines([label], self.fB, self.s_small, self.col["accent"])
            self.lines(tl, self.fB, self.s_title, self.col["title"])
            self.y += 1.0 * P.MM
        if tb["summary"] and item.get("summary"):
            self.para(item["summary"], size=self.s_body * 1.08, color=self.col["muted"], after=1.0)
        if tb["files"] and item.get("files"):
            self.para("Files: " + ", ".join(item["files"]), font=self.fm, size=self.s_small, color=self.col["muted"],
                      after=1.0)
        if style == "rule":
            self.y += 1.0 * P.MM
            self.page.line(self.x0, self.y, self.x1, self.y, self.col["accent"], 1.2)
        self.y += 4.0 * P.MM

    def sections(self, item: Dict[str, Any]) -> List[Dict[str, Any]]:
        ss = self.st["sections"]

        def hit(t: str, pats: Sequence[str]) -> int:
            for i, p in enumerate(pats):
                if fnmatch.fnmatch(t.lower(), p.lower()):
                    return i
            return -1

        secs = [s for s in item.get("sections") or [] if hit(str(s.get("title", "")), ss["hide"]) < 0]
        first = sorted((s for s in secs if hit(str(s.get("title", "")), ss["order"]) >= 0),
                       key=lambda s: hit(str(s.get("title", "")), ss["order"]))
        return first + [s for s in secs if s not in first]

    def datasheet(self, item: Dict[str, Any], image: Optional[str], bookmarks: bool = True) -> int:
        """Lays out one datasheet from a new page; returns its first page's index."""
        self.ctx = {"title": str(item.get("title", "")), "kind": KIND_LABEL.get(item.get("kind", ""),
                                                                                str(item.get("kind", ""))),
                    "file": str(item.get("file", ""))}
        self.new_page(first=True)
        start = len(self.doc.pages) - 1
        self.title_block(item)
        if image and self.st["image"]["show"]:
            self.picture(image)
        brk = self.st["sections"]["page_break_before"]
        for s in self.sections(item):
            t = str(s.get("title", ""))
            if any(fnmatch.fnmatch(t.lower(), p.lower()) for p in brk) and not self.at_top():
                self.new_page()
            self.heading(t)
            if bookmarks:
                self.doc.bookmark(t, len(self.doc.pages) - 1, max(0.0, self.y - 10 * P.MM))
            if s.get("text"):
                self.para(s["text"])
            if s.get("rows"):
                self.kv(s["rows"])
            if s.get("list"):
                self.olist(s["list"])
            t_ = s.get("table") or {}
            if t_.get("rows"):
                self.table(t_.get("head") or [], t_["rows"])
        if self.st["sections"]["files"] and item.get("files"):
            self.heading("Files")
            self.lines([ln for f in item["files"] for ln in wrap(f, self.fm, self.s_table, self.width)], self.fm,
                       self.s_table, self.col["text"])
        if self.st["notice"]:
            self.y += 4 * P.MM
            self.para(self.fmt(self.st["notice"]), size=self.s_small, color=self.col["muted"])
        return start

    # ----------------------------------------------------------------------------------------------------------- #
    def chrome(self) -> None:
        """The header and footer of every page, now that the number of pages is known."""
        n = len(self.doc.pages)
        hd, ft = self.st["header"], self.st["footer"]
        s = self.s_small
        wm = self.st["watermark"]
        for i, (pg, ctx) in enumerate(zip(self.doc.pages, self.page_ctx)):
            if wm["text"]:                                 # over the content, see-through
                t = self.fmt(wm["text"], i + 1, n, ctx)
                tw = self.fB.width(t, wm["size"])
                a = math.radians(wm["angle"])
                cx, cy, k = self.pw / 2.0, self.ph / 2.0, wm["size"] * 0.35
                pg.text_rotated(cx - math.cos(a) * tw / 2.0 + math.sin(a) * k, cy + math.sin(a) * tw / 2.0 +
                                math.cos(a) * k, t, self.fB, wm["size"], wm["color"], wm["angle"], wm["opacity"])
            if i in self.no_chrome:
                continue
            if self.has_head:
                x0, x1 = self.x0, self.x1
                if self.logo:
                    key, iw, ih = self.logo
                    lw = iw * self.logo_h / ih
                    if self.st["logo"]["position"] == "left":
                        pg.image(key, self.x0, self.mt, lw, self.logo_h)
                        x0 += lw + 3 * P.MM
                    else:
                        pg.image(key, self.x1 - lw, self.mt, lw, self.logo_h)
                        x1 -= lw + 3 * P.MM
                self._slots(pg, hd, i + 1, n, ctx, x0, x1, self.mt + self.head_h / 2.0 + s * 0.35)
                if hd["rule"]:
                    y = self.mt + self.head_h + 1.6 * P.MM
                    pg.line(self.x0, y, self.x1, y, self.col["rule"], 0.5)
            if self.has_foot:
                yb = self.ph - self.mb - self.foot_h / 2.0 + s * 0.35
                self._slots(pg, ft, i + 1, n, ctx, self.x0, self.x1, yb)
                if ft["rule"]:
                    y = self.ph - self.mb - self.foot_h - 1.6 * P.MM
                    pg.line(self.x0, y, self.x1, y, self.col["rule"], 0.5)

    def _slots(self, pg: P.Page, spec: Dict[str, Any], page: int, pages: int, ctx: Dict[str, Any], x0: float,
               x1: float, base: float) -> None:
        s, f, col = self.s_small, self.fb, self.col["muted"]
        txt = {k: self.fmt(spec.get(k, ""), page, pages, ctx) for k in ("left", "center", "right")}
        w = x1 - x0
        share = w / 3.0 - 6 if txt["center"] else w / 2.0 - 6
        l_ = _ellipsis(txt["left"], f, s, share if txt["right"] else w)
        r_ = _ellipsis(txt["right"], f, s, share if txt["left"] else w)
        if l_:
            pg.text(x0, base, l_, f, s, col)
        if r_:
            pg.text(x1 - f.width(r_, s), base, r_, f, s, col)
        if txt["center"]:
            c_ = _ellipsis(txt["center"], f, s, w / 3.0)
            pg.text(x0 + (w - f.width(c_, s)) / 2.0, base, c_, f, s, col)

    # ----------------------------------------------------------------------------------------------------------- #
    def cover(self, counts: List[Tuple[str, int]], image: Optional[str] = None) -> None:
        bk = self.st["book"]
        self.ctx = {"title": self.fmt(bk["title"]), "kind": "", "file": ""}
        self.new_page(first=True, chrome=False)
        y = self.mt
        if self.logo:
            key, iw, ih = self.logo
            h = min(self.logo_h * 2.2, 30 * P.MM)
            w = iw * h / ih
            x = self.x0 if self.st["logo"]["position"] == "left" else self.x1 - w
            self.page.image(key, x, y, w, h)
            y += h
        if self.st.get("company"):
            self.y = max(y + 4 * P.MM, self.mt)
            self.lines([self.st["company"]], self.fB, self.s_body * 1.2, self.col["muted"])
        self.y = max(self.y, self.ph * 0.30)
        self.page.rect(self.x0, self.y, 28 * P.MM, 2.2, fill=self.col["accent"])
        self.y += 6 * P.MM
        self.lines(wrap(self.fmt(bk["title"]), self.fB, self.s_title * 1.7, self.width), self.fB, self.s_title * 1.7,
                   self.col["title"])
        if bk["subtitle"]:
            self.lines(wrap(self.fmt(bk["subtitle"]), self.fB, self.s_title * 0.95, self.width), self.fB,
                       self.s_title * 0.95, self.col["accent"])
        self.y += 5 * P.MM
        if bk["text"]:
            self.para(self.fmt(bk["text"]), size=self.s_body * 1.15, color=self.col["muted"], after=6)
        facts = [("Board", self.meta.get("board", ""))]
        if self.meta.get("revision"):
            facts.append(("Revision", self.meta["revision"]))
        facts += [(label, str(n)) for label, n in counts if n]
        facts.append(("Made by", self.meta.get("generator", "PCB TestKit")))
        self.kv(facts)
        if image and bk["cover_image"]:
            try:
                key, iw, ih = self.doc.image(image)
            except (OSError, ValueError) as e:
                self.warns.append("cover picture not used: %s" % e)
            else:
                room = self.bottom - self.y - 4 * P.MM
                s = min(self.width / iw, room / ih)
                if s > 0 and ih * s > 25 * P.MM:
                    self.page.image(key, self.x0 + (self.width - iw * s) / 2.0, self.y + 4 * P.MM, iw * s, ih * s)

    def contents_pages(self, entries: List[Tuple[str, str, str]]) -> List[int]:
        """Reserves the contents pages for these (group, title, file) entries; returns their page indexes."""
        per_line, grp = self.lh(self.s_body) * 1.25, self.lh(self.s_body) * 2.2
        y, pages, last = self.top + self.lh(self.s_title) + 6 * P.MM, 1, None
        for g, _t, _f in entries:
            add = (grp if g != last else 0.0) + per_line
            if y + add > self.bottom:
                pages, y = pages + 1, self.top
            y += add
            last = g
        self.ctx = {"title": "Contents", "kind": "", "file": ""}
        idx = []
        for _ in range(pages):
            self.new_page(first=not idx)
            idx.append(len(self.doc.pages) - 1)
        return idx

    def fill_contents(self, pages: List[int], entries: List[Tuple[str, str, str, int]]) -> None:
        per_line, grp = self.lh(self.s_body) * 1.25, self.lh(self.s_body) * 2.2
        k = 0
        pg = self.doc.pages[pages[k]]
        y = self.top
        pg.text(self.x0, self.baseline(y, self.s_title, self.fB), "Contents", self.fB, self.s_title, self.col["title"])
        y += self.lh(self.s_title) + 6 * P.MM
        last = None
        for g, title, fname, target in entries:
            add = (grp if g != last else 0.0) + per_line
            if y + add > self.bottom and k + 1 < len(pages):
                k += 1
                pg, y = self.doc.pages[pages[k]], self.top
            if g != last:
                y += grp - self.lh(self.s_body)
                pg.text(self.x0, self.baseline(y, self.s_body, self.fB), g, self.fB, self.s_body, self.col["accent"])
                y += self.lh(self.s_body)
                last = g
            num = str(target + 1)
            nw = self.fb.width(num, self.s_body)
            fw = self.fm.width(fname, self.s_small)
            room = self.width - nw - 8 * P.MM
            t = _ellipsis(title, self.fb, self.s_body, room * 0.62 if fw > room * 0.38 else room - fw - 4 * P.MM)
            b = self.baseline(y, self.s_body, self.fb)
            pg.text(self.x0 + 3 * P.MM, b, t, self.fb, self.s_body, self.col["link"])
            f_ = _ellipsis(fname, self.fm, self.s_small, room - self.fb.width(t, self.s_body) - 6 * P.MM)
            pg.text(self.x0 + 3 * P.MM + self.fb.width(t, self.s_body) + 3 * P.MM, b, f_, self.fm, self.s_small,
                    self.col["muted"])
            pg.text(self.x1 - nw, b, num, self.fb, self.s_body, self.col["text"])
            pg.line(self.x0 + 3 * P.MM, y + per_line - 1.0, self.x1, y + per_line - 1.0, self.col["rule"], 0.3)
            pg.link(self.x0, y, self.width, per_line, target, 0.0)
            y += per_line


# --------------------------------------------------------------------------------------------------------------- #
# writing them
# --------------------------------------------------------------------------------------------------------------- #
def _meta(name: str, revision: str, generator: str) -> Dict[str, str]:
    from . import __version__
    return {"board": name, "revision": revision or "", "generator": generator or "PCB TestKit",
            "version": __version__}


def _order(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    order = {k: i for i, (k, _) in enumerate(KIND_GROUP)}
    return sorted(items, key=lambda it: (order.get(it.get("kind", ""), 9), str(it.get("title", "")),
                                         str(it.get("file", ""))))


def render_one(item: Dict[str, Any], image: Optional[str], style: Dict[str, Any], meta: Dict[str, str],
               path: str, warns: List[str]) -> str:
    sh = Sheet(style, dict(meta, doc_title="%s: datasheet" % item.get("title", ""), subject=item.get("summary", "")),
               warns)
    sh.datasheet(item, image)
    sh.chrome()
    return sh.doc.save(path)


def render_book(items: List[Dict[str, Any]], images: Dict[str, Optional[str]], style: Dict[str, Any],
                meta: Dict[str, str], path: str, warns: List[str], cover_image: Optional[str] = None) -> str:
    bk = style["book"]
    items = _order(items)
    sh = Sheet(style, dict(meta, doc_title="%s: datasheets" % meta.get("board", ""),
                           subject="Datasheets of every output"), warns)
    counts = [(g, sum(1 for it in items if it.get("kind") == k)) for k, g in KIND_GROUP]
    if bk["cover"]:
        sh.cover(counts, cover_image)
    groups = dict(KIND_GROUP)
    entries = [(groups.get(it.get("kind", ""), "Other"), str(it.get("title", "")), str(it.get("file", "")))
               for it in items]
    toc = sh.contents_pages(entries) if bk["contents"] else []
    starts = []
    for it in items:
        try:
            s = sh.datasheet(it, images.get(it.get("id", "")), bookmarks=False)
        except Exception as e:  # noqa: BLE001 - one datasheet that fails leaves the others in the book
            warns.append("book: %s left out: %r" % (it.get("file"), e))
            starts.append(-1)
            continue
        sh.doc.bookmark(str(it.get("title", "")), s)
        starts.append(s)
    if toc:
        sh.fill_contents(toc, [(g, t, f, s) for (g, t, f), s in zip(entries, starts) if s >= 0])
    sh.chrome()
    return sh.doc.save(path)


def style_for(design: Any) -> Tuple[Dict[str, Any], List[str], str]:
    """(style, what was wrong in it, where it comes from) for a board's run."""
    cfg = getattr(design, "cfg", {}) or {}
    path, src = find_style(cfg, getattr(design, "project_dir", "") or "")
    st, warns = load_style(path)
    return st, warns, (os.path.basename(path) + " (" + src + ")") if path else "default"


def write(items: List[Dict[str, Any]], ddir: str, name: str, revision: str, generator: str,
          style: Dict[str, Any], warns: Optional[List[str]] = None) -> Dict[str, Any]:
    """A PDF of every datasheet (``items`` with ``id``; ``image``: a path relative to ``ddir`` or absolute) and the
    book. Returns {"pdfs": {id: file}, "book": file or None, "errors": [...], "warnings": [...]}; never raises."""
    warns = warns if warns is not None else []
    meta = _meta(name, revision, generator)
    out: Dict[str, Any] = {"pdfs": {}, "book": None, "errors": [], "warnings": warns}
    images: Dict[str, Optional[str]] = {}
    for it in items:
        img = it.get("_image") or it.get("image")
        if img and not os.path.isabs(img):
            img = os.path.normpath(os.path.join(ddir, img))
        images[it["id"]] = img if img and os.path.isfile(img) else None
    for it in items:
        try:
            p = render_one(it, images[it["id"]], style, meta, os.path.join(ddir, it["id"] + ".pdf"), warns)
            out["pdfs"][it["id"]] = os.path.basename(p)
        except Exception as e:  # noqa: BLE001 - one datasheet that fails costs only its own PDF
            out["errors"].append("%s.pdf: %r" % (it["id"], e))
    if style["book"]["enabled"] and items:
        try:
            cov = next((c for c in (os.path.join(ddir, os.pardir, "visuals", f) for f in COVER_IMAGES)
                        if os.path.isfile(c)), None)
            p = render_book(items, images, style, meta, os.path.join(ddir, book_name(name)), warns,
                            os.path.normpath(cov) if cov else None)
            out["book"] = os.path.basename(p)
        except Exception as e:  # noqa: BLE001
            out["errors"].append("book: %r" % e)
    seen, uniq = set(), []
    for w in warns:
        if w not in seen:
            seen.add(w)
            uniq.append(w)
    out["warnings"] = uniq
    return out


def book_name(name: str) -> str:
    return "%s-datasheets.pdf" % re.sub(r"[^A-Za-z0-9._-]+", "_", name or "board")


def render_folder(out_dir: str, style_path: str = "", name: str = "") -> Dict[str, Any]:
    """Re-renders the PDFs of an output folder from its datasheets' JSON (``datasheet-style render``)."""
    from .datasheets import DS_DIR
    ddir = out_dir if os.path.basename(os.path.normpath(out_dir)) == DS_DIR else os.path.join(out_dir, DS_DIR)
    if not os.path.isdir(ddir):
        return {"errors": ["no datasheets in %s: run the board first" % out_dir], "pdfs": {}, "book": None,
                "warnings": []}
    items = []
    for f in sorted(os.listdir(ddir)):
        if f.endswith(".json"):
            try:
                with open(os.path.join(ddir, f), encoding="utf-8") as fh:
                    it = json.load(fh)
            except (OSError, ValueError):
                continue
            if isinstance(it, dict) and it.get("id") and it.get("sections") is not None:
                items.append(it)
    if not name:
        name = next((str(it["board"]) for it in items if it.get("board")), "") or \
            os.path.commonprefix([str(it.get("file", "")) for it in items]).rstrip("-_.") or "board"
    st, warns = load_style(style_path)
    gen = next((str(it.get("generator")) for it in items if it.get("generator")), "PCB TestKit")
    rev = next((str(it.get("revision")) for it in items if it.get("revision")), "")
    res = write(items, ddir, name, rev, gen, st, warns)
    res["dir"] = ddir
    return res
