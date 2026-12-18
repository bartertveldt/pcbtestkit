"""1.4.0: the engine choice saved as your default (R3) and render time estimates (R3.1)."""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbtestkit import rendertime as RT  # noqa: E402
from pcbtestkit import settings  # noqa: E402
from pcbtestkit.visuals import RENDERERS, Renderer, remember_render_choice, render_choice  # noqa: E402


class _Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_eng_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        keys = ("PCBTESTKIT_HOME", "PCBTESTKIT_RENDERER")
        old = {k: os.environ.get(k) for k in keys}

        def restore():
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)
        for k in keys:
            os.environ.pop(k, None)
        os.environ["PCBTESTKIT_HOME"] = os.path.join(self.tmp, "home")


class TestEngineChoice(_Env):
    def test_auto_follows_the_saved_default(self):
        self.assertEqual(render_choice({"visuals": {"renderer": "auto"}})["renderer"], "auto")
        remember_render_choice("builtin")
        rc = render_choice({"visuals": {"renderer": "auto"}})
        self.assertEqual((rc["renderer"], rc["from"]), ("builtin", "default"))
        self.assertEqual(render_choice({"visuals": {"renderer": "kicad"}})["renderer"], "kicad")   # the board first
        self.assertEqual(render_choice(None)["renderer"], "builtin")
        remember_render_choice("auto")
        self.assertEqual(render_choice(None)["renderer"], "auto")

    def test_blender_is_no_longer_an_engine(self):
        """Blender (R2.1) is gone: the GPU renderer (R4) is faster and as good. A board or a default that still
        names it draws automatically (the GPU renderer, else KiCad)."""
        self.assertEqual(RENDERERS, ("auto", "kicad", "builtin"))
        rc = render_choice({"visuals": {"renderer": "blender", "blender": {"engine": "cycles"}}})
        self.assertEqual(rc, {"renderer": "auto", "from": "auto"})
        d = settings.load()
        d["render"] = {"renderer": "blender", "blender": {"engine": "eevee"}}
        settings.save(d)
        self.assertEqual(render_choice(None)["renderer"], "auto")
        os.environ["PCBTESTKIT_RENDERER"] = "blender"
        self.assertEqual(Renderer(os.path.join(self.tmp, "out"), 320, 200, renderer="kicad").mode, "auto")
        from pcbtestkit.config import DEFAULTS
        self.assertNotIn("blender", DEFAULTS["visuals"])
        self.assertNotIn("blender", RT.FIRST_GUESS)
        for mod in ("blender", "blender_scene"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, "pcbtestkit", mod + ".py")))


class TestRenderTimes(_Env):
    def test_first_guess_then_measured(self):
        per, measured = RT.per_picture("kicad", "standard", 1280, 720)
        self.assertFalse(measured)
        self.assertGreater(per, 0)
        RT.record("kicad", "standard", 1280, 720, 100, 50.0)
        per, measured = RT.per_picture("kicad", "standard", 1280, 720)
        self.assertTrue(measured)
        self.assertAlmostEqual(per, 0.5, places=3)
        self.assertAlmostEqual(RT.per_picture("kicad", "standard", 2560, 1440)[0], 2.0, places=2)
        RT.record("kicad", "standard", 1280, 720, 100, 100.0)      # slower now: the average moves towards it
        per2 = RT.per_picture("kicad", "standard", 1280, 720)[0]
        self.assertTrue(0.5 < per2 < 1.0)

    def test_frames_per_board_and_the_estimate(self):
        board = os.path.join(self.tmp, "b.kicad_pcb")
        n, known = RT.frames(board, "explainer", 24)
        self.assertFalse(known)
        self.assertEqual(n, RT.FIRST_FRAMES["explainer"])
        RT.remember_frames(board, "explainer", 1000, 24)
        self.assertEqual(RT.frames(board, "explainer", 24), (1000, True))
        self.assertEqual(RT.frames(board, "explainer", 12)[0], 500)
        RT.record("builtin", "basic", 1000, 1000, 10, 20.0)
        est = RT.estimate("builtin", {"explainer": {"quality": "basic", "w": 1000, "h": 1000, "fps": 24},
                                      "stills": {"quality": "basic", "w": 1000, "h": 1000}}, board)
        self.assertAlmostEqual(est["scenes"]["explainer"]["seconds"], 2000.0, places=1)
        self.assertTrue(est["measured"])
        self.assertAlmostEqual(est["seconds"], 2000.0 + 2.0 * RT.FIRST_FRAMES["stills"], places=1)
        self.assertEqual(RT.words(40), "about 40 s")
        self.assertEqual(RT.words(12 * 60), "about 12 min")
        self.assertEqual(RT.words(130 * 60), "about 2 h 10 min")


if __name__ == "__main__":
    unittest.main()
