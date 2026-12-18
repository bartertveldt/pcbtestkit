"""1.4.0 (R4): the native GPU renderer: its geometry, its camera, and (where this computer has a GPU) its pictures,
its server and its place in the toolkit's renderer."""
import math
import os
import random
import shutil
import struct
import sys
import tempfile
import unittest
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

from pcbtestkit import glrender as GR  # noqa: E402
from pcbtestkit import meshrender as MR  # noqa: E402

GPU = GR.available()


def read_png(path):
    """(w, h, rows of RGB tuples) of a PNG the toolkit wrote (8-bit RGB, any filter)."""
    with open(path, "rb") as fh:
        d = fh.read()
    i, idat, w, h, ch = 8, b"", 0, 0, 3
    while i < len(d):
        n, t = struct.unpack(">I4s", d[i:i + 8])
        c = d[i + 8:i + 8 + n]
        i += 12 + n
        if t == b"IHDR":
            w, h, _bd, ct = struct.unpack(">IIBB", c[:10])
            ch = {2: 3, 6: 4}[ct]
        elif t == b"IDAT":
            idat += c
    raw = zlib.decompress(idat)
    st, p, prev, rows = w * ch, 0, bytearray(w * ch), []
    for _y in range(h):
        f, line = raw[p], bytearray(raw[p + 1:p + 1 + st])
        p += 1 + st
        for x in range(st):
            a = line[x - ch] if x >= ch else 0
            b = prev[x]
            c = prev[x - ch] if x >= ch else 0
            if f == 1:
                line[x] = (line[x] + a) & 255
            elif f == 2:
                line[x] = (line[x] + b) & 255
            elif f == 3:
                line[x] = (line[x] + (a + b) // 2) & 255
            elif f == 4:
                pp = a + b - c
                pa, pb, pc = abs(pp - a), abs(pp - b), abs(pp - c)
                line[x] = (line[x] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[x * ch:x * ch + 3]) for x in range(w)])
        prev = line
    return w, h, rows


def box_mesh(x0, y0, z0, x1, y1, z1, rgb, **kw):
    v = [c for z in (z0, z1) for y in (y0, y1) for x in (x0, x1) for c in (x, y, z)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    f = [i for a, b, c, d in quads for i in (a, b, c, a, c, d)]
    return MR.Mesh(v, f, rgb, **kw)


def slab_scene():
    """A green 60 x 40 mm board 1.6 mm thick (KiCad's 3D frame: Y up, the board's Y negated) with a red block on it,
    the block as a placed model."""
    board = [box_mesh(100, -140, 0, 160, -100, 1.6, (0.08, 0.35, 0.15), metal=0.0, rough=0.6)]
    block = [box_mesh(-4, -4, 0, 4, 4, 6, (0.8, 0.1, 0.1), linear=True)]
    place = [1.0, 0.0, 0.0, 125.0, 0.0, 1.0, 0.0, -120.0, 0.0, 0.0, 1.0, 1.6]
    return [("board", board, None), ("block", block, place)], (100.0, 100.0, 160.0, 140.0), 1.6


class TestGeometry(unittest.TestCase):
    def test_materials_board_colours_and_guesses(self):
        mask = MR.Mesh([0.0] * 9, [0, 1, 2], (0.08, 0.2, 0.14), 0.83, 0.0, 0.6)
        rgb, a, metal, rough = GR.material(mask)
        self.assertAlmostEqual(rgb[1], 0.2 ** 2.2, places=4)       # sRGB board colours worked in linear light
        self.assertTrue(GR.thin(mask))
        self.assertTrue(0.83 < a < 0.95)                           # KiCad's mask: deep, the copper just showing
        self.assertEqual((metal, rough), (0.0, 0.6))
        pin = MR.Mesh([0.0] * 9, [0, 1, 2], (0.65, 0.64, 0.57), linear=True)
        self.assertEqual(GR.material(pin)[2], 1.0)                 # a STEP model's grey: tin, a metal
        white = MR.Mesh([0.0] * 9, [0, 1, 2], (0.9, 0.9, 0.88), linear=True)
        self.assertEqual(GR.material(white)[2], 0.0)               # brighter: a white plastic
        jig = MR.Mesh([0.0] * 9, [0, 1, 2], (0.95, 0.55, 0.12))
        self.assertEqual(GR.material(jig)[2], 0.0)                 # the toolkit's orange jig is no gold
        self.assertFalse(GR.thin(jig))
        clay = MR.Mesh([0.0] * 9, [0, 1, 2], (0.2, 0.4, 0.9), 0.5)       # the toolkit's see-through clay (VRML)
        self.assertFalse(GR.thin(clay))
        self.assertEqual(GR.material(clay)[1], 0.5)                  # stays see-through

    def test_pack_groups_and_normals(self):
        op = box_mesh(0, 0, 0, 1, 1, 1, (0.5, 0.5, 0.5))
        th = MR.Mesh([0, 0, 2, 1, 0, 2, 0, 1, 2], [0, 1, 2], (0.08, 0.2, 0.14), 0.83, 0.0, 0.6)
        tr = MR.Mesh([0, 0, 3, 1, 0, 3, 0, 1, 3], [0, 1, 2], (0.9, 0.9, 0.9), 0.4, linear=True)
        data, n_op, n_th, n_tr, rt, rtm, mats = GR.pack([tr, th, op])
        self.assertEqual((n_op, n_th, n_tr), (36, 3, 3))           # opaque first, then thin layers, then glass
        self.assertEqual(len(data), (36 + 3 + 3) * 12)
        self.assertEqual(len(rt) // 9, 12)                         # only opaque triangles are traced
        self.assertEqual(len(mats), 1)
        # a box keeps its edges: every normal of the opaque box is a face normal
        for i in range(36):
            n = data[i * 12 + 3:i * 12 + 6]
            self.assertAlmostEqual(sorted(abs(c) for c in n)[-1], 1.0, places=5)

    def test_the_laminate_under_the_mask_takes_its_colour(self):
        fr4 = box_mesh(0, 0, 0, 10, 10, 1.5, (0.42, 0.45, 0.29), metal=0.0, rough=0.8)
        mask = MR.Mesh([0, 0, 1.56, 10, 0, 1.56, 0, 10, 1.56], [0, 1, 2], (0.08, 0.2, 0.14), 0.83, 0.0, 0.6)
        data, n_op, _th, _tr, _rt, _rtm, mats = GR.pack([fr4, mask])
        mrgb = GR.material(mask)[0]
        tops = [i for i in range(n_op) if abs(data[i * 12 + 5]) > 0.9]
        sides = [i for i in range(n_op) if abs(data[i * 12 + 5]) < 0.1]
        self.assertTrue(tops and sides)
        for i in tops:
            self.assertAlmostEqual(data[i * 12 + 7], mrgb[1], places=5)
        for i in sides:                                             # the edge: a darker laminate
            self.assertLess(data[i * 12 + 6], 0.42 ** 2.2)
        self.assertEqual(len(mats), 2)

    def test_solder_paste_on_the_pads_that_have_it(self):
        """KiCad draws the paste over the pads; its export leaves it out: made from the pads, just over the copper."""
        from types import SimpleNamespace as NS
        from pcbtestkit.pcb import Pad

        def pad(n, kind, shape, x, y, angle, w, h, layers, **kw):
            return Pad("U1", n, kind, shape, x, y, angle, w, h, 0.0 if kind == "smd" else 0.8, 0.0, 0.0, layers, "",
                       **kw)
        pads = [pad("1", "smd", "rect", 110.0, 120.0, 90.0, 2.0, 1.0, ["F.Cu", "F.Paste", "F.Mask"]),
                pad("2", "smd", "roundrect", 115.0, 120.0, 0.0, 2.0, 1.0, ["F.Cu", "F.Paste", "F.Mask"], rratio=0.25,
                    paste_margin=-0.1),
                pad("3", "smd", "rect", 120.0, 120.0, 0.0, 1.0, 1.0, ["F.Cu", "F.Mask"]),          # no paste
                pad("4", "thru_hole", "circle", 125.0, 120.0, 0.0, 1.6, 1.6, ["*.Cu", "*.Mask"]),
                pad("5", "smd", "circle", 130.0, 120.0, 0.0, 1.0, 1.0, ["B.Cu", "B.Paste", "B.Mask"])]
        fp = NS(pads=pads, paste_margin=None, paste_ratio=None)
        b = NS(footprints=[fp], paste_margin=0.0, paste_ratio=0.0)
        copper = [box_mesh(100, -140, 1.51, 160, -100, 1.55, (0.7, 0.61, 0.0), metal=1.0, rough=0.4),
                  box_mesh(100, -140, -0.04, 160, -100, 0.0, (0.7, 0.61, 0.0), metal=1.0, rough=0.4)]
        key, meshes, place = MR.paste_part(b, copper, 1.6)
        self.assertTrue(key.startswith("paste|"))
        self.assertIsNone(place)
        top, bottom = meshes
        tv = [top.v[i:i + 3] for i in range(0, len(top.v), 3)]
        self.assertTrue(all(abs(z - 1.562) < 1e-6 for _x, _y, z in tv))          # just over the copper
        one = [(x, y) for x, y, _z in tv if abs(x - 110.0) < 1.5]                  # pad 1, turned 90 degrees
        self.assertAlmostEqual(min(x for x, _y in one), 109.5, places=6)
        self.assertAlmostEqual(max(y for _x, y in one), -119.0, places=6)
        two = [(x, y) for x, y, _z in tv if abs(x - 115.0) < 1.5]                  # pad 2: 0.1 mm smaller a side
        self.assertAlmostEqual(max(x for x, _y in two), 115.9, places=6)
        self.assertAlmostEqual(max(y for _x, y in two), -119.6, places=6)
        self.assertFalse([1 for x, _y, _z in tv if x > 119.0])                       # pads 3 and 4: none
        bv = [bottom.v[i:i + 3] for i in range(0, len(bottom.v), 3)]
        self.assertTrue(all(abs(z + 0.052) < 1e-6 and abs(x - 130.0) <= 0.5 + 1e-6 for x, _y, z in bv))
        nz = lambda m, i: ((m.v[3 * m.f[i + 1]] - m.v[3 * m.f[i]]) * (m.v[3 * m.f[i + 2] + 1] - m.v[3 * m.f[i] + 1]) -
                           (m.v[3 * m.f[i + 1] + 1] - m.v[3 * m.f[i] + 1]) * (m.v[3 * m.f[i + 2]] - m.v[3 * m.f[i]]))
        self.assertGreater(nz(top, 0), 0.0)                                        # facing up
        self.assertLess(nz(bottom, 0), 0.0)                                        # facing down
        self.assertIsNone(MR.paste_part(b, [], 1.6))                               # no copper: no paste

    def test_bvh_covers_every_item(self):
        rnd = random.Random(7)
        n = 300
        lo, hi = [], []
        for _ in range(n):
            x, y, z = rnd.uniform(0, 100), rnd.uniform(0, 100), rnd.uniform(0, 10)
            lo += [x, y, z]
            hi += [x + rnd.uniform(0, 3), y + rnd.uniform(0, 3), z + rnd.uniform(0, 3)]
        nodes, order = GR.build_bvh(lo, hi, n)
        self.assertEqual(sorted(order), list(range(n)))
        seen = []

        def walk(i, bound):
            nd = nodes[i]
            for c in range(3):
                self.assertGreaterEqual(nd[c], bound[c] - 1e-9)
                self.assertLessEqual(nd[3 + c], bound[3 + c] + 1e-9)
            if nd[7] > 0:
                for k in order[int(nd[6]):int(nd[6]) + int(nd[7])]:
                    seen.append(k)
                    for c in range(3):                              # every item inside its leaf
                        self.assertGreaterEqual(lo[3 * k + c], nd[c] - 1e-9)
                        self.assertLessEqual(hi[3 * k + c], nd[3 + c] + 1e-9)
            else:
                walk(int(nd[6]), nd)
                walk(int(nd[6]) + 1, nd)
        walk(0, (-1e9,) * 3 + (1e9,) * 3)
        self.assertEqual(sorted(seen), list(range(n)))

    def test_inverse_of_a_placement(self):
        a = math.radians(30)
        m = [math.cos(a), -math.sin(a), 0.0, 5.0, math.sin(a), math.cos(a), 0.0, -2.0, 0.0, 0.0, -1.0, 1.6]
        iv = GR._inv3x4(m)
        p = (1.0, 2.0, 3.0)
        q = [sum(m[r * 4 + c] * p[c] for c in range(3)) + m[r * 4 + 3] for r in range(3)]
        back = [sum(iv[r * 4 + c] * q[c] for c in range(3)) + iv[r * 4 + 3] for r in range(3)]
        for u, v in zip(p, back):
            self.assertAlmostEqual(u, v, places=9)

    def test_the_view_frames_as_kicads_camera(self):
        """The GL matrices put every point where the measured KiCad camera does (both projections)."""
        rnd = random.Random(3)
        pts = [rnd.uniform(100, 160) if k % 3 == 0 else rnd.uniform(-140, -100) if k % 3 == 1 else rnd.uniform(0, 8)
               for k in range(60)]
        for persp in (False, True):
            for side, rot in (("top", "-45,0,30"), ("bottom", "-40,0,155"), ("top", None)):
                cam = MR.Camera(640, 400, (100, 100, 160, 140), 1.6, side, rot, 1.2, persp)
                xs, ys, _n, _v = cam.project(pts)
                view = GR.View(cam, (100, -140, 0), (160, -100, 8))
                for i in range(0, len(pts), 3):
                    p = pts[i:i + 3] + [1.0]
                    c = [sum(view.vp[r * 4 + k] * p[k] for k in range(4)) for r in range(4)]
                    sx = (c[0] / c[3] * 0.5 + 0.5) * 640
                    sy = (1.0 - (c[1] / c[3] * 0.5 + 0.5)) * 400
                    self.assertAlmostEqual(sx, xs[i // 3], delta=0.01)
                    self.assertAlmostEqual(sy, ys[i // 3], delta=0.01)
                    self.assertTrue(-1.0 <= c[2] / c[3] <= 1.0)          # inside the depth range

    def test_presets(self):
        self.assertEqual(GR.QUALITIES, ("basic", "standard", "best", "high", "ultra"))
        self.assertTrue(GR.PRESETS["high"]["rt"] and GR.PRESETS["ultra"]["spp"] > GR.PRESETS["high"]["spp"])
        self.assertFalse(GR.PRESETS["best"].get("rt"))


class TestRequired(unittest.TestCase):
    def test_the_gpu_renderer_runs_where_ci_says_it_must(self):
        """CI on a machine with an OpenGL (Mesa's software one on Windows) sets PCBTESTKIT_REQUIRE_GPU: there every GPU
        test must run, through the platform's own way to an OpenGL context (WGL on Windows), not be skipped."""
        if not os.environ.get("PCBTESTKIT_REQUIRE_GPU"):
            self.skipTest("PCBTESTKIT_REQUIRE_GPU is not set")
        from pcbtestkit import glctx
        self.assertTrue(GPU, GR._AVAILABLE)
        g = glctx.create()
        try:
            want = "wgl" if os.name == "nt" else "cgl" if sys.platform == "darwin" else "egl"
            self.assertEqual(g.kind, want)
            print("\nOpenGL here: %s" % g.info)
        finally:
            g.close()


@unittest.skipUnless(GPU, "no GPU (hardware OpenGL 3.3) on this computer")
class TestGPU(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = GR.Engine()

    @classmethod
    def tearDownClass(cls):
        cls.engine.close()

    def picture(self, quality, side="top", rot="-45,0,30", w=320, h=200):
        parts, box, t = slab_scene()
        cam = MR.Camera(w, h, box, t, side, rot)
        img = self.engine.render(parts, cam, quality)
        self.assertEqual(len(img), w * h * 3)
        return [[tuple(img[(y * w + x) * 3:(y * w + x) * 3 + 3]) for x in range(w)] for y in range(h)], cam

    def test_every_preset_draws_the_scene(self):
        for q in GR.QUALITIES[:4]:
            rows, cam = self.picture(q)
            corner = rows[0][0]
            self.assertTrue(abs(corner[0] - 204) < 12 and abs(corner[2] - 229) < 12, (q, corner))   # KiCad's sky
            # the block's top centre, where KiCad's camera puts it: red
            xs, ys, _n, _v = cam.project([125.0, -120.0, 7.6])
            r, g, b = rows[int(ys[0])][int(xs[0])]
            self.assertTrue(r > 2 * g and r > 2 * b, (q, (r, g, b)))
            # the board: green
            xs, ys, _n, _v = cam.project([150.0, -105.0, 1.6])
            r, g, b = rows[int(ys[0])][int(xs[0])]
            self.assertTrue(g > r and g > b, (q, (r, g, b)))

    def lit_and_shadowed(self, q, n=0):
        """The far board and the board just past the block's corner away from corner light ``n`` (in its shadow
        alone), seen from above: their pixels."""
        rows, cam = self.picture(q, rot=None, w=400, h=260)
        k = self.engine._corner(n)
        h = math.hypot(k[0], k[1])
        d = 4.0 * math.sqrt(2.0) + 1.2                              # 1.2 mm past the block's corner
        xs, ys, _n, _v = cam.project([125.0 - d * k[0] / h, -120.0 - d * k[1] / h, 1.6])
        shade = rows[int(ys[0])][int(xs[0])]
        xs, ys, _n, _v = cam.project([150.0, -105.0, 1.6])
        return rows[int(ys[0])][int(xs[0])], shade

    def test_shadows_as_deep_as_kicads(self):
        """KiCad's four corner lights each take about 0.15 of the board's shown colour where a part shades it (its
        pictures: 58 against 68); so here, from standard up. Draft has no shadows."""
        for q in ("basic", "standard", "best", "high"):
            lit, shade = self.lit_and_shadowed(q)
            r = shade[1] / float(lit[1])
            if q == "basic":
                self.assertGreater(r, 0.97, (q, lit, shade))
            else:
                self.assertTrue(0.78 < r < 0.92, (q, lit, shade, r))

    def test_ray_traced_and_rasterised_light_the_open_board_alike(self):
        """The shadow maps' soft edges are taken on the surface's own plane: a board tilted to a light never shadows
        itself (it did in the traced presets: the open board a sixth darker)."""
        far = {q: self.lit_and_shadowed(q)[0] for q in ("standard", "best", "high")}
        for q in ("best", "high"):
            self.assertLess(abs(sum(far[q]) - sum(far["standard"])), 0.04 * sum(far["standard"]), far)

    def test_the_corner_lights_are_kicads(self):
        """Four equal lights CORNER_UP high over the board's corners, fixed to the board whatever the camera (as
        KiCad's), under it seen from below."""
        first = None
        for rot in (None, "-45,0,30", "-30,0,140", "-80,0,0"):
            self.picture("basic", rot=rot, w=64, h=40)
            k = self.engine._key()
            self.assertEqual(k, first or k)
            first = k
            self.assertAlmostEqual(sum(c * c for c in k), 1.0, places=6)
            self.assertAlmostEqual(k[2], GR.CORNER_UP, places=6)
            self.assertAlmostEqual(math.degrees(math.atan2(k[1], k[0])), GR.CORNER_AZ, places=6)
            ka = math.atan2(k[1], k[0])
            tops = self.engine._tops()
            self.assertEqual(len(tops), 3)
            for n, t in enumerate(tops, 1):
                self.assertAlmostEqual(t[2], k[2], places=6)
                turn = (math.atan2(t[1], t[0]) - ka) % (2 * math.pi)
                self.assertAlmostEqual(turn, n * math.pi / 2, places=6)
        self.picture("basic", "bottom", "-40,0,155", w=64, h=40)
        self.assertAlmostEqual(self.engine._key()[2], -GR.CORNER_UP, places=6)   # seen from below: lit from below

    def test_every_side_of_a_part_casts_a_shadow(self):
        """KiCad lights a board from four corners, so some of every part's shadow faces the camera: each corner light
        alone shades the board past the block's corner away from it."""
        old = dict(GR.LIGHTS)
        GR.LIGHTS.update(sky=(0.0, 0.0, 0.0), ground=(0.0, 0.0, 0.0), fill=0.0)
        try:
            for q in ("standard", "high"):
                for n in range(4):
                    lit, shade = self.lit_and_shadowed(q, n)
                    self.assertLess(sum(shade), sum(lit) * 0.93, (q, n, lit, shade))
        finally:
            GR.LIGHTS.clear()
            GR.LIGHTS.update(old)

    def test_no_grain_on_rough_metal(self):
        """Ray traced, a plated block's sides (facing the dark board below and the bright studio above) are smooth and
        light grey, as KiCad draws plated tabs: rough metal reflects the studio, not a few random rays a pixel (each
        the board or the studio: grain, and the board's green)."""
        parts, box, t = slab_scene()
        parts[1] = ("block-metal", [box_mesh(-4, -4, 0, 4, 4, 6, (0.65, 0.64, 0.57), linear=True)], parts[1][2])
        w, h = 400, 260
        cam = MR.Camera(w, h, box, t, "top", "-60,0,-20")
        img = self.engine.render(parts, cam, "high")
        for p in ([125.0, -124.0, 4.6], [129.0, -120.0, 4.6]):              # the two sides seen
            xs, ys, _n, _v = cam.project(p)
            x0, y0 = int(xs[0]), int(ys[0])
            g = [img[((y0 + dy) * w + x0 + dx) * 3 + 1] for dy in range(-2, 3) for dx in range(-2, 3)]
            c = img[(y0 * w + x0) * 3:(y0 * w + x0) * 3 + 3]
            self.assertLess(max(g) - min(g), 12, (p, g))
            self.assertTrue(c[0] > 100 and abs(c[1] - c[0]) < 12, (p, tuple(c)))

    def test_metal_reflects_a_bright_studio_and_plastic_does_not_wash_out(self):
        """Only the studio lit: a plated (grey, matte) block's top shows it brightly, the red plastic's top barely
        (KiCad draws plated tabs bright grey and plastics in their own colours)."""
        old = dict(GR.LIGHTS)
        GR.LIGHTS.update(corner=(0.0, 0.0, 0.0), sky=(0.0, 0.0, 0.0), ground=(0.0, 0.0, 0.0),
                         fill=0.0, env_sky=(0.8, 0.82, 0.88), env_ground=(0.28, 0.28, 0.29))
        try:
            lum = {}
            for name, rgb in (("plastic", (0.8, 0.1, 0.1)), ("metal", (0.65, 0.64, 0.57))):
                parts, box, t = slab_scene()
                parts[1] = ("block-" + name, [box_mesh(-4, -4, 0, 4, 4, 6, rgb, linear=True)], parts[1][2])
                cam = MR.Camera(320, 200, box, t, "top", "-45,0,30")
                img = self.engine.render(parts, cam, "basic")
                xs, ys, _n, _v = cam.project([125.0, -120.0, 7.6])
                i = (int(ys[0]) * 320 + int(xs[0])) * 3
                lum[name] = sum(img[i:i + 3])
            self.assertGreater(lum["metal"], 300, lum)
            self.assertLess(lum["plastic"], 40, lum)                # its gloss keeps the (here unlit) sky
        finally:
            GR.LIGHTS.clear()
            GR.LIGHTS.update(old)

    def test_ray_traced_pictures_cast_a_shadow_on_the_floor(self):
        plain, _cam = self.picture("basic", rot=None, w=400, h=260)
        traced, _cam = self.picture("high", rot=None, w=400, h=260)
        shade = sum(1 for y in range(260) for x in range(400)
                    if plain[y][x][2] > plain[y][x][1] + 12                 # KiCad's blue-grey background there
                    and sum(traced[y][x]) < sum(plain[y][x]) - 40)          # darker: the floor's shadow
        self.assertGreater(shade, 200)
        self.assertLess(shade, 400 * 260 // 3)

    def test_tracing_in_bands_draws_the_same_picture(self):
        """A slow GPU traces in bands of rows (each GPU job short: Windows' 2 s TDR); the picture is the same."""
        whole, _cam = self.picture("high", w=200, h=120)
        old = GR.TRACE_BAND_PX, GR.TRACE_JOB_S
        GR.TRACE_BAND_PX, GR.TRACE_JOB_S = 200 * 20, 0.0           # every sample in bands of a few rows
        try:
            banded, _cam = self.picture("high", w=200, h=120)
        finally:
            GR.TRACE_BAND_PX, GR.TRACE_JOB_S = old
        diff = max(abs(a - b) for ra, rb in zip(whole, banded) for pa, pb in zip(ra, rb) for a, b in zip(pa, pb))
        self.assertLessEqual(diff, 2)

    def test_a_bottom_view_is_lit(self):
        rows, cam = self.picture("standard", "bottom", "-40,0,155")
        xs, ys, _n, _v = cam.project([150.0, -105.0, 0.0])
        self.assertGreater(sum(rows[int(ys[0])][int(xs[0])]), 60)

    def test_models_stay_uploaded(self):
        self.picture("basic")
        n = len(self.engine.geos)
        self.picture("best")
        self.assertEqual(len(self.engine.geos), n)


@unittest.skipUnless(GPU, "no GPU (hardware OpenGL 3.3) on this computer")
class TestServer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_gl_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.old = {k: os.environ.get(k) for k in ("PCBTESTKIT_HOME", "PCBTESTKIT_RENDERER", "PCBTESTKIT_NO_GPU",
                                                     "PCBTESTKIT_NO_KICAD_3D")}
        self.addCleanup(self.restore)
        os.environ["PCBTESTKIT_HOME"] = os.path.join(self.tmp, "home")
        os.environ["PCBTESTKIT_NO_KICAD_3D"] = "1"
        os.environ.pop("PCBTESTKIT_NO_GPU", None)

    def restore(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_the_renderer_draws_on_the_gpu(self):
        from test_meshrender import ORANGE, scene
        from pcbtestkit.visuals import Renderer
        p = scene(self.tmp, [("a", 130, 120, 0.0, ORANGE, 4.0)])
        rd = Renderer(self.tmp, 320, 200, quality="best", renderer="builtin")
        try:
            png = os.path.join(self.tmp, "x.png")
            self.assertTrue(rd.render(p, png, rotate="-45,0,30"))
            self.assertEqual(rd.drawn_by["x.png"], "gpu")
            w, h, rows = read_png(png)
            self.assertEqual((w, h), (320, 200))
            self.assertTrue(any(r > 150 and 60 < g < 140 and b < 60 for row in rows for (r, g, b) in row))
            # the same picture again comes from the cache; a new one goes to the server that is running
            self.assertTrue(rd.render(p, os.path.join(self.tmp, "y.png"), rotate="-30,0,10", quality="high"))
            self.assertEqual(rd.drawn_by["y.png"], "gpu")
            self.assertTrue(rd.choose(p) == "builtin")                      # auto would choose it too
        finally:
            rd.close()
        self.assertEqual(rd._gpu_all, [])

    def test_a_failing_picture_is_drawn_otherwise(self):
        s = GR.Server()
        try:
            ans = s.picture(board=os.path.join(self.tmp, "nothing.kicad_pcb"), png=os.path.join(self.tmp, "n.png"),
                            w=64, h=40)
            self.assertFalse(ans["ok"])
            self.assertIn("error", ans)
            # the server goes on
            from test_meshrender import ORANGE, scene
            p = scene(self.tmp, [("a", 130, 120, 0.0, ORANGE, 4.0)])
            ans = s.picture(board=p, png=os.path.join(self.tmp, "ok.png"), w=64, h=40, quality="basic")
            self.assertTrue(ans["ok"], ans)
        finally:
            s.close()


class TestFrameReuse(unittest.TestCase):
    """A video's frames: what one frame shares with the one before is not read again."""

    def scene_text(self, dx):
        from pcbtestkit import kicad_writer as W
        from pcbtestkit.visuals import model_footprint
        return W.board([], [W.gr_rect(0, 0, 40, 30), model_footprint("J1", 10.0 + dx, 5.0, "${KIPRJMOD}/jig.wrl"),
                            model_footprint("R1", 20.0, 15.0, "${KIPRJMOD}/r.wrl")])

    def test_blocks_parse_as_the_whole_and_are_kept(self):
        from pcbtestkit import sexpr as S
        a, b = self.scene_text(0.0), self.scene_text(3.0)
        for t in (a, b):
            root, bare = MR.scene_board(t)
            self.assertEqual(root, S.parse(t))
            self.assertEqual(bare, MR._bare_text(t))
        n = len(MR._BLOCKS)
        MR.scene_board(a)
        MR.scene_board(b)
        self.assertEqual(len(MR._BLOCKS), n)                       # both frames' blocks were kept
        self.assertEqual(MR.scene_board("(kicad_pcb (version 1)")[0], None)   # broken: parsed whole instead

    def test_a_packed_model_is_shared_between_servers(self):
        d = tempfile.mkdtemp()
        old = os.environ.get("PCBTESTKIT_GL_SHARE")
        os.environ["PCBTESTKIT_GL_SHARE"] = d
        try:
            fr4 = box_mesh(0, 0, 0, 10, 10, 1.5, (0.42, 0.45, 0.29), metal=0.0, rough=0.8)
            mask = MR.Mesh([0, 0, 1.56, 10, 0, 1.56, 0, 10, 1.56], [0, 1, 2], (0.08, 0.2, 0.14), 0.83, 0.0, 0.6)
            packed = GR.pack([fr4, mask])
            self.assertIsNone(GR.shared_pack("k"))
            GR.share_pack("k", packed)
            got = GR.shared_pack("k")
            self.assertEqual(got[1:4], packed[1:4])
            for a, b in ((got[0], packed[0]), (got[4], packed[4]), (got[5], packed[5])):
                self.assertEqual(list(a), list(b))
            self.assertEqual(len(got[6]), len(packed[6]))
            for m, n in zip(got[6], packed[6]):
                self.assertTrue(all(abs(x - y) < 1e-6 for x, y in zip(m, n)))
            self.assertIsNone(GR.shared_pack("other"))
        finally:
            if old is None:
                os.environ.pop("PCBTESTKIT_GL_SHARE", None)
            else:
                os.environ["PCBTESTKIT_GL_SHARE"] = old
            shutil.rmtree(d, True)

    def test_picture_hashes_are_written_once_a_second_and_at_the_end(self):
        from pcbtestkit import visuals as V
        d = tempfile.mkdtemp()
        try:
            for k in range(200):
                V.remember_render(d, "f%d.png" % k, "key%d" % k)
            self.assertEqual(V.render_hashes(d)["f199.png"], "key199")
            V.flush_hashes()
            V._HASH_MEM.clear()
            got = V.render_hashes(d)
            self.assertEqual(len(got), 200)
            self.assertEqual(got["f7.png"], "key7")
        finally:
            shutil.rmtree(d, True)

    def test_caption_parts_share_every_scene_once(self):
        import types
        if "wx" not in sys.modules:                                 # the share needs no wx: a stand-in to import it
            try:
                import wx  # noqa: F401
            except ImportError:
                sys.modules["wx"] = types.ModuleType("wx")
        from pcbtestkit import video_frames as VF
        job = {"scenes": [{"kind": "anim", "images": ["x"] * n} for n in (40, 3, 25, 1, 60, 8)] + [{"kind": "card"}]}
        for parts in (1, 2, 3, 6):
            got = [VF.share(job, k, parts) for k in range(parts)]
            self.assertEqual(sorted(i for g in got for i in g), list(range(7)))
        loads = [sum(len(job["scenes"][i].get("images") or [1]) for i in VF.share(job, k, 2)) for k in range(2)]
        self.assertLess(max(loads) - min(loads), 30)


if __name__ == "__main__":
    unittest.main()
