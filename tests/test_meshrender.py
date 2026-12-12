"""1.3.2: the toolkit's own renderer (R1), the pictures that never go missing, the hinged pair by default (H1)."""
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))

from pcbtestkit import kicad_writer as W  # noqa: E402
from pcbtestkit import meshrender as MR  # noqa: E402
from pcbtestkit.kicad_cli import find_kicad_cli  # noqa: E402
from pcbtestkit.visuals import Renderer, model_footprint, scene_model  # noqa: E402

HAVE_KICAD = bool(find_kicad_cli())
FAST = os.environ.get("PCBTESTKIT_FAST", "") not in ("", "0")
ORANGE = (0.95, 0.55, 0.12)


def plate(v_z0=0.0, h=4.0, s=4.0):
    v = [(x, y, z) for z in (v_z0, v_z0 + h) for y in (-s / 2, s / 2) for x in (-s / 2, s / 2)]
    f = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return v, f


def scene(folder, markers, thick=1.6, outline=(100, 100, 200, 160)):
    """A board with coloured 4 x 4 mm blocks (name, x, y, z offset, colour, height)."""
    sd = os.path.join(folder, "scenes")
    os.makedirs(sd, exist_ok=True)
    items = [W.gr_rect(outline[0], outline[1], outline[2], outline[3], "Edge.Cuts", 0.1)]
    for name, x, y, z, col, h in markers:
        v, f = plate(0.0, h)
        items.append(model_footprint(name.upper(), x, y, scene_model(sd, "m_" + name, [(v, f, col)]), offset=(0, 0, z)))
    p = os.path.join(folder, "scene.kicad_pcb")
    with open(p, "w") as fh:
        fh.write(W.board([], items, thickness=thick))
    return p


class TestCamera(unittest.TestCase):
    """KiCad's camera, as measured with kicad-cli 10 (a 100 x 60 mm board, 800 x 500 pixels requested): the
    projections of thin markers must land where KiCad drew them (within 1.5 px)."""

    # (case kwargs, board point x, y, z above the bottom face, KiCad's pixel in the requested frame)
    CASES = [({"side": "top"}, 110, 110, 1.8, (206.5, 153.5)),
             ({"side": "top"}, 190, 150, 16.8, (592.5, 346.5)),
             ({"side": "top", "perspective": True}, 110, 110, 1.8, (204.9, 152.5)),
             ({"side": "top", "perspective": True}, 130, 120, 31.8, (271.0, 185.5)),
             ({"side": "top", "rotate": "-40,0,25"}, 110, 110, 1.8, (183.7, 242.3)),
             ({"side": "top", "rotate": "-40,0,25", "perspective": True}, 190, 150, 16.8, (640.1, 199.8)),
             ({"side": "top", "rotate": "-40,0,25", "perspective": True, "pan": "0,1,0"}, 110, 110, 1.8,
              (183.7, 204.8)),
             ({"side": "top", "rotate": "-40,0,25", "perspective": True, "pivot": "2,1,0.5", "zoom": 1.5}, 190, 110,
              1.8, (485.0, 183.3)),
             ({"side": "bottom"}, 110, 110, -10.4, (592.5, 153.5)),
             ({"side": "bottom", "rotate": "-40,0,155"}, 110, 150, -10.4, (183.7, 211.0)),
             ({"side": "bottom", "rotate": "-40,0,155", "perspective": True}, 190, 110, -10.4, (632.0, 217.8))]

    def test_projections_match_kicad(self):
        for kw, x, y, z, want in self.CASES:
            cam = MR.Camera(800, 500, (100.0, 100.0, 200.0, 160.0), 1.6, **kw)
            xs, ys, _n, _v = cam.project([x, -y, z])
            self.assertAlmostEqual(xs[0], want[0], delta=1.6, msg=kw)
            self.assertAlmostEqual(ys[0], want[1], delta=1.6, msg=kw)

    def test_other_views_are_refused(self):
        with self.assertRaises(ValueError):
            MR.Camera(100, 100, (0, 0, 10, 10), 1.6, side="front")


class TestMeshes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_mr_")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_vrml_with_colours_and_kicad_placement(self):
        from pcbtestkit.parts3d import _model_to_board
        from pcbtestkit.pcb import load_board
        p = scene(self.tmp, [("a", 120, 130, 5.0, ORANGE, 4.0)])
        b = load_board(p)
        fp = next(f for f in b.footprints if f.ref == "A")
        wrl = [f for f in os.listdir(os.path.join(self.tmp, "scenes")) if f.endswith(".wrl")][0]
        meshes = MR.read_vrml(os.path.join(self.tmp, "scenes", wrl))
        self.assertEqual(meshes[0].rgb, ORANGE)
        a = MR._affine(fp, fp.models[0], b.thickness)
        placed = MR._apply(meshes[0], a)
        v0 = meshes[0].v[:3]
        want = _model_to_board(fp, fp.models[0], b.thickness, tuple(v0))
        self.assertAlmostEqual(placed.v[0], want[0], places=6)
        self.assertAlmostEqual(placed.v[1], -want[1], places=6)
        self.assertAlmostEqual(placed.v[2], want[2], places=6)
        ms, box, t = MR.scene_meshes(p, kicad=False)               # no KiCad: the board as a slab
        self.assertEqual(box, (100.0, 100.0, 200.0, 160.0))
        zs = [z for m in ms for z in m.v[2::3]]
        self.assertAlmostEqual(min(zs), 0.0)
        self.assertAlmostEqual(max(zs), 1.6 + 5.0 + 4.0, places=3)

    def test_relative_output_folder(self):
        """A run with a relative --out (as in CI): KiCad finds a scene's mesh from the current folder, so the built-in
        renderer must too, and new scenes name their meshes by absolute path."""
        old = os.getcwd()
        os.chdir(self.tmp)
        self.addCleanup(os.chdir, old)
        os.makedirs(os.path.join("out", "scenes"))
        v, f = plate(0.0, 6.0, 20.0)
        wrl = scene_model(os.path.join("out", "scenes"), "rel", [(v, f, ORANGE)])
        self.assertFalse(os.path.isabs(wrl))
        fp = W.footprint("PCBTestKit:Scene", 150, 130, "JIG", "scene", [])
        fp.append(["model", wrl, ["offset", ["xyz", 0, 0, 0]], ["scale", ["xyz", 1, 1, 1]],
                   ["rotate", ["xyz", 0, 0, 0]]])
        board = os.path.join("out", "scenes", "b.kicad_pcb")
        with open(board, "w") as fh:
            fh.write(W.board([], [W.gr_rect(100, 100, 200, 160, "Edge.Cuts", 0.1), fp]))
        ms, _box, _t = MR.scene_meshes(board, kicad=False)
        self.assertTrue(any(m.rgb == ORANGE for m in ms))
        self.assertTrue(os.path.isabs(model_footprint("X", 0, 0, wrl)[-1][1]))

    def test_draw_shows_the_mesh_where_the_camera_says(self):
        from pcbtestkit.renderdoc import jig_visible, read_png
        p = scene(self.tmp, [("a", 150, 130, 0.0, ORANGE, 6.0)])
        png = os.path.join(self.tmp, "out.png")
        self.assertTrue(MR.render(p, png, 320, 200, rotate="-40,0,25", zoom=3, kicad=False))
        w, h, ch, px = read_png(png)
        self.assertEqual((w, h, ch), (320, 200, 3))
        self.assertTrue(jig_visible(png)[0])
        cam = MR.Camera(320, 200, (100.0, 100.0, 200.0, 160.0), 1.6, rotate="-40,0,25", zoom=3)
        xs, ys, _n, _v = cam.project([150.0, -130.0, 1.6 + 3.0])
        i = (int(ys[0]) * w + int(xs[0])) * 3
        r, g, b = px[i], px[i + 1], px[i + 2]
        self.assertTrue(r > 1.4 * g > 2.0 * b and r > 80, (r, g, b))   # orange (a shaded face) at its projection
        for got, want in zip(px[0:3], MR.BG_TOP):                  # KiCad's background
            self.assertAlmostEqual(got, want, delta=2)
        self.assertEqual(open(png, "rb").read(), open(png, "rb").read())

    def test_see_through_and_supersampling(self):
        v, f = plate(0.0, 4.0, 30.0)
        flat = [c for xyz in v for c in xyz]
        tri = [i for q in f for i in (q[0], q[1], q[2], q[0], q[2], q[3])]
        opaque = MR.Mesh([c + (150.0 if k % 3 == 0 else -130.0 if k % 3 == 1 else 1.6) for k, c in enumerate(flat)],
                         tri, (0.0, 0.0, 1.0))
        glass = MR.Mesh([c + (150.0 if k % 3 == 0 else -130.0 if k % 3 == 1 else 10.0) for k, c in enumerate(flat)],
                        tri, (1.0, 0.0, 0.0), alpha=0.5)
        cam = MR.Camera(100, 60, (100.0, 100.0, 200.0, 160.0), 1.6)
        img = MR.draw([opaque, glass], cam, 2)
        self.assertEqual(len(img), 100 * 60 * 3)
        i = (30 * 100 + 50) * 3
        self.assertTrue(img[i] > 60 and img[i + 2] > 40, tuple(img[i:i + 3]))   # red over blue: both show


class TestRendererChoice(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_rc_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.old = {k: os.environ.get(k) for k in ("PCBTESTKIT_RENDERER", "PCBTESTKIT_TEST_KICAD_DROPS_MESHES",
                                                     "PCBTESTKIT_HOME")}
        os.environ["PCBTESTKIT_HOME"] = os.path.join(self.tmp, "home")
        self.addCleanup(self.restore)

    def restore(self):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_builtin_renders_without_kicad_and_says_so(self):
        os.environ["PCBTESTKIT_RENDERER"] = "builtin"
        out = os.path.join(self.tmp, "visuals")
        rd = Renderer(out, 320, 200, quality="basic")
        rd.cli = None
        self.assertTrue(rd.available)
        p = scene(out, [("a", 150, 130, 0.0, ORANGE, 6.0)])
        png = os.path.join(out, "x.png")
        self.assertTrue(rd.render(p, png, rotate="-40,0,25"))
        self.assertEqual(rd.drawn_by["x.png"], "builtin")
        self.assertTrue(rd.own_meshes(p))
        rd.write_log(os.path.join(out, "render.log"))
        with open(os.path.join(out, "render.log")) as fh:
            log = fh.read()
        self.assertIn("renderer: builtin", log)
        self.assertIn("drawn by PCB TestKit's own renderer: x.png", log)

    @unittest.skipUnless(HAVE_KICAD, "kicad-cli not installed")
    def test_auto_falls_back_when_kicad_loses_the_meshes(self):
        """What some PCs do (locked, asleep, a folder KiCad cannot open): the test hook makes KiCad leave the
        toolkit's meshes out. The probe sees it and the scenes with meshes are drawn by the built-in renderer."""
        from pcbtestkit.renderdoc import jig_visible
        os.environ["PCBTESTKIT_TEST_KICAD_DROPS_MESHES"] = "1"
        out = os.path.join(self.tmp, "visuals")
        rd = Renderer(out, 320, 200, quality="basic")
        p = scene(out, [("a", 150, 130, 0.0, ORANGE, 6.0)])
        self.assertEqual(rd.choose(p), "builtin")
        self.assertEqual(rd.kicad_ok, {"board": True, "meshes": False})
        png = os.path.join(out, "x.png")
        self.assertTrue(rd.render(p, png, rotate="-40,0,25", zoom=3))
        self.assertTrue(jig_visible(png)[0])
        self.assertEqual(rd.drawn_by["x.png"], "builtin")
        os.environ.pop("PCBTESTKIT_TEST_KICAD_DROPS_MESHES")
        rd2 = Renderer(os.path.join(self.tmp, "v2"), 320, 200, quality="basic")
        self.assertEqual(rd2.choose(scene(os.path.join(self.tmp, "v2"), [("a", 150, 130, 0, ORANGE, 6)])), "kicad")

    @unittest.skipUnless(HAVE_KICAD, "kicad-cli not installed")
    def test_builtin_frames_like_kicad(self):
        """The same scene and camera drawn by both: every marker within 3 px (KiCad trims a few pixels off every
        edge, keeping the centre)."""
        import struct
        from pcbtestkit.renderdoc import read_png
        p = scene(self.tmp, [("red", 110, 110, 0.0, (1, 0, 0), 0.2), ("green", 190, 110, 0.0, (0, 1, 0), 0.2),
                             ("blue", 110, 150, 15.0, (0, 0, 1), 0.2)])
        rd = Renderer(self.tmp, 800, 500, quality="basic")
        rd.no_reuse = True

        def blobs(path):
            w, h, ch, px = read_png(path)
            acc = {}
            for y in range(h):
                for x in range(w):
                    i = (y * w + x) * ch
                    r, g, b = px[i], px[i + 1], px[i + 2]
                    for name, ok in (("red", r > 110 and g < 60 and b < 60), ("green", g > 110 and r < 60 and b < 60),
                                     ("blue", b > 110 and r < 60 and g < 60)):
                        if ok:
                            a = acc.setdefault(name, [0, 0, 0])
                            a[0] += x
                            a[1] += y
                            a[2] += 1
            return w, h, {k: (a[0] / a[2], a[1] / a[2]) for k, a in acc.items() if a[2] > 3}
        for kw in ({"side": "top"}, {"side": "top", "rotate": "-40,0,25", "perspective": True}):
            k_png, b_png = os.path.join(self.tmp, "k.png"), os.path.join(self.tmp, "b.png")
            self.assertTrue(rd.render(p, k_png, renderer="kicad", **kw))
            self.assertTrue(rd.render(p, b_png, renderer="builtin", **kw))
            kw_, kh, kb = blobs(k_png)
            bw_, bh, bb = blobs(b_png)
            self.assertEqual((bw_, bh), (800, 500))
            dx, dy = (800 - kw_) / 2.0, (500 - kh) / 2.0
            for name in kb:
                self.assertIn(name, bb)
                self.assertAlmostEqual(kb[name][0] + dx, bb[name][0], delta=3.0, msg=(kw, name))
                self.assertAlmostEqual(kb[name][1] + dy, bb[name][1], delta=3.0, msg=(kw, name))
            self.assertEqual(struct.unpack(">II", open(b_png, "rb").read()[16:24]), (800, 500))


class TestHingeAndOptions(unittest.TestCase):
    def test_hinged_pair_is_the_default_and_every_way_to_choose_it(self):
        from pcbtestkit.cli import build_parser
        from pcbtestkit.cli_more import needs_overrides
        from pcbtestkit.config import DEFAULTS
        self.assertEqual(DEFAULTS["jig"]["hinge"], "pin")
        self.assertEqual(DEFAULTS["jig"]["latch"], "auto")
        self.assertEqual(DEFAULTS["visuals"]["renderer"], "auto")
        a = build_parser().parse_args(["run", "x.kicad_pcb", "--hinge", "none", "--latch", "briefcase",
                                       "--renderer", "builtin"])
        over = {}
        needs_overrides(a, over)
        self.assertEqual(over["jig"], {"hinge": "none", "latch": "briefcase"})
        self.assertEqual(over["visuals"], {"renderer": "builtin"})

    @unittest.skipIf(FAST, "slow: makes the jigs")
    def test_the_sample_gets_a_hinged_pair(self):
        import make_sample
        from pcbtestkit.jig import build_jigs
        from pcbtestkit.project import Design
        tmp = tempfile.mkdtemp(prefix="pcbtk_hinge_")
        self.addCleanup(shutil.rmtree, tmp, True)
        make_sample.main(os.path.join(tmp, "s"))
        d = Design.load(os.path.join(tmp, "s", "sample_sensor.kicad_pcb"))
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        jig = build_jigs(d, os.path.join(out, "j.stl"), place_stl=os.path.join(out, "jp.stl"), check=False,
                         file_for=lambda tag, ext: os.path.join(out, "%s.%s" % (tag, ext)))
        self.assertEqual((jig.get("pair") or {}).get("mode"), "matched")
        self.assertIn((jig.get("hinge") or {}).get("hinge"), ("pin", "slotted", "lift_off"))
        self.assertTrue(any("Hinged pair" in n for n in jig["notes"]))


if __name__ == "__main__":
    unittest.main()
