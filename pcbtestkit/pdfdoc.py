"""A small PDF writer, standard library only, for the PDF datasheets (:mod:`pcbtestkit.datasheet_pdf`).

- the standard fonts (Helvetica, Times, Courier: nothing to embed, Windows-1252 text) or any TrueType font
  (``.ttf``, the first font of a ``.ttc``), embedded as a subset with its Unicode map so the text can be searched and
  copied; fonts whose licence forbids embedding are refused;
- PNG (every colour type and bit depth but interlaced; transparency becomes a soft mask) and JPEG images;
- a page of another PDF as a form (a letterhead, read by :mod:`pcbtestkit.pdfread`);
- links between pages, bookmarks;
- the same bytes for the same input: no time stamp, the file ID is a hash of the content.

Coordinates given to :class:`Page` are in points (1/72 inch) from the top left corner of the page.
"""
from __future__ import annotations

import copy
import hashlib
import math
import os
import re
import struct
import unicodedata
import zlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

MM = 72.0 / 25.4
PAGE_SIZES_MM = {"A3": (297.0, 420.0), "A4": (210.0, 297.0), "A5": (148.0, 210.0), "LETTER": (215.9, 279.4),
                 "LEGAL": (215.9, 355.6), "TABLOID": (279.4, 431.8)}


class Name(str):
    """A PDF name (``/Type``)."""


class Ref(object):
    """An indirect object of the document being written."""
    __slots__ = ("n",)

    def __init__(self, n: int):
        self.n = n


class Raw(bytes):
    """Bytes written as they are (already PDF syntax)."""


# --------------------------------------------------------------------------------------------------------------- #
# objects
# --------------------------------------------------------------------------------------------------------------- #
def _num(v: float) -> bytes:
    src = getattr(v, "src", None)                    # a number read from another PDF keeps its own spelling
    if src is not None:
        return src
    if isinstance(v, int):
        return b"%d" % v
    if not math.isfinite(v):
        v = 0.0
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return (s if s not in ("-0", "", "-") else "0").encode()


_NAME_ESC = re.compile(rb"[^\x21-\x7e]|[#()<>\[\]{}/%]")


def _name(s: str) -> bytes:
    return b"/" + _NAME_ESC.sub(lambda m: b"#%02X" % m.group(0)[0], s.encode("utf-8"))


def lit(b: bytes) -> bytes:
    """A literal string operand."""
    return b"(" + b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)").replace(b"\r", b"\\r") + b")"


def text_string(s: str) -> bytes:
    """A PDF text string (titles, bookmarks): plain when it is printable ASCII, else UTF-16BE."""
    if all(32 <= ord(c) < 127 for c in s):
        return lit(s.encode("ascii"))
    return b"<FEFF" + s.encode("utf-16-be").hex().upper().encode() + b">"


def ser(o: Any) -> bytes:
    """An object in PDF syntax: None, bool, int, float, :class:`Name`, str (text), bytes (a hex string),
    list, dict (names as keys), :class:`Ref`, :class:`Raw`."""
    if o is None:
        return b"null"
    if o is True:
        return b"true"
    if o is False:
        return b"false"
    if isinstance(o, Raw):
        return bytes(o)
    if isinstance(o, Ref):
        return b"%d 0 R" % o.n
    if isinstance(o, Name):
        return _name(o)
    if isinstance(o, (int, float)):
        return _num(o)
    if isinstance(o, str):
        return text_string(o)
    if isinstance(o, (bytes, bytearray)):
        return b"<" + bytes(o).hex().upper().encode() + b">"
    if isinstance(o, (list, tuple)):
        return b"[" + b" ".join(ser(x) for x in o) + b"]"
    if isinstance(o, dict):
        return b"<<" + b"".join(_name(k) + b" " + ser(v) for k, v in o.items()) + b">>"
    raise TypeError("cannot write %r to a PDF" % type(o))


class Writer:
    """The objects of one PDF file, numbered as they are added."""

    def __init__(self) -> None:
        self.objs: List[Optional[bytes]] = []

    def reserve(self) -> Ref:
        self.objs.append(None)
        return Ref(len(self.objs))

    def put(self, ref: Ref, obj: Any) -> Ref:
        self.objs[ref.n - 1] = ser(obj)
        return ref

    def add(self, obj: Any) -> Ref:
        return self.put(self.reserve(), obj)

    def stream(self, d: Dict[str, Any], data: bytes, compress: bool = True, ref: Optional[Ref] = None) -> Ref:
        d = dict(d)
        if compress:
            data = zlib.compress(bytes(data), 6)
            d["Filter"] = Name("FlateDecode")
        d["Length"] = len(data)
        ref = ref or self.reserve()
        self.objs[ref.n - 1] = ser(d) + b"\nstream\n" + bytes(data) + b"\nendstream"
        return ref

    def raw_stream(self, d: Dict[str, Any], data: bytes, ref: Optional[Ref] = None) -> Ref:
        """A stream whose data is already encoded the way ``d`` says (Filter, DecodeParms)."""
        return self.stream(d, data, compress=False, ref=ref)

    def tobytes(self, root: Ref, info: Optional[Ref] = None) -> bytes:
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offs = []
        for i, body in enumerate(self.objs):
            offs.append(len(out))
            out += b"%d 0 obj\n" % (i + 1) + (body if body is not None else b"null") + b"\nendobj\n"
        fid = hashlib.md5(bytes(out)).digest()
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(offs) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offs)
        tr: Dict[str, Any] = {"Size": len(offs) + 1, "Root": root}
        if info is not None:
            tr["Info"] = info
        tr["ID"] = [fid, fid]
        out += b"trailer\n" + ser(tr) + b"\nstartxref\n%d\n%%%%EOF\n" % xref
        return bytes(out)


# --------------------------------------------------------------------------------------------------------------- #
# colours
# --------------------------------------------------------------------------------------------------------------- #
_HEX = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def rgb(c: Any) -> Optional[Tuple[float, float, float]]:
    """'#rrggbb', '#rgb' or [r, g, b] (0-255) as 0-1 floats; None for '' / none / transparent or a bad value."""
    if isinstance(c, (list, tuple)) and len(c) == 3:
        try:
            return tuple(max(0.0, min(1.0, float(v) / 255.0)) for v in c)  # type: ignore[return-value]
        except (TypeError, ValueError):
            return None
    m = _HEX.match(str(c or "").strip())
    if not m:
        return None
    h = m.group(1)
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def is_color(c: Any) -> bool:
    return c in ("", None, "none") or rgb(c) is not None


# --------------------------------------------------------------------------------------------------------------- #
# fonts
# --------------------------------------------------------------------------------------------------------------- #
# advance widths (1/1000 em) of the characters 32-126 in the standard fonts (Adobe's AFM files)
_W = {
    "Helvetica": "278 278 355 556 556 889 667 191 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 556 "
                 "556 556 278 278 584 584 584 556 1015 667 667 722 722 667 611 778 722 278 500 667 556 833 722 778 "
                 "667 778 722 667 611 722 667 944 667 667 611 278 278 278 469 556 333 556 556 500 556 556 278 556 556 "
                 "222 222 500 222 833 556 556 556 556 333 500 278 556 500 722 500 500 500 334 260 334 584",
    "Helvetica-Bold": "278 333 474 556 556 889 722 238 333 333 389 584 278 333 278 278 556 556 556 556 556 556 556 "
                      "556 556 556 333 333 584 584 584 611 975 722 722 722 722 667 611 778 722 278 556 722 611 833 "
                      "722 778 667 778 722 667 611 722 667 944 667 667 611 333 278 333 584 556 333 556 611 556 611 "
                      "556 333 611 611 278 278 556 278 889 611 611 611 611 389 556 333 611 556 778 556 556 500 389 280 "
                      "389 584",
    "Times-Roman": "250 333 408 500 500 833 778 180 333 333 500 564 250 333 250 278 500 500 500 500 500 500 500 500 "
                   "500 500 278 278 564 564 564 444 921 722 667 667 722 611 556 722 722 333 389 722 611 889 722 722 "
                   "556 722 667 556 611 722 722 944 722 722 611 333 278 333 469 500 333 444 500 444 500 444 333 500 "
                   "500 278 278 500 278 778 500 500 500 500 333 389 278 500 500 722 500 500 444 480 200 480 541",
    "Times-Bold": "250 333 555 500 500 1000 833 278 333 333 500 570 250 333 250 278 500 500 500 500 500 500 500 500 "
                  "500 500 333 333 570 570 570 500 930 722 667 722 722 667 611 778 778 389 500 778 667 944 722 778 "
                  "611 778 722 556 667 722 722 1000 722 722 667 333 278 333 581 500 333 500 556 444 556 444 333 500 "
                  "556 278 333 556 278 833 556 500 556 556 444 389 333 556 500 722 500 500 444 394 220 394 520",
}
_METRICS = {"Helvetica": (718, -207, 718), "Helvetica-Bold": (718, -207, 718), "Times-Roman": (683, -217, 662),
            "Times-Bold": (676, -205, 676), "Courier": (629, -157, 562), "Courier-Bold": (629, -157, 562)}
# the standard fonts by family: (regular, bold)
STD_FAMILIES = {"helvetica": ("Helvetica", "Helvetica-Bold"), "arial": ("Helvetica", "Helvetica-Bold"),
                "sans": ("Helvetica", "Helvetica-Bold"), "sans-serif": ("Helvetica", "Helvetica-Bold"),
                "times": ("Times-Roman", "Times-Bold"), "times-roman": ("Times-Roman", "Times-Bold"),
                "serif": ("Times-Roman", "Times-Bold"), "courier": ("Courier", "Courier-Bold"),
                "mono": ("Courier", "Courier-Bold"), "monospace": ("Courier", "Courier-Bold")}
# Helvetica's widths of the Windows-1252 characters above 127 that are not an accented letter
_SPECIAL = {"\u20ac": 556, "\u2018": 222, "\u2019": 222, "\u201a": 222, "\u201c": 333, "\u201d": 333, "\u201e": 333,
            "\u2022": 350, "\u2013": 556, "\u2014": 1000, "\u2026": 1000, "\u2122": 1000, "\xa0": 278, "\xa9": 737,
            "\xae": 737, "\xb0": 400, "\xb1": 584, "\xb5": 556, "\xb7": 278, "\xd7": 584, "\xf7": 584, "\xb2": 333,
            "\xb3": 333, "\xb9": 333, "\xbc": 834, "\xbd": 834, "\xbe": 834, "\xa7": 556, "\xb6": 537, "\xab": 556,
            "\xbb": 556, "\xa2": 556, "\xa3": 556, "\xa5": 556, "\xa6": 260, "\xa8": 333, "\xaa": 370, "\xac": 584,
            "\xaf": 333, "\xb4": 333, "\xb8": 333, "\xba": 365, "\xbf": 611, "\xa1": 333, "\xdf": 611, "\xc6": 1000,
            "\xe6": 889, "\xd8": 778, "\xf8": 611, "\u0152": 1000, "\u0153": 944, "\u2020": 556, "\u2021": 556,
            "\u2030": 1000, "\u02c6": 333, "\u02dc": 333, "\u2039": 333, "\u203a": 333, "\u0192": 556, "\xd0": 722,
            "\xf0": 556, "\xde": 667, "\xfe": 556, "\xad": 333}
# characters the standard fonts do not have, written the way a datasheet would spell them
TRANSLIT = {"\u2265": ">=", "\u2264": "<=", "\u2192": "->", "\u2190": "<-", "\u2194": "<->", "\u21d2": "=>",
            "\u03a9": "Ohm", "\u2126": "Ohm", "\u2248": "~", "\u2212": "-", "\u2011": "-", "\u2010": "-",
            "\u2300": "dia. ", "\u2205": "dia. ", "\u2713": "yes", "\u2714": "yes", "\u2717": "no", "\u2718": "no",
            "\u2009": " ", "\u202f": " ", "\u2002": " ", "\u2003": " ", "\u200b": "", "\ufeff": "", "\t": " ",
            "\r": "", "\n": " ", "\u221e": "inf", "\u0394": "delta ", "\u03bc": "\xb5", "\u2032": "'", "\u2033": '"',
            "\u2044": "/", "\u00b7": "\xb7"}


def clean_text(s: Any) -> str:
    s = str(s if s is not None else "")
    if any(ord(c) > 126 or c in "\t\r\n" for c in s):
        s = "".join(TRANSLIT.get(c, c) for c in s)
    return s


def _winansi(s: str) -> bytes:
    s = clean_text(s)
    try:
        return s.encode("cp1252")
    except UnicodeEncodeError:
        out = []
        for c in s:
            try:
                out.append(c.encode("cp1252"))
            except UnicodeEncodeError:
                base = "".join(ch for ch in unicodedata.normalize("NFKD", c) if ord(ch) < 127)
                out.append(base.encode("ascii") if base else b"?")
        return b"".join(out)


class StdFont:
    """One of the standard fonts (no file: every PDF reader has them)."""
    std = True

    def __init__(self, base: str):
        if base not in _METRICS:
            raise ValueError("not a standard font: %s" % base)
        self.base = self.name = base
        mono = base.startswith("Courier")
        w = [600] * 95 if mono else [int(x) for x in _W[base].split()]
        if len(w) != 95:                                   # pragma: no cover - a typo in the tables above
            raise ValueError("width table of %s" % base)
        n_w = w[ord("n") - 32]
        tab = [n_w] * 256
        for b in range(32, 127):
            tab[b] = w[b - 32]
        for b in range(128, 256):
            try:
                ch = bytes([b]).decode("cp1252")
            except UnicodeDecodeError:
                continue
            if mono:
                tab[b] = 600
            elif ch in _SPECIAL:
                tab[b] = int(round(_SPECIAL[ch] * n_w / 556.0))
            else:
                bc = unicodedata.normalize("NFD", ch)[0]
                tab[b] = w[ord(bc) - 32] if 32 <= ord(bc) < 127 else n_w
        self.tab = tab
        self.ascent, self.descent, self.cap = _METRICS[base]

    def width(self, s: str, size: float) -> float:
        return sum(map(self.tab.__getitem__, _winansi(s))) * size / 1000.0


class TrueType:
    """A TrueType font file (``.ttf``, or the first font of a ``.ttc``): its widths, Unicode map and outlines."""
    std = False

    def __init__(self, path: str, index: int = 0):
        with open(path, "rb") as fh:
            data = fh.read()
        self.path, self.data = path, data
        base = os.path.basename(path)
        off = 0
        if data[:4] == b"ttcf":
            n = struct.unpack_from(">I", data, 8)[0]
            off = struct.unpack_from(">I", data, 12 + 4 * (index if index < n else 0))[0]
        tag = data[off:off + 4]
        if tag == b"OTTO":
            raise ValueError("%s has PostScript (CFF) outlines: use a TrueType (.ttf) font" % base)
        if tag not in (b"\x00\x01\x00\x00", b"true"):
            raise ValueError("%s is not a TrueType font" % base)
        n = struct.unpack_from(">H", data, off + 4)[0]
        T: Dict[str, Tuple[int, int]] = {}
        for i in range(n):
            t, _cs, o, ln = struct.unpack_from(">4sIII", data, off + 12 + 16 * i)
            T[t.decode("latin-1")] = (o, ln)
        missing = [t for t in ("head", "hhea", "hmtx", "maxp", "cmap", "loca", "glyf") if t not in T]
        if missing:
            raise ValueError("%s lacks the %s table(s)" % (base, ", ".join(missing)))
        self.T = T
        head = self.table("head")
        self.upem = struct.unpack_from(">H", head, 18)[0] or 1000
        self.bbox = struct.unpack_from(">hhhh", head, 36)
        self.loc_fmt = struct.unpack_from(">h", head, 50)[0]
        hhea = self.table("hhea")
        asc, desc = struct.unpack_from(">hh", hhea, 4)
        nhm = max(1, struct.unpack_from(">H", hhea, 34)[0])
        self.ng = struct.unpack_from(">H", self.table("maxp"), 4)[0]
        hm = self.table("hmtx")
        adv = [struct.unpack_from(">H", hm, 4 * i)[0] for i in range(min(nhm, len(hm) // 4))] or [self.upem // 2]
        self.adv = adv + [adv[-1]] * max(0, self.ng - len(adv))
        self.fstype, cap = 0, asc
        if "OS/2" in T:
            o2 = self.table("OS/2")
            self.fstype = struct.unpack_from(">H", o2, 8)[0]
            if struct.unpack_from(">H", o2, 0)[0] >= 2 and len(o2) >= 90:
                cap = struct.unpack_from(">h", o2, 88)[0] or asc
        if (self.fstype & 0x000F) == 0x0002 or self.fstype & 0x0200:
            raise ValueError("%s may not be embedded in a document (its licence: OS/2 fsType %d)" % (base, self.fstype))
        self.italic, fixed = 0.0, False
        if "post" in T and T["post"][1] >= 16:
            p = self.table("post")
            hi, lo = struct.unpack_from(">hH", p, 4)
            self.italic = hi + lo / 65536.0
            fixed = struct.unpack_from(">I", p, 12)[0] != 0
        self.flags = 32 | (1 if fixed else 0) | (64 if self.italic else 0)
        s = 1000.0 / self.upem
        self.ascent, self.descent, self.cap = asc * s, desc * s, cap * s
        self.name = self._ps_name() or re.sub(r"[^A-Za-z0-9-]", "", os.path.splitext(base)[0]) or "Font"
        self.cmap = self._cmap(self.table("cmap"))
        nl = self.ng + 1
        lb = self.table("loca")
        self.loca = ([2 * v for v in struct.unpack_from(">%dH" % nl, lb, 0)] if self.loc_fmt == 0
                     else list(struct.unpack_from(">%dI" % nl, lb, 0)))
        self._wcache: Dict[str, int] = {}

    def table(self, t: str) -> bytes:
        o, ln = self.T[t]
        return self.data[o:o + ln]

    def _ps_name(self) -> str:
        if "name" not in self.T:
            return ""
        b = self.table("name")
        try:
            n, so = struct.unpack_from(">HH", b, 2)
            for i in range(n):
                pid, eid, lid, nid, ln, o = struct.unpack_from(">HHHHHH", b, 6 + 12 * i)
                if nid != 6:
                    continue
                raw = b[so + o: so + o + ln]
                s = raw.decode("utf-16-be", "ignore") if pid in (0, 3) else raw.decode("latin-1", "ignore")
                s = re.sub(r"[^A-Za-z0-9_.-]", "", s)
                if s:
                    return s[:60]
        except struct.error:
            pass
        return ""

    @staticmethod
    def _cmap(c: bytes) -> Dict[int, int]:
        n = struct.unpack_from(">H", c, 2)[0]
        subs: Dict[Tuple[int, int, int], int] = {}
        for i in range(n):
            pid, eid, o = struct.unpack_from(">HHI", c, 4 + 8 * i)
            if o + 2 <= len(c):
                subs[(pid, eid, struct.unpack_from(">H", c, o)[0])] = o
        for key in ((3, 10, 12), (0, 6, 12), (0, 4, 12), (3, 1, 4), (0, 3, 4), (0, 2, 4), (0, 1, 4), (0, 0, 4),
                    (3, 0, 4)):
            if key in subs:
                break
        else:
            raise ValueError("the font has no Unicode character map")
        o, m = subs[key], {}
        if key[2] == 4:
            seg2 = struct.unpack_from(">H", c, o + 6)[0]
            seg = seg2 // 2
            ends = struct.unpack_from(">%dH" % seg, c, o + 14)
            starts = struct.unpack_from(">%dH" % seg, c, o + 16 + seg2)
            deltas = struct.unpack_from(">%dh" % seg, c, o + 16 + 2 * seg2)
            rpos = o + 16 + 3 * seg2
            ros = struct.unpack_from(">%dH" % seg, c, rpos)
            for i in range(seg):
                st, en, de, ro = starts[i], ends[i], deltas[i], ros[i]
                if st == 0xFFFF:
                    continue
                for ch in range(st, en + 1):
                    if ro == 0:
                        g = (ch + de) & 0xFFFF
                    else:
                        a = rpos + 2 * i + ro + 2 * (ch - st)
                        if a + 2 > len(c):
                            continue
                        g = struct.unpack_from(">H", c, a)[0]
                        if g:
                            g = (g + de) & 0xFFFF
                    if g:
                        m[ch] = g
        else:
            ngr = struct.unpack_from(">I", c, o + 12)[0]
            for i in range(ngr):
                st, en, g0 = struct.unpack_from(">III", c, o + 16 + 12 * i)
                for ch in range(st, min(en, st + 0xFFFF) + 1):
                    m[ch] = g0 + ch - st
        return m

    def gids(self, s: str) -> List[Tuple[int, str]]:
        """(glyph, the text it stands for) of every character of ``s``."""
        out: List[Tuple[int, str]] = []
        for c in str(s):
            if c in "\t\r\n":
                c = " "
            g = self.cmap.get(ord(c), 0)
            if not g:
                alt = TRANSLIT.get(c)
                if alt is None:
                    alt = "".join(ch for ch in unicodedata.normalize("NFKD", c) if not unicodedata.combining(ch))
                if alt and alt != c and all(self.cmap.get(ord(a)) for a in alt):
                    out.extend((self.cmap[ord(a)], a) for a in alt)
                    continue
            if g or c not in ("\u200b", "\ufeff"):
                out.append((g, c))
        return out

    def width(self, s: str, size: float) -> float:
        w = self._wcache.get(s)
        if w is None:
            adv = self.adv
            w = sum(adv[g] if g < len(adv) else 0 for g, _ in self.gids(s))
            if len(self._wcache) < 20000:
                self._wcache[s] = w
        return w * size / float(self.upem)

    def subset(self, used: Sequence[int]) -> bytes:
        """The font with only these glyphs' outlines (and the parts of composite glyphs); glyph numbers stay."""
        data, go = self.data, self.T["glyf"][0]
        want = set(g for g in used if 0 <= g < self.ng) | {0}
        todo = list(want)
        while todo:
            g = todo.pop()
            s, e = self.loca[g], self.loca[g + 1]
            if e - s < 10 or struct.unpack_from(">h", data, go + s)[0] >= 0:
                continue
            p = go + s + 10
            while p + 4 <= go + e:
                flags, cg = struct.unpack_from(">HH", data, p)
                if cg < self.ng and cg not in want:
                    want.add(cg)
                    todo.append(cg)
                p += 4 + (4 if flags & 1 else 2)
                p += 2 if flags & 8 else 4 if flags & 0x40 else 8 if flags & 0x80 else 0
                if not flags & 0x20:
                    break
        glyf = bytearray()
        loca: List[int] = []
        for g in range(self.ng):
            loca.append(len(glyf))
            if g in want:
                glyf += data[go + self.loca[g]: go + self.loca[g + 1]]
                glyf += b"\0" * (-len(glyf) % 4)
        loca.append(len(glyf))
        long_ = self.loc_fmt == 1 or len(glyf) > 0x1FFFE
        head = bytearray(self.table("head"))
        head[8:12] = b"\0\0\0\0"
        head[50:52] = struct.pack(">h", 1 if long_ else 0)
        tables = {"head": bytes(head), "glyf": bytes(glyf),
                  "loca": struct.pack(">%dI" % len(loca), *loca) if long_ else
                  struct.pack(">%dH" % len(loca), *[v // 2 for v in loca])}
        for t in ("hhea", "hmtx", "maxp", "cvt ", "fpgm", "prep", "OS/2"):
            if t in self.T:
                tables[t] = self.table(t)
        return _sfnt(tables)


def _checksum(b: bytes) -> int:
    b = b + b"\0" * (-len(b) % 4)
    return sum(struct.unpack(">%dI" % (len(b) // 4), b)) & 0xFFFFFFFF


def _sfnt(tables: Dict[str, bytes]) -> bytes:
    tags = sorted(tables)
    n = len(tags)
    es = 0
    while (1 << (es + 1)) <= n:
        es += 1
    sr = (1 << es) * 16
    directory, body, head_at = b"", bytearray(), 0
    start = 12 + 16 * n
    for t in tags:
        b = tables[t]
        if t == "head":
            head_at = start + len(body)
        directory += struct.pack(">4sIII", t.encode("latin-1"), _checksum(b), start + len(body), len(b))
        body += b + b"\0" * (-len(b) % 4)
    font = bytearray(struct.pack(">IHHHH", 0x00010000, n, sr, es, n * 16 - sr) + directory + body)
    font[head_at + 8: head_at + 12] = struct.pack(">I", (0xB1B0AFBA - _checksum(bytes(font))) & 0xFFFFFFFF)
    return bytes(font)


_TT_CACHE: Dict[Tuple[str, float, int], TrueType] = {}


def load_font(spec: str, bold: bool = False) -> Any:
    """A font by standard family name (helvetica, times, courier, ...) or by the path of a TrueType file."""
    key = str(spec or "helvetica").strip()
    fam = STD_FAMILIES.get(key.lower())
    if fam:
        return StdFont(fam[1] if bold else fam[0])
    if key in _METRICS:
        return StdFont(key)
    st = os.stat(key)
    ck = (os.path.abspath(key), st.st_mtime, st.st_size)
    if ck not in _TT_CACHE:
        if len(_TT_CACHE) > 16:
            _TT_CACHE.clear()
        _TT_CACHE[ck] = TrueType(key)
    return _TT_CACHE[ck]


class DocFont:
    """A font as one document uses it (resource name, the glyphs used so far)."""

    def __init__(self, font: Any, key: str, fake_bold: bool = False):
        self.font, self.key, self.fake_bold = font, key, fake_bold
        self.used: Dict[int, str] = {}
        self.ascent, self.descent, self.cap = font.ascent, font.descent, font.cap

    def width(self, s: str, size: float) -> float:
        return self.font.width(s, size)

    def operand(self, s: str) -> bytes:
        if self.font.std:
            return lit(_winansi(s))
        gs = self.font.gids(s)
        for g, c in gs:
            self.used.setdefault(g, c)
        return b"<" + "".join("%04X" % g for g, _ in gs).encode() + b">"

    def write(self, w: Writer, ref: Ref) -> None:
        f = self.font
        if f.std:
            w.put(ref, {"Type": Name("Font"), "Subtype": Name("Type1"), "BaseFont": Name(f.base),
                        "Encoding": Name("WinAnsiEncoding")})
            return
        gids = sorted(set(self.used) | {0})
        tag = "".join(chr(65 + b % 26) for b in hashlib.md5((f.name + repr(gids)).encode()).digest()[:6])
        name = Name("%s+%s" % (tag, f.name))
        sub = f.subset(gids)
        s = 1000.0 / f.upem
        ff = w.stream({"Length1": len(sub)}, sub)
        fd = w.add({"Type": Name("FontDescriptor"), "FontName": name, "Flags": f.flags,
                    "FontBBox": [int(round(v * s)) for v in f.bbox], "ItalicAngle": f.italic,
                    "Ascent": int(round(f.ascent)), "Descent": int(round(f.descent)), "CapHeight": int(round(f.cap)),
                    "StemV": 80, "FontFile2": ff})
        warr: List[Any] = []
        run: List[int] = []
        prev = None
        for g in gids:
            wd = int(round((f.adv[g] if g < len(f.adv) else 0) * s))
            if prev is not None and g == prev + 1:
                run.append(wd)
            else:
                if run:
                    warr.append(run)
                warr.append(g)
                run = [wd]
            prev = g
        if run:
            warr.append(run)
        cid = w.add({"Type": Name("Font"), "Subtype": Name("CIDFontType2"), "BaseFont": name,
                     "CIDSystemInfo": {"Registry": "Adobe", "Ordering": "Identity", "Supplement": 0},
                     "FontDescriptor": fd, "DW": 0, "W": warr, "CIDToGIDMap": Name("Identity")})
        pairs = sorted((g, c) for g, c in self.used.items() if g)
        cm = [b"/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CIDSystemInfo << /Registry (Adobe) "
              b"/Ordering (UCS) /Supplement 0 >> def\n/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
              b"1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n"]
        for i in range(0, len(pairs), 100):
            chunk = pairs[i:i + 100]
            cm.append(b"%d beginbfchar\n" % len(chunk))
            cm.extend(b"<%04X> <%s>\n" % (g, c.encode("utf-16-be").hex().upper().encode()) for g, c in chunk)
            cm.append(b"endbfchar\n")
        cm.append(b"endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n")
        tu = w.stream({}, b"".join(cm))
        w.put(ref, {"Type": Name("Font"), "Subtype": Name("Type0"), "BaseFont": name, "Encoding": Name("Identity-H"),
                    "DescendantFonts": [cid], "ToUnicode": tu})


# --------------------------------------------------------------------------------------------------------------- #
# images
# --------------------------------------------------------------------------------------------------------------- #
class ImageData:
    """An image ready for a PDF: its XObject dictionary (no Length), encoded data and soft mask."""

    def __init__(self, w: int, h: int, d: Dict[str, Any], data: bytes, smask: Optional["ImageData"] = None):
        self.w, self.h, self.d, self.data, self.smask = w, h, d, data, smask


def _swar(n: int) -> Tuple[int, int]:
    return int.from_bytes(b"\x7f" * n, "little"), int.from_bytes(b"\x80" * n, "little")


def _add(x: int, y: int, lo: int, hi: int) -> int:
    """Byte by byte (x + y) mod 256 of two little-endian rows held as integers."""
    return ((x & lo) + (y & lo)) ^ ((x ^ y) & hi)


def _sub(x: int, y: int, lo: int, hi: int) -> int:
    """Byte by byte (x - y) mod 256."""
    return ((x | hi) - (y & lo)) ^ ((x ^ ~y) & hi)


def unfilter_png(raw: bytes, h: int, rowlen: int, bpp: int) -> bytearray:
    """The pixel rows of PNG image data (zlib already undone): every row's filter reversed."""
    out = bytearray(h * rowlen)
    lo, hi = _swar(rowlen)
    mask = (1 << (8 * rowlen)) - 1
    prev = bytes(rowlen)
    pos = 0
    for y in range(h):
        if pos + 1 + rowlen > len(raw):
            raise ValueError("PNG data too short")
        ft = raw[pos]
        line = raw[pos + 1: pos + 1 + rowlen]
        pos += 1 + rowlen
        if ft == 0:
            cur = line
        elif ft == 1:                                   # Sub: a prefix sum with stride bpp, by doubling
            v, s = int.from_bytes(line, "little"), 8 * bpp
            while s < 8 * rowlen:
                v = _add(v, (v << s) & mask, lo, hi)
                s <<= 1
            cur = v.to_bytes(rowlen, "little")
        elif ft == 2:
            cur = _add(int.from_bytes(line, "little"), int.from_bytes(prev, "little"), lo, hi).to_bytes(rowlen,
                                                                                                         "little")
        elif ft == 3:
            c = bytearray(line)
            for i in range(min(bpp, rowlen)):
                c[i] = (c[i] + (prev[i] >> 1)) & 255
            for i in range(bpp, rowlen):
                c[i] = (c[i] + ((c[i - bpp] + prev[i]) >> 1)) & 255
            cur = c
        elif ft == 4:
            c = bytearray(line)
            for i in range(min(bpp, rowlen)):
                c[i] = (c[i] + prev[i]) & 255
            for i in range(bpp, rowlen):
                a, b, cc = c[i - bpp], prev[i], prev[i - bpp]
                pa, pb, pc = abs(b - cc), abs(a - cc), abs(a + b - 2 * cc)
                c[i] = (c[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else cc)) & 255
            cur = c
        else:
            raise ValueError("bad PNG row filter %d" % ft)
        out[y * rowlen:(y + 1) * rowlen] = cur
        prev = cur
    return out


def _deflate_up(px: bytes, h: int, rowlen: int) -> bytes:
    """Pixel rows compressed with the PNG 'Up' predictor on every row (``/Predictor 12``)."""
    lo, hi = _swar(rowlen)
    out = bytearray()
    prev = 0
    for y in range(h):
        v = int.from_bytes(px[y * rowlen:(y + 1) * rowlen], "little")
        out.append(2)
        out += _sub(v, prev, lo, hi).to_bytes(rowlen, "little")
        prev = v
    return zlib.compress(bytes(out), 6)


def _flate_image(w: int, h: int, cs: Any, px: bytes, colors: int) -> Tuple[Dict[str, Any], bytes]:
    d = {"Type": Name("XObject"), "Subtype": Name("Image"), "Width": w, "Height": h, "ColorSpace": cs,
         "BitsPerComponent": 8, "Filter": Name("FlateDecode"),
         "DecodeParms": {"Predictor": 12, "Colors": colors, "BitsPerComponent": 8, "Columns": w}}
    return d, _deflate_up(px, h, w * colors)


def _png(data: bytes) -> ImageData:
    pos, idat = 8, []
    w = h = bd = ct = il = 0
    plte, trns = b"", None
    while pos + 8 <= len(data):
        ln, typ = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8: pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct, _c, _f, il = struct.unpack(">IIBBBBB", body[:13])
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat.append(body)
        elif typ == b"IEND":
            break
    if not w or not h or not idat:
        raise ValueError("not a complete PNG")
    if il:
        raise ValueError("interlaced PNG: save it without interlacing")
    colors = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ct)
    if colors is None or bd not in (1, 2, 4, 8, 16) or (ct in (2, 4, 6) and bd < 8):
        raise ValueError("unsupported PNG (colour type %d, %d bits)" % (ct, bd))
    z = b"".join(idat)
    cs: Any = Name("DeviceGray") if ct in (0, 4) else Name("DeviceRGB")
    if ct == 3:
        cs = [Name("Indexed"), Name("DeviceRGB"), max(0, len(plte) // 3 - 1), plte[:len(plte) // 3 * 3]]
    base = {"Type": Name("XObject"), "Subtype": Name("Image"), "Width": w, "Height": h}
    if ct in (0, 2, 3) and (trns is None or ct != 3):
        d = dict(base, ColorSpace=cs, BitsPerComponent=bd, Filter=Name("FlateDecode"),
                 DecodeParms={"Predictor": 15, "Colors": colors, "BitsPerComponent": bd, "Columns": w})
        if trns is not None and len(trns) >= 2 * colors:      # one colour is transparent: a colour key mask
            vals = struct.unpack(">%dH" % colors, trns[:2 * colors])
            d["Mask"] = [v for v in vals for _ in (0, 1)]
        return ImageData(w, h, d, z)                            # the PNG's own data, as it is
    rowlen = (w * colors * bd + 7) // 8
    px = unfilter_png(zlib.decompressobj().decompress(z, h * (rowlen + 1)), h, rowlen, max(1, colors * bd // 8))
    if ct == 3:                                                  # a palette with transparency (bit depth 8)
        if bd != 8:
            return ImageData(w, h, dict(base, ColorSpace=cs, BitsPerComponent=bd, Filter=Name("FlateDecode")),
                             zlib.compress(bytes(px), 6))
        table = bytes(trns[i] if i < len(trns) else 255 for i in range(256))
        alpha = px.translate(table)
        d, enc = _flate_image(w, h, cs, px, 1)
        d["DecodeParms"]["Colors"] = 1
        sm = None if alpha.count(255) == len(alpha) else ImageData(w, h, *_flate_image(w, h, Name("DeviceGray"), alpha,
                                                                                        1))
        return ImageData(w, h, d, enc, sm)
    if bd == 16:
        px = px[0::2]
    if ct in (4, 6):
        n = colors - 1
        alpha = px[n::colors]
        col = bytearray(w * h * n)
        for k in range(n):
            col[k::n] = px[k::colors]
        px = col
        sm = None if alpha.count(255) == len(alpha) else ImageData(w, h, *_flate_image(w, h, Name("DeviceGray"), alpha,
                                                                                        1))
        return ImageData(w, h, *_flate_image(w, h, cs, px, n), smask=sm)
    return ImageData(w, h, *_flate_image(w, h, cs, px, colors))


def _jpeg(data: bytes) -> ImageData:
    i, adobe = 2, False
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        m = data[i + 1]
        if m in (0xD8, 0x01, 0xFF) or 0xD0 <= m <= 0xD7:
            i += 1 if m == 0xFF else 2
            continue
        ln = struct.unpack_from(">H", data, i + 2)[0]
        if m == 0xEE and data[i + 4:i + 9] == b"Adobe":
            adobe = True
        if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            _bpc, h, w, nc = struct.unpack_from(">BHHB", data, i + 4)
            cs = {1: "DeviceGray", 3: "DeviceRGB", 4: "DeviceCMYK"}.get(nc)
            if not cs or not w or not h:
                raise ValueError("unsupported JPEG (%d components)" % nc)
            d = {"Type": Name("XObject"), "Subtype": Name("Image"), "Width": w, "Height": h, "ColorSpace": Name(cs),
                 "BitsPerComponent": 8, "Filter": Name("DCTDecode")}
            if nc == 4 and adobe:
                d["Decode"] = [1, 0, 1, 0, 1, 0, 1, 0]
            return ImageData(w, h, d, data)
        i += 2 + ln
    raise ValueError("no frame header in the JPEG")


_IMG_CACHE: Dict[Tuple[str, float, int], ImageData] = {}


def load_image(path: str) -> ImageData:
    """A PNG or JPEG file as PDF image data (cached: a run embeds the same render in several datasheets)."""
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_mtime, st.st_size)
    if key in _IMG_CACHE:
        return _IMG_CACHE[key]
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        img = _png(data)
    elif data[:2] == b"\xff\xd8":
        img = _jpeg(data)
    else:
        raise ValueError("%s is neither PNG nor JPEG" % os.path.basename(path))
    if len(_IMG_CACHE) > 48:
        _IMG_CACHE.clear()
    _IMG_CACHE[key] = img
    return img


# --------------------------------------------------------------------------------------------------------------- #
# the document
# --------------------------------------------------------------------------------------------------------------- #
def _c(color: Any, op: bytes) -> bytes:
    c = rgb(color)
    return b"" if c is None else b"%s %s %s %s\n" % (_num(c[0]), _num(c[1]), _num(c[2]), op)


class Page:
    """One page: drawing in points from the top left corner."""

    def __init__(self, doc: "Doc", w: float, h: float):
        self.doc, self.w, self.h = doc, w, h
        self.ops: List[bytes] = []
        self.links: List[Tuple[Tuple[float, float, float, float], int, float]] = []

    def text(self, x: float, y: float, s: str, font: DocFont, size: float, color: Any = "#000000") -> None:
        """``s`` with its baseline at ``y``."""
        if not s:
            return
        op = b"BT\n" + _c(color, b"rg")
        if font.fake_bold:                     # outlined too; in its own graphics state (Tr outlives ET)
            op = b"q\n" + op + _c(color, b"RG") + b"2 Tr %s w\n" % _num(size * 0.03)
        op += b"/%s %s Tf\n1 0 0 1 %s %s Tm\n%s Tj\nET\n" % (font.key.encode(), _num(size), _num(x),
                                                              _num(self.h - y), font.operand(s))
        self.ops.append(op + (b"Q\n" if font.fake_bold else b""))

    def text_rotated(self, x: float, y: float, s: str, font: DocFont, size: float, color: Any, deg: float,
                     opacity: float = 1.0) -> None:
        a = math.radians(deg)
        ca, sa = math.cos(a), math.sin(a)
        gs = b"/%s gs\n" % self.doc.alpha(opacity).encode() if opacity < 1.0 else b""
        self.ops.append(b"q\n" + gs + b"BT\n" + _c(color, b"rg") + b"/%s %s Tf\n%s %s %s %s %s %s Tm\n%s Tj\nET\nQ\n" % (
            font.key.encode(), _num(size), _num(ca), _num(sa), _num(-sa), _num(ca), _num(x), _num(self.h - y),
            font.operand(s)))

    def rect(self, x: float, y: float, w: float, h: float, fill: Any = None, stroke: Any = None,
             lw: float = 0.5) -> None:
        if rgb(fill) is None and rgb(stroke) is None:
            return
        op = b"q\n" + _c(fill, b"rg") + _c(stroke, b"RG") + b"%s w\n" % _num(lw)
        op += b"%s %s %s %s re\n" % (_num(x), _num(self.h - y - h), _num(w), _num(h))
        op += b"B\n" if rgb(fill) is not None and rgb(stroke) is not None else b"f\n" if rgb(fill) is not None else b"S\n"
        self.ops.append(op + b"Q\n")

    def line(self, x1: float, y1: float, x2: float, y2: float, color: Any, lw: float = 0.5) -> None:
        if rgb(color) is None or lw <= 0:
            return
        self.ops.append(b"q\n" + _c(color, b"RG") + b"%s w\n%s %s m %s %s l S\nQ\n" % (
            _num(lw), _num(x1), _num(self.h - y1), _num(x2), _num(self.h - y2)))

    def image(self, key: str, x: float, y: float, w: float, h: float) -> None:
        self.ops.append(b"q\n%s 0 0 %s %s %s cm\n/%s Do\nQ\n" % (_num(w), _num(h), _num(x), _num(self.h - y - h),
                                                                 key.encode()))

    def form(self, key: str, bbox: Sequence[float], x: float, y: float, w: float, h: float) -> None:
        """A form (an imported page) scaled into the box (x, y, w, h)."""
        bw, bh = max(1e-6, bbox[2] - bbox[0]), max(1e-6, bbox[3] - bbox[1])
        sx, sy = w / bw, h / bh
        self.ops.append(b"q\n%s 0 0 %s %s %s cm\n/%s Do\nQ\n" % (
            _num(sx), _num(sy), _num(x - bbox[0] * sx), _num(self.h - y - h - bbox[1] * sy), key.encode()))

    def link(self, x: float, y: float, w: float, h: float, page_index: int, top: float = 0.0) -> None:
        """A link from this box to another page of the document (``top``: the point from the top to show)."""
        self.links.append(((x, self.h - y - h, x + w, self.h - y), page_index, top))


class Doc:
    """A PDF document: pages, fonts, images, imported pages, bookmarks."""

    def __init__(self, title: str = "", author: str = "", subject: str = "", creator: str = "PCB TestKit",
                 keywords: str = ""):
        self.info = {"Title": title, "Author": author, "Subject": subject, "Creator": creator,
                     "Producer": "PCB TestKit", "Keywords": keywords}
        self.pages: List[Page] = []
        self.fonts: Dict[Tuple[int, bool], DocFont] = {}
        self.images: Dict[str, Tuple[str, ImageData]] = {}
        self.forms: Dict[Tuple[str, int], Tuple[str, List[float]]] = {}
        self.outline: List[Tuple[str, int, float]] = []
        self.w = Writer()
        self._form_refs: Dict[str, Ref] = {}
        self.gstates: Dict[float, str] = {}
        self._bold: Dict[int, DocFont] = {}

    def alpha(self, a: float) -> str:
        """The resource name of a graphics state that paints with opacity ``a``."""
        a = round(max(0.0, min(1.0, a)), 3)
        if a not in self.gstates:
            self.gstates[a] = "GS%d" % (len(self.gstates) + 1)
        return self.gstates[a]

    def font(self, font: Any, fake_bold: bool = False) -> DocFont:
        """The font as this document uses it; ``fake_bold``: the same font drawn bold (outlined), sharing its
        resource and glyphs."""
        k = (id(font), False)
        if k not in self.fonts:
            self.fonts[k] = DocFont(font, "F%d" % (len(self.fonts) + 1))
        if not fake_bold:
            return self.fonts[k]
        if id(font) not in self._bold:
            b = copy.copy(self.fonts[k])                    # same key, same glyph set
            b.fake_bold = True
            self._bold[id(font)] = b
        return self._bold[id(font)]

    def image(self, path: str) -> Tuple[str, int, int]:
        """(resource name, width px, height px) of a PNG or JPEG file."""
        ap = os.path.abspath(path)
        if ap not in self.images:
            self.images[ap] = ("Im%d" % (len(self.images) + 1), load_image(path))
        key, img = self.images[ap]
        return key, img.w, img.h

    def pdf_page(self, path: str, index: int = 0) -> Tuple[str, List[float]]:
        """(resource name, bounding box) of a page of another PDF (``index`` from 0)."""
        ap = os.path.abspath(path)
        k = (ap, index)
        if k not in self.forms:
            from .pdfread import import_page
            ref, bbox = import_page(self.w, path, index)
            key = "Fm%d" % (len(self.forms) + 1)
            self._form_refs[key] = ref
            self.forms[k] = (key, bbox)
        return self.forms[k]

    def page(self, w: float, h: float) -> Page:
        p = Page(self, w, h)
        self.pages.append(p)
        return p

    def bookmark(self, title: str, page_index: int, top: float = 0.0) -> None:
        self.outline.append((title, page_index, top))

    def tobytes(self) -> bytes:
        w = self.w
        font_refs = {f.key: w.reserve() for f in self.fonts.values()}
        xobj: Dict[str, Ref] = dict(self._form_refs)
        for key, img in self.images.values():
            sm = None
            if img.smask is not None:
                sm = w.raw_stream(img.smask.d, img.smask.data)
            d = dict(img.d)
            if sm is not None:
                d["SMask"] = sm
            xobj[key] = w.raw_stream(d, img.data)
        res: Dict[str, Any] = {"ProcSet": [Name("PDF"), Name("Text"), Name("ImageB"), Name("ImageC"),
                                           Name("ImageI")]}
        if font_refs:
            res["Font"] = dict(font_refs)
        if xobj:
            res["XObject"] = xobj
        if self.gstates:
            res["ExtGState"] = {k: {"Type": Name("ExtGState"), "ca": a, "CA": a} for a, k in self.gstates.items()}
        res_ref = w.add(res)
        pages_ref = w.reserve()
        page_refs = [w.reserve() for _ in self.pages]
        for p, ref in zip(self.pages, page_refs):
            content = w.stream({}, b"".join(p.ops))
            d: Dict[str, Any] = {"Type": Name("Page"), "Parent": pages_ref, "MediaBox": [0, 0, p.w, p.h],
                                 "Resources": res_ref, "Contents": content}
            annots = []
            for rect, target, top in p.links:
                if 0 <= target < len(page_refs):
                    tp = self.pages[target]
                    annots.append(w.add({"Type": Name("Annot"), "Subtype": Name("Link"), "Rect": list(rect),
                                         "Border": [0, 0, 0],
                                         "Dest": [page_refs[target], Name("XYZ"), None, tp.h - top, None]}))
            if annots:
                d["Annots"] = annots
            w.put(ref, d)
        for f in self.fonts.values():                       # after the pages: their glyphs are known now
            f.write(w, font_refs[f.key])
        w.put(pages_ref, {"Type": Name("Pages"), "Kids": page_refs, "Count": len(page_refs)})
        cat: Dict[str, Any] = {"Type": Name("Catalog"), "Pages": pages_ref,
                               "ViewerPreferences": {"DisplayDocTitle": True}}
        marks = [(t, i, top) for t, i, top in self.outline if 0 <= i < len(page_refs)]
        if marks:
            root = w.reserve()
            refs = [w.reserve() for _ in marks]
            for k, ((t, i, top), ref) in enumerate(zip(marks, refs)):
                it: Dict[str, Any] = {"Title": t, "Parent": root,
                                      "Dest": [page_refs[i], Name("XYZ"), None, self.pages[i].h - top, None]}
                if k:
                    it["Prev"] = refs[k - 1]
                if k + 1 < len(refs):
                    it["Next"] = refs[k + 1]
                w.put(ref, it)
            w.put(root, {"Type": Name("Outlines"), "First": refs[0], "Last": refs[-1], "Count": len(refs)})
            cat["Outlines"] = root
            cat["PageMode"] = Name("UseOutlines")
        info = w.add({k: v for k, v in self.info.items() if v})
        return w.tobytes(w.add(cat), info)

    def save(self, path: str) -> str:
        data = self.tobytes()
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
        return path
