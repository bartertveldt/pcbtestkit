"""One page of another PDF as a form XObject of the PDF being written: a letterhead under the datasheets.

Standard library only. It reads what PDF writers make today: classic and compressed cross-reference sections (the
objects are found by scanning the file, so a damaged cross-reference does not matter), object streams, Flate /
ASCIIHex / ASCII85 / RunLength data, inherited page resources. Encrypted files are refused. The page's resources
(fonts, images, colour spaces, ...) are copied as they are.
"""
from __future__ import annotations

import re
import zlib
from typing import Any, Dict, List, Tuple

from .pdfdoc import Name, Ref, Writer, ser, unfilter_png

WS = b"\x00\t\n\x0c\r "
DELIM = b"()<>[]{}/%"
MAX_BYTES = 64 << 20


class PdfError(ValueError):
    pass


class PRef(object):
    """A reference inside the PDF being read."""
    __slots__ = ("n",)

    def __init__(self, n: int):
        self.n = n


class Real(float):
    """A real number that keeps its own spelling when it is written again."""
    src = b""


class Stream(object):
    __slots__ = ("d", "raw")

    def __init__(self, d: Dict[str, Any], raw: bytes):
        self.d, self.raw = d, raw


_NUM = re.compile(rb"[+-]?(\d+\.?\d*|\.\d+)")
_INT_REF = re.compile(rb"\s*(\d+)\s+(\d+)\s+R(?=[\s/\[\]<>()%]|$)")
_OBJ = re.compile(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj(?=[\s/\[<(%])")


def _skip(b: bytes, i: int) -> int:
    n = len(b)
    while i < n:
        c = b[i]
        if c in WS:
            i += 1
        elif c == 0x25:                         # % comment
            while i < n and b[i] not in b"\r\n":
                i += 1
        else:
            break
    return i


def _token_end(b: bytes, i: int) -> int:
    n = len(b)
    while i < n and b[i] not in WS and b[i] not in DELIM:
        i += 1
    return i


def parse(b: bytes, i: int, depth: int = 0) -> Tuple[Any, int]:
    """The object at ``i`` and where it ends."""
    if depth > 64:
        raise PdfError("objects nested too deep")
    i = _skip(b, i)
    if i >= len(b):
        raise PdfError("unexpected end of data")
    c = b[i:i + 1]
    if c == b"/":
        j = _token_end(b, i + 1)
        raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), b[i + 1:j])
        return Name(raw.decode("latin-1")), j
    if c == b"(":
        out, j, lvl = bytearray(), i + 1, 1
        esc = {ord("n"): b"\n", ord("r"): b"\r", ord("t"): b"\t", ord("b"): b"\b", ord("f"): b"\f"}
        while j < len(b):
            ch = b[j]
            if ch == 0x5C:                       # backslash
                j += 1
                if j >= len(b):
                    break
                e = b[j]
                if e in esc:
                    out += esc[e]
                    j += 1
                elif 0x30 <= e <= 0x37:
                    k = j
                    while k < len(b) and k < j + 3 and 0x30 <= b[k] <= 0x37:
                        k += 1
                    out.append(int(b[j:k], 8) & 255)
                    j = k
                elif e in b"\r\n":
                    j += 2 if b[j:j + 2] == b"\r\n" else 1
                else:
                    out.append(e)
                    j += 1
                continue
            if ch == 0x28:
                lvl += 1
            elif ch == 0x29:
                lvl -= 1
                if lvl == 0:
                    return bytes(out), j + 1
            out.append(ch)
            j += 1
        raise PdfError("unterminated string")
    if c == b"<":
        if b[i + 1:i + 2] == b"<":
            d: Dict[str, Any] = {}
            j = i + 2
            while True:
                j = _skip(b, j)
                if b[j:j + 2] == b">>":
                    return d, j + 2
                k, j = parse(b, j, depth + 1)
                if not isinstance(k, Name):
                    raise PdfError("dictionary key is not a name")
                v, j = parse(b, j, depth + 1)
                d[str(k)] = v
        j = b.find(b">", i)
        if j < 0:
            raise PdfError("unterminated hex string")
        h = re.sub(rb"[^0-9A-Fa-f]", b"", b[i + 1:j])
        if len(h) % 2:
            h += b"0"
        return bytes.fromhex(h.decode()), j + 1
    if c == b"[":
        arr: List[Any] = []
        j = i + 1
        while True:
            j = _skip(b, j)
            if b[j:j + 1] == b"]":
                return arr, j + 1
            if j >= len(b):
                raise PdfError("unterminated array")
            v, j = parse(b, j, depth + 1)
            arr.append(v)
    m = _NUM.match(b, i)
    if m:
        tok = m.group(0)
        j = m.end()
        if b"." not in tok:
            r = _INT_REF.match(b, i)
            if r:
                return PRef(int(r.group(1))), r.end()
            return int(tok), j
        v = Real(float(tok))
        v.src = tok
        return v, j
    j = _token_end(b, i)
    word = b[i:j]
    if word == b"true":
        return True, j
    if word == b"false":
        return False, j
    if word == b"null":
        return None, j
    raise PdfError("unexpected %r" % b[i:i + 12])


def _inflate(data: bytes) -> bytes:
    """Flate data, at most MAX_BYTES of it; a damaged stream gives what inflates before the damage."""
    try:
        return zlib.decompressobj().decompress(data, MAX_BYTES)
    except zlib.error:
        z, out, pos, step = zlib.decompressobj(), bytearray(), 0, 4096
        while pos < len(data) and len(out) < MAX_BYTES:
            before = z.copy()
            try:
                out += z.decompress(data[pos:pos + step])
                pos += step
            except zlib.error:
                if step == 1:
                    break
                z, step = before, 1                    # the damaged block again, a byte at a time
        return bytes(out[:MAX_BYTES])


def _decode(s: Stream, resolve) -> bytes:
    data = s.raw
    filters = resolve(s.d.get("Filter"))
    parms = resolve(s.d.get("DecodeParms"))
    if not isinstance(filters, list):
        filters = [filters] if filters else []
    if not isinstance(parms, list):
        parms = [parms] * len(filters)
    for f, p in zip(filters, parms + [None] * len(filters)):
        f = str(resolve(f))
        p = resolve(p) or {}
        if f in ("FlateDecode", "Fl"):
            out = _inflate(data)
            pred = int(resolve(p.get("Predictor", 1)) or 1) if isinstance(p, dict) else 1
            if pred >= 10:
                cols = int(resolve(p.get("Columns", 1)) or 1)
                colors = int(resolve(p.get("Colors", 1)) or 1)
                bpc = int(resolve(p.get("BitsPerComponent", 8)) or 8)
                rowlen = (cols * colors * bpc + 7) // 8
                out = bytes(unfilter_png(out, len(out) // (rowlen + 1), rowlen, max(1, colors * bpc // 8)))
            elif pred == 2:
                raise PdfError("TIFF predictor not supported")
            data = out
        elif f in ("ASCIIHexDecode", "AHx"):
            h = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
            data = bytes.fromhex((h + b"0" * (len(h) % 2)).decode())
        elif f in ("ASCII85Decode", "A85"):
            import base64
            t = re.sub(rb"\s", b"", data)
            if t.startswith(b"<~"):
                t = t[2:]
            t = t.split(b"~>")[0]
            data = base64.a85decode(t)
        elif f in ("RunLengthDecode", "RL"):
            out, i = bytearray(), 0
            while i < len(data):
                n = data[i]
                if n == 128:
                    break
                if n < 128:
                    out += data[i + 1:i + 2 + n]
                    i += n + 2
                else:
                    out += data[i + 1:i + 2] * (257 - n)
                    i += 2
            data = bytes(out)
        else:
            raise PdfError("data compressed with %s is not supported" % f)
    return data


class Reader:
    """The objects, trailer and pages of a PDF file."""

    def __init__(self, path: str):
        with open(path, "rb") as fh:
            data = fh.read()
        if not data.lstrip()[:5] == b"%PDF-":
            raise PdfError("not a PDF file")
        self.data = data
        self.objs: Dict[int, Any] = {}
        trailers: List[Dict[str, Any]] = []
        pos = 0
        while True:
            m = _OBJ.search(data, pos)
            if not m:
                break
            try:
                v, end = self._indirect(m.end())
            except (PdfError, IndexError, ValueError):
                pos = m.end()
                continue
            self.objs[int(m.group(1))] = v
            if isinstance(v, Stream) and v.d.get("Type") == "XRef":
                trailers.append(v.d)
            pos = end
        for t in re.finditer(rb"trailer\s*<<", data):
            try:
                d, _ = parse(data, t.end() - 2)
                trailers.append(d)
            except (PdfError, IndexError, ValueError):
                pass
        for n, v in list(self.objs.items()):                  # object streams
            if isinstance(v, Stream) and v.d.get("Type") == "ObjStm":
                try:
                    self._objstm(v)
                except (PdfError, IndexError, ValueError):
                    continue
        if any("Encrypt" in t for t in trailers):
            raise PdfError("the PDF is encrypted")
        root = next((t["Root"] for t in reversed(trailers) if "Root" in t), None)
        if root is None:                                       # no trailer: the catalog itself
            root = next((PRef(n) for n, v in sorted(self.objs.items()) if isinstance(v, dict) and
                         v.get("Type") == "Catalog"), None)
        cat = self.resolve(root)
        if not isinstance(cat, dict) or "Pages" not in cat:
            raise PdfError("no page tree")
        self.pages: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
        self._walk(cat["Pages"], {}, set())
        if not self.pages:
            raise PdfError("the PDF has no pages")

    def _indirect(self, i: int) -> Tuple[Any, int]:
        b = self.data
        v, j = parse(b, i)
        j = _skip(b, j)
        if isinstance(v, dict) and b.startswith(b"stream", j):
            j += 6
            if b[j:j + 2] == b"\r\n":
                j += 2
            elif b[j:j + 1] in (b"\n", b"\r"):
                j += 1
            ln = v.get("Length")
            end = -1
            if isinstance(ln, int) and not isinstance(ln, bool) and 0 <= ln <= len(b) - j:
                k = _skip(b, j + ln)
                if b.startswith(b"endstream", k):
                    end = j + ln
            if end < 0:
                k = b.find(b"endstream", j)
                if k < 0:
                    raise PdfError("stream without end")
                end = k
                if b[end - 2:end] == b"\r\n":
                    end -= 2
                elif b[end - 1:end] in (b"\n", b"\r"):
                    end -= 1
            v = Stream(v, b[j:end])
            j = b.find(b"endstream", end) + 9
        k = _skip(b, j)
        if b.startswith(b"endobj", k):
            j = k + 6
        return v, j

    def _objstm(self, s: Stream) -> None:
        data = _decode(s, self.resolve)
        n, first = int(self.resolve(s.d.get("N", 0))), int(self.resolve(s.d.get("First", 0)))
        nums = [int(x) for x in data[:first].split()]
        for k in range(min(n, len(nums) // 2)):
            num, off = nums[2 * k], nums[2 * k + 1]
            if num in self.objs:
                continue
            try:
                self.objs[num] = parse(data, first + off)[0]
            except (PdfError, IndexError, ValueError):
                continue

    def resolve(self, v: Any, depth: int = 0) -> Any:
        while isinstance(v, PRef) and depth < 32:
            v = self.objs.get(v.n)
            depth += 1
        return v

    def _walk(self, node: Any, inh: Dict[str, Any], seen: set) -> None:
        if isinstance(node, PRef):
            if node.n in seen:
                return
            seen.add(node.n)
        nd = self.resolve(node)
        if not isinstance(nd, dict):
            return
        inh = dict(inh)
        for k in ("Resources", "MediaBox", "CropBox", "Rotate"):
            if k in nd:
                inh[k] = nd[k]
        kids = self.resolve(nd.get("Kids"))
        if nd.get("Type") == "Pages" or isinstance(kids, list):
            for kid in kids or []:
                self._walk(kid, inh, seen)
        else:
            self.pages.append((nd, inh))

    def content(self, page: Dict[str, Any]) -> bytes:
        c = self.resolve(page.get("Contents"))
        parts = c if isinstance(c, list) else [c]
        out = []
        for p in parts:
            s = self.resolve(p)
            if isinstance(s, Stream):
                out.append(_decode(s, self.resolve))
        return b"\n".join(out)

    def copy(self, w: Writer, v: Any, memo: Dict[int, Ref]) -> Any:
        """``v`` and everything it refers to, as objects of the PDF being written."""
        if isinstance(v, PRef):
            if v.n in memo:
                return memo[v.n]
            if len(memo) > 20000:
                raise PdfError("the page refers to too many objects")
            ref = w.reserve()
            memo[v.n] = ref
            t = self.objs.get(v.n)
            if isinstance(t, Stream):
                d = {k: self.copy(w, x, memo) for k, x in t.d.items() if k != "Length"}
                w.raw_stream(d, t.raw, ref=ref)
            else:
                w.put(ref, self.copy(w, t, memo))
            return ref
        if isinstance(v, dict):
            return {k: self.copy(w, x, memo) for k, x in v.items() if k != "Parent"}
        if isinstance(v, list):
            return [self.copy(w, x, memo) for x in v]
        if isinstance(v, Stream):
            raise PdfError("a stream that is not an indirect object")
        return v


def import_page(w: Writer, path: str, index: int = 0) -> Tuple[Ref, List[float]]:
    """Page ``index`` (from 0; past the end: the last page) of the PDF at ``path`` as a form XObject in ``w``.
    Returns (its reference, its bounding box in points)."""
    rd = Reader(path)
    page, inh = rd.pages[max(0, min(index, len(rd.pages) - 1))]
    box = rd.resolve(inh.get("CropBox") or inh.get("MediaBox")) or [0, 0, 595.28, 841.89]
    box = [float(rd.resolve(x) or 0) for x in box][:4]
    x0, y0, x1, y1 = min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])
    content = rd.content(page)
    rot = int(rd.resolve(inh.get("Rotate")) or 0) % 360
    bbox = [x0, y0, x1, y1]
    if rot in (90, 180, 270):                         # upright, the way a viewer shows the page
        m = {90: [0, -1, 1, 0, -y0, x1], 180: [-1, 0, 0, -1, x1, y1], 270: [0, 1, -1, 0, y1, -x0]}[rot]
        content = b"q " + b" ".join(ser(v) for v in m) + b" cm\n" + content + b"\nQ"
        bw, bh = x1 - x0, y1 - y0
        bbox = [0.0, 0.0, bh, bw] if rot in (90, 270) else [0.0, 0.0, bw, bh]
    res = rd.copy(w, inh.get("Resources") or {}, {})
    if not isinstance(res, (dict, Ref)):
        res = {}
    ref = w.stream({"Type": Name("XObject"), "Subtype": Name("Form"), "BBox": bbox, "Matrix": [1, 0, 0, 1, 0, 0],
                    "Resources": res}, content)
    return ref, bbox


def page_count(path: str) -> int:
    return len(Reader(path).pages)

