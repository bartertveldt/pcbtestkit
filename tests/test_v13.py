"""Tests of the 1.3.0 items: every test names the item (E, F, A, B) it checks."""
import json
import math
import re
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


def _load(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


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


class TestSnugness(Sample):
    """A7 and E3: how snug every part sits, as numbers, top views and the clay."""

    def test_known_gaps_give_their_bands(self):
        from pcbtestkit import fitmap as FM

        class B:
            thickness = 1.6

        class V:
            board = B()
        Q = 100
        nx, ny, res = 30, 10, 0.25
        support = 5.0
        # three regions of a part's top 0.15, 0.5 and 1.2 mm below the pocket floor
        H = [[int(round((support - 2.0) * Q))] * nx for _ in range(ny)]
        tops = {0: 0.15, 1: 0.5, 2: 1.2}
        tris = []
        for k, gap in tops.items():
            z = 1.6 + 2.0 - gap
            x0, x1 = k * 10 * res, (k + 1) * 10 * res
            tris += [(x0, 0.0, z, x1, 0.0, z, x1, ny * res, z), (x0, 0.0, z, x1, ny * res, z, x0, ny * res, z)]

        class M:
            pass
        m = M()
        m.tris = tris
        g = {"H": H, "nx": nx, "ny": ny, "res": res, "ox": 0.0, "oy": 0.0, "support": support}
        fld = FM.holding_field(V(), g, {"X1": m}, ["X1"], Q)
        b = FM.DEFAULT_BANDS
        seen = {}
        for key, (gap, _r) in fld["cells"].items():
            seen.setdefault(round(gap, 2), set()).add(FM.band_of(gap, b))
        self.assertEqual(seen[0.15], {0})
        self.assertEqual(seen[0.5], {1})
        self.assertEqual(seen[1.2], {3})
        self.assertEqual(FM.band_of(-0.01, b), -1)

    def test_clay_volume_is_conserved(self):
        from pcbtestkit import fitmap as FM
        nx, ny = 20, 12
        cells = {}
        for j in range(ny):
            for i in range(nx):
                gap = 0.1 if 5 <= i < 15 and 3 <= j < 9 else (3.0 if i < 3 else 1.0)
                cells[j * nx + i] = (gap, "X")
        fld = {"cells": cells, "intentional": {}, "nx": nx, "ny": ny, "res": 0.25}
        c = FM.squeeze(fld, 2.0)
        out = c["volume_shown_mm3"] + c["excess_mm3"] + c["pooled_mm3"]
        self.assertAlmostEqual(out, c["volume_in_mm3"], delta=0.02 * c["volume_in_mm3"])
        self.assertTrue(all(c["thick"][k] <= max(0.0, cells[k][0]) + 1e-9 for k in cells))   # never above the gap

    def test_clay_shots_only_when_asked_or_needed(self):
        from pcbtestkit.animate import Stage
        from pcbtestkit.jig import build_jigs
        for clay, want in (("off", False), ("on", True), ("auto", False), (None, True)):
            d = self.design(video={"clay": clay} if clay else {})
            st = Stage.__new__(Stage)
            st.design, st.jig = d, build_jigs(d, grids={})
            self.assertEqual(st.clay_on(), want, clay)     # the sample has no loose part: auto leaves the video as it was

    def test_clay_is_seen_through_the_holding_jig(self):
        """E3: the holding jig is see-through (neutral grey) in the clay shots, and the clay is see-through: in its
        own colour as laid on (yours: video.clay_color, video.clay_transparency), squeezed down to the room left and
        in that room's colour where the jig reaches it."""
        from pcbtestkit import animate as A
        from pcbtestkit import visuals as V
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        src = os.path.join(tmp, "jig.wrl")
        with open(src, "w", encoding="latin-1") as fh:
            fh.write("#VRML V2.0 utf8\n" + A._shape_wrl([(0, 0, 0), (1, 0, 0), (0, 1, 0)], "0,1,2,-1", (0.95, 0.55, 0.12)))
        st = A.Stage.__new__(A.Stage)
        g = st.ghost(src)
        with open(g, encoding="latin-1") as fh:
            text = fh.read()
        self.assertIn("transparency 0.62", text)
        self.assertIn("diffuseColor 0.860 0.870 0.900", text)
        self.assertEqual(st.ghost(src), g)                                    # written once
        st.design = self.design()
        thick = st.clay_mm()
        self.assertAlmostEqual(thick, 2.0)
        cells = {(i, j): (1.0 if i < 2 else 0.0, 0.3 if i < 2 else 5.0) for i in range(4) for j in range(3)}
        corner = lambda i, j: (i * 0.5, -j * 0.5)

        def zs_of(wrl):
            out = {}
            for shape in wrl.split("Shape {")[1:]:
                key = "fresh" if "transparency %.2f" % A.CLAY_FRESH_T in shape else "band"
                pts = shape.split("point [")[1].split("]")[0]
                out.setdefault(key, []).extend(float(v.split()[2]) * 2.54 for v in pts.split(","))
            return out
        _p, laid = st._clay_body(os.path.join(tmp, "c"), cells, corner, thick, None, (0.2, 0.5, 1.0))
        self.assertEqual(set(zs_of(laid)), {"fresh"})                          # not pressed yet: all fresh clay
        self.assertAlmostEqual(max(zs_of(laid)["fresh"]), 1.0 + thick, places=3)
        _p, pressed = st._clay_body(os.path.join(tmp, "d"), cells, corner, thick, 0.0, (0.2, 0.5, 1.0))
        z = zs_of(pressed)
        self.assertIn("transparency %.2f" % A.CLAY_T, pressed)                 # the part shows through it
        self.assertLessEqual(max(z["band"]), 1.0 + 0.3 + 1e-3)                # squeezed down to the room left
        self.assertAlmostEqual(max(z["fresh"]), thick, places=3)               # out of the jig's reach: as laid
        _p, half = st._clay_body(os.path.join(tmp, "e"), cells, corner, thick, 0.0, (0.2, 0.5, 1.0), cut=-0.6)
        self.assertLess(half.count(",-1"), pressed.count(",-1"))               # cut open: fewer faces
        st.design = self.design(video={"clay_color": "#FF0000", "clay_transparency": 0.7})   # your own colour
        _p, red = st._clay_body(os.path.join(tmp, "r"), cells, corner, st.clay_mm(), None, (0.2, 0.5, 1.0))
        self.assertIn("diffuseColor 1.000 0.000 0.000", red)
        self.assertIn("transparency 0.70", red)
        self.assertEqual(A._rgb01([255, 0, 0], (0, 0, 0)), (1.0, 0.0, 0.0))
        self.assertEqual(A._rgb01("not a colour", (0.1, 0.2, 0.3)), (0.1, 0.2, 0.3))
        for q in ("standard", "best"):                                        # see-through needs refractions
            self.assertTrue(V.RAYTRACE_PRESETS[q].get("raytrace_refractions"))

    def test_outputs(self):
        from pcbtestkit import pipeline
        out = os.path.join(self.tmp, "out_snug")
        pipeline.run_pipeline(self.design(), out, outputs={"visuals": False, "video": False})
        fit = _load(os.path.join(out, "sample_sensor-jig-fit.json"))
        hold = fit["jigs"]["hand_top"]["holding"]
        self.assertEqual(hold["U1"]["verdict"], "intentional room")          # its heat insert
        self.assertEqual(hold["C1"]["verdict"], "snug")
        self.assertTrue(all(abs(sum(x["share_pct"]) - 100) < 0.5 for x in hold.values()))
        for f in fit["jigs"]["hand_top"]["png"].values():
            with open(os.path.join(out, f), "rb") as fh:
                self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
        guide = [f for f in os.listdir(out) if f.endswith("-guide.html")][0]
        html = open(os.path.join(out, guide), encoding="utf-8").read()
        self.assertIn("How snug every part sits", html)
        self.assertIn("intentional room", html)
        self.assertNotIn(self.tmp, json.dumps(fit))


class TestCosts(Sample):
    """E6 F6.1, F6.2: every build states its cost as a range, from price tables that are data."""

    OWN = {"currency": "EUR", "fab_table": "pool",
           "items": {"pogo_P75": 1.0, "receptacle_P75": 0.5, "wire_per_connection": 0.1},
           "rates": {"machine_per_h": 0.0, "operator_per_h": 36.0}}

    def test_kit_equals_a_hand_calculation(self):
        from pcbtestkit import costs as K
        from pcbtestkit import pipeline
        out = os.path.join(self.tmp, "out_costs")
        d = self.design(costs=self.OWN, production={"volume": 200}, printer="generic-single")    # PLA, one material
        res = pipeline.run_pipeline(d, out, outputs={"visuals": False, "video": False})
        kit = _load(os.path.join(out, "sample_sensor-costs.json"))
        fx = _load(os.path.join(out, "sample_sensor-fixture.json"))
        jg = _load(os.path.join(out, "sample_sensor-jig.json"))
        items = {i["item"]: i for i in kit["items"]}
        pins = fx["pogo_count"]
        self.assertEqual(items["Pogo pins P75"]["total"], [pins * 1.0] * 3)
        self.assertEqual(items["Pogo receptacles P75"]["total"], [pins * 0.5] * 3)
        # fixture board: (setup + rate x area x 5 boards) / 5, from the pool table
        area = fx["outline"]["width"] * fx["outline"]["height"] / 100.0
        want = [(s_ + r * area * 5) / 5 for s_, r in zip([10, 25, 60], [0.04, 0.08, 0.16])]
        got = [i for n, i in items.items() if n.startswith("Fixture board")][0]["total"]
        for a, b in zip(got, want):
            self.assertAlmostEqual(a, b, delta=0.01)
        # a printed jig: grams x price per kg (machine time free here): volume x density x fill
        v = jg["mesh"]["volume_mm3"]
        g_typ = v / 1000.0 * 1.24 * 0.5
        self.assertAlmostEqual(items["Top side holding jig"]["total"][1], g_typ / 1000.0 * 20.0, delta=0.01)
        # the total is the sum of the items; per tested board = one-off / volume + time x rate + consumables
        tot = [round(sum(i["total"][k] for i in kit["items"]), 2) for k in range(3)]
        for a, b in zip(kit["one_off"], tot):
            self.assertAlmostEqual(a, b, delta=0.05)
        per = kit["per_tested_board"]
        self.assertEqual(per["volume"], 200)
        self.assertAlmostEqual(per["per_board"][1], kit["one_off"][1] / 200 + per["running"][1], delta=0.01)
        self.assertEqual(res["costs"]["one_off"], kit["one_off"])
        # the purchase list, ranges with the currency, in the guide and report
        with open(os.path.join(out, "sample_sensor-costs.csv"), encoding="utf-8") as fh:
            self.assertEqual(len(fh.read().strip().splitlines()), len(kit["items"]) + 1)
        for page in ("guide", "report"):
            with open(os.path.join(out, "sample_sensor-%s.html" % page), encoding="utf-8") as fh:
                html = fh.read()
            self.assertIn("What it costs", html)
            self.assertIn("\u20ac", html)
            self.assertIn("not checked against a quote", html)

    def test_tool_cli_and_environment(self):
        from pcbtestkit.agent import Workspace
        ws = Workspace(self.pcb, persist=False)
        r = ws.call("get_costs", {"volume": 50, "items": True})
        self.assertTrue(r["ok"], r)
        lo, typ, hi = r["one_off"]
        self.assertTrue(0 < lo <= typ <= hi)
        self.assertEqual(r["per_tested_board"]["volume"], 50)
        env = os.path.join(ROOT, "docs", "examples", "environment")
        if os.path.exists(os.path.join(env, "environment.json")):
            e = ws.call("get_costs", {"path": env})
            self.assertTrue(e["ok"], e)
            self.assertGreater(e["boards_fit"], 0)
            self.assertLessEqual(e["total"][0], e["total"][1])


class TestMatchedPair(Sample):
    """E2: the placement and holding jigs share one outline and slot together, without changing any pocket."""

    def _build(self, **jig):
        from pcbtestkit.jig import build_jigs
        grids = {}
        j = build_jigs(self.design(jig=jig), grids=grids)
        return j, grids

    def test_one_outline_same_pockets(self):
        m, gm = self._build()
        s_, gs = self._build(pair="separate")
        self.assertEqual(m["pair"]["mode"], "matched")
        self.assertEqual(s_["pair"]["mode"], "separate")
        h, p = gm["holding"], gm["placement"]
        self.assertEqual((h["nx"], h["ny"]), (p["nx"], p["ny"]))                 # identical outlines
        self.assertAlmostEqual(h["ox"], p["ax0"], places=6)
        self.assertAlmostEqual(h["oy"] + h["ny"] * h["res"], p["ay1"], places=6)
        self.assertTrue(m["fit"]["ok"], m["fit"]["summary"])
        self.assertEqual(m["fit"]["stack_collisions"], 0)
        from pcbtestkit.jig import heightmap_mesh, mesh_check
        for g in (h, p):
            self.assertTrue(mesh_check(heightmap_mesh(g["H"], g["nx"], g["ny"], g["res"]))["watertight"])
        # every pocket floor exactly as deep as on its own (board coordinates, below the support plane)
        for ref in m["parts_to_place"]:
            a = {(round(h["ox"] + i * h["res"], 3), round(h["oy"] + j * h["res"], 3)): d
                 for (i, j), d in pocket_cells(h, ref).items()}
            gh = gs["holding"]
            b = {(round(gh["ox"] + i * gh["res"], 3), round(gh["oy"] + j * gh["res"], 3)): d
                 for (i, j), d in pocket_cells(gh, ref).items()}
            self.assertEqual(a, b, ref)

    def test_pins_never_land_on_a_part_or_the_board(self):
        from pcbtestkit.jig import outline_segments, point_inside, present_parts, select_parts, view_meshes
        m, _g = self._build()
        pins = m["pair"]["pins"]
        self.assertEqual(sorted(p["socket"] for p in pins), ["round", "slot"])
        d = self.design()
        segs = outline_segments(d)
        ms = view_meshes(d, present_parts(d, select_parts(d)[0], None))
        for p in pins:
            x, y = p["at"]
            self.assertFalse(point_inside(x, y, segs))
            for mm in ms.values():
                b = mm.bbox
                self.assertFalse(b[0] - 2 <= x <= b[3] + 2 and b[1] - 2 <= y <= b[4] + 2, (p, mm.ref))

    def test_lip_only_and_separate(self):
        lip, g = self._build(registration="lip")
        self.assertEqual(lip["pair"]["pins"], [])
        self.assertTrue(lip["fit"]["ok"], lip["fit"]["summary"])
        small = self._build(pair="matched")[0]
        self.assertIn("Matched pair", " ".join(small["notes"]))
        tiny_bed = self.design(batch={"bed_mm": [70, 60]})
        from pcbtestkit.jig import build_jigs
        j = build_jigs(tiny_bed)
        self.assertEqual(j["pair"]["mode"], "separate")
        self.assertIn("printer bed", j["pair"]["why"])


def make_env(root, name, ain=32, vout=4, max_batch=12):
    """A synthetic test environment: one station board (the example station with ``ain`` inputs and ``vout``
    supplies) and an environment.json, as an environment build would leave them."""
    import hashlib
    import make_station
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    orig = make_station.pin_map

    def pins():
        m = orig()
        for k, v in list(m.items()):
            if v.startswith("AIN") and int(v[3:]) > ain:
                del m[k]
            if v.startswith("VOUT") and int(v[4:]) > vout:
                del m[k]
        return m
    make_station.pin_map = pins
    try:
        text = make_station.build()
    finally:
        make_station.pin_map = orig
    pcb = os.path.join(d, "station.kicad_pcb")
    with open(pcb, "w", encoding="utf-8") as fh:
        fh.write(text)
    sha = hashlib.sha1(text.encode()).hexdigest()
    from pcbtestkit.environment import default_spec
    spec = default_spec()
    spec["max_batch"] = max_batch
    env = {"schema": "pcbtestkit-environment/1", "name": name, "id": "id-" + name, "spec": spec,
           "stations": [{"name": "st-" + name, "board": "station.kicad_pcb", "board_sha": sha,
                         "resources": {"ain": ain, "vout": vout, "buses": {}, "dio": 8}, "plate_mm": [260, 190]}],
           "boards": []}
    with open(os.path.join(d, "environment.json"), "w", encoding="utf-8") as fh:
        json.dump(env, fh)
    return d


class TestEnvironmentMatching(Sample):
    """E1: every environment you built is remembered; a new board is matched against all of them. A6: the doctor."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.envs = os.path.join(cls.tmp, "envs")
        cls.big = make_env(cls.envs, "big", ain=32, vout=4)
        cls.small = make_env(cls.envs, "small", ain=8, vout=1, max_batch=2)
        cls.nosup = make_env(cls.envs, "nosupply", ain=32, vout=0)

    def setUp(self):
        from pcbtestkit import settings
        if os.path.exists(settings.path()):
            os.remove(settings.path())

    def test_registry(self):
        from pcbtestkit import registry as RG, settings
        # 1.2.0's remembered environment becomes the default entry
        settings.remember_environment({"path": self.small})
        reg = RG.load()
        self.assertEqual([(e["name"], e.get("default")) for e in reg], [("small", True)])
        RG.register(self.big)
        RG.register(self.big, name="Lab B")                       # once, renamed
        self.assertEqual(sorted(e["name"] for e in RG.load()), ["Lab B", "small"])
        found = RG.discover([self.envs])
        self.assertEqual(found, [self.nosup])                      # listed, not registered
        self.assertEqual(len(RG.load()), 2)
        gone = make_env(self.tmp, "gone")
        RG.register(gone)
        shutil.rmtree(gone)
        rows = {r["name"]: r for r in RG.listing()}
        self.assertEqual(rows["gone"]["health"], "missing")       # kept until forgotten
        self.assertTrue(RG.forget("gone"))
        self.assertNotIn("gone", [e["name"] for e in RG.load()])
        inv = RG.set_inventory(self.big, ["swd=4", "isp=2", "P75=400"])
        self.assertEqual(inv["programmers"], {"swd": 4, "avr_isp": 2})

    @slow
    def test_match_batch_and_throughput(self):
        from pcbtestkit import registry as RG
        for e in (self.big, self.small, self.nosup):
            RG.register(e)
        m = RG.match(self.pcb, "batch", exact=3)
        ok = [r for r in m["rows"] if r["batch"] >= 1]
        self.assertEqual(m["chosen"]["env"], "big")
        self.assertEqual(sorted(r["env"] for r in ok), ["big", "small"])
        no = [r for r in m["rows"] if r["env"] == "nosupply"][0]
        self.assertEqual(no["batch"], 0)
        self.assertIn("suppl", no["why"] + str(no["limit"]))
        self.assertTrue(all(r["exact"] for r in ok))
        t = RG.match(self.pcb, "throughput", exact=3)
        best = max((r for r in t["rows"] if r["batch"] >= 1), key=lambda r: r["boards_per_h"])
        self.assertEqual(t["chosen"]["env"], best["env"])
        # auto: the same choice on two runs, recorded on the design
        d1 = self.design(environment={"path": "auto"})
        d2 = self.design(environment={"path": "auto"})
        self.assertEqual(d1.environment_match["chosen"]["env"], d2.environment_match["chosen"]["env"])
        self.assertEqual(d1.environment["station"], "st-big")
        # a missing environment folder never breaks a run
        gone = make_env(self.tmp, "gone2")
        RG.register(gone)
        shutil.rmtree(gone)
        m2 = RG.match(self.pcb, "batch", exact=1)
        self.assertIn("gone2", [s["env"] for s in m2["skipped"]])
        from pcbtestkit.agent import Workspace
        r = Workspace(self.pcb, persist=False).call("match_test_environments", {"exact": 1})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["chosen"]["env"], "big")

    def test_doctor(self):
        from pcbtestkit import registry as RG
        RG.register(self.big)
        rows = RG.doctor()
        self.assertEqual(rows[0]["name"], "big")
        with open(os.path.join(self.big, "station.kicad_pcb"), "a", encoding="utf-8") as fh:
            fh.write("\n")
        rows = RG.doctor()
        self.assertTrue(any("edited since the build" in n for n in rows[0]["notes"]), rows)


class TestInterfaces(unittest.TestCase):
    """E8: environments described by their connections and mechanics."""
    ENV = os.path.join(ROOT, "docs", "examples", "environment")

    def test_example_environment_lists_its_station_pins(self):
        if not os.path.exists(os.path.join(self.ENV, "environment.json")):
            self.skipTest("published examples not present")
        from pcbtestkit import facility as F
        from pcbtestkit import interfaces as IF
        env = _load(os.path.join(self.ENV, "environment.json"))
        desc = IF.describe(env, self.ENV)
        self.assertTrue(desc["derived"])
        for sh, st in zip(desc["stations"], env["stations"]):
            fac = F.facility_from_pcb(os.path.join(self.ENV, st["board"]))[0]
            fns = [f for c in fac["fixture"]["connectors"] for f in c["pins"].values()]
            rows = {r["group"]: r for r in sh["rows"]}
            self.assertEqual(rows["analog_in"]["count"], sum(1 for f in fns if f.startswith("AIN")))
            if any(f.startswith("VOUT") for f in fns):
                self.assertEqual(rows["supplies"]["count"], len({f for f in fns if f.startswith("VOUT")}))
            holes = {tuple(h["at_mm"]) for h in fac["fixture"]["holes"]}
            m = sh["mechanics"]
            drawn = {tuple(p["at_mm"]) for p in m["locating"] + m["fixings"]}
            self.assertEqual(drawn, holes)                    # every hole of the station board is in the sheet
            svg = IF.plate_svg(m, str)
            self.assertEqual(svg.count("P1 round"), 1)
        html = IF.page(desc)
        self.assertIn("Locating pins", html)

    def test_fixture_hole_check_names_the_hole(self):
        from pcbtestkit import interfaces as IF
        mech = {"locating": [{"id": "P1", "at_mm": [5.0, 5.0], "d_mm": 3.0, "kind": "round"},
                             {"id": "P2", "at_mm": [255.0, 185.0], "d_mm": 3.0, "kind": "slot"}],
                "fixings": [{"id": "F1", "at_mm": [255.0, 5.0], "d_mm": 3.2}]}
        good = [{"at_mm": [5.0, 5.0], "d_mm": 3.2}, {"at_mm": [255.0, 185.0], "d_mm": 3.2}, {"at_mm": [255.0, 5.0], "d_mm": 3.2}]
        self.assertEqual(IF.check_fixture_holes(good, mech), [])
        bad = [dict(good[0], at_mm=[5.5, 5.0])] + good[1:]
        errs = IF.check_fixture_holes(bad, mech)
        self.assertEqual(len(errs), 1)
        self.assertIn("P1", errs[0])
        self.assertIn("0.50 mm off", errs[0])

    def test_validation_and_vectors(self):
        from pcbtestkit import interfaces as IF
        r = IF.validate_files()
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual(r["tests"]["run"], r["tests"]["passed"])


def _cube(x0, y0, z0, x1, y1, z1):
    v = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return v, f


class TestRenders(unittest.TestCase):
    """B7 and B8: renders that can be trusted."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_r_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_stencil_sheet_has_an_opening_for_every_pad(self):
        """1.3.3: the paste shot's stencil is a steel sheet with an opening over every pad; its top is the sheet less
        the openings, and every opening has its four walls."""
        from pcbtestkit import animate as A
        holes = [(-5.0, -1.0, -3.0, 1.0), (2.0, 2.0, 3.0, 4.0), (2.5, -4.0, 4.0, -3.0)]
        v, f = A._sheet_with_holes(-10.0, -6.0, 10.0, 6.0, holes, 0.0, 0.12)

        def area(face):
            pts = [v[i] for i in face]
            return abs(sum(pts[k][0] * pts[(k + 1) % len(pts)][1] - pts[(k + 1) % len(pts)][0] * pts[k][1]
                           for k in range(len(pts)))) / 2.0
        top = [fc for fc in f if all(abs(v[i][2] - 0.12) < 1e-9 for i in fc)]
        want = 20.0 * 12.0 - sum((c - a) * (d - b) for a, b, c, d in holes)
        self.assertAlmostEqual(sum(area(fc) for fc in top), want, places=6)
        walls = [fc for fc in f if len({round(v[i][2], 3) for i in fc}) == 2]
        self.assertEqual(len(walls), 4 * (len(holes) + 1))

    def test_png_reader_and_hue_share(self):
        from pcbtestkit import fitmap as FM
        from pcbtestkit.renderdoc import hue_share, read_png
        fld = {"cells": {k: (0.1, "X") for k in range(40)}, "intentional": {}, "nx": 10, "ny": 8, "res": 0.25,
               "frame": "y_down"}
        p = os.path.join(self.tmp, "f.png")
        FM.write_png(p, fld, FM.DEFAULT_BANDS, scale=3)
        w, h, ch, px = read_png(p)
        self.assertEqual((w, h, ch), (30, 24, 3))
        self.assertEqual(tuple(px[:3]), (245, 245, 245))                 # the top row: no cells
        self.assertAlmostEqual(hue_share(p, (195, 215), 0.3, 1), 0.5, delta=0.01)   # half the picture is band 0 blue

    def test_faces_point_outwards_after_any_transform(self):
        from pcbtestkit.visuals import orient_outward, wrl_text
        v, f = _cube(0, 0, 0, 2, 3, 4)
        mirrored = [(x, -y, z) for x, y, z in v]                       # a mirror turns every face inside out
        fixed = orient_outward(mirrored, f)
        self.assertEqual(fixed, [tuple(reversed(x)) for x in f])
        self.assertEqual(orient_outward(v, f), f)
        big = (v * 1, f * 5)
        txt = wrl_text([(v, f * 30000, (1, 0.5, 0.1))], split=50000)
        self.assertEqual(txt.count("Shape {"), 4)                       # 180000 faces in pieces of 50000

    def test_scene_models_are_named_by_content(self):
        from pcbtestkit.visuals import scene_model
        a = scene_model(self.tmp, "jig", [(_cube(0, 0, 0, 1, 1, 1)[0], _cube(0, 0, 0, 1, 1, 1)[1], (1, 0.5, 0.1))])
        b = scene_model(self.tmp, "jig", [(_cube(0, 0, 0, 2, 1, 1)[0], _cube(0, 0, 0, 2, 1, 1)[1], (1, 0.5, 0.1))])
        c = scene_model(self.tmp, "jig", [(_cube(0, 0, 0, 1, 1, 1)[0], _cube(0, 0, 0, 1, 1, 1)[1], (1, 0.5, 0.1))])
        self.assertNotEqual(a, b)
        self.assertEqual(a, c)

    @slow
    def test_regression_scene_and_check(self):
        """A large jig, turned over, rewritten twice under one name: every render shows it; a scene without the jig
        is flagged."""
        from pcbtestkit import kicad_writer as W
        from pcbtestkit.kicad_cli import find_kicad_cli
        from pcbtestkit.renderdoc import jig_visible
        from pcbtestkit.visuals import Renderer, model_footprint, scene_model
        if not find_kicad_cli():
            self.skipTest("kicad-cli not installed")
        rd = Renderer(self.tmp, 480, 300, quality="basic")
        for k, size in enumerate((40.0, 46.0)):
            v, f = _cube(0, 0, 0, size, 30, 12)
            turned = [(x, -y, -z) for x, y, z in v]                     # turned over: 180 degrees about X
            v2, f2 = [], []
            # many faces: the box's top split into a fine grid of quads
            n = 60
            for j in range(n):
                for i in range(n):
                    x0, y0 = size * i / n, 30.0 * j / n
                    x1, y1 = size * (i + 1) / n, 30.0 * (j + 1) / n
                    b = len(v2)
                    v2 += [(x0, -y0, -12.01), (x1, -y0, -12.01), (x1, -y1, -12.01), (x0, -y1, -12.01)]
                    f2.append((b, b + 1, b + 2, b + 3))
            wrl = scene_model(self.tmp, "regression_jig", [(turned, f, (0.95, 0.55, 0.12)), (v2, f2, (0.95, 0.55, 0.12))])
            pcb = os.path.join(self.tmp, "scene.kicad_pcb")               # the scene board: one name, rewritten
            with open(pcb, "w", encoding="utf-8") as fh:
                fh.write(W.board([], [W.gr_rect(80, 80, 140, 130, "Edge.Cuts", 0.1),
                                      model_footprint("JIG", 90, 90, wrl, offset=(0, 0, 14))], thickness=1.6))
            png = os.path.join(self.tmp, "scene_%d.png" % k)
            self.assertTrue(rd.render(pcb, png, rotate="-40,0,25", zoom=0.8), rd.log)
            self.assertTrue(jig_visible(png)[0], (k, jig_visible(png)))
        with open(pcb, "w", encoding="utf-8") as fh:
            fh.write(W.board([], [W.gr_rect(80, 80, 140, 130, "Edge.Cuts", 0.1)], thickness=1.6))
        png = os.path.join(self.tmp, "no_jig.png")
        self.assertTrue(rd.render(pcb, png, rotate="-40,0,25"))
        self.assertFalse(jig_visible(png)[0])

    @slow
    def test_doctor(self):
        from pcbtestkit import renderdoc as RD
        from pcbtestkit.kicad_cli import find_kicad_cli
        if not find_kicad_cli():
            self.skipTest("kicad-cli not installed")
        rep = RD.run(os.path.join(self.tmp, "doc"))
        self.assertTrue(os.path.exists(rep["report"]))
        steps = {s["step"]: s for s in rep["steps"]}
        self.assertTrue(steps["render a scene model"]["shows_model"], rep)
        self.assertIn("command", steps["render a scene model"])

    @slow
    def test_published_pictures_show_their_jigs(self):
        import glob
        from pcbtestkit.renderdoc import jig_visible
        pics = sorted(glob.glob(os.path.join(ROOT, "docs", "examples", "**", "visuals", "jig*.png"), recursive=True))
        if not pics:
            self.skipTest("published examples not present")
        bad = [p for p in pics if not jig_visible(p)[0]]
        self.assertEqual(bad, [])


class TestKiCadDialog(unittest.TestCase):
    """The KiCad dialog under KiCad's own Python 3.9 with wxPython (F5.13 HOT, B9 room, E1 environments)."""

    @slow
    def test_dialog_smoke(self):
        from pcbtestkit.video import kicad_python
        kp = kicad_python()
        if not kp:
            self.skipTest("KiCad's Python not found")
        chk = subprocess.run([kp, "-c", "import wx"], capture_output=True)
        if chk.returncode:
            self.skipTest("KiCad's Python has no wxPython")
        r = subprocess.run([kp, os.path.join(ROOT, "tools", "dialog_smoke.py")], capture_output=True, text=True,
                           timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])


class TestAssemblyPhases(Sample):
    """E9: an SMD phase of its own, and only the phases a board needs, everywhere."""

    VARIANTS = {"both": {}, "smd_only": {"jig": {"parts": []}}, "hand_only": {"assembly": {"smd": "none"}},
                "fab": {"assembly": {"smd": "fab"}}}

    def test_phase_plan(self):
        from pcbtestkit.assembly import phase_plan
        kinds = {k: [(ph["kind"], ph.get("by")) for ph in phase_plan(self.design(**v))["phases"]]
                 for k, v in self.VARIANTS.items()}
        self.assertEqual(kinds["both"], [("smd", "house"), ("smd", "house"), ("hand", None)])
        self.assertEqual(kinds["smd_only"], [("smd", "house"), ("smd", "house")])
        self.assertEqual(kinds["hand_only"], [("hand", None)])
        self.assertEqual(kinds["fab"], [("smd", "fab"), ("smd", "fab"), ("hand", None)])

    def test_profile_never_exceeds_the_weakest_part(self):
        from pcbtestkit.assembly import part_limit, phase_plan, smd_phase
        d = self.design(assembly={"reflow": {"paste": "sac305"}})
        plan = phase_plan(d)
        for ph in [p for p in plan["phases"] if p["kind"] == "smd"]:
            info = smd_phase(d, ph, plan)
            lim = min([part_limit(d.board.by_ref[r])[0] for r in ph["parts"]] + [260])
            self.assertLessEqual(info["profile"]["peak_c"], lim - 5 if lim < 260 else 245)
            self.assertIn(info["stencil"]["thickness_mm"], (0.10, 0.12, 0.15))
        # a part that takes only 230 C caps the peak, and SAC305 then warns
        fp = d.board.by_ref[plan["phases"][0]["parts"][0]]
        old = fp.value
        fp.value = "supercap 1F"
        try:
            info = smd_phase(d, plan["phases"][0], plan)
            self.assertEqual(info["profile"]["peak_c"], 225)
            self.assertIn("SnBi", info["profile"]["warning"])
        finally:
            fp.value = old

    @slow
    def test_every_output_has_only_its_phases(self):
        import re
        from pcbtestkit import pipeline
        smd_words, hand_words = ("reflow", "paste", "stencil"), ("hand-solder", "jig")
        for name, ov in self.VARIANTS.items():
            out = os.path.join(self.tmp, "out_" + name)
            pipeline.run_pipeline(self.design(**ov), out, outputs={"visuals": False, "video": False})
            with open(os.path.join(out, "sample_sensor-guide.html"), encoding="utf-8") as fh:
                text = re.sub(r"<style.*?</style>|<script.*?</script>", "", fh.read(), flags=re.S).lower()
            plan = _load(os.path.join(out, "sample_sensor-testplan.json"))
            kit = _load(os.path.join(out, "sample_sensor-costs.json"))
            smd_house = any(p["kind"] == "smd" and p.get("by") == "house" for p in plan["assembly"]["phases"])
            hand = any(p["kind"] == "hand" for p in plan["assembly"]["phases"])
            for w in smd_words:
                self.assertEqual(w in text, smd_house, (name, w))
            for w in hand_words:
                self.assertEqual(w in text, hand, (name, w))
            asm = plan["timing"]["assembly"]
            self.assertEqual(bool(asm.get("smd_batch_s")), smd_house, name)
            self.assertEqual(bool(asm.get("parts")), hand, name)
            groups = {i["group"] for i in kit["items"]}
            self.assertEqual("smd" in groups, smd_house, name)
            self.assertEqual(any("jig" in i["item"].lower() for i in kit["items"]), hand, name)
            if smd_house and name == "smd_only":
                self.assertFalse(any(f.endswith("-jig.stl") for f in os.listdir(out)))

    def test_video_shots_follow_the_plan(self):
        from pcbtestkit.animate import Stage
        for name, ov, want in (("both", {}, True), ("fab", {"assembly": {"smd": "fab"}}, False)):
            d = self.design(**ov)
            from pcbtestkit.assembly import phase_plan
            d.assembly_plan = phase_plan(d)

            class RD:
                scene_dir = self.tmp
                log = []
            st = Stage.__new__(Stage)
            st.design, st.b, st.rd = d, d.board, RD()
            st.jig_parts, st.later = [], []
            self.assertEqual(st.smd_house(), want, name)


class TestRouting(Sample):
    """E7: every connection, in less time."""

    def _fx(self, **over):
        from pcbtestkit.fixture import build_fixture
        from pcbtestkit.testplan import build_testplan
        d = self.design(**over)
        return build_fixture(d, build_testplan(d, []))

    def test_tracks_only_and_fixed_pins_give_the_same_board(self):
        a = self._fx()
        b = self._fx(fixture={"planes": {}, "pin_assignment": "fixed"})
        self.assertEqual(a["kicad_pcb"], b["kicad_pcb"])           # the sample routes fully: no plane needed
        self.assertEqual(a["routing"]["unrouted_connections"], 0)
        self.assertEqual(a["routing"]["planes"], {})
        c = self._fx()
        self.assertEqual(a["kicad_pcb"], c["kicad_pcb"])           # deterministic
        self.assertTrue(c["routing"]["reused"])                     # and the routing is reused while nothing changed

    def test_ground_plane(self):
        fx = self._fx(fixture={"planes": {"GND": "on"}})
        st = fx["routing"]
        self.assertEqual(st["unrouted_connections"], 0)
        pl = st["planes"]["GND"]
        self.assertGreaterEqual(pl["pins_on_plane"], 1)
        self.assertIn(pl["layer"], ("F.Cu", "B.Cu"))
        self.assertIn("(zone", fx["kicad_pcb"])
        tracks_gnd = fx["kicad_pcb"].count('"GND"')
        self.assertTrue(tracks_gnd)
        from pcbtestkit.kicad_cli import drc_file, find_kicad_cli
        cli = find_kicad_cli()
        if cli:
            path = os.path.join(self.tmp, "plane.kicad_pcb")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(fx["kicad_pcb"])
            rep = drc_file(cli, path, refill=True)
            self.assertEqual(len(rep.get("unconnected_items", [])), 0)
            bad = [v for v in rep.get("violations", []) if v.get("type") in ("clearance", "shorting_items",
                                                                              "tracks_crossing", "hole_clearance")]
            self.assertEqual(bad, [])

    def test_unrouted_connections_are_named_with_a_fix(self):
        fx = self._fx(fixture={"clearance_mm": 2.0, "power_track_mm": 0.25, "planes": {}})
        st = fx["routing"]
        self.assertGreater(st["unrouted_connections"], 0)
        n = st["unrouted_nets"][0]
        self.assertIn("reason", st["unrouted"][n])
        self.assertTrue(st["fixes"])
        self.assertTrue(any("GND plane" in f for f in st["fixes"]))
        self.assertGreaterEqual(st["ripups"], 0)

    def test_a_batch_is_routed_once_and_copied(self):
        fx = self._fx(batch={"count": 2}, fixture={"batch_connector": "per_site"})
        st = fx["routing"]
        self.assertEqual(st["unrouted_connections"], 0)
        self.assertTrue(st["copied_nets"], st)
        self.assertTrue(all(n.startswith("S2_") for n in st["copied_nets"]))

    def test_power_tracks_follow_the_current(self):
        a = self._fx(supply={"current_limit_a": 0.3})
        b = self._fx(supply={"current_limit_a": 4.0})
        self.assertAlmostEqual(a["routing"]["power_track_mm"], 0.5, places=3)
        self.assertGreater(b["routing"]["power_track_mm"], 1.0)

    def test_pins_by_position(self):
        from pcbtestkit.facility import assign_pins
        fac = {"id": "x", "fixture": {"connectors": [{
            "name": "T", "shared": True, "angle": 0, "pins_across": 2, "pins_along": 4, "pitch_mm": 2.54,
            "pins": {"1": "AIN1", "2": "GND", "3": "AIN2", "4": "GND", "5": "AIN3", "6": "GND", "7": "AIN4", "8": "GND"}}]}}
        chans = ["CH01", "CH02", "CH03", "CH04"]
        pos = {"CH01": (0.0, 30.0), "CH02": (0.0, 20.0), "CH03": (0.0, 10.0), "CH04": (0.0, 0.0)}
        fixed = assign_pins(fac, chans, False, [], 1, pos, "fixed")[0]["pins"]
        by_pos = assign_pins(fac, chans, False, [], 1, pos, "position")[0]["pins"]
        f = {q["function"]: q["signal"] for q in fixed if q["function"].startswith("AIN")}
        p = {q["function"]: q["signal"] for q in by_pos if q["function"].startswith("AIN")}
        self.assertEqual(f, {"AIN1": "CH01", "AIN2": "CH02", "AIN3": "CH03", "AIN4": "CH04"})
        self.assertEqual(p, {"AIN1": "CH04", "AIN2": "CH03", "AIN3": "CH02", "AIN4": "CH01"})

    @slow
    def test_station_fixture_of_eight_boards(self):
        """The published environment's sensor_20 fixture (1.2.0 left connections unrouted): every connection made,
        within 40 s."""
        import time
        env = os.path.join(ROOT, "docs", "examples", "environment")
        if not os.path.exists(os.path.join(env, "environment.json")):
            self.skipTest("published examples not present")
        import make_collection
        coll = os.path.join(self.tmp, "coll")
        make_collection.main(coll, count=128, seed=7)
        from pcbtestkit.fixture import build_fixture
        from pcbtestkit.testplan import build_testplan
        d = Design.load(os.path.join(coll, "sensor_20", "sensor_20.kicad_pcb"),
                        overrides={"environment": {"path": env, "station": "station-1", "batch": 8}})
        plan = build_testplan(d, [])
        t0 = time.time()
        fx = build_fixture(d, plan)
        self.assertEqual(fx["routing"]["unrouted_connections"], 0, fx["routing"].get("unrouted"))
        self.assertLess(time.time() - t0, 40.0)


class TestHingedPair(Sample):
    """E4: the jig pair folds on a hinge and latches; its motions are checked against every part."""

    def _jigs(self, out=None, **jig):
        from pcbtestkit.jig import build_jigs
        if out:
            os.makedirs(out, exist_ok=True)
            return build_jigs(self.design(jig=jig), os.path.join(out, "s-jig.stl"), None, None,
                              os.path.join(out, "s-jig-placement.stl"), None,
                              file_for=lambda tag, ext: os.path.join(out, "s-%s.%s" % (tag, ext)))
        return build_jigs(self.design(jig=jig), grids={})

    def test_no_hinge_changes_nothing(self):
        a, b = self._jigs(hinge="none"), self._jigs()            # 1.3.2 (H1): hinged by default
        self.assertNotIn("hinge", a)
        self.assertIn("hinge", b)
        self.assertEqual([p["depth_mm"] for p in a["pockets"]], [p["depth_mm"] for p in b["pockets"]])

    def test_pin_hinge_with_sweeps_and_parts(self):
        from pcbtestkit.jig import mesh_check
        from pcbtestkit.visuals import read_stl
        out = os.path.join(self.tmp, "hinged")
        j = self._jigs(out, hinge="pin", lead_trim_mm=2.0)
        h = j["hinge"]
        self.assertIn(h["hinge"], ("pin", "slotted"))
        self.assertTrue(h["fold"]["ok"], h)                  # the sweep passes, with the slot it chose
        if h["hinge"] == "slotted":
            self.assertGreater(h["slot_mm"], 0)
            self.assertTrue(any("slotted hinge" in n for n in j["notes"]))
        self.assertGreaterEqual(len(h["knuckles"]), 3)
        self.assertEqual(len(h["knuckles"]) % 2, 1)
        self.assertTrue(j["mesh"]["watertight"])
        self.assertTrue(j["placement"]["mesh"]["watertight"])
        for f in h["files"].values():
            tris = [tuple(tuple(v) for v in t) for t in read_stl(os.path.join(out, f))]
            self.assertTrue(mesh_check(tris)["watertight"], f)
        self.assertEqual(h["latch"], "briefcase")
        self.assertNotIn("lever", h["files"])                     # 1.4.1: the draw latch is printed in place
        self.assertTrue(h["briefcase"]["ok"])
        self.assertAlmostEqual(h["briefcase"]["clamp_n"], 15.0, delta=0.75)
        self.assertTrue(any("draw latch printed in place" in n for n in h["notes"]), h["notes"])
        # the timing counts the fold, the latch and the swing
        from pcbtestkit.timing import assembly_times, settings
        d = self.design()
        hinged = assembly_times(d, j, 1, settings(d.cfg))["batch_s"]
        plain = assembly_times(d, self._jigs(hinge="none"), 1, settings(d.cfg))["batch_s"]
        self.assertGreater(hinged, plain)

    def test_a_briefcase_latch_that_cannot_hold_becomes_a_snap(self):
        h = self._jigs(latch="briefcase", latch_force_n=400.0)["hinge"]
        self.assertEqual(h["latch"], "snap")
        self.assertIn("snap", h)
        self.assertTrue(any("made a snap latch" in n and "crossbar" in n for n in h["notes"]), h["notes"])

    def test_long_leads_give_a_captive_slot(self):
        # 1.3.2: the placement jig lifts straight off the soldered leads up a closed slot; nothing comes apart
        for hinge in ("pin", "lift_off", "print_in_place"):
            j = self._jigs(os.path.join(self.tmp, "leads_" + hinge), hinge=hinge)
            h = j["hinge"]
            self.assertEqual(h["hinge"], "print_in_place" if hinge == "print_in_place" else "slotted", hinge)
            self.assertGreater(h["slot_mm"], 0)
            self.assertTrue(any("lifts straight off" in n for n in j["notes"]), j["notes"])
            if hinge == "lift_off":
                self.assertTrue(any("lift_off" in n and "gone" in n for n in j["notes"]))

    def test_refusals(self):
        j = self.design(jig={"hinge": "print_in_place", "lead_trim_mm": 2.0}, batch={"bed_mm": [100, 100]})
        from pcbtestkit.jig import build_jigs
        r = build_jigs(j)
        self.assertTrue(any("one piece refused" in n for n in r["notes"]), r["notes"])
        self.assertFalse((r.get("hinge") or {}).get("one_piece"))
        r2 = self._jigs(hinge="living", lead_trim_mm=2.0, multi_material={"allow": False})
        self.assertTrue(any("living hinge refused" in n for n in r2["notes"]))

    def test_the_video_never_moves_one_jig_through_the_other(self):
        """1.3.3: in the video the holding jig folds about the placement jig's pin (its slot turning with it) and,
        after the flip, the placement jig swings up and away: neither goes into the other jig on the way."""
        import math
        from pcbtestkit import animate as A
        from pcbtestkit import video as V
        from pcbtestkit.hinge import fold_slide
        from pcbtestkit.pipeline import run_pipeline
        from pcbtestkit.visuals import Renderer
        self.assertEqual(fold_slide(120.0, 4.0), 0.0)                     # standing up: the pin at the slot's end
        self.assertEqual(fold_slide(30.0, 4.0), 4.0)                      # over the parts: slid out the whole slot
        self.assertAlmostEqual(fold_slide(75.0, 4.0), 2.0)
        cap = {}

        def fake(design, spec, plan, fixture, jig, visuals, out_dir, out_path, work_dir=None, size=None, fade=0.6,
                 paths=None, visuals_dir=None, progress=None, cancel=None):
            rd = Renderer(visuals_dir, 160, 90, quality="basic", renderer="builtin")
            cap["st"] = A.Stage(design, plan, fixture, jig, paths, rd, os.path.join(rd.scene_dir, "anim"), 6,
                                (160, 90), "basic")
            return {"ok": False, "reason": "test"}
        old = V.build_video
        V.build_video = fake
        try:
            run_pipeline(self.design(outputs={"video": True, "visuals": False, "report": False, "datasheets": False,
                                              "placer_video": False}), os.path.join(self.tmp, "out_pass"))
        finally:
            V.build_video = old
        st = cap["st"]
        tw, hp = st.two(), st.jig["hinge"]
        ax = hp["axis"]

        def verts(m):
            return list(m.verts) + [p for v, _f, _c in (getattr(m, "extra", None) or []) for p in v]

        def top_of(vs, M):
            top = {}
            for p in vs:
                x, y, z = M.apply(p)
                k = (int(math.floor(x)), int(math.floor(y)))
                top[k] = max(z, top.get(k, -1e9))
            return top

        def depths(vs, M, top, pin):
            """How far each vertex of the moving jig is below the still jig's top, away from the knuckles."""
            out = []
            for p in vs:
                x, y, z = M.apply(p)
                tz = top.get((int(math.floor(x)), int(math.floor(y))))
                off = abs(x - pin[0]) if ax["along"] == "y" else abs(y - pin[1])
                out.append(tz - z if tz is not None and off > hp["knuckle_r"] + 3.0 else 0.0)
            return out

        def pin_at(pose):
            return pose.apply(((ax["at"] - st.vbb.cx) if ax["along"] == "y" else 0.0,
                               -(ax["at"] - st.vbb.cy) if ax["along"] == "x" else 0.0, hp["z_axis"] - st.t))
        va, vb = verts(tw["mesh_a"]), verts(tw["mesh_b"])
        up, fin = tw["up"], tw["final"]
        top_a, top_b = top_of(va, up * tw["A_D"].inv()), top_of(vb, fin * tw["B_D"].inv())
        # what nests in the other jig when the pair is closed (posts, rims) is left out; everything else of the
        # moving jig must stay above the still jig at every moment
        fold = [lambda t: depths(vb, st.fold_motion(t) * up * tw["B_D"].inv(), top_a, pin_at(up)), 1.0]
        swing = [lambda t: depths(va, st.swing_motion(t) * fin * tw["A_D"].inv(), top_b, pin_at(fin)), 0.0]
        for f, closed in (fold, swing):
            free = [k for k, d in enumerate(f(closed)) if d < 0.3]
            self.assertGreater(len(free), 100)
            for k in range(25):
                d = f(k / 24.0)
                self.assertLess(max(d[i] for i in free), 0.5, k / 24.0)
        # the hinge itself: the pin is the placement jig's and the slot is in the holding jig's knuckles. While the
        # holding jig folds the pin stays in its slot (closed it is at the slot's top end, the slot reaching down
        # the slot's length); while the placement jig swings away the pin only slides along the slot
        slot = float(hp.get("slot_mm") or 0.0)
        P = pin_at(up)
        for k in range(25):
            q = st.fold_motion(k / 24.0).inv().apply(P)                  # the pin, in the closed holding jig
            self.assertAlmostEqual(q[0], P[0], places=6)
            self.assertAlmostEqual(q[1], P[1], places=6)
            self.assertTrue(P[2] - slot - 1e-6 <= q[2] <= P[2] + 1e-6, (k, q[2] - P[2]))
        P = pin_at(fin)
        for k in range(25):
            q = st.swing_motion(k / 24.0).apply(P)                        # the pin, carried by the placement jig
            self.assertAlmostEqual(q[0], P[0], places=6)
            self.assertAlmostEqual(q[1], P[1], places=6)
            self.assertTrue(P[2] - 1e-6 <= q[2] <= P[2] + slot + 1e-6, (k, q[2] - P[2]))
        # the swing goes up: the part of the placement jig over the board's middle rises
        z0 = fin.apply((0.0, 0.0, 0.0))[2]
        self.assertGreater((st.swing_motion(0.6) * fin).apply((0.0, 0.0, 0.0))[2], z0 + 5.0)
        # 1.4.0, the door hinge: its leaf is a piece of its own in the video. It turns with the holding jig but stays
        # round the pin (the jig slides along it), and after the flip it lifts with the pin and does not turn
        P = pin_at(up)
        for k in range(25):
            t_ = k / 24.0
            lf, hj = st.fold_motion(t_, leaf=True), st.fold_motion(t_)
            for c_, w_ in zip(lf.apply(P), P):
                self.assertAlmostEqual(c_, w_, places=6)                  # the leaf's knuckle stays on the pin
            d_ = (hj.inv() * lf).apply((0.0, 0.0, 0.0))                   # the jig only slides along it: no turn
            e_ = (hj.inv() * lf).apply((10.0, 10.0, 10.0))
            for c_, w_ in zip(e_, (10.0 + d_[0], 10.0 + d_[1], 10.0 + d_[2])):
                self.assertAlmostEqual(c_, w_, places=6)
        P = pin_at(fin)
        for k in range(25):
            t_ = k / 24.0
            lf = st.swing_motion(t_, leaf=True)
            for c_, w_ in zip(lf.apply(P), st.swing_motion(t_).apply(P)):
                self.assertAlmostEqual(c_, w_, places=6)                  # round the pin as it lifts
            self.assertAlmostEqual(lf.apply((5.0, 0.0, 0.0))[0] - lf.apply((0.0, 0.0, 0.0))[0], 5.0, places=6)
        if hp.get("one_piece"):
            self.assertTrue(st.two().get("wl"))                          # the leaf has its scene file
            items = st.stack_items(up, a=A.Xf(), b=st.fold_motion(0.5), leaf=st.fold_motion(0.5, leaf=True))
            self.assertIn("JIG_L", "".join(str(it) for it in items))

    def test_knuckle_with_a_slot(self):
        from pcbtestkit import hinge as Hg
        from pcbtestkit.jig import mesh_check
        plain = Hg.holed_prism(0, 10, (-4, -10, 4, 6), (0, 0, 1.65), "x")
        slot = Hg.holed_prism(0, 10, (-4, -10, 4, 6), (0, 0, 1.65), "x", slot=4.0)
        a, b = mesh_check(Hg.tris(plain)), mesh_check(Hg.tris(slot))
        self.assertTrue(a["watertight"] and b["watertight"])
        self.assertAlmostEqual(a["volume_mm3"] - b["volume_mm3"], 2 * 1.65 * 4.0 * 10, delta=6.0)


class TestEngravingAndCoupons(Sample):
    """A3: engraving on the jigs; A1: calibration coupons whose results replace the defaults."""

    def test_engraving(self):
        from pcbtestkit.jig import build_jigs
        self.assertNotIn("label", build_jigs(self.design(), grids={})["engraved"])     # 1.3.3: no label by default
        j = build_jigs(self.design(jig={"engrave_label": True}), grids={})
        lab = j["engraved"]["label"]
        self.assertEqual(lab["text"], "SAMPLE_SENSOR H")
        self.assertEqual(j["placement"]["engraved"]["label"]["text"], "SAMPLE_SENSOR P")
        self.assertEqual({m["ref"] for m in j["engraved"]["marks"]}, {"C1", "C2", "U1", "J2", "J3"})
        self.assertTrue(j["fit"]["ok"], j["fit"]["summary"])
        off = build_jigs(self.design(jig={"engrave": False}), grids={})
        self.assertEqual(off.get("engraved"), {})
        self.assertEqual([p["depth_mm"] for p in j["pockets"]], [p["depth_mm"] for p in off["pockets"]])
        g = {}
        build_jigs(self.design(batch={"count": 2}, jig={"engrave_label": True}), grids=g)
        lv = int(round(lab["level_mm"] * 100))
        cut = sum(1 for r in g["holding"]["H"] for v in r if v == lv - 30)
        self.assertGreater(cut, 2 * lab["cells"])          # two labels and two slot numbers

    def test_coupons_and_calibration(self):
        from pcbtestkit import coupons as CP
        from pcbtestkit.jig import mesh_check
        from pcbtestkit.visuals import read_stl
        out = os.path.join(self.tmp, "coupons")
        rep = CP.make(out, {"id": "generic-idex"}, ("fit", "hinge", "squeeze", "snap", "shore"))
        for f in rep["files"].values():
            tris = [tuple(tuple(v) for v in t) for t in read_stl(os.path.join(out, f))]
            self.assertTrue(mesh_check(tris)["watertight"], f)
        self.assertIn("mate_clearance_mm=<value>", rep["record_with"])
        CP.calibrate("generic-idex", ["mate_clearance_mm=0.2", "hinge_clearance_mm=0.3"])
        d = self.design(printer="generic-idex")
        self.assertEqual(d.cfg["jig"]["mate_clearance_mm"], 0.2)
        self.assertEqual(d.cfg["jig"]["hinge_clearance_mm"], 0.3)
        own = self.design(printer="generic-idex", jig={"mate_clearance_mm": 0.3})
        self.assertEqual(own.cfg["jig"]["mate_clearance_mm"], 0.3)            # the project's own value wins
        self.assertEqual(self.design().cfg["jig"]["mate_clearance_mm"], 0.25)  # another printer: the default
        with self.assertRaises(ValueError):
            CP.calibrate("generic-idex", ["bogus=1"])

    def test_station_page_lists_its_connections(self):
        import make_station
        from pcbtestkit import facility as F
        from pcbtestkit import interfaces as IF
        pcb = make_station.main(os.path.join(self.tmp, "station"))
        fac = F.facility_from_pcb(pcb)[0]
        st = {"station": {"id": "st", "name": "Station"}, "_facility": fac,
              "boards": [{"name": "a", "status": "ok", "batch": 4, "needs": {"channels": 5, "supply": True,
                                                                             "buses": ["i2c"]}}]}
        sh = IF.sheet_from_station(st)
        rows = {r["group"]: r for r in sh["rows"]}
        self.assertEqual(rows["analog_in"]["count"], 32)
        self.assertEqual(rows["analog_in"]["used"], 20)
        self.assertEqual(rows["supplies"]["used"], 4)
        self.assertIn("32 analog in", sh["summary"])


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


class TestInterlocks(unittest.TestCase):
    """E5 F5.14: woodpile beams built into the bodies and verified; F5.6: the layered mesher."""

    def blocks(self, kind):
        from pcbtestkit.layered import Layered
        L = Layered(60, 40, 0.25, ["rigid", "flex"])
        for j in range(40):
            for i in range(60):
                if kind == "flat":
                    L.cols[j][i] = [(0, 320, 0), (320, 600, 1)]
                elif kind == "wall":
                    L.cols[j][i] = [(0, 600, 0 if i < 30 else 1)]
                elif kind == "L":
                    L.cols[j][i] = [(0, 320, 0), (320, 600, 0 if i < 30 else 1)]
                else:                                   # a sliver too thin for beams
                    L.cols[j][i] = [(0, 300, 0), (300, 330, 1)]
        return L

    def test_flat_wall_and_l_interfaces(self):
        from pcbtestkit.interlock import settings, weave
        from pcbtestkit.jig import mesh_check
        from pcbtestkit.layered import connected
        st = settings({}, 0.4, 0.25)
        for kind in ("flat", "wall", "L"):
            L = self.blocks(kind)
            v0 = sum(L.volumes().values())
            r = weave(L, 0, 1, st)
            self.assertTrue(r["ok"], (kind, r))
            self.assertAlmostEqual(sum(L.volumes().values()), v0, places=6)   # the bodies keep their volume
            self.assertEqual(L.overlaps(), 0)
            self.assertGreaterEqual(min(r["reach"]), 0.3, kind)               # each reaches across
            self.assertEqual((connected(L, 0), connected(L, 1)), (1, 1), kind)
            for m in (0, 1):
                self.assertTrue(mesh_check(L.mesh(m))["watertight"], (kind, m))

    def test_a_sliver_keeps_the_plain_contact(self):
        from pcbtestkit.interlock import settings, weave
        L = self.blocks("sliver")
        before = [list(c) for row in L.cols for c in row]
        r = weave(L, 0, 1, settings({}, 0.4, 0.25))
        self.assertFalse(r["ok"])
        self.assertIn("plain contact", r["note"])
        self.assertEqual(before, [list(c) for row in L.cols for c in row])      # never written half-divided

    def test_single_material_mesh_is_the_heightmap(self):
        import random
        from pcbtestkit.jig import heightmap_mesh, mesh_check
        from pcbtestkit.layered import Layered
        rnd = random.Random(3)
        H = [[rnd.choice([0, 200, 300, 450]) for _i in range(12)] for _j in range(10)]
        a = mesh_check(Layered.from_heightmap(H, 12, 10, 0.5).mesh(0))
        self.assertTrue(a["watertight"])
        self.assertEqual(a["volume_mm3"], mesh_check(heightmap_mesh(H, 12, 10, 0.5))["volume_mm3"])

    def test_pull_coupon(self):
        from pcbtestkit.interlock import pull_coupon
        tmp = tempfile.mkdtemp()
        try:
            r = pull_coupon(os.path.join(tmp, "r.stl"), os.path.join(tmp, "f.stl"))
            self.assertEqual(r["beams"], [0.8, 1.2, 1.6])
            self.assertTrue(all(b["ok"] for b in r["bars"]), r["bars"])
            self.assertTrue(all(m["watertight"] for m in r["mesh"].values()))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMultiMaterial(unittest.TestCase):
    """E5: part needs as geometry and materials; strategies; outputs (acceptance on the 'needs' sample)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pcbtk13mm_")
        cls.proj = os.path.join(cls.tmp, "needs")
        make_sample.main(cls.proj, variant="needs")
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

    def build(self, tag, over):
        from pcbtestkit.jig import build_jigs
        out = os.path.join(self.tmp, tag)
        os.makedirs(out, exist_ok=True)
        d = Design.load(self.pcb, overrides=over)
        j = build_jigs(d, os.path.join(out, "s-jig.stl"), os.path.join(out, "s-jig.scad"), None,
                       os.path.join(out, "s-jig-placement.stl"), None,
                       file_for=lambda t, e: os.path.join(out, "s-%s.%s" % (t, e)))
        return j, out

    def test_suggestions_and_nothing_applied(self):
        from pcbtestkit import needs as N
        d = Design.load(self.pcb)
        rows = {(r["ref"], r["need"]): r for r in N.table(d)}
        for key in (("C1", "flex"), ("C2", "flex"), ("J1", "flex"), ("D10", "cushion"), ("D10", "polarity_key"),
                    ("U1", "retain")):
            self.assertEqual(rows[key]["state"], "suggested", key)
        self.assertEqual(rows[("J1", "heat")]["state"], "accepted")      # detected hot parts, as in 1.2.0
        self.assertEqual(rows[("U1", "heat")]["state"], "accepted")
        from pcbtestkit.jig import build_jigs
        m = build_jigs(d, check=False)["materials"]     # 1.4.0: only the hot parts' heat zones (the default printer)
        self.assertEqual(sorted(m["parts"]), ["J1", "U1"])
        self.assertTrue(all(p["needs"] == ["heat"] for p in m["parts"].values()), m["parts"])
        single = Design.load(self.pcb, overrides={"printer": "generic-single"})
        self.assertNotIn("materials", build_jigs(single, check=False))     # one material: as in 1.2.0

    def test_needs_off_gives_the_same_jig(self):
        import hashlib
        a, out_a = self.build("off", {"jig": {"needs_auto": "off"}})
        b, out_b = self.build("suggest", {})
        for f in ("s-jig.stl", "s-jig-placement.stl"):
            with open(os.path.join(out_a, f), "rb") as fa, open(os.path.join(out_b, f), "rb") as fb:
                self.assertEqual(hashlib.md5(fa.read()).hexdigest(), hashlib.md5(fb.read()).hexdigest(), f)

    @slow
    def test_accept_all_on_two_tools(self):
        from pcbtestkit.jig import mesh_check
        from pcbtestkit.multimat import read_3mf
        j, out = self.build("idex", {"printer": "generic-idex",
                                     "jig": {"multi_material": {"allow": True}, "needs_auto": "apply"}})
        m = j["materials"]
        self.assertEqual(m["strategy"], "multi_tool")
        self.assertTrue(m["ok"], m.get("errors"))
        self.assertTrue(j["fit"]["ok"], j["fit"]["summary"])
        self.assertTrue(all(b["mesh"]["watertight"] for b in m["bodies"]))
        objs = read_3mf(os.path.join(out, m["files"]["3mf"]))
        self.assertEqual(len(objs), 2)
        self.assertTrue(all(mesh_check(t)["watertight"] for t in objs.values()))
        self.assertTrue(any(x.get("beams") for x in m["interlocks"]))
        # the hot parts' liners are cast silicone (F5.4), with a core each
        self.assertIn("Cast silicone", " ".join(m["parts"]["U1"]["done"]))
        self.assertTrue(m["files"].get("cores"))
        with open(os.path.join(out, m["files"]["materials_json"])) as fh:
            doc = json.load(fh)
        self.assertEqual({b["material"] for b in doc["bodies"]} >= {"petg", "tpu-95a"}, True)
        with open(os.path.join(out, "s-jig.scad")) as fh:
            self.assertIn("module material_tpu_95a()", fh.read())

    @slow
    def test_one_tool_gives_inserts(self):
        j, _out = self.build("inserts", {"printer": {"id": "generic-single", "inventory": ["petg", "tpu-95a"]},
                                         "jig": {"multi_material": {"allow": True}, "needs_auto": "apply"}})
        m = j["materials"]
        self.assertEqual(m["strategy"], "inserts")
        self.assertTrue(m["ok"], m.get("errors"))
        self.assertTrue(any("Press each liner" in s_ for s_ in m["steps"]), m["steps"])
        self.assertTrue(any(b["how"] == "separate" for b in m["bodies"]))

    def test_not_allowed_is_only_suggested(self):
        j, _out = self.build("single", {"printer": "generic-idex", "jig": {"needs": {"C1": {"flex": "medium"}},
                                                                            "multi_material": {"allow": False}}})
        m = j["materials"]
        self.assertEqual(m["strategy"], "single")
        self.assertEqual(m["suggested"], "multi_tool")
        self.assertIn("more room", " ".join(m["parts"]["C1"]["done"]))
        self.assertTrue(j["fit"]["ok"], j["fit"]["summary"])
        self.assertNotIn("bodies", m)

    def test_cut_templates(self):
        j, out = self.build("cut", {"printer": {"id": "generic-single", "inventory": ["petg"]},
                                    "jig": {"multi_material": {"allow": True, "strategy": "cut"},
                                            "needs": {"D10": {"cushion": "gentle"}}}})
        m = j["materials"]
        self.assertEqual(m["strategy"], "cut")
        svg = m["files"]["templates"][0]
        with open(os.path.join(out, svg)) as fh:
            self.assertIn("1:1", fh.read())

    def test_lead_combs(self):
        from pcbtestkit.jig import build_jigs
        g0, g1 = {}, {}
        build_jigs(Design.load(self.pcb), grids=g0, check=False)
        build_jigs(Design.load(self.pcb, overrides={"jig": {"needs": {"D10": {"support_leads": "on"}}}}), grids=g1,
                   check=False)
        def low(g):
            H = g["placement"]["H"]
            m = min(min(r) for r in H)
            return sum(1 for row in H for v in row if v == m)
        self.assertLess(low(g1), low(g0))           # narrower comb holes under D10's leads


class TestDowngrades(unittest.TestCase):
    """E6 F6.3: downgrading a test environment to a budget (made-up boards, nothing built)."""

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "tests"))
        from test_toolkit import _fake_env, _fake_profile
        from pcbtestkit import environment as E
        spec = E.load_spec(None, {"max_stations": 2, "max_batch": 8})
        profs = [_fake_profile("can_%d" % i, ch=2, buses=["can"], site=(60.0, 70.0)) for i in range(3)]
        profs += [_fake_profile("eth_%d" % i, ch=4, buses=["ethernet"], site=(60.0, 70.0), prio=0.3) for i in range(2)]
        profs += [_fake_profile("analog", ch=20, site=(60.0, 70.0))]
        m1 = E.model_from_resources({"ain": 24, "vout": 4, "buses": {"can": 2}, "dio": 0}, [300.0, 220.0], spec,
                                    "station-1")
        m2 = E.model_from_resources({"ain": 16, "vout": 4, "buses": {"ethernet": 2}, "dio": 0}, [300.0, 220.0], spec,
                                    "station-2")
        self.env = _fake_env(profs, [m1, m2], spec)

    def test_options_save_money_and_say_what_is_lost(self):
        from pcbtestkit import downgrade as D
        opt = D.options(self.env)
        self.assertTrue(opt["options"])
        nets = [o["net"] for o in opt["options"]]
        self.assertEqual(nets, sorted(nets, reverse=True))                   # saving minus lost worth, best first
        for o in opt["options"]:
            self.assertGreater(o["saving"], 0)
            self.assertAlmostEqual(o["net"], o["saving"] - o["lost_worth"], delta=1.0)
        drop = [o for o in opt["options"] if o["change"]["kind"] == "drop_board"]
        self.assertTrue(all(o["loses"] and "no longer fit" in o["loses"][0] for o in drop))
        cut = [o for o in opt["options"] if o["change"]["kind"] == "vout" and o["change"]["to"] == 1]
        self.assertTrue(cut and any("batch of" in x for x in cut[0]["loses"]), cut)  # fewer supplies: smaller batches
        self.assertIn("| D1 |", D.options_md(opt))

    def test_budget_keep_and_left_out(self):
        from pcbtestkit import downgrade as D
        now = D.options(self.env)["now"]
        budget = 0.5 * now["cost"]
        p = D.plan(self.env, budget=budget)
        self.assertTrue(p["within_budget"])
        self.assertLessEqual(p["after"]["cost"], budget + 1e-6)
        kept = [x["boards_kept"] for x in p["steps"]]
        self.assertEqual(kept[-1], p["after"]["boards_fit"])
        for x in p["left_out"]:
            self.assertEqual(len(x["instead"]), 3)                           # by hand, own fixture, dedicated tester
        # not worse in worth per euro than taking stations away one by one until within the budget
        ctx_names = [st["name"] for st in self.env["stations"]]
        naive = None
        for name in ctx_names:
            o = [x for x in D.options(self.env, top=200)["options"] if x["change"] == {"kind": "remove_station",
                                                                                     "station": name}]
            if o:
                after_cost = now["cost"] - o[0]["saving"]
                after_worth = now["worth"] - o[0]["lost_worth"]
                if after_cost <= budget and (naive is None or after_worth / after_cost > naive):
                    naive = after_worth / after_cost
        mine = p["after"]["worth"] / max(1.0, p["after"]["cost"])
        if naive is not None:
            self.assertGreaterEqual(mine, naive - 1e-9)
        k = D.plan(self.env, keep="all")
        self.assertEqual(k["after"]["boards_fit"], k["before"]["boards_fit"])   # every board still fits
        self.assertLess(k["after"]["cost"], k["before"]["cost"])
        self.assertTrue(all(r["why"] for r in k["rebuild"]))
        two = D.plan(self.env, keep=["can_0", "analog"])
        self.assertEqual(two["unknown"], [])
        self.assertIn("Fixtures to make again", D.plan_md(k))

    def test_mcp_direction_down(self):
        from pcbtestkit.agent import _upgrade_goal
        g = _upgrade_goal(self.env, direction="down", budget=1500)
        self.assertEqual(g["direction"], "down")
        self.assertIn("steps", g)
        o = _upgrade_goal(self.env, direction="down")
        self.assertTrue(o["options"])

    def test_catalog_page_costs(self):
        from pcbtestkit import environment as E
        html = E.environment_html(self.env)
        self.assertIn("id='costs'", html)
        self.assertIn("<svg", html[html.index("id='costs'"):])
        self.assertIn("data-num>Cost</th>", html)

    @slow
    def test_apply_builds_a_new_environment(self):
        import hashlib
        import make_collection
        from pcbtestkit import downgrade as D
        from pcbtestkit import registry as R
        from pcbtestkit.environment import build_environment, load_spec
        tmp = tempfile.mkdtemp(prefix="pcbtk_down_")
        old_home = os.environ.get("PCBTESTKIT_HOME")
        os.environ["PCBTESTKIT_HOME"] = os.path.join(tmp, "home")
        try:
            col = os.path.join(tmp, "boards")
            make_collection.main(col, count=3, seed=5)
            env_dir = os.path.join(tmp, "env")
            build_environment([col], env_dir, load_spec(None, {"name": "Lab D"}), jobs=1, visuals=False, route=False,
                              video="none")

            def digest():
                h = hashlib.sha256()
                for root, _d, fs in sorted(os.walk(env_dir)):
                    for f in sorted(fs):
                        with open(os.path.join(root, f), "rb") as fh:
                            h.update(f.encode() + fh.read())
                return h.hexdigest()
            before = digest()
            with open(os.path.join(env_dir, "environment.json")) as fh:
                env = json.load(fh)
            p = D.plan(env, keep="all")
            self.assertTrue(p["changes"])
            out = D.apply(env_dir, p["changes"], jobs=1, visuals=False, route=False, video="none")
            self.assertEqual(digest(), before)                             # the old one is untouched
            self.assertTrue(out["out_dir"].endswith("env-rev2"))
            self.assertEqual(out["summary"]["compatible"], p["after"]["boards_fit"])
            self.assertIn("env-rev2", [x["name"] for x in R.listing()])
        finally:
            if old_home is None:
                os.environ.pop("PCBTESTKIT_HOME", None)
            else:
                os.environ["PCBTESTKIT_HOME"] = old_home
            shutil.rmtree(tmp, ignore_errors=True)


class TestDropInPlacer(Sample):
    """E10: the drop-in placer on the sample board (SMD top side and the hand pass), single and in a batch."""

    def plan(self, kind="smd", batch=1, **slide):
        from pcbtestkit import slides as SL
        from pcbtestkit.assembly import phase_plan
        from pcbtestkit.jig import build_jigs
        from pcbtestkit.sides import view
        d = self.design(batch={"count": batch})
        grids = {}
        build_jigs(d, grids=grids, check=False)
        ph = [p for p in phase_plan(d)["phases"] if p["side"] == "top" and
              p["kind"] == ("smd" if kind == "smd" else "hand")][0]
        base = grids["nest_top"] if kind == "smd" else grids["top"]["placement"]
        st = SL.settings({"slide": dict({"enabled": True}, **slide)})
        return SL.plan_pass(view(d, "top"), "top", kind, ph["parts"], base, st, mounted=set(), paste_mm=0.15), ph

    def test_data_validates(self):
        from pcbtestkit import slides as SL
        r = SL.validate()
        self.assertTrue(r["ok"], r["errors"])
        self.assertEqual(r["tests"]["run"], r["tests"]["passed"])

    def test_every_part_slides_or_has_a_reason(self):
        for kind in ("smd", "tht"):
            pl, ph = self.plan(kind)
            slid = {p.ref for p in pl["parts"]}
            left = {x["ref"]: x["why"] for x in pl["left"]}
            self.assertEqual(slid | set(left), set(ph["parts"]), kind)
            self.assertTrue(all(left.values()), left)
            self.assertTrue(pl["checks"]["ok"], pl["checks"])
            self.assertEqual(pl["gate"]["steps"], 1)                     # one pull releases everything
        pl, _ph = self.plan("smd")
        self.assertIn("U3", {x["ref"] for x in pl["left"]})            # the QFN is placed by hand
        self.assertIn("leadless", [x["why"] for x in pl["left"] if x["ref"] == "U3"][0])

    def test_slots_reject_bigger_parts_and_keyed_parts_turned_round(self):
        from pcbtestkit import slides as SL
        pl, _ph = self.plan("smd")
        ps = pl["parts"]
        for a in ps:
            for b in ps:
                if a is b:
                    continue
                bw = max(i for i, _j in b.exit) - min(i for i, _j in b.exit)
                bh = max(j for _i, j in b.exit) - min(j for _i, j in b.exit)
                aw = max(i for i, _j in a.load) - min(i for i, _j in a.load)
                ah = max(j for _i, j in a.load) - min(j for _i, j in a.load)
                if min(bw, bh) > min(aw, ah) or max(bw, bh) > max(aw, ah):     # b is bigger than a's slot
                    for deg in (0, 90, 180, 270):
                        self.assertFalse(SL.fits_in(b.exit, a.load, b.ci, b.cj, deg, int(round(a.ci - b.ci)),
                                                    int(round(a.cj - b.cj))), (b.ref, a.ref, deg))
        keyed = [p for p in ps if p.keyed]
        u2 = next((p for p in ps if p.ref == "U2"), None)
        if u2 is not None and u2.exact:                                 # with KiCad's real 3D shape of the SOT-223
            self.assertTrue(u2.keyed)                                   # it only goes in one way
        for p in keyed:
            self.assertTrue(SL.fits_in(p.exit, p.load, p.ci, p.cj, 0))
            self.assertFalse(SL.fits_in(p.exit, p.load, p.ci, p.cj, 180))

    @slow
    def test_batch_sequential_and_per_board(self):
        pl, _ph = self.plan("smd", batch=4, gate="sequential")
        self.assertTrue(pl["checks"]["gate"]["ok"], pl["checks"])
        n = len(pl["parts"])
        self.assertEqual(pl["gate"]["steps"], n)
        for st in pl["gate"]["release"]:                                # one part, on every board, per step
            refs = {x.split("/")[0] for x in st["opens"]}
            boards = {x.split("/")[1] for x in st["opens"]}
            self.assertEqual(len(refs), 1, st)
            self.assertEqual(len(boards), 4, st)
        pb, _ph = self.plan("smd", batch=4, tray="per_board")
        self.assertTrue(pb["checks"]["gate"]["ok"])
        for st in pb["gate"]["release"]:                                # one board per step
            self.assertEqual(len({x.split("/")[1] for x in st["opens"]}), 1, st)

    def test_written_parts_are_watertight_and_off_by_default(self):
        from pcbtestkit import slides as SL
        pl, _ph = self.plan("smd")
        tmp = tempfile.mkdtemp()
        try:
            w = SL.write(pl, os.path.join(tmp, "p"), "test")
            self.assertEqual(set(w["files"]), {"slides", "tray", "gate", "rod"})        # A10: the clearing strip
            self.assertTrue(all(m["watertight"] for m in w["mesh"].values()), w["mesh"])
            self.assertIn("<svg", SL.loading_map_svg(pl, lambda x: x))
            self.assertEqual(SL.build_placers(self.design(), {"phases": []}, {}, lambda t, e: os.path.join(tmp, t)), [])
            c = SL.slide_coupon(os.path.join(tmp, "coupon.stl"))
            self.assertTrue(c["mesh"]["watertight"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestBedPacking(unittest.TestCase):
    """A2: every printed part on as few beds as possible, per material, one 3MF per bed."""

    def test_pack_and_write(self):
        from pcbtestkit.beds import pack, write_bed_3mf
        from pcbtestkit.jig import heightmap_mesh, mesh_check, write_stl
        from pcbtestkit.multimat import read_3mf
        tmp = tempfile.mkdtemp()
        try:
            def part(name, w, h, mat="pla", qty=1):
                nx, ny = int(w / 0.5), int(h / 0.5)
                H = [[300] * nx for _ in range(ny)]
                f = os.path.join(tmp, name + ".stl")
                write_stl(f, heightmap_mesh(H, nx, ny, 0.5))
                return {"label": name, "bodies": [(f, mat)], "qty": qty, "w": w, "h": h}
            its = [part("big", 200, 150), part("mid", 90, 60, qty=2), part("small", 40, 30, qty=3),
                   part("soft", 20, 20, "tpu-95a"), part("long", 300, 20)]
            beds = pack(its, [220, 220])
            self.assertTrue(any(b["too_big"] and b["parts"][0]["item"]["label"] == "long" for b in beds))
            self.assertEqual({tuple(b["materials"]) for b in beds}, {("pla",), ("tpu-95a",)})
            n = sum(len(b["parts"]) for b in beds)
            self.assertEqual(n, 1 + 2 + 3 + 1 + 1)
            for b in beds:
                if b["too_big"]:
                    continue
                boxes = []
                for p in b["parts"]:
                    w, h = p["item"]["w"], p["item"]["h"]
                    if p["turned"]:
                        w, h = h, w
                    self.assertLessEqual(p["x"] + w, 220 + 1e-6)
                    self.assertLessEqual(p["y"] + h, 220 + 1e-6)
                    for (x, y, a, c) in boxes:                               # no two parts overlap
                        self.assertTrue(p["x"] >= x + a or x >= p["x"] + w or p["y"] >= y + c or y >= p["y"] + h)
                    boxes.append((p["x"], p["y"], w, h))
            b = next(x for x in beds if x["materials"] == ["pla"] and not x["too_big"])
            from pcbtestkit.visuals import read_stl
            for p in b["parts"]:
                it = p["item"]
                tr = read_stl(it["bodies"][0][0])
                it["_tris"] = {it["bodies"][0][0]: tr}
                xs = [v[0] for t in tr for v in t]
                ys = [v[1] for t in tr for v in t]
                zs = [v[2] for t in tr for v in t]
                it["_bbox"] = (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
            f = os.path.join(tmp, "bed.3mf")
            write_bed_3mf(f, b, {}, "test bed")
            objs = read_3mf(f)
            self.assertTrue(objs and all(mesh_check(t)["watertight"] for t in objs.values()))
            import zipfile
            with zipfile.ZipFile(f) as z:                                     # the same bytes on every run (A8)
                self.assertEqual({i.date_time for i in z.infolist()}, {(1980, 1, 1, 0, 0, 0)})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMultiplexers(Sample):
    """A4: analog multiplexers scan many nets per ADC input; plan, runner, timing and cost include them."""

    def plan(self, **tp):
        from pcbtestkit.pipeline import analyze
        d = self.design(testplan=tp)
        _f, p = analyze(d)
        return d, p

    def test_more_nets_through_fewer_inputs(self):
        from pcbtestkit.runner.hw import Hardware
        from pcbtestkit.timing import settings, test_times
        d0, p0 = self.plan(max_channels=4)
        d1, p1 = self.plan(max_channels=4, mux={"enabled": True, "ratio": 8})
        self.assertIsNone(p0.get("mux"))
        mx = p1["mux"]
        self.assertGreater(len(mx["map"]), 4)                           # more channels than ADC inputs
        self.assertGreater(p1["coverage"]["percent"], p0["coverage"]["percent"])
        self.assertEqual(mx["boards"], -(-len(mx["map"]) // 8))
        for ch, e in mx["map"].items():
            self.assertTrue(0 <= e["address"] < 8 and 1 <= e["mux"] <= mx["boards"], (ch, e))
        hw = Hardware({"adc": {"type": "simulated"}}, p1, simulate=True)
        self.assertTrue(all(hw.read_v(ch) >= 0 for ch in mx["map"]))
        self.assertGreater(test_times(p1, 1, settings(d1.cfg))["phases_s"].get("powered", 0) +
                           test_times(p1, 1, settings(d1.cfg))["one_board_s"], 0)
        from pcbtestkit import costs as K
        kit = K.board_kit(d1, p1, None, None)
        self.assertTrue(any("multiplexer" in i["item"].lower() for i in kit["items"]))


class TestWearCounters(Sample):
    """A5: the runner counts pogo-pin and jig cycles and warns near their rated life, with the price."""

    def test_plan_and_runner(self):
        from pcbtestkit.jig import build_jigs
        from pcbtestkit.pipeline import analyze
        from pcbtestkit.wear import plan_wear
        d = self.design()
        _f, plan = analyze(d)
        w = plan_wear(d, plan, build_jigs(d, check=False))
        self.assertGreater(w["fixture"]["rated_cycles"], 1000)
        self.assertIn("pins", w["fixture"]["replace"])
        self.assertLessEqual(w["jigs"]["rated_cycles"], 8000)
        sys.path.insert(0, os.path.join(ROOT, "pcbtestkit", "runner"))
        import importlib
        R = importlib.import_module("pcbtest_runner")
        tmp = tempfile.mkdtemp()
        try:
            class A:
                results, simulate = tmp, False
            plan2 = dict(plan, wear={"warn_at": 0.9, "fixture": {"rated_cycles": 10, "replace": "about EUR 5"},
                                     "jigs": {"rated_cycles": 20, "why": "PLA", "replace": "about EUR 3"}})
            msgs = []
            for _ in range(9):
                msgs = R.count_wear(A, plan2, 1)
            self.assertTrue(any("pogo pins" in m and "EUR 5" in m for m in msgs), msgs)
            self.assertFalse(any("jigs" in m for m in msgs))
            R.show_wear(A, plan2, "fixture")
            self.assertEqual(R.load_wear(A)["sites"], {})
            self.assertEqual(R.load_wear(A)["jig"], 9)
            class S(A):
                simulate = True
            self.assertEqual(R.count_wear(S, plan2, 1), [])                 # simulated runs do not count
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestMagazineAndStencil(Sample):
    """E10 with the fifth request: a magazine per part position, one press per board; THT in slots one board at a
    time; a printed paste stencil from the paste layer on pins on the nest."""

    def test_magazines(self):
        from pcbtestkit import slides as SL
        from pcbtestkit.assembly import phase_plan
        from pcbtestkit.sides import view
        from pcbtestkit.slides.magazine import plan_magazine, write
        d = self.design()
        ph = [p for p in phase_plan(d)["phases"] if p["kind"] == "smd" and p["side"] == "top"][0]
        st = SL.settings({"slide": {"enabled": True, "tray": "magazine"}})
        pl = plan_magazine(view(d, "top"), "top", "smd", ph["parts"], st, 4, mounted=set(), paste_mm=0.15)
        self.assertTrue(pl["parts"])
        self.assertTrue(pl["checks"]["ok"], pl["checks"])
        self.assertEqual(set(p.ref for p in pl["parts"]) | {x["ref"] for x in pl["left"]}, set(ph["parts"]))
        for x in pl["checks"]["one_at_a_time"]["parts"]:                 # one part per pocket, never two
            self.assertLess(x["pocket_mm"], x["part_mm"])                # the next part rests above the shuttle
            self.assertGreaterEqual(x["pocket_mm"], 0.6 * x["part_mm"] - 1e-6)   # the pocket's wall pushes it
            self.assertLess(x["exit_mm"], x["part_mm"])                  # the exit wall holds the next one back
            self.assertGreater(x["exit_mm"], x["part_mm"] - x["pocket_mm"])      # and lets the bottom one out
        self.assertTrue(all(m["depth"] == 4 for m in pl["magazine"]["magazines"]))   # one per board
        self.assertEqual(len(pl["magazine"]["pins"]), 2)
        tmp = tempfile.mkdtemp()
        try:
            w = write(pl, os.path.join(tmp, "m"), "t")
            self.assertEqual(set(w["files"]), {"slides", "shuttle", "magazines", "rod"})
            self.assertTrue(all(m["watertight"] for m in w["mesh"].values()), w["mesh"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_stencil_from_the_paste_layer(self):
        from pcbtestkit import stencil as STN
        from pcbtestkit.jig import build_jigs
        from pcbtestkit.sides import view
        d0, d1 = self.design(), self.design(assembly={"printed_stencil": True})
        g0, g1 = {}, {}
        build_jigs(d0, grids=g0, check=False)
        build_jigs(d1, grids=g1, check=False)
        self.assertNotIn("stencil_pins", g0["nest_top"])                  # off: the nest as before
        self.assertEqual(len(g1["nest_top"]["stencil_pins"]), 2)
        self.assertIn("nest_bottom", g1)                                  # a nest on every SMD side
        v = view(d1, "top")
        ops = STN.openings(v)
        pads = [pd for fp in v.components() if fp.side == "top" for pd in fp.pads
                if not pd.is_tht and "F.Paste" in pd.layers]
        self.assertEqual(len(ops), len(pads))
        st = STN.build(v, g1["nest_top"], None, d1.cfg)
        res = st["res"]
        for o in ops[:10]:                                                # an opening at every pad's centre
            i, j = int((o["x"] - st["ax0"]) / res), int((st["ay1"] - o["y"]) / res)
            self.assertEqual(st["H"][j][i], 0, o)
        for px, py in g1["nest_top"]["stencil_pins"]:                     # a hole over every pin
            i, j = int((px - st["ax0"]) / res), int((st["ay1"] - py) / res)
            self.assertEqual(st["H"][j][i], 0)
        tmp = tempfile.mkdtemp()
        try:
            w = STN.write(v, st, ops, tmp, "s", "top", "")
            self.assertTrue(w["mesh"].get("watertight", True))
            self.assertTrue(os.path.exists(os.path.join(tmp, w["files"]["svg"])))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPlacerVideo(Sample):
    """E10 with the seventh request: the placer video is built from the placer's own plan; the shots and their
    scenes are checked without rendering (kicad-cli is not needed)."""

    def magazine_entry(self, d):
        from pcbtestkit import slides as SL
        from pcbtestkit.assembly import phase_plan
        from pcbtestkit.sides import view
        from pcbtestkit.slides.magazine import plan_magazine
        ph = [p for p in phase_plan(d)["phases"] if p["kind"] == "smd" and p["side"] == "top"][0]
        st = SL.settings({"slide": {"enabled": True, "tray": "magazine"}})
        pl = plan_magazine(view(d, "top"), "top", "smd", ph["parts"], st, 2, mounted=set(), paste_mm=0.15)
        slid = {p.ref for p in pl["parts"]}
        return {"plan": pl, "summary": {}, "boards": [[0.0, 0.0], [60.0, 0.0]],
                "without": sorted(fp.ref for fp in d.board.footprints if fp.ref and
                                  (fp.ref in slid or fp.ref not in ph["parts"]))}

    def test_magazine_shots(self):
        from pcbtestkit import placer_video as PV
        d = self.design()
        e = self.magazine_entry(d)
        d.placer_plans = [e]
        tmp = tempfile.mkdtemp()
        try:
            r = PV.build_shots(d, {}, tmp, fps=6, size=(320, 180), render=False)
            names = [s.name for s in r["built"]]
            self.assertEqual(names, ["p0_parts", "p0_section_press", "p0_section_spring", "p0_section_release",
                                     "p0_press", "p0_next", "p0_clear"])
            self.assertTrue(all(s.jobs for s in r["built"]))
            sec = r["built"][1]
            ref = sec.meta["part"]
            self.assertLess(sec.meta["pocket_mm"], sec.meta["part_mm"])  # the coin-dispenser pocket
            text, files = sec.jobs[-1]["make"](os.path.join(tmp, "f"))
            for body in ("BLOCK", "SHUTTLE", "PLATE"):                     # the placer's own printed parts
                self.assertTrue('"%s"' % body in text, body)
            self.assertTrue("Pb0_%s_" % ref in text)                      # the part has landed
            self.assertTrue("Edge.Cuts" in text)                           # the plate the camera centres on
            spring = next(s for s in r["built"] if s.name == "p0_section_spring")
            text, files = spring.jobs[len(spring.jobs) // 3]["make"](os.path.join(tmp, "g"))
            self.assertTrue('"SPRING"' in text and '"SHUTTLE"' in text)     # the spring, squeezed by the tongue
            self.assertTrue(any(f.endswith("_spring.wrl") for f in files))
            self.assertTrue(any("pivot" in j["cam"] for j in sec.jobs + spring.jobs))   # the camera looks up/down
            # every shot's scenes are valid KiCad boards with the bodies written once
            wrls = [f for f in os.listdir(os.path.join(tmp, "scenes", "placer")) if f.endswith(".wrl")]
            self.assertTrue(any("block" in f for f in wrls) and any("shuttle" in f for f in wrls), wrls)
            scenes = PV.captions(e, {s.name: {"images": ["x.png"], "fps": 6, "hold": 0.5, "meta": s.meta}
                                     for s in r["built"]}, "p0")
            self.assertEqual(len(scenes), 7)                               # one caption per shot
            self.assertIn("pocket", scenes[1]["caption"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_motion_and_cut(self):
        from pcbtestkit import placer_video as PV
        from pcbtestkit.animate import Stage
        from pcbtestkit.visuals import Renderer
        d = self.design()
        e = self.magazine_entry(d)
        tmp = tempfile.mkdtemp()
        try:
            st = Stage(d, {}, None, None, {}, Renderer(tmp, 320, 180), tmp)
            rig = PV.rig_for(st, e)
            self.assertIsInstance(rig, PV.MagazineRig)
            for p in rig.parts:
                z0 = rig.rail(p)
                sx, sy, sz = rig.fall(p, z0, 0.0)                          # it starts in the tube over its chute
                self.assertAlmostEqual(sx, p.slot_di * rig.res)
                self.assertAlmostEqual(sz, z0)
                self.assertEqual(tuple(round(v, 6) for v in rig.fall(p, z0, 1.0)), (0.0, 0.0, 0.0))   # on its pads
                self.assertGreater(z0, float(rig.plan["ztop_mm"]))         # it rides above the block
            p = rig.pick()
            j_cut = int(math.floor(p.cj + p.slot_dj))
            shapes = PV._shapes(PV._cut(rig.plan["layered"], j_cut), PV.BLOCK, j_cut)
            self.assertEqual(len(shapes), 2)                               # the cut face in its own colour
            self.assertNotEqual(shapes[0][2], shapes[1][2])
            spot = rig.hidden_spot(p.ci + p.slot_di - rig.d / 2.0, j_cut, 0.5 * (rig.plan["zb_mm"] +
                                                                                  rig.plan["ztop_mm"]))
            self.assertIsNotNone(spot)
            self.assertLess(spot[1], rig.ay1 - j_cut * rig.res)            # behind the cut
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_explainer_drop_uses_the_placer(self):
        from pcbtestkit.animate import Stage
        from pcbtestkit.visuals import Renderer
        d = self.design()
        e = self.magazine_entry(d)
        d.placer_plans = [e]
        d.placers = [{"kind": "smd", "side": "top", "slid": [{"ref": p.ref} for p in e["plan"]["parts"]]}]
        tmp = tempfile.mkdtemp()
        try:
            st = Stage(d, {}, None, None, {}, Renderer(tmp, 320, 180), tmp, fps=6)
            sh = st.shot_drop()
            self.assertEqual(sh.meta["gate"], "magazine")
            self.assertEqual(sorted(sh.meta["parts"]), sorted(p.ref for p in e["plan"]["parts"]))
            text, _f = sh.jobs[0]["make"](os.path.join(tmp, "f"))
            self.assertTrue('"BLOCK"' in text and '"SHUTTLE"' in text)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @unittest.skipIf(os.name == "nt", "a shell script stands in for kicad-cli")
    def test_renderer_pivot(self):
        from pcbtestkit.visuals import Renderer
        tmp = tempfile.mkdtemp()
        try:
            cli = os.path.join(tmp, "fake-cli")
            log = os.path.join(tmp, "args.txt")
            with open(cli, "w") as fh:            # writes its arguments and the image kicad-cli would write
                fh.write("#!/bin/sh\necho \"$@\" > '%s'\nwhile [ $# -gt 0 ]; do if [ \"$1\" = -o ]; then "
                         "printf x > \"$2\"; fi; shift; done\n" % log)
            os.chmod(cli, 0o755)
            rd = Renderer(tmp, 64, 64, quality="basic", renderer="kicad")     # KiCad's own arguments
            rd.cli = cli
            rd.no_reuse = True
            scene = os.path.join(tmp, "s.kicad_pcb")
            with open(scene, "w") as fh:
                fh.write("(kicad_pcb)")
            self.assertTrue(rd.render(scene, os.path.join(tmp, "a.png"), pivot="0,0,1.5"))
            with open(log) as fh:
                self.assertIn("--pivot 0,0,1.5", fh.read())
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_caption_frames_follow_their_pictures(self):
        from pcbtestkit import video as V
        tmp = tempfile.mkdtemp()
        try:
            for name in ("a.png", "c_a.png"):
                with open(os.path.join(tmp, name), "w") as fh:
                    fh.write("x")
            with open(os.path.join(tmp, "storyboard.json"), "w") as fh:
                json.dump({"scenes": [{"kind": "anim", "images": ["a.png"]}]}, fh)
            with open(os.path.join(tmp, "frames.json"), "w") as fh:
                json.dump([["c_a.png"]], fh)
            old = os.path.getmtime(os.path.join(tmp, "frames.json")) - 10
            os.utime(os.path.join(tmp, "a.png"), (old, old))
            self.assertEqual(V._kept_captions(tmp), [["c_a.png"]])          # drawn after its picture: kept
            new = old + 20
            os.utime(os.path.join(tmp, "a.png"), (new, new))                 # the picture was rendered again
            self.assertIsNone(V._kept_captions(tmp))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_tray_shots(self):
        from pcbtestkit import placer_video as PV
        from pcbtestkit import slides as SL
        from pcbtestkit.assembly import phase_plan
        from pcbtestkit.jig import build_jigs
        from pcbtestkit.sides import view
        d = self.design(batch={"count": 2})
        grids = {}
        build_jigs(d, grids=grids, check=False)
        ph = [p for p in phase_plan(d)["phases"] if p["side"] == "top" and p["kind"] == "hand"][0]
        st = SL.settings({"slide": {"enabled": True, "gate": "sequential"}})
        pl = SL.plan_pass(view(d, "top"), "top", "tht", ph["parts"], grids["top"]["placement"], st, mounted=set())
        self.assertTrue(pl["parts"])
        d.placer_plans = [{"plan": pl, "summary": {}, "boards": pl["board_offsets"], "without": []}]
        tmp = tempfile.mkdtemp()
        try:
            r = PV.build_shots(d, {}, tmp, fps=6, size=(320, 180), render=False)
            self.assertEqual([s.name for s in r["built"]], ["p0_parts", "p0_section_press", "p0_press", "p0_clear"])
            press = r["built"][-2]
            self.assertEqual(press.meta["steps"], pl["gate"]["steps"])
            text, _f = press.jobs[-1]["make"](os.path.join(tmp, "f"))
            for body in ("BLOCK", "GATE", "TRAY", "NEST"):
                self.assertTrue('"%s"' % body in text, body)
            for p in pl["parts"]:                                          # every part of every board has landed
                for b in range(len(pl["shifts"])):
                    self.assertTrue("Pb%d_%s_" % (b, p.ref) in text, (b, p.ref))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPlacerKindsClearingDatasheets(Sample):
    """The eleventh request: choose the placers (SMD and/or THT) with the paste stencil coming with the SMD one; a
    stuck part can be got out (A10); a datasheet for every output, the KiCad projects in depth (A9)."""

    def placers(self, **slide):
        from pcbtestkit import slides as SL
        from pcbtestkit.assembly import phase_plan
        from pcbtestkit.jig import build_jigs
        d = self.design(slide=dict({"enabled": True}, **slide))
        grids = {}
        build_jigs(d, grids=grids, check=False)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        plans = []
        out = SL.build_placers(d, phase_plan(d), grids, lambda t, e: os.path.join(tmp, "%s.%s" % (t, e)),
                               plans=plans)
        return d, [x for x in out if x.get("slid")], plans, tmp

    def test_choose_the_placers(self):
        from pcbtestkit import stencil as STN
        _d, both, _p, _t = self.placers()
        self.assertEqual({x["kind"] for x in both}, {"smd", "tht"})
        _d, smd, _p, _t = self.placers(kinds="smd")
        self.assertEqual({x["kind"] for x in smd}, {"smd"})
        _d, tht, _p, _t = self.placers(kinds="tht")
        self.assertEqual({x["kind"] for x in tht}, {"tht"})
        # the paste stencil comes with an SMD placer ("auto"), never with a THT-only one; true and false win
        self.assertTrue(STN.wanted({"slide": {"enabled": True}}))
        self.assertTrue(STN.wanted({"slide": {"enabled": True, "kinds": "smd"}}))
        self.assertFalse(STN.wanted({"slide": {"enabled": True, "kinds": "tht"}}))
        self.assertFalse(STN.wanted({}))                                    # no placer: as before, no stencil
        self.assertTrue(STN.wanted({"assembly": {"printed_stencil": True}}))
        self.assertFalse(STN.wanted({"assembly": {"printed_stencil": False}, "slide": {"enabled": True}}))

    def test_every_chute_can_be_cleared(self):
        from pcbtestkit import slides as SL
        for slide in ({"tray": "magazine"}, {"layout": "radial"}):
            _d, out, plans, tmp = self.placers(**slide)
            for x in out:
                co = x["clean_out"]
                self.assertTrue(co["ok"], co)
                self.assertEqual({c["ref"] for c in co["parts"]}, {s["ref"] for s in x["slid"]})
                for c in co["parts"]:                                       # straight, or a bend the strip follows
                    self.assertIn(c["access"], ("straight", "bend"))
                    self.assertLessEqual(c["bend_deg"], SL.STRIP_BEND)
                w, t, length = co["rod_mm"]
                self.assertLessEqual(t, 1.0)                                # thin enough to bend
                self.assertIn("rod", x["files"])                            # the clearing strip is printed with it
                self.assertTrue(x["mesh"]["rod"]["watertight"])
                self.assertTrue(x["checks"]["clean_out"]["ok"])
            for e in plans:                                                 # it fits through every funnel's exit
                rod_w = e["plan"]["clean_out"]["rod_mm"][0]
                for p in e["plan"]["parts"]:
                    ii = [i for i, _j in p.exit]
                    jj = [j for _i, j in p.exit]
                    res = e["plan"]["grid"]["res"]
                    self.assertLess(rod_w, min(max(ii) - min(ii) + 1, max(jj) - min(jj) + 1) * res)

    def test_guide_says_how_to_clear_a_jam(self):
        from pcbtestkit.guide import stuck_card
        _d, out, _p, _t = self.placers(tray="magazine")
        html = stuck_card(next(x for x in out if x["kind"] == "smd"))
        self.assertIn("If a part gets stuck", html)
        self.assertIn("Lift the placer straight off the board", html)
        self.assertIn("-rod.stl", html)

    def test_datasheets_for_printed_parts_and_kicad_projects(self):
        from pcbtestkit import datasheets as DS
        from pcbtestkit.jig import heightmap_mesh, write_stl
        d = self.design()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        name = d.board.name
        H = [[200] * 40 for _ in range(30)]                                  # a 10 x 7.5 x 2 mm block
        write_stl(os.path.join(tmp, name + "-placer-smd-top-rod.stl"), heightmap_mesh(H, 40, 30, 0.25), "t")
        shutil.copy(self.pcb, os.path.join(tmp, name + "-fixture.kicad_pcb"))   # any KiCad board stands in
        with open(os.path.join(tmp, name + "-notes.txt"), "w") as fh:
            fh.write("x")
        r = DS.build(d, {}, {"probes": [{"id": "PP01", "net": "GND", "role": "ground", "x": 1, "y": 2}],
                             "pogo": {"family": "P75"}}, {"sites": [{}]}, None, {}, tmp)
        self.assertEqual(r["errors"], [])
        kinds = {it["file"]: it["kind"] for it in r["items"]}
        self.assertEqual(kinds, {name + "-placer-smd-top-rod.stl": "printed", name + "-fixture.kicad_pcb": "pcb"})
        rod = _load(os.path.join(tmp, "datasheets", name + "-placer-smd-top-rod.stl.json"))
        self.assertEqual(rod["facts"]["size_mm"], [10.0, 7.5, 2.0])          # the numbers are the file's
        self.assertAlmostEqual(rod["facts"]["volume_mm3"], 150.0, delta=1.0)
        pcb = _load(os.path.join(tmp, "datasheets", name + "-fixture.kicad_pcb.json"))
        bb = d.board.outline_bbox()
        self.assertEqual(pcb["facts"]["outline_mm"], [round(bb.w, 2), round(bb.h, 2)])
        self.assertEqual(pcb["facts"]["layers"], len(d.board.copper_layers))
        titles = [s["title"] for s in pcb["sections"]]
        for want in ("Board", "Copper and drills", "Drill table", "Fabs that make it", "Test fixture",
                     "Bill of materials (on the board)", "Ordering", "Assembly"):
            self.assertIn(want, titles)
        with open(os.path.join(tmp, "datasheets", name + "-fixture.kicad_pcb.html")) as fh:
            html = fh.read()
        self.assertNotIn(tmp, html)                                           # no absolute paths
        self.assertIn("kicad-cli pcb export gerbers", html)
        man = _load(DS.write_manifest(tmp, r["by_file"]))
        rows = {f["path"]: f for f in man["files"]}
        self.assertEqual(rows[name + "-fixture.kicad_pcb"]["datasheet"], "datasheets/%s-fixture.kicad_pcb.html" % name)
        self.assertEqual(rows[name + "-notes.txt"]["kind"], "text")
        self.assertEqual(len(rows[name + "-notes.txt"]["sha256"]), 64)
        self.assertNotIn("datasheet", rows[name + "-notes.txt"])

    def test_station_board_datasheet(self):
        from pcbtestkit import station_board as SB
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        st = {"name": "st1", "title": "Station 1", "plate_mm": [160, 120], "gnd_every": 6,
              "resources": {"ain": 8, "vout": 2, "buses": {"can": 1}, "dio": 2}}
        SB.write_station(st, tmp)
        it = _load(os.path.join(tmp, "datasheets", "st1.kicad_pcb.json"))
        sec = {s["title"]: s for s in it["sections"]}
        self.assertIn("Socket pinout (every fixture plugs in here)", sec)
        nets = {r[2] for r in sec["Socket pinout (every fixture plugs in here)"]["table"]["rows"]}
        self.assertTrue({"CAN1_H", "CAN1_L", "GND"} <= nets, nets)

    def test_get_datasheet_tool(self):
        from pcbtestkit import datasheets as DS
        from pcbtestkit.agent import Workspace
        from pcbtestkit.jig import heightmap_mesh, write_stl
        d = self.design()
        od = os.path.join(self.proj, "production_test")
        os.makedirs(od, exist_ok=True)
        write_stl(os.path.join(od, d.board.name + "-jig.stl"), heightmap_mesh([[100] * 8] * 8, 8, 8, 0.5), "t")
        DS.build(d, {}, {}, None, None, {}, od)
        ws = Workspace(self.pcb)
        r = ws.call("get_datasheet", {})
        self.assertTrue(r["ok"], r)
        self.assertIn([d.board.name + "-jig.stl", "printed", "Holding (soldering) jig"], r["datasheets"])
        r = ws.call("get_datasheet", {"file": d.board.name + "-jig.stl", "pointer": "/facts/size_mm"})
        self.assertEqual(r["value"], [4.0, 4.0, 1.0])
        self.assertFalse(ws.call("get_datasheet", {"file": "nope.stl"})["ok"])

    def test_video_shows_the_paste_and_the_clearing(self):
        from pcbtestkit import placer_video as PV
        from pcbtestkit.jig import build_jigs
        d, _out, plans, _tmp = self.placers(tray="magazine")
        d.placer_plans = [e for e in plans if e["plan"]["kind"] == "smd"]
        self.assertTrue(d.placer_plans[0]["paste"])                          # the stencil came with the SMD placer
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        r = PV.build_shots(d, {}, tmp, fps=4, size=(320, 180), render=False)
        names = [s.name for s in r["built"]]
        self.assertEqual(names[0], "p0_paste")
        self.assertEqual(names[-1], "p0_clear")
        paste = r["built"][0]
        text, _f = paste.jobs[len(paste.jobs) // 2]["make"](os.path.join(tmp, "a"))
        self.assertTrue('"STENCIL"' in text and '"CARD"' in text and '"NEST"' in text)
        clear = r["built"][-1]
        text, files = clear.jobs[len(clear.jobs) // 2]["make"](os.path.join(tmp, "b"))
        self.assertTrue('"STRIP"' in text and any(f.endswith("_strip.wrl") for f in files))


if __name__ == "__main__":
    unittest.main()
