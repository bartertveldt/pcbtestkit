"""Tests of the 1.3.0 backlog (docs/roadmap/v1.3.0.md): every test names the item it checks."""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))

import make_sample  # noqa: E402
from pcbtestkit.project import Design  # noqa: E402

FAST = os.environ.get("PCBTESTKIT_FAST", "") not in ("", "0")
slow = unittest.skipIf(FAST, "slow test: left out with PCBTESTKIT_FAST=1")


class Sample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pcbtk13_")
        cls.proj = os.path.join(cls.tmp, "sample_sensor")
        make_sample.main(cls.proj)
        cls.pcb = os.path.join(cls.proj, "sample_sensor.kicad_pcb")
        cls.home = os.path.join(cls.tmp, "home")
        cls._old_home = os.environ.get("PCBTESTKIT_HOME")
        os.environ["PCBTESTKIT_HOME"] = cls.home

    @classmethod
    def tearDownClass(cls):
        if cls._old_home is None:
            os.environ.pop("PCBTESTKIT_HOME", None)
        else:
            os.environ["PCBTESTKIT_HOME"] = cls._old_home
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def design(self, **over):
        return Design.load(self.pcb, overrides=over or None)


def pocket_cells(g, ref):
    """{(i, j): depth below the support (mm)} of a part's pocket in a holding-jig grid."""
    k = [n for n, (r, _t) in enumerate(g["owners"]) if r == ref]
    out = {}
    for key, own in g["owner"].items():
        if own in k:
            j, i = divmod(key, g["nx"])
            out[(i, j)] = (int(round(g["support"] * 100)) - g["H"][j][i]) / 100.0
    return out


def extent_along(cells, res, axis):
    """Length (mm) of a set of cells along a unit vector ``axis``."""
    vals = [((i + 0.5) * axis[0] + (j + 0.5) * axis[1]) * res for i, j in cells]
    return max(vals) - min(vals) + res


class TestRoomPerDirection(Sample):
    """B9: extra room is horizontal unless asked otherwise; an object sets each direction in the part's frame."""

    def _pocket(self, room):
        from pcbtestkit.jig import build_jigs
        grids = {}
        j = build_jigs(self.design(jig={"room": room, "heat_insert_mm": 0}), grids=grids)
        self.assertTrue(j["fit"]["ok"], j["fit"]["summary"])
        return pocket_cells(grids["holding"], "C1"), grids["holding"]

    def test_number_is_horizontal_only(self):
        base, g = self._pocket({})
        wide, _g = self._pocket({"C1": 0.5})
        res = g["res"]
        self.assertAlmostEqual(max(wide.values()), max(base.values()), places=2)          # exactly as deep
        for ax in ((1, 0), (0, 1)):
            self.assertAlmostEqual(extent_along(wide, res, ax) - extent_along(base, res, ax), 1.0, delta=res + 1e-6)

    def test_z_only_makes_it_deeper(self):
        base, g = self._pocket({})
        deep, _g = self._pocket({"C1": {"z_mm": 0.5}})
        self.assertAlmostEqual(max(deep.values()) - max(base.values()), 0.5, places=2)
        self.assertEqual(sorted(deep), sorted(base))                                      # not wider

    def test_x_widens_along_the_parts_own_x(self):
        from pcbtestkit.jig import part_axes
        base, g = self._pocket({})
        wx_, _g = self._pocket({"C1": {"x_mm": 0.5}})
        fp = self.design().board.by_ref["C1"]
        ux, uy = part_axes(fp)
        res = g["res"]
        self.assertAlmostEqual(extent_along(wx_, res, ux) - extent_along(base, res, ux), 1.0, delta=res + 1e-6)
        self.assertAlmostEqual(extent_along(wx_, res, uy), extent_along(base, res, uy), delta=1e-6)
        self.assertAlmostEqual(max(wx_.values()), max(base.values()), places=2)

    def test_turned_footprint(self):
        """The stretch follows the footprint: a part turned 90 degrees gets its X room along the board's Y."""
        from pcbtestkit.jig import stretch_in_part_frame

        class Turned:
            def to_board(self, lx, ly):            # KiCad: 90 degrees counter-clockwise on screen (y down)
                return (10.0 + ly, 10.0 - lx)
        env = {5 * 20 + 5: (0.0, 1.0)}
        out = stretch_in_part_frame(env, Turned(), 20, 20, 0.25, 0.5, 0.0)
        cells = {divmod(k, 20)[::-1] for k in out}
        self.assertEqual({i for i, _j in cells}, {5})
        self.assertEqual({j for _i, j in cells}, set(range(3, 8)))

    def test_cli_and_mcp_forms(self):
        from pcbtestkit.agent import Workspace
        from pcbtestkit.cli_more import parse_room
        self.assertEqual(parse_room("J1=1.5,C*=xy0.4+z0.5,U3=x0.5"),
                         {"J1": 1.5, "C*": {"xy_mm": 0.4, "z_mm": 0.5}, "U3": {"x_mm": 0.5}})
        ws = Workspace(self.pcb, persist=False)
        self.assertTrue(ws.call("set_jig_options", {"room": {"C1": {"x_mm": 0.4, "z_mm": 0.2}}})["ok"])
        self.assertEqual(ws.call("set_jig_options", {"room": {"C1": {"w_mm": 1}}})["error"]["code"], "BAD_VALUE")
        self.assertEqual(ws.call("set_jig_options", {"room": {"C1": {"x_mm": 11}}})["error"]["code"], "OUT_OF_RANGE")


class TestHotParts(Sample):
    """F5.13: mark hot parts anywhere, with every heat parameter."""

    def test_dialog_cli_and_mcp_write_the_same(self):
        from pcbtestkit import needs as N
        from pcbtestkit.agent import Workspace
        from pcbtestkit.cli_more import needs_overrides

        class A:
            hot, not_hot, printer, needs_auto = "J2", "U1", None, None
        over = {}
        needs_overrides(A(), over)
        dialog = N.set_heat(N.set_heat({}, "J2", N.dialog_heat_value(True, "hot", {}, detected=False)),
                            "U1", N.dialog_heat_value(False, "hot", {}, detected=True))
        ws = Workspace(self.pcb, persist=False)
        r = ws.call("set_jig_needs", {"updates": [{"ref": "J2", "need": "heat", "value": "hot"},
                                                  {"ref": "U1", "need": "heat", "value": "off"}]})
        self.assertTrue(r["ok"], r)
        mcp = ws.design.user_config["jig"]["needs"]
        self.assertEqual(over["jig"]["needs"], dialog)
        self.assertEqual(dialog, mcp)
        self.assertEqual(dialog, {"J2": {"heat": "hot"}, "U1": {"heat": "off"}})

    def test_unticking_a_detected_part_removes_its_room(self):
        from pcbtestkit.jig import build_jigs
        self.assertIn("U1", build_jigs(self.design())["room"])
        j = build_jigs(self.design(jig={"needs": {"U1": {"heat": "off"}}}))
        self.assertNotIn("U1", j["room"])
        self.assertTrue(j["fit"]["ok"], j["fit"]["summary"])

    def test_very_hot_on_pla_warns_and_uses_an_insert(self):
        from pcbtestkit.jig import build_jigs
        j = build_jigs(self.design(printer={"id": "generic-single", "inventory": ["pla"]},
                                   jig={"needs": {"J2": {"heat": "very_hot"}}}))
        plan = j["room"]["J2"]["heat"]
        self.assertEqual(plan["method"], "insert")
        self.assertEqual(plan["max_temp_c"], 230)
        self.assertTrue(plan["warning"], plan)
        self.assertTrue(any(n.startswith("Heat warning: J2") for n in j["notes"]), j["notes"])
        self.assertTrue(j["fit"]["ok"], j["fit"]["summary"])

    def test_heat_material_contact_on_ribs(self):
        """A printer with a heat-resistant material and multi-material allowed: the hot zone is in that material,
        the jig touches the part on ribs only and stands 0.5 mm off it elsewhere; it still touches as it lands."""
        from pcbtestkit.jig import build_jigs
        from tests.test_v13 import pocket_cells as pc
        over = dict(printer={"id": "generic-toolchanger", "inventory": ["petg", "tpu-95a", "pa-cf"], "hardened": True},
                    jig={"multi_material": {"allow": True}, "needs": {"J2": {"heat": "hot"}}})
        grids = {}
        j = build_jigs(self.design(**over), grids=grids)
        plan = j["room"]["J2"]["heat"]
        self.assertEqual((plan["method"], plan["material"], plan["contact"]), ("material", "pa-cf", "ribs"))
        self.assertTrue(j["fit"]["ok"], j["fit"]["summary"])
        self.assertIn("J2", j["fit"]["touching"])
        cells = pc(grids["holding"], "J2")
        depths = sorted(set(round(v, 2) for v in cells.values()))
        self.assertGreater(len(depths), 1)                       # ribs and the stand-off between them

    def test_every_parameter_round_trips(self):
        from pcbtestkit import needs as N
        from pcbtestkit.agent import Workspace
        ws = Workspace(self.pcb, persist=False)
        sch = ws.call("get_schema", {"name": "jig_needs"})
        self.assertTrue(sch["ok"])
        params = sch["needs"]["heat"]["params"]
        self.assertEqual(len(N.CATALOGUE), 16)
        for key in ("max_temp_c", "process", "solder", "duration_s", "room_xy_mm", "room_z_mm", "contact",
                    "contact_area_pct", "standoff_mm", "keepout_mm", "method", "material", "min_hdt_c", "zone_mm",
                    "insert", "insert_thickness_mm", "insert_retention", "wall_min_mm", "strength", "vent", "sink_mm",
                    "cooldown_s", "max_cycles"):
            self.assertIn(key, params)
        values = {"max_temp_c": 180, "process": "hot_air", "solder": "snbi", "duration_s": 12, "room_xy_mm": 0.8,
                  "room_z_mm": 0.3, "contact": "points", "contact_area_pct": 20, "standoff_mm": 0.7,
                  "keepout_mm": 2.0, "method": "gap", "material": "pa-cf", "min_hdt_c": 200, "zone_mm": 4,
                  "insert": "ptfe", "insert_thickness_mm": 0.5, "insert_retention": "glue", "wall_min_mm": 2,
                  "strength": "very_strong", "vent": True, "sink_mm": [10, 10, 3], "cooldown_s": 40,
                  "max_cycles": 300}
        r = ws.call("set_jig_needs", {"updates": [{"ref": "J2", "need": "heat", "value": values}]})
        self.assertTrue(r["ok"], r)
        rows = ws.call("get_jig_needs", {"ref": "J2", "with_params": True})["rows"]
        got = [row[6] for row in rows if row[1] == "heat"][0]
        for k, v in values.items():
            self.assertEqual(got[k], v, k)
        for k, v in values.items():                   # the dialog's Advanced editor parses what it shows
            self.assertEqual(N.parse_param("heat", k, json.dumps(v))[0], v, k)
        bad = ws.call("set_jig_needs", {"updates": [{"ref": "J2", "need": "heat", "value": {"contact": "glue"}}]})
        self.assertEqual(bad["error"]["code"], "BAD_VALUE")

    def test_suggestions_change_nothing_until_accepted(self):
        from pcbtestkit.agent import Workspace
        from pcbtestkit.jig import build_jigs
        ws = Workspace(self.pcb, persist=False)
        rows = ws.call("get_jig_needs", {"suggested_only": True})["rows"]
        self.assertIn(["C1", "flex", "suggested", "medium"], [r[:4] for r in rows])
        topics = {d["topic"] for d in ws.call("get_open_decisions")["decisions"]}
        self.assertIn("jig_needs", topics)
        a = build_jigs(self.design())
        b = build_jigs(self.design(jig={"needs_auto": "off"}))
        self.assertEqual([p["depth_mm"] for p in a["pockets"]], [p["depth_mm"] for p in b["pockets"]])


class TestDataFiles(unittest.TestCase):
    """Materials, printers, need rules and package tolerances are data with validators and test vectors."""

    def test_every_data_file_validates(self):
        from pcbtestkit.cli_more import validate_all
        for kind, r in validate_all():
            self.assertTrue(r["ok"], (kind, r["errors"]))
            self.assertGreater(r["tests"]["run"], 0, kind)
            self.assertEqual(r["tests"]["run"], r["tests"]["passed"], kind)

    def test_a_broken_file_names_the_file_and_field(self):
        from pcbtestkit import material as M
        tmp = tempfile.mkdtemp()
        try:
            bad = os.path.join(tmp, "bad.json")
            with open(bad, "w") as fh:
                json.dump({"id": "x", "name": "X", "family": "x", "kind": "rigid", "modulus_mpa": 1000,
                           "hdt_c": 60, "max_service_c": 50, "density_g_cm3": 1.2, "price_per_kg": -3,
                           "print": None, "bonds_with": {"pla": "great"}, "printed": True}, fh)
            r = M.validate([bad])
            self.assertFalse(r["ok"])
            text = " ".join(r["errors"])
            self.assertIn("bad.json/x", text)
            self.assertIn("price_per_kg", text)
            self.assertIn("bonds_with[pla]", text)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_cli(self):
        r = subprocess.run([sys.executable, "-m", "pcbtestkit", "data", "validate"], cwd=ROOT, capture_output=True,
                           text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([sys.executable, "-m", "pcbtestkit", "materials", "show", "tpu-95a"], cwd=ROOT,
                           capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)["shore"], "95A")


if __name__ == "__main__":
    unittest.main()
