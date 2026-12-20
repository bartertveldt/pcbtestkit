"""1.3.2: the toolkit's own renderer (R1), the pictures that never go missing, the hinged pair by default (H1);
1.3.3: the one-piece door hinge with its slide, the PCB TestKit lettering."""
import json
import math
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

    def test_vrml_scene_graph_transforms_and_reuse(self):
        """1.3.3: KiCad's board export places every part's model in nested Transforms and uses a shape again by
        name (DEF / USE); every placed copy is read where KiCad puts it."""
        text = """#VRML V2.0 utf8
Transform { translation 10 0 0 children [
  Transform { rotation 0 0 1 1.5707963 translation 0 5 0 children [
    DEF CUBE Shape { appearance Appearance { material DEF RED Material { diffuseColor 1 0 0 transparency 0.25 } }
      geometry IndexedFaceSet { coord Coordinate { point [ 0 0 0, 1 0 0, 1 1 0, 0 1 0 ] } coordIndex [ 0, 1, 2, 3, -1 ] } }
  ] }
] }
Group { children [ Transform { scale 2 2 2 children [ USE CUBE ] } ] }
Shape { appearance Appearance { material USE RED } geometry IndexedFaceSet { coord Coordinate { point [ 0 0 1, 1 0 1, 0 1 1 ] } coordIndex [ 0 1 2 -1 ] } }
"""
        ms = MR.vrml_meshes(text, unit=1.0)
        self.assertEqual(len(ms), 3)
        self.assertTrue(all(m.rgb == (1.0, 0.0, 0.0) and abs(m.alpha - 0.75) < 1e-9 for m in ms))
        a = ms[0].v
        # (1, 0, 0) turned 90 degrees about z is (0, 1, 0), then moved by (0, 5, 0) and (10, 0, 0)
        self.assertAlmostEqual(a[3], 10.0, places=5)
        self.assertAlmostEqual(a[4], 6.0, places=5)
        self.assertEqual(max(ms[1].v[0::3]), 2.0)                       # the reused cube, scaled
        self.assertEqual(len(ms[0].f), 6)                               # the quad as two triangles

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
                                                     "PCBTESTKIT_HOME", "PCBTESTKIT_NO_GPU")}
        os.environ["PCBTESTKIT_HOME"] = os.path.join(self.tmp, "home")
        os.environ["PCBTESTKIT_NO_GPU"] = "1"               # the processor's renderer (the GPU's: test_glrender)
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
        self.assertIn("drawn by PCB TestKit's own renderer on the processor: x.png", log)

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
        self.assertEqual(DEFAULTS["jig"]["hinge"], "print_in_place")
        self.assertTrue(DEFAULTS["jig"]["badge_sides"])              # 1.3.3: "PCB TestKit" split along the sides
        self.assertFalse(DEFAULTS["jig"]["badge"])                   # no marks underneath, no label on top
        self.assertFalse(DEFAULTS["jig"]["engrave_label"])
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
        hp = jig.get("hinge") or {}
        self.assertEqual(hp.get("hinge"), "print_in_place")
        self.assertTrue(hp.get("one_piece"))
        self.assertTrue(any("Hinged pair: one piece" in n for n in jig["notes"]))
        # the one-piece print: there, closed, on the bed, both jigs and their knuckles in it
        one = os.path.join(out, hp["files"]["one_piece"])
        self.assertTrue(os.path.exists(one))
        self.assertTrue(hp["one_piece_mesh"]["watertight"], hp["one_piece_mesh"])
        w, l, h = hp["one_piece_mesh"]["size_mm"]
        self.assertTrue((w <= 220 and l <= 220), (w, l))
        self.assertGreater(hp["one_piece_mesh"]["volume_mm3"],
                           0.95 * (jig["mesh"]["volume_mm3"] + jig["placement"]["mesh"]["volume_mm3"]) * 0.5)
        self.assertNotIn("pin", hp["files"])                # the pin is printed with the knuckles
        self.assertTrue(all(wm > 0.5 for wm in hp["web_mm"]), hp["web_mm"])   # every knuckle joins its jig
        self.assertGreaterEqual(hp["wall_mm"], 1.5)
        self.assertGreater(hp["slot_mm"], 0)                # the slide: tall parts and long leads on the sample
        # 1.3.3: the hinge makes the print no taller than the holding jig (a briefcase latch only by how far its
        # bail rises above the jig, as it reaches over the other jig when closed); "PCB TestKit" split along the
        # sides, never on the hinge side; no label on top, no marks underneath by default
        above = (hp.get("briefcase") or {}).get("above_mm", 0.0) if hp.get("latch") == "briefcase" else 0.0
        self.assertLess(above, 10.0)
        self.assertLessEqual(h, jig["support_height_mm"] + 1.6 + 4.0 + above)
        self.assertTrue(jig.get("badge_sides"))
        self.assertNotIn(hp["edge_word"], [b["side"] for b in jig["badge_sides"]])
        self.assertNotIn("badge", jig)
        self.assertNotIn("label", jig.get("engraved") or {})
        # the beds print the one piece instead of the two jigs
        from pcbtestkit.beds import collect
        labels = [p["label"] for p in collect(d, {"jig_stl": os.path.join(out, "j.stl"),
                                                  "jig_place_stl": os.path.join(out, "jp.stl")}, jig, [], None)]
        self.assertTrue(any(lb.startswith("Hinged jig pair, one piece") for lb in labels), labels)
        self.assertFalse(any(lb.startswith("Placement jig") for lb in labels), labels)


class TestJigPictures(unittest.TestCase):
    @unittest.skipIf(FAST, "slow: makes the jigs and draws every still")
    def test_a_board_without_placers_gets_every_jig_picture(self):
        """1.3.2: the jig with the parts in it (PCB above / seated) was drawn only inside the placer loop, so a board
        without a drop-in placer had no jig_exploded or jig_assembled picture (and one with two placers drew them
        twice)."""
        import make_sample
        from pcbtestkit.jig import build_jigs
        from pcbtestkit.project import Design
        from pcbtestkit.renderdoc import jig_visible
        from pcbtestkit.visuals import build_visuals
        tmp = tempfile.mkdtemp(prefix="pcbtk_jigpics_")
        self.addCleanup(shutil.rmtree, tmp, True)
        make_sample.main(os.path.join(tmp, "s"))
        d = Design.load(os.path.join(tmp, "s", "sample_sensor.kicad_pcb"),
                        overrides={"visuals": {"renderer": "builtin", "width": 320, "height": 200, "quality": "basic"}})
        self.assertFalse(getattr(d, "placers", None))
        out = os.path.join(tmp, "out")
        os.makedirs(out)
        paths = {"jig_stl": os.path.join(out, "s-jig.stl"), "jig_place_stl": os.path.join(out, "s-jig-placement.stl")}
        jig = build_jigs(d, paths["jig_stl"], place_stl=paths["jig_place_stl"], check=False,
                         file_for=lambda tag, ext: os.path.join(out, "s-%s.%s" % (tag, ext)))
        res = build_visuals(d, {}, None, jig, paths, os.path.join(out, "visuals"))
        for name in ("jig_iso", "jig_exploded", "jig_assembled"):
            self.assertIn(name, res["images"])
            self.assertTrue(jig_visible(res["images"][name])[0], name)


def _planes(mesh):
    """The face planes (normal, offset) of a closed convex mesh, facing out (whichever way its faces are wound): a
    point is inside when below every one."""
    v, f = mesh
    cx, cy, cz = (sum(p[k] for p in v) / len(v) for k in range(3))
    out = []
    for a, b, c in f:
        A, B, C = v[a], v[b], v[c]
        u = (B[0] - A[0], B[1] - A[1], B[2] - A[2])
        w = (C[0] - A[0], C[1] - A[1], C[2] - A[2])
        n = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
        L = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2)
        if L > 1e-9:
            n = (n[0] / L, n[1] / L, n[2] / L)
            d = n[0] * A[0] + n[1] * A[1] + n[2] * A[2]
            if n[0] * cx + n[1] * cy + n[2] * cz > d:
                n, d = (-n[0], -n[1], -n[2]), -d
            out.append((n, d))
    return out


def _inside(planes, p, tol=0.05):
    return all(n[0] * p[0] + n[1] * p[1] + n[2] * p[2] < d - tol for n, d in planes)


class TestOnePieceHinge(unittest.TestCase):
    """1.3.3: the one-piece door hinge. Snug knuckles on a printed pin, a captive slide to the holding jig; it never
    runs into the other jig while it folds, and nothing in it is joined that should move."""

    def setup(self, slot=0.0, edge="y1"):
        from types import SimpleNamespace
        from pcbtestkit import hinge as Hg
        st = Hg.settings({"hinge": "print_in_place"})
        d = Hg.dims(st, True)
        res, nx, ny = 0.5, 120, 80                      # two 60 x 40 mm jigs: holding 25.4 mm, placement 10 mm
        t, sup, rest = 1.6, 23.8, 10.0
        gh = {"H": [[int((t + sup) * 100)] * nx for _ in range(ny)], "nx": nx, "ny": ny, "res": res, "ox": 0.0,
              "oy": 0.0, "support": sup}
        gp = {"H": [[int(rest * 100)] * nx for _ in range(ny)], "nx": nx, "ny": ny, "res": res, "ax0": 0.0,
              "ay1": 40.0, "rest": rest}
        z_ax = (t + sup - rest) / 2.0
        c = 40.0 + d["off"] if edge == "y1" else -d["off"]
        kn = [{"from": a, "to": b, "jig": "holding" if o else "placement"}
              for a, b, o in Hg._segments(0, 60, d["min_knuckle"], d["clr"])]
        hp = {"hinge": "print_in_place", "one_piece": True, "z_axis": z_ax, "knuckle_r": d["r_k"],
              "axis": {"edge": edge, "along": "x", "at": c, "z": z_ax}, "pin_d": 2 * d["pin_r"],
              "hole_d": 2 * d["hole_r"], "clearance_mm": d["clr"], "slot_mm": slot, "knuckles": kn, "latch": "none",
              "latches": [], "slide": {"mouth": d["mouth"], "rail": d["rail"]}}
        view = SimpleNamespace(board=SimpleNamespace(thickness=t))
        sh = Hg.shells(hp, view, gh, gp)
        turn = Hg._turn(hp)
        unf = lambda m: [turn(x, y, t + sup - z) for x, y, z in m[0]]          # holding frame -> unfolded
        geo = {"place": [[(x, 40.0 - y, z - rest) for x, y, z in m[0]] for m in sh["placement"]],
               "leaf": [unf(m) for m in sh["leaf"]], "tongue": [unf(m) for m in sh["tongue"]],
               "rail": [unf(m) for m in sh["rail"]]}
        return Hg, d, hp, sh, geo, (t, sup, rest, c, z_ax)

    def test_every_shell_is_closed_and_the_pin_is_printed_in(self):
        from pcbtestkit.jig import mesh_check
        Hg, d, hp, sh, geo, _ = self.setup(slot=8.0)
        for key in ("placement", "leaf", "tongue", "rail"):
            self.assertTrue(sh[key], key)
            for m in sh[key]:
                self.assertTrue(mesh_check(Hg.tris(m))["watertight"], key)
        self.assertNotIn("pin", sh)
        self.assertGreaterEqual(hp["wall_mm"], 1.5)
        self.assertTrue(all(w > 0.5 for w in hp["web_mm"]), hp["web_mm"])
        self.assertEqual(hp["knuckles"][0]["jig"], "placement")      # the outer knuckles hold the pin's ends
        self.assertEqual(hp["knuckles"][-1]["jig"], "placement")

    def test_snug_on_the_pin(self):
        Hg, d, hp, sh, geo, (t, sup, rest, c, z_ax) = self.setup()
        self.assertAlmostEqual(d["hole_r"] - d["pin_r"], 0.3, places=6)  # 0.3 mm round the pin, between knuckles
        self.assertAlmostEqual(d["clr"], 0.3, places=6)
        near = min(math.hypot(y - c, z - z_ax) for m in geo["leaf"] for x, y, z in m)
        self.assertGreaterEqual(near, d["pin_r"] + 0.3 - 1e-6)           # the leaf never touches the pin
        ks = hp["knuckles"]
        for k1, k2 in zip(ks, ks[1:]):
            self.assertAlmostEqual(k2["from"] - k1["to"], 0.3, places=3)

    def test_nothing_joins_on_the_first_layers(self):
        """On the bed the squashed first layer spreads: parts that move against each other stand 0.7 mm apart in
        the first 0.6 mm."""
        Hg, d, hp, sh, geo, (t, sup, rest, c, z_ax) = self.setup()
        low = lambda ms: [(x, y) for m in ms for x, y, z in m if z < -rest + 0.6 - 1e-6]
        leaf, rail = low(geo["leaf"]), low(geo["rail"])
        self.assertTrue(leaf and rail)
        gap = min(abs(y1 - y2) for _x, y1 in leaf for _x2, y2 in rail)
        self.assertGreaterEqual(gap, 0.69)
        place = low(geo["place"])
        for kn in hp["knuckles"]:
            xs = [x for x, _y in (leaf if kn["jig"] == "holding" else place) if kn["from"] - 1 <= x <= kn["to"] + 1]
            self.assertGreaterEqual(min(xs), kn["from"] + 0.19)
            self.assertLessEqual(max(xs), kn["to"] - 0.19)

    def test_the_slide_is_captive_and_runs_free(self):
        Hg, d, hp, sh, geo, (t, sup, rest, c, z_ax) = self.setup(slot=8.0)
        rail = [_planes((geo["rail"][k], sh["rail"][k][1])) for k in range(len(geo["rail"]))]
        tongue = [p for m in geo["tongue"] for p in m]

        def hits(dv=0.0, du=0.0):
            return sum(1 for x, y, z in tongue for pl in rail if _inside(pl, (x, y + du, z + dv)))
        for dv in (0.0, 2.0, 4.0, 6.0, 8.0):                          # runs free over its whole travel...
            self.assertEqual(hits(dv=dv), 0, dv)
        self.assertGreater(hits(dv=8.0 + 0.3 + 0.6), 0)                # ...and stops at the groove's end
        self.assertGreater(hits(dv=-0.8), 0)                           # and at its floor
        self.assertGreater(hits(du=1.0), 0)                            # the dovetail cannot pull out sideways
        self.assertGreater(hits(du=-1.0), 0)

    def test_the_fold_never_reaches_the_other_jig(self):
        for slot, edge in ((0.0, "y1"), (8.0, "y1"), (0.0, "y0")):
            Hg, d, hp, sh, geo, (t, sup, rest, c, z_ax) = self.setup(slot, edge)
            sg = 1.0 if edge == "y1" else -1.0
            u_p = 40.0 if edge == "y1" else 0.0
            u_h = 2 * c - u_p

            def rot(y, z, a_):
                u, v = y - c, z - z_ax
                return c + u * math.cos(a_) - v * math.sin(a_), z_ax + u * math.sin(a_) + v * math.cos(a_)
            in_place = lambda y2, z2: (y2 - u_p) * sg < -0.05 and -rest + 0.05 < z2 < -0.05
            in_hold = lambda y2, z2: (y2 - u_h) * sg > 0.05 and -rest + 0.05 < z2 < -rest + t + sup - 0.05
            # closing: the leaf turns on the pin; the holding jig turns with it, slid out along the leaf by the
            # slide's travel (it drops back the last part, straight down)
            for deg in range(0, 181, 5):
                a = math.radians(deg) * sg
                for m in geo["leaf"] + geo["tongue"]:
                    for x, y, z in m:
                        self.assertFalse(in_place(*rot(y, z, a)), (slot, edge, deg, y, z))
                for m in geo["rail"]:
                    for x, y, z in m:
                        self.assertFalse(in_place(*rot(y, z - slot, a)), (slot, edge, deg, y, z))
                for m in geo["place"]:
                    for x, y, z in m:
                        y2, z2 = rot(y, z, -a)
                        self.assertFalse(in_hold(y2, z2 + slot), (slot, edge, deg, y, z))
            for drop in (slot, slot / 2.0, 0.0):
                for m in geo["rail"]:
                    for x, y, z in m:
                        y2, z2 = rot(y, z - drop, math.pi * sg)
                        self.assertFalse(in_place(y2, z2), (drop, y, z))
                        self.assertGreater(z2, -rest - 0.05)

    def test_bottom_marks_and_the_shared_font(self):
        from pcbtestkit import badge as BG
        H = [[2000] * 360 for _ in range(300)]
        cells, info = BG.bottom_cells(H, 360, 300, 0.25, 30)
        self.assertGreater(info["count"], 4)
        self.assertEqual(info["depth_mm"], 0.3)
        H[150][180] = 0                                                # a hole: the text over it is left out
        cells2, info2 = BG.bottom_cells(H, 360, 300, 0.25, 30)
        self.assertNotIn((180, 150), cells2)
        g = BG._glyphs()
        for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-+./_* PCBTestKit":
            self.assertIn(ch, g)

    def test_split_side_text_reads_whole_when_closed(self):
        from pcbtestkit import badge as BG
        from pcbtestkit.jig import mesh_check
        res, nx, ny = 0.25, 355, 295
        Hp = [[975] * nx for _ in range(ny)]
        stack = 3538
        hold = lambda X, Y: 2538
        low, high, where = BG.split_sides(Hp, nx, ny, res, hold, stack, ("Y0",), {"Y1": [(36.0, 53.0)]})
        self.assertEqual(sorted(w["wall"] for w in where), ["X0", "X1", "Y1"])
        self.assertTrue(all(w["letters_mm"] >= 4.0 for w in where), where)
        self.assertTrue([w for w in where if w["wall"] == "Y1"][0]["split"])     # either side of the latch
        for m in low + high:
            self.assertTrue(mesh_check([(m[0][a], m[0][b], m[0][c]) for a, b, c in m[1]])["watertight"])
        zl = max(p[2] for m in low for p in m[0])
        zh = min(p[2] for m in high for p in m[0])
        self.assertAlmostEqual(zl, 9.75, places=6)                    # the placement jig's top...
        self.assertAlmostEqual(zh, 10.0, places=6)                    # ...and the holding jig's face above it
        xs = [p[0] for m in low for p in m[0] if p[0] < 0]                # the west wall (X0)
        self.assertAlmostEqual(min(xs), -BG.PROUD, places=6)
        # no flush seam (a finger notch): no letters there
        Hn = [row[:] for row in Hp]
        for j in range(ny):
            for i in range(0, 20):
                Hn[j][i] = 800
        _l, _h, w2 = BG.split_sides(Hn, nx, ny, res, hold, stack, ("Y0", "Y1", "X1"), {})
        self.assertEqual(w2, [])


if __name__ == "__main__":
    unittest.main()
