"""PDF datasheets in your own style (A9): the PDF writer (fonts, images, links, bookmarks), the letterhead reader,
the style file and its checks, the layout, the book, the CLI, the MCP tool and the build."""
import glob
import json
import os
import re
import shutil
import struct
import sys
import tempfile
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))

import make_sample  # noqa: E402
from pcbtestkit import datasheet_pdf as DP  # noqa: E402
from pcbtestkit import pdfdoc as P  # noqa: E402
from pcbtestkit import pdfread as R  # noqa: E402

FONT_CANDIDATES = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:\\Windows\\Fonts\\arial.ttf"]
FONT_CANDIDATES += sorted(glob.glob("/usr/share/fonts/truetype/*/*.ttf"))[:5]


def _font():
    for f in FONT_CANDIDATES:
        if os.path.isfile(f):
            try:
                P.TrueType(f)
                return f
            except ValueError:
                continue
    return None


TTF = _font()


def check_pdf(test, path_or_bytes):
    """The file's own structure: header, every cross-reference offset at its object, startxref, %%EOF; then read
    back with pdfread. Returns the reader."""
    data = path_or_bytes
    if isinstance(path_or_bytes, str):
        with open(path_or_bytes, "rb") as fh:
            data = fh.read()
    test.assertTrue(data.startswith(b"%PDF-1.7\n"))
    test.assertTrue(data.endswith(b"%%EOF\n"))
    sx = int(re.search(rb"startxref\n(\d+)\n%%EOF\n$", data).group(1))
    test.assertEqual(data[sx:sx + 5], b"xref\n")
    m = re.match(rb"xref\n0 (\d+)\n", data[sx:])
    n = int(m.group(1))
    table = data[sx + m.end(): sx + m.end() + 20 * n]
    for i in range(1, n):
        off = int(table[20 * i: 20 * i + 10])
        test.assertTrue(data[off:].startswith(b"%d 0 obj\n" % i), "object %d not at its offset" % i)
    tmp = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    tmp.write(data)
    tmp.close()
    try:
        return R.Reader(tmp.name)
    finally:
        os.unlink(tmp.name)


def page_texts(rd):
    """The text shown with the standard fonts, per page."""
    out = []
    for page, _inh in rd.pages:
        c = rd.content(page)
        lits = re.findall(rb"\(((?:[^()\\]|\\.)*)\)\s*Tj", c)
        out.append(" ".join(re.sub(rb"\\(.)", rb"\1", s).decode("cp1252") for s in lits))
    return out


def png_bytes(w, h, ct, rows, bd=8, palette=b"", trns=None):
    """A PNG whose rows use every filter type in turn (0-4), written the way an encoder does."""
    colors = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    bpp = max(1, colors * bd // 8)
    raw = bytearray()
    prev = bytes(len(rows[0]))
    for y, row in enumerate(rows):
        ft = y % 5
        out = bytearray()
        for i, x in enumerate(row):
            a = row[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 0:
                p = 0
            elif ft == 1:
                p = a
            elif ft == 2:
                p = b
            elif ft == 3:
                p = (a + b) // 2
            else:
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                p = a if pa <= pb and pa <= pc else b if pb <= pc else c
            out.append((x - p) & 255)
        raw.append(ft)
        raw += out
        prev = row

    def chunk(t, body):
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)
    data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, bd, ct, 0, 0, 0))
    if palette:
        data += chunk(b"PLTE", palette)
    if trns is not None:
        data += chunk(b"tRNS", trns)
    return data + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b"")


def item(title="Holding jig", kind="printed", n_rows=6, **extra):
    it = {"id": title.replace(" ", "_") + ".stl", "file": title.replace(" ", "_") + ".stl", "kind": kind,
          "title": title, "summary": "What %s is." % title, "files": [title.replace(" ", "_") + ".stl"],
          "sections": [{"title": "What it is", "text": "A printed part.", "rows": [("Used for", "soldering"),
                                                                                ("Size", "10 x 20 x 3 mm")]},
                       {"title": "Pockets", "table": {"head": ["Part", "Size (mm)", "Depth (mm)"],
                                                      "rows": [["C%d" % i, "3.2 x 1.6", "%.1f" % (i / 10.0)]
                                                               for i in range(n_rows)]}},
                       {"title": "Assembly", "list": ["Print it.", "Clean it."]},
                       {"title": "Life and care", "rows": [("Rated life", "5000 cycles")]}]}
    it.update(extra)
    return it


class TestPdfWriter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_pdf_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_document_structure_links_and_bookmarks(self):
        d = P.Doc(title="T", creator="PCB TestKit")
        f = d.font(P.load_font("helvetica"))
        a = d.page(595.28, 841.89)
        a.text(50, 60, "Hello (world) \\ back", f, 12)
        a.rect(50, 100, 100, 20, fill="#14845a", stroke="#000")
        a.line(50, 130, 150, 130, "#d3d8df", 0.5)
        a.link(50, 100, 100, 20, 1)
        b = d.page(595.28, 841.89)
        b.text(50, 60, "Second", f, 12)
        d.bookmark("First", 0)
        d.bookmark("Zweite Seite \u2013 \u00fc", 1, 100)
        data = d.tobytes()
        rd = check_pdf(self, data)
        self.assertEqual(len(rd.pages), 2)
        self.assertEqual(page_texts(rd)[0], "Hello (world) \\ back")
        ann = rd.resolve(rd.pages[0][0]["Annots"])
        dest = rd.resolve(ann[0])["Dest"]
        self.assertIs(rd.resolve(dest[0]), rd.pages[1][0])                  # the link goes to the second page
        cat = next(v for v in rd.objs.values() if isinstance(v, dict) and v.get("Type") == "Catalog")
        self.assertEqual(rd.resolve(cat["Outlines"])["Count"], 2)
        titles = [rd.resolve(v).get("Title") for v in rd.objs.values() if isinstance(v, dict) and "Title" in v
                  and "Parent" in v]
        self.assertIn("Zweite Seite \u2013 \u00fc".encode("utf-16-be"), [t[2:] for t in titles if t[:2] == b"\xfe\xff"])

    def test_same_bytes_every_time(self):
        def make():
            d = P.Doc(title="x")
            f = d.font(P.load_font("times", bold=True))
            d.page(200, 200).text(10, 20, "same", f, 9)
            return d.tobytes()
        self.assertEqual(make(), make())
        self.assertNotIn(b"CreationDate", make())

    def test_standard_font_text_is_windows_1252(self):
        f = P.load_font("helvetica")
        self.assertEqual(P._winansi("\u2265 5 \u00b5m \u03a9 \u2013 \u00e9 \u4e2d"), b">= 5 \xb5m Ohm \x96 \xe9 ?")
        self.assertAlmostEqual(f.width("Hi", 10), (722 + 222) / 100.0)
        self.assertAlmostEqual(f.width("\u00e9", 10), 5.56)                   # an accented letter: its base letter
        self.assertEqual(P.load_font("courier").width("anything", 10), 48.0)

    def test_png_rows_unfiltered_for_every_filter(self):
        import random
        rnd = random.Random(7)
        for bpp, w in ((1, 9), (3, 7), (4, 33)):
            rows = [bytes(rnd.randrange(256) for _ in range(w * bpp)) for _ in range(11)]
            ct = {1: 0, 3: 2, 4: 6}[bpp]
            data = png_bytes(w, len(rows), ct, rows)
            idat = _idat(data)
            self.assertEqual(bytes(P.unfilter_png(idat, len(rows), w * bpp, bpp)), b"".join(rows))

    def test_png_with_alpha_becomes_a_soft_mask(self):
        w, h = 6, 5
        rows = [bytes(v for x in range(w) for v in (x * 40, y * 50, 200, 255 if x < 3 else 80)) for y in range(h)]
        path = os.path.join(self.tmp, "a.png")
        with open(path, "wb") as fh:
            fh.write(png_bytes(w, h, 6, rows))
        img = P.load_image(path)
        self.assertIsNotNone(img.smask)
        s = R.Stream(dict(img.d), img.data)
        rgb = R._decode(s, lambda v: v)
        self.assertEqual(rgb, b"".join(bytes(r[i] for i in range(len(r)) if i % 4 != 3) for r in rows))
        alpha = R._decode(R.Stream(dict(img.smask.d), img.smask.data), lambda v: v)
        self.assertEqual(alpha, b"".join(r[3::4] for r in rows))
        opaque = os.path.join(self.tmp, "o.png")
        with open(opaque, "wb") as fh:
            fh.write(png_bytes(w, h, 6, [bytes(v if i % 4 != 3 else 255 for i, v in enumerate(r)) for r in rows]))
        self.assertIsNone(P.load_image(opaque).smask)                          # all opaque: no mask

    def test_png_rgb_is_embedded_as_it_is_and_palette_and_jpeg(self):
        rows = [bytes([10, 20, 30] * 4) for _ in range(3)]
        p = os.path.join(self.tmp, "rgb.png")
        with open(p, "wb") as fh:
            fh.write(png_bytes(4, 3, 2, rows))
        img = P.load_image(p)
        self.assertEqual(img.d["DecodeParms"]["Predictor"], 15)
        self.assertEqual(zlib.decompress(img.data), _idat_raw(p))
        pal = os.path.join(self.tmp, "pal.png")
        with open(pal, "wb") as fh:
            fh.write(png_bytes(3, 2, 3, [b"\x00\x01\x02", b"\x02\x01\x00"], palette=b"\xff\x00\x00\x00\xff\x00"
                                                                                    b"\x00\x00\xff", trns=b"\x00"))
        pimg = P.load_image(pal)
        self.assertEqual(pimg.d["ColorSpace"][0], "Indexed")
        self.assertEqual(R._decode(R.Stream(pimg.smask.d, pimg.smask.data), lambda v: v), b"\x00\xff\xff\xff\xff\x00")
        jpg = os.path.join(self.tmp, "x.jpg")
        with open(jpg, "wb") as fh:                                           # SOI, SOF0 (8 bit, 2 x 3, 3 comps), EOI
            fh.write(b"\xff\xd8\xff\xc0\x00\x11\x08\x00\x02\x00\x03\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01\xff\xd9")
        j = P.load_image(jpg)
        self.assertEqual((j.w, j.h, j.d["Filter"], j.d["ColorSpace"]), (3, 2, "DCTDecode", "DeviceRGB"))
        bad = os.path.join(self.tmp, "i.png")
        data = bytearray(png_bytes(2, 2, 2, [bytes(6)] * 2))
        data[28] = 1                                                          # interlaced
        with open(bad, "wb") as fh:
            fh.write(bytes(data))
        with self.assertRaisesRegex(ValueError, "interlaced"):
            P.load_image(bad)

    @unittest.skipUnless(TTF, "no TrueType font on this computer")
    def test_truetype_subset_embedded_with_its_unicode_map(self):
        tt = P.TrueType(TTF)
        used = [g for g, _ in tt.gids("Hello \u00b5")]
        sub = tt.subset(used)
        self.assertEqual(sum(struct.unpack(">%dI" % (len(sub) // 4), sub)) & 0xFFFFFFFF, 0xB1B0AFBA)
        self.assertLess(len(sub), len(tt.data))
        n, = struct.unpack_from(">H", sub, 4)                                 # the subset's own glyph table
        tabs = {sub[12 + 16 * i:16 + 16 * i].decode("latin-1"): struct.unpack_from(">II", sub, 20 + 16 * i)
                for i in range(n)}
        self.assertNotIn("cmap", tabs)
        lo, ln = tabs["loca"]
        fmt = struct.unpack_from(">h", sub, tabs["head"][0] + 50)[0]
        loca = (struct.unpack_from(">%dI" % (tt.ng + 1), sub, lo) if fmt else
                [2 * v for v in struct.unpack_from(">%dH" % (tt.ng + 1), sub, lo)])
        kept = {g for g in range(tt.ng) if loca[g + 1] > loca[g]}
        self.assertTrue(set(g for g in used if tt.loca[g + 1] > tt.loca[g]) <= kept)
        self.assertLess(len(kept), 40)                                         # (composite glyphs bring their parts)
        d = P.Doc()
        f = d.font(tt)
        bold = d.font(tt, fake_bold=True)
        pg = d.page(300, 200)
        pg.text(10, 30, "Hello \u00b5", f, 12)
        pg.text(10, 60, "Hello", bold, 12)
        rd = check_pdf(self, d.tobytes())
        fonts = [v for v in rd.objs.values() if isinstance(v, dict) and v.get("Subtype") == "Type0"]
        self.assertEqual(len(fonts), 1)
        tu = R._decode(rd.resolve(fonts[0]["ToUnicode"]), rd.resolve)
        self.assertIn(b"<%04X> <0048>" % tt.cmap[ord("H")], tu)
        c = rd.content(rd.pages[0][0])
        self.assertIn(b"2 Tr", c)                                              # the drawn bold, and only there:
        self.assertLess(c.index(b"q\nBT"), c.index(b"2 Tr"))                  # in its own graphics state
        self.assertEqual(c.count(b"2 Tr"), 1)
        self.assertTrue(c.rstrip().endswith(b"Q"))
        self.assertRegex(str(fonts[0]["BaseFont"]), r"^[A-Z]{6}\+")

    def test_fonts_that_cannot_be_used(self):
        p = os.path.join(self.tmp, "x.ttf")
        with open(p, "wb") as fh:
            fh.write(b"OTTO" + bytes(64))
        with self.assertRaisesRegex(ValueError, "CFF"):
            P.TrueType(p)
        with open(p, "wb") as fh:
            fh.write(b"nope" + bytes(64))
        with self.assertRaisesRegex(ValueError, "not a TrueType"):
            P.TrueType(p)


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _idat(data):
    out, pos = b"", 8
    while pos < len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        if data[pos + 4:pos + 8] == b"IDAT":
            out += data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
    return zlib.decompress(out)


def _idat_raw(path):
    with open(path, "rb") as fh:
        return _idat(fh.read())


def letterhead(path, rotate=0):
    d = P.Doc()
    f = d.font(P.load_font("times", bold=True))
    pg = d.page(595.28, 841.89)
    pg.rect(0, 0, 595.28, 60, fill="#123a6b")
    pg.text(40, 40, "ACME letterhead", f, 20, "#ffffff")
    data = d.tobytes()
    if rotate:
        assert b"/Type /Page/Parent" in data
        data = data.replace(b"/Type /Page/Parent", b"/Type /Page/Rotate %d/Parent" % rotate)   # (offsets move)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def objstm_pdf(path, encrypt=False):
    """A PDF 1.5 the way newer writers make it: the catalog and pages in an object stream, a cross-reference
    stream, no trailer dictionary."""
    content = zlib.compress(b"0 0 1 rg 10 10 50 50 re f")
    objs = {1: b"<</Type/Catalog/Pages 2 0 R>>", 2: b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            3: b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]/Contents 4 0 R/Resources<<>>>>"}
    body = b""
    head = []
    for n in (1, 2, 3):
        head.append(b"%d %d" % (n, len(body)))
        body += objs[n] + b"\n"
    hdr = b" ".join(head) + b"\n"
    stm = zlib.compress(hdr + body)
    out = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    off4 = len(out)
    out += b"4 0 obj\n<</Length %d/Filter/FlateDecode>>stream\n" % len(content) + content + b"\nendstream\nendobj\n"
    off5 = len(out)
    out += b"5 0 obj\n<</Type/ObjStm/N 3/First %d/Length %d/Filter/FlateDecode>>stream\n" % (len(hdr), len(stm))
    out += stm + b"\nendstream\nendobj\n"
    off6 = len(out)
    rows = [b"\x00\x00\x00\x00\xff\xff"] + [b"\x02" + struct.pack(">I", 5) + bytes([i]) for i in range(3)]
    rows += [b"\x01" + struct.pack(">I", off4) + b"\x00", b"\x01" + struct.pack(">I", off5) + b"\x00",
             b"\x01" + struct.pack(">I", off6) + b"\x00"]
    xd = b"".join(rows)
    enc = b"/Encrypt<</Filter/Standard>>" if encrypt else b""
    out += (b"6 0 obj\n<</Type/XRef/Size 7/W[1 4 1]/Root 1 0 R%s/Length %d>>stream\n" % (enc, len(xd)) + xd +
            b"\nendstream\nendobj\nstartxref\n%d\n%%%%EOF\n" % off6)
    with open(path, "wb") as fh:
        fh.write(bytes(out))
    return path


class TestLetterhead(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_lh_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _import(self, src, index=0):
        d = P.Doc()
        key, bbox = d.pdf_page(src, index)
        d.page(612, 792).form(key, bbox, 0, 0, 612, 792)
        rd = check_pdf(self, d.tobytes())
        res = rd.resolve(rd.pages[0][1]["Resources"])
        form = rd.resolve(rd.resolve(res["XObject"])[key])
        self.assertEqual(form.d["Subtype"], "Form")
        return R._decode(form, rd.resolve), [float(x) for x in form.d["BBox"]], rd, form

    def test_a_page_of_another_pdf_with_its_fonts(self):
        src = letterhead(os.path.join(self.tmp, "lh.pdf"))
        content, bbox, rd, form = self._import(src)
        self.assertEqual(bbox, [0.0, 0.0, 595.28, 841.89])
        self.assertIn(b"(ACME letterhead) Tj", content)
        fonts = rd.resolve(rd.resolve(form.d["Resources"])["Font"])
        self.assertEqual([str(rd.resolve(v)["BaseFont"]) for v in fonts.values()], ["Times-Bold"])

    def test_object_streams_xref_streams_and_rotation(self):
        content, bbox, _rd, _f = self._import(objstm_pdf(os.path.join(self.tmp, "o.pdf")))
        self.assertEqual(content, b"0 0 1 rg 10 10 50 50 re f")
        self.assertEqual(bbox, [0.0, 0.0, 200.0, 100.0])
        src = letterhead(os.path.join(self.tmp, "r.pdf"), rotate=90)
        content, bbox, _rd, _f = self._import(src)
        self.assertEqual(bbox, [0.0, 0.0, 841.89, 595.28])                  # shown upright: landscape
        self.assertTrue(content.startswith(b"q 0 -1 1 0 0 595.28 cm"))

    def test_damaged_compressed_data_gives_what_inflates(self):
        import time
        good = zlib.compress(b"0 0 1 rg 10 10 50 50 re f\n" * 2000)
        t = time.time()
        out = R._inflate(good[:len(good) // 2] + bytes(range(256)) * 400)
        self.assertLess(time.time() - t, 2.0)
        self.assertTrue(out.startswith(b"0 0 1 rg 10 10 50 50 re f\n"))
        self.assertEqual(R._inflate(good + b"junk after the end"), b"0 0 1 rg 10 10 50 50 re f\n" * 2000)

    def test_encrypted_and_broken_files_are_refused(self):
        with self.assertRaisesRegex(R.PdfError, "encrypted"):
            R.Reader(objstm_pdf(os.path.join(self.tmp, "e.pdf"), encrypt=True))
        bad = os.path.join(self.tmp, "b.pdf")
        with open(bad, "wb") as fh:
            fh.write(b"hello")
        with self.assertRaises(R.PdfError):
            R.Reader(bad)
        st, warns = DP.load_style(data={"letterhead": {"file": bad}})
        sh = DP.Sheet(st, DP._meta("b", "", "g"), warns)
        sh.datasheet(item(), None)                                            # the page stays plain
        self.assertTrue(any("letterhead" in w for w in warns), warns)


class TestStyle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_st_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_what_is_wrong_is_said_and_the_default_kept(self):
        st, warns = DP.load_style(data={
            "colour": "x", "colors": {"accent": "#12345", "text": "#333", "stripe": ""},
            "page": {"size": "B7", "margins_mm": [10, 20]}, "sizes": {"body": 200, "title": 24},
            "headings": {"style": "wavy"}, "tables": {"key_width": 0.5, "stripes": "yes"},
            "logo": {"file": "missing.png"}, "sections": {"hide": "Life and care"}})
        joined = " | ".join(warns)
        for bit in ("unknown key colour", "colors.accent", "page.size", "sizes.body", "headings.style",
                    "tables.stripes", "logo.file missing.png not found"):
            self.assertIn(bit, joined)
        self.assertEqual(st["colors"]["accent"], DP.DEFAULT_STYLE["colors"]["accent"])
        self.assertEqual((st["colors"]["text"], st["colors"]["stripe"]), ("#333", ""))
        self.assertEqual(st["page"]["margins_mm"], [10.0, 20.0, 10.0, 20.0])
        self.assertEqual((st["sizes"]["body"], st["sizes"]["title"]), (9.0, 24.0))
        self.assertEqual((st["tables"]["key_width"], st["sections"]["hide"]), (0.5, ["Life and care"]))
        self.assertEqual(st["logo"]["file"], "")

    def test_the_starter_file_is_the_default_and_files_are_relative_to_it(self):
        st, warns = DP.load_style(data=DP.starter_style())
        self.assertEqual(warns, [])
        self.assertEqual({k: v for k, v in st.items() if k != "_source"}, DP.DEFAULT_STYLE)
        for k in [k for k in DP.HELP if "." in k]:
            self.assertIsNotNone(DP._get(DP.DEFAULT_STYLE, k), k)              # every help line names a real key
        os.makedirs(os.path.join(self.tmp, "brand"))
        with open(os.path.join(self.tmp, "brand", "logo.png"), "wb") as fh:
            fh.write(png_bytes(2, 2, 2, [bytes(6)] * 2))
        sp = os.path.join(self.tmp, "brand", "style.json")
        with open(sp, "w") as fh:
            json.dump({"logo": {"file": "logo.png"}, "fonts": {"body": "Times"}}, fh)
        st, warns = DP.load_style(sp)
        self.assertEqual((warns, st["logo"]["file"]), ([], os.path.join(self.tmp, "brand", "logo.png")))
        self.assertEqual(st["fonts"]["body"], "Times")
        with open(sp, "w") as fh:
            fh.write("{broken")
        st, warns = DP.load_style(sp)
        self.assertIn("not used", warns[0])
        self.assertEqual(st["page"], DP.DEFAULT_STYLE["page"])

    def test_where_the_style_comes_from(self):
        proj = os.path.join(self.tmp, "proj")
        os.makedirs(proj)
        old = os.environ.get("PCBTESTKIT_HOME")
        os.environ["PCBTESTKIT_HOME"] = os.path.join(self.tmp, "home")
        self.addCleanup(lambda: os.environ.pop("PCBTESTKIT_HOME", None) if old is None else
                        os.environ.__setitem__("PCBTESTKIT_HOME", old))
        from pcbtestkit import settings as S
        self.assertEqual(DP.find_style({}, proj), ("", "default"))
        S.save({"datasheet_style": "/shared/house.json"})
        self.assertEqual(DP.find_style({}, proj)[0], "/shared/house.json")
        with open(os.path.join(proj, DP.STYLE_FILE), "w") as fh:
            fh.write("{}")
        self.assertEqual(DP.find_style({}, proj), (os.path.join(proj, DP.STYLE_FILE), "next to the board"))
        self.assertEqual(DP.find_style({"datasheets": {"style": "brand/s.json"}}, proj)[0],
                         os.path.join(proj, "brand/s.json"))


class TestLayout(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_ly_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def render(self, it, style=None, image=None):
        st, warns = DP.load_style(data=style or {})
        path = os.path.join(self.tmp, "x.pdf")
        DP.render_one(it, image, st, DP._meta("myboard", "B", "PCB TestKit 1.3.0"), path, warns)
        return check_pdf(self, path), warns

    def test_long_tables_go_on_with_their_head_and_tall_rows_are_split(self):
        it = item(n_rows=150)
        it["sections"].append({"title": "Notes", "rows": [("Long", " ".join(["word"] * 2500)),
                                                         ("Path", "a/" * 400)]})
        rd, warns = self.render(it)
        texts = page_texts(rd)
        self.assertGreater(len(texts), 4)
        with_rows = [t for t in texts if re.search(r"\bC\d+\b", t)]
        self.assertGreater(len(with_rows), 1)
        for t in with_rows:
            self.assertIn("Part Size (mm) Depth (mm)", t)                     # the head on every page of the table
        self.assertIn("C149", " ".join(texts))
        self.assertIn("Page 1 of %d" % len(texts), texts[0])
        self.assertIn("Page %d of %d" % (len(texts), len(texts)), texts[-1])
        self.assertEqual(warns, [])

    def test_sections_hidden_ordered_and_placeholders(self):
        rd, _w = self.render(item(), {"sections": {"hide": ["life*"], "order": ["Assembly"]}, "company": "ACME",
                                      "header": {"left": "{company} {board} rev {revision}"},
                                      "footer": {"left": "{kind}: {file}", "right": "{page}/{pages}"},
                                      "notice": "Made by {generator}", "watermark": {"text": "DRAFT"}})
        t = " ".join(page_texts(rd))
        self.assertNotIn("Life and care", t)
        self.assertLess(t.index("Assembly"), t.index("Pockets"))
        for want in ("ACME myboard rev B", "printed part: Holding_jig.stl", "1/1", "Made by PCB TestKit 1.3.0",
                     "DRAFT"):
            self.assertIn(want, t)

    def test_text_beyond_windows_1252_and_every_heading_and_title_style(self):
        it = item(summary="\u2265 5 \u00b5m, \u03a9 \u4e2d")
        for tb, hd, lines in (("band", "band", "grid"), ("plain", "rule", "none"), ("rule", "plain", "rows")):
            rd, warns = self.render(it, {"title_block": {"style": tb}, "headings": {"style": hd, "uppercase": True},
                                         "tables": {"lines": lines, "stripes": False},
                                         "page": {"size": [100, 150], "orientation": "landscape"}})
            self.assertIn(">= 5 \u00b5m, Ohm ?", " ".join(page_texts(rd)))
            self.assertEqual(warns, [])
            box = [float(v) for v in rd.pages[0][0]["MediaBox"]]
            self.assertAlmostEqual(box[2], 150 * P.MM, places=1)               # landscape: the long side across

    def test_picture_logo_and_letterhead(self):
        img = os.path.join(self.tmp, "p.png")
        with open(img, "wb") as fh:
            fh.write(png_bytes(4, 3, 6, [bytes(range(16))] * 3))
        lh = letterhead(os.path.join(self.tmp, "lh.pdf"))
        rd, warns = self.render(item(), {"logo": {"file": img}, "letterhead": {"file": lh, "other_pages": 0}},
                                image=img)
        self.assertEqual(warns, [])
        res = rd.resolve(rd.pages[0][1]["Resources"])
        xo = rd.resolve(res["XObject"])
        self.assertEqual(sorted(xo), ["Fm1", "Im1"])                          # one image object for picture and logo
        c = rd.content(rd.pages[0][0])
        self.assertLess(c.index(b"/Fm1 Do"), c.index(b"/Im1 Do"))             # the letterhead first, under it all

    def test_book_cover_contents_links_and_bookmarks(self):
        ddir = os.path.join(self.tmp, "datasheets")
        os.makedirs(ddir)
        items = [item("Fixture board", "pcb", 80), item("Holding jig"), item("Bed 1", "bed"),
                 item("Paste stencil", "stencil")]
        st, warns = DP.load_style(data={})
        res = DP.write(items, ddir, "myboard", "A", "PCB TestKit", st, warns)
        self.assertEqual((res["errors"], res["warnings"]), ([], []))
        self.assertEqual(len(res["pdfs"]), 4)
        rd = check_pdf(self, os.path.join(ddir, res["book"]))
        self.assertEqual(res["book"], "myboard-datasheets.pdf")
        texts = page_texts(rd)
        self.assertIn("myboard", texts[0])
        self.assertIn("Contents", texts[1])
        page_of = {id(p): i for i, (p, _) in enumerate(rd.pages)}
        targets = [page_of[id(rd.resolve(rd.resolve(a)["Dest"][0]))] for a in rd.resolve(rd.pages[1][0]["Annots"])]
        titles = ["Fixture board", "Holding jig", "Paste stencil", "Bed 1"]   # KiCad projects, printed, stencils, beds
        self.assertEqual([next(t for t in titles if t in texts[i].split("Page")[0][:400]) for i in targets], titles)
        cat = next(v for v in rd.objs.values() if isinstance(v, dict) and v.get("Type") == "Catalog")
        self.assertEqual(rd.resolve(cat["Outlines"])["Count"], 4)
        again = DP.write(items, ddir, "myboard", "A", "PCB TestKit", DP.load_style(data={})[0])
        with open(os.path.join(ddir, res["book"]), "rb") as fh:
            first = fh.read()
        self.assertEqual(again["book"], res["book"])
        with open(os.path.join(ddir, res["book"]), "rb") as fh:
            self.assertEqual(fh.read(), first)                                 # the same bytes every run


class TestDatasheetPdfs(unittest.TestCase):
    """The build writes a PDF of every datasheet and the book; the CLI and the MCP tool."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pcbtk_dsp_")
        cls.proj = os.path.join(cls.tmp, "sample_sensor")
        make_sample.main(cls.proj)
        cls.pcb = os.path.join(cls.proj, "sample_sensor.kicad_pcb")
        cls._old_home = os.environ.get("PCBTESTKIT_HOME")
        os.environ["PCBTESTKIT_HOME"] = os.path.join(cls.tmp, "home")

    @classmethod
    def tearDownClass(cls):
        if cls._old_home is None:
            os.environ.pop("PCBTESTKIT_HOME", None)
        else:
            os.environ["PCBTESTKIT_HOME"] = cls._old_home
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def build(self, **over):
        from pcbtestkit import datasheets as DS
        from pcbtestkit.jig import heightmap_mesh, write_stl
        from pcbtestkit.project import Design
        d = Design.load(self.pcb, overrides=over or None)
        od = tempfile.mkdtemp(dir=self.tmp)
        write_stl(os.path.join(od, d.board.name + "-jig.stl"), heightmap_mesh([[100] * 8] * 8, 8, 8, 0.5), "t")
        shutil.copy(self.pcb, os.path.join(od, d.board.name + "-fixture.kicad_pcb"))
        return DS.build(d, {}, {"probes": [], "pogo": {"family": "P75"}}, {"sites": [{}]}, None, {}, od), od

    def test_the_build_writes_every_pdf_and_the_book(self):
        from pcbtestkit import datasheets as DS
        r, od = self.build()
        self.assertEqual(r["errors"], [])
        ddir = os.path.join(od, "datasheets")
        for it in r["items"]:
            self.assertTrue(os.path.isfile(os.path.join(od, it["pdf"])), it)
            js = _load(os.path.join(od, it["json"]))
            self.assertEqual((js["pdf"], js["board"]), (os.path.basename(it["pdf"]), "sample_sensor"))
            self.assertNotIn("_image", js)
            with open(os.path.join(od, it["datasheet"])) as fh:
                self.assertIn("href='%s'" % os.path.basename(it["pdf"]), fh.read())
        self.assertEqual(r["book"], os.path.join(ddir, "sample_sensor-datasheets.pdf"))
        check_pdf(self, r["book"])
        with open(os.path.join(ddir, "index.html")) as fh:
            idx = fh.read()
        self.assertIn("sample_sensor-datasheets.pdf", idx)
        self.assertNotIn(self.tmp, idx)
        man = _load(DS.write_manifest(od, r["by_file"]))
        self.assertEqual(sum(1 for f in man["files"] if f["kind"] == "pdf"), len(r["items"]) + 1)
        r2, od2 = self.build(datasheets={"pdf": False})
        self.assertIsNone(r2["book"])
        self.assertEqual(glob.glob(os.path.join(od2, "datasheets", "*.pdf")), [])

    def test_the_boards_own_style_and_a_bad_one(self):
        with open(os.path.join(self.proj, DP.STYLE_FILE), "w") as fh:
            json.dump({"company": "ACME", "colors": {"accent": "green"}}, fh)
        self.addCleanup(os.remove, os.path.join(self.proj, DP.STYLE_FILE))
        r, od = self.build()
        self.assertIn("next to the board", r["style"])
        self.assertTrue(any("colors.accent" in w for w in r["style_warnings"]), r["style_warnings"])
        rd = check_pdf(self, r["book"])
        self.assertIn("ACME", " ".join(page_texts(rd)[:2]))

    def test_cli_init_check_render_and_use(self):
        from pcbtestkit.cli import main
        sp = os.path.join(self.tmp, "house.json")
        self.assertEqual(main(["datasheet-style", "init", sp]), 0)
        self.assertEqual(main(["datasheet-style", "init", sp]), 1)            # not overwritten without --force
        self.assertEqual(main(["datasheet-style", "check", sp]), 0)
        st = _load(sp)
        st["company"] = "House style"
        st["page"]["size"] = "Letter"
        with open(sp, "w") as fh:
            json.dump(st, fh)
        _r, od = self.build()
        for f in glob.glob(os.path.join(od, "datasheets", "*.pdf")):
            os.remove(f)
        self.assertEqual(main(["datasheet-style", "render", od, "--style", sp]), 0)
        book = os.path.join(od, "datasheets", "sample_sensor-datasheets.pdf")
        rd = check_pdf(self, book)
        self.assertAlmostEqual(float(rd.pages[0][0]["MediaBox"][2]), 612.0, places=0)
        self.assertEqual(main(["datasheet-style", "use", sp]), 0)
        from pcbtestkit import settings as S
        self.assertEqual(S.load()["datasheet_style"], os.path.abspath(sp))
        self.assertEqual(main(["datasheet-style", "use", "--forget"]), 0)
        self.assertNotIn("datasheet_style", S.load())
        with open(sp, "w") as fh:
            json.dump({"colors": {"text": 5}}, fh)
        self.assertEqual(main(["datasheet-style", "check", sp]), 1)

    def test_mcp_tool(self):
        from pcbtestkit.agent import Workspace
        ws = Workspace(self.pcb)
        r = ws.call("set_datasheet_options", {"style": "nope.json"})
        self.assertEqual(r["error"]["code"], "NOT_FOUND")
        with open(os.path.join(self.proj, "brand.json"), "w") as fh:
            json.dump({"company": "ACME"}, fh)
        r = ws.call("set_datasheet_options", {"pdf": True, "style": "brand.json"})
        self.assertTrue(r["ok"], r)
        cfg = _load(os.path.join(self.proj, "pcbtestkit.json"))
        self.assertEqual(cfg["datasheets"], {"pdf": True, "style": "brand.json"})
        self.assertTrue(ws.call("set_datasheet_options", {"style": ""})["ok"])

    def test_station_breadcrumbs_keep_the_manifest_true(self):
        import hashlib
        from pcbtestkit import datasheets as DS
        from pcbtestkit import htmlkit as K
        from pcbtestkit.station import link_pages
        out = os.path.join(self.tmp, "st_out")
        bdir = os.path.join(out, "b1")
        os.makedirs(bdir)
        for f in ("b1-guide.html", "b1-report.html"):
            with open(os.path.join(bdir, f), "w", encoding="utf-8") as fh:
                fh.write("<html>%s%s<p>page</p></html>" % (K.CTX_OPEN, K.CTX_CLOSE))
        DS.write_manifest(bdir)
        st = {"station": {"name": "S1"}, "boards": [{"name": "b1", "status": "ok", "batch": 2,
                                                    "outputs": {"guide": "b1/b1-guide.html",
                                                                "report": "b1/b1-report.html"}}]}
        self.assertEqual(link_pages(st, out), 2)
        for f in _load(os.path.join(bdir, DS.MANIFEST))["files"]:
            with open(os.path.join(bdir, f["path"]), "rb") as fh:
                self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), f["sha256"], f["path"])

    def test_station_board_pdf(self):
        from pcbtestkit import station_board as SB
        sd = os.path.join(self.tmp, "env", "stations", "st1")
        SB.write_station({"name": "st1", "title": "Station 1", "plate_mm": [160, 120], "gnd_every": 6,
                          "resources": {"ain": 8, "vout": 2, "buses": {"can": 1}, "dio": 2}}, sd)
        pdf = os.path.join(sd, "datasheets", "st1.kicad_pcb.pdf")
        rd = check_pdf(self, pdf)
        self.assertIn("Test station board", " ".join(page_texts(rd)))
        self.assertFalse(glob.glob(os.path.join(sd, "datasheets", "*-datasheets.pdf")))   # no book of one


if __name__ == "__main__":
    unittest.main()
