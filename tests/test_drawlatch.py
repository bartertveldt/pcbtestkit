"""1.4.1: the briefcase latch is a draw latch printed in place on the hinged pair (pcbtestkit.drawlatch)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pcbtestkit import drawlatch as DL  # noqa: E402
from pcbtestkit import material as M  # noqa: E402

SAMPLE = (25.88, 9.75, 0.25)       # the sample board's holding and placement walls at the latch, and the gap between


class TestSpring(unittest.TestCase):
    def test_the_crossbar_is_a_textbook_beam(self):
        E, b, h, S = 2100.0, 6.0, 2.0, 30.0
        EI = E * b * h ** 3 / 12.0
        free = DL.spring(S, b, h, E, 1e-9, hook_w=1e-6)
        self.assertAlmostEqual(free["k"] / (48 * EI / S ** 3), 1.0, places=5)     # simply supported, point load
        self.assertAlmostEqual(free["m_mid"], S / 4.0, places=4)                     # FL/4 in the middle
        held = DL.spring(S, b, h, E, 1e12, hook_w=1e-6)
        self.assertAlmostEqual(held["k"] / (192 * EI / S ** 3), 1.0, places=5)     # both ends held
        self.assertAlmostEqual(held["m_end"], S / 8.0, places=4)                     # FL/8 at the ends
        spread = DL.spring(S, b, h, E, 1e-9, hook_w=8.0)
        self.assertLess(spread["m_mid"], free["m_mid"])                              # the catch spreads the load


class TestSampleLatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = DL.design(*SAMPLE, M.get("petg"))
        cls.s = DL.summary(cls.d)

    def test_it_clamps_what_was_asked(self):
        self.assertTrue(self.d["ok"], self.d["why"])
        self.assertAlmostEqual(self.s["clamp_n"], 15.0, delta=0.75)
        lo, hi = self.s["clamp_band_n"]                                 # the print tolerance on the bail's length
        self.assertLess(lo, 15.0)
        self.assertGreater(hi, 15.0)
        self.assertGreater(lo, 0.6 * 15.0)

    def test_it_locks_over_centre(self):
        s = self.s
        self.assertGreater(s["past_dead_centre_deg"], 10.0)
        self.assertGreater(s["dead_centre_stretch_mm"], s["stretch_mm"])
        self.assertGreater(s["open_lip_n"], 1.0)                        # a pull at the lever's lip opens it
        self.assertGreater(s["slack_open_mm"], self.d["b"] / 2.0 + 0.5)  # open, the bail lifts off the catch

    def test_strains_stay_within_the_material(self):
        s = self.s
        self.assertLessEqual(s["strain_pct"], s["strain_allowed_pct"])            # held closed (creep)
        self.assertLessEqual(s["peak_strain_pct"], s["peak_allowed_pct"])         # passing the dead centre
        self.assertLessEqual(s["arm_strain_pct"], s["arm_allowed_pct"])           # the arms, across the layers

    def test_it_prints_in_place(self):
        from pcbtestkit.hinge import tris
        from pcbtestkit.jig import mesh_check
        d = self.d
        for a, b, g in DL.printed_gaps(d):
            self.assertGreaterEqual(g, d["gap_mm"] - 0.01, (a, b, g))
        self.assertEqual(DL.overhangs(d), [])
        self.assertGreater(d["checks"]["min_clearance_mm"], 0.05)       # the lever's swing hits nothing
        for part, ms in DL.meshes(d).items():
            for m in ms:
                self.assertTrue(mesh_check(tris(m))["watertight"], part)
        ext = DL.extent(d)
        self.assertLess(ext["base_mm"], 15.0)
        self.assertLess(ext["catch_mm"], 15.0)

    def test_every_rigid_material(self):
        for mid in ("petg", "pla", "abs", "asa", "pc"):
            d = DL.design(*SAMPLE, M.get(mid))
            self.assertTrue(d["ok"], (mid, d["why"]))
            self.assertAlmostEqual(d["force_closed"], 15.0, delta=0.75)
        # carbon nylon holds 40 % of its strength across its layers: the bail's arms, which bend across them, cannot
        # take the stretch at any force, so a PA-CF pair gets the snap latch and says why
        d = DL.design(*SAMPLE, M.get("pa-cf"))
        self.assertFalse(d["ok"])
        self.assertIn("strain limit", d["why"])

    def test_what_does_not_fit_says_why(self):
        stack = sum(SAMPLE)
        d = DL.design(16.0, 9.75, stack - 16.0 - 9.75, M.get("petg"))
        self.assertFalse(d["ok"])
        self.assertIn("base wall", d["why"])
        d = DL.design(25.88, 5.0, stack - 25.88 - 5.0, M.get("petg"))
        self.assertFalse(d["ok"])
        self.assertIn("catch", d["why"])
        d = DL.design(*SAMPLE, M.get("petg"), force=400.0)
        self.assertFalse(d["ok"])
        self.assertIn("crossbar", d["why"])

    def test_the_plan_and_the_files_share_one_design(self):
        a = DL.design_cached(*SAMPLE, {k: M.get("petg").get(k) for k in DL.MAT_FIELDS})
        b = DL.design_cached(*SAMPLE, {k: M.get("petg").get(k) for k in DL.MAT_FIELDS})
        self.assertIs(a, b)


if __name__ == "__main__":
    unittest.main()
