"""Tests of 1.4.0 (docs/roadmap/v1.4.0.md): every test names the item it checks."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))

import make_sample  # noqa: E402
from pcbtestkit import printer as PR  # noqa: E402
from pcbtestkit.project import Design  # noqa: E402

FAST = os.environ.get("PCBTESTKIT_FAST", "") not in ("", "0")
slow = unittest.skipIf(FAST, "slow test: left out with PCBTESTKIT_FAST=1")


class Sample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="pcbtk14_")
        cls.proj = os.path.join(cls.tmp, "sample_sensor")
        make_sample.main(cls.proj)
        cls.pcb = os.path.join(cls.proj, "sample_sensor.kicad_pcb")
        cls._old_home = os.environ.get("PCBTESTKIT_HOME")

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="home", dir=self.tmp)       # an empty catalog for every test
        os.environ["PCBTESTKIT_HOME"] = self.home

    @classmethod
    def tearDownClass(cls):
        if cls._old_home is None:
            os.environ.pop("PCBTESTKIT_HOME", None)
        else:
            os.environ["PCBTESTKIT_HOME"] = cls._old_home
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def design(self, **over):
        return Design.load(self.pcb, overrides=over or None)


class TestPrinterParameters(Sample):
    """P1: a parameter set for virtually any printer; the 1.3 profiles still read."""

    def test_the_data_and_its_vectors(self):
        r = PR.validate()
        self.assertTrue(r["ok"], r["errors"])
        self.assertGreaterEqual(r["records"], 50)
        self.assertEqual(r["tests"]["passed"], r["tests"]["run"])

    def test_every_parameter_is_explained_and_checked(self):
        paths = {p[0] for p in PR.PARAMS}
        for must in ("bed_mm", "heads[].nozzle", "heads[].slots", "heads[].flexible_slots", "head_change",
                     "chamber.max_c", "purge.slot_mm3", "motion.max_speed_mm_s", "supports.soluble", "costs.hour_rate",
                     "inventory", "calibration"):
            self.assertIn(must, paths)
        self.assertTrue(all(len(p[4]) > 10 for p in PR.PARAMS))
        self.assertEqual(PR.parse_value("heads[0].max_nozzle_c", "300"), 300.0)
        for path, bad in (("heads[].max_nozzle_c", "900"), ("heads[].nozzle", "gold"), ("chamber.heated", "lava"),
                          ("bed_mm", "a, b"), ("nope", "1")):
            with self.assertRaises(ValueError):
                PR.parse_value(path, bad)

    def test_a_13_profile_and_its_flat_overrides(self):
        p = PR.resolve({"printer": {"id": "generic-toolchanger", "hardened": False, "tools": 2}})
        self.assertEqual((p["tools"], p["tool_type"], p["hardened"]), (2, "toolchanger", False))
        self.assertFalse(PR.can_print(p, PR.M.get("pa-cf"))[0])
        mmu = PR.resolve({"printer": "generic-mmu"})
        self.assertEqual((mmu["tool_type"], mmu["tools"], len(mmu["heads"])), ("mmu_single_nozzle", 4, 1))

    def test_heads_slots_and_tools(self):
        x1, errs = PR.compose("bambu-x1c", ["bambu-ams"])
        self.assertEqual(errs, [])
        self.assertEqual((x1["tools"], x1["tool_type"]), (4, "mmu_single_nozzle"))
        petg, tpu, pacf = (PR.M.get(m) for m in ("petg", "tpu-95a", "pa-cf"))
        a = PR.assign(x1, [petg, pacf, tpu])
        self.assertEqual(a["dropped"], ["tpu-95a"])                 # no TPU through the AMS
        self.assertIn("flexible", a["why"]["tpu-95a"])
        h2d, _e = PR.compose("bambu-h2d", [])
        self.assertEqual(PR.assign(h2d, [petg, tpu])["dropped"], [])          # two nozzles: one each
        u1, _e = PR.compose("snapmaker-u1", [])
        self.assertFalse(PR.can_print(u1, PR.M.get("asa"))[0])                 # open printer


class TestPresetsAndAddons(Sample):
    """P2, P5: presets by brand and model with add-ons; the default setup."""

    def test_brands_and_models(self):
        br = PR.brands()
        for b in ("Prusa Research", "Bambu Lab", "Creality", "Elegoo", "Anycubic", "QIDI", "Voron Design", "Sovol",
                  "Snapmaker", "Raise3D", "UltiMaker", "BCN3D", "FlashForge", "Generic"):
            self.assertIn(b, br)
        self.assertEqual(list(br)[-1], "Generic")
        ids = [a["id"] for a in PR.addons_for("prusa-core-one-plus")]
        for must in ("prusa-indx-4", "prusa-indx-8", "indx-hardened-nozzles", "prusa-ht-hotend", "prusa-mmu3"):
            self.assertIn(must, ids)

    def test_addons_change_the_printer_and_clash(self):
        p, errs = PR.compose("prusa-core-one-plus", ["prusa-indx-8"])
        self.assertEqual((errs, p["tools"], p["bed_mm"][:2], p["max_nozzle_c"]), ([], 8, [248.0, 205.0], 300.0))
        _p, errs = PR.compose("prusa-core-one-plus", ["prusa-indx-4", "prusa-ht-hotend"])
        self.assertTrue(any("can't go with" in e for e in errs), errs)
        _p, errs = PR.compose("bambu-a1", ["prusa-indx-4"])
        self.assertTrue(any("does not fit" in e for e in errs), errs)
        ht, errs = PR.compose("prusa-core-one-plus", ["prusa-ht-hotend"])
        self.assertEqual((errs, ht["max_nozzle_c"], ht["hardened"]), ([], 400.0, True))

    def test_the_default_setup(self):
        d = PR.default_printer()
        self.assertFalse(d.get("catalog"))
        self.assertEqual((d["preset"], d["addons"], d["tools"]), ("prusa-core-one-plus",
                                                                  ["prusa-indx-4", "indx-hardened-nozzles"], 4))
        self.assertTrue(all(PR.can_print(d, PR.M.get(m))[0] for m in d["inventory"]), d["inventory"])
        self.assertEqual(PR.resolve({})["id"], "default")
        self.assertEqual(self.design().cfg["printer"], "auto")
        self.assertTrue(self.design().cfg["jig"]["multi_material"]["allow"])

    def test_multi_material_jig_by_default_stays_one_piece(self):
        """P5: the hot parts get a PA-CF zone in the default setup, and the hinged pair is still one print."""
        from pcbtestkit.jig import build_jigs
        out = os.path.join(self.tmp, "p5")
        os.makedirs(out, exist_ok=True)
        j = build_jigs(self.design(), os.path.join(out, "s-jig.stl"), None, None, os.path.join(out, "s-jig-placement.stl"),
                       None, file_for=lambda t, e: os.path.join(out, "s-%s.%s" % (t, e)))
        m = j["materials"]
        self.assertEqual((m["strategy"], m["rigid"]), ("multi_tool", "petg"))
        self.assertTrue(all("pa-cf" in " ".join(p["done"]).lower() or "PA-CF" in " ".join(p["done"])
                            for p in m["parts"].values()), m["parts"])
        h = j["hinge"]
        self.assertTrue(h.get("one_piece"), h.get("notes"))
        self.assertEqual(h["one_piece_materials"], ["petg", "pa-cf"])
        self.assertTrue(os.path.exists(os.path.join(out, h["files"]["one_piece_3mf"])))
        self.assertTrue(os.path.exists(os.path.join(out, h["files"]["one_piece_bodies"][0])))
        import zipfile
        with zipfile.ZipFile(os.path.join(out, h["files"]["one_piece_3mf"])) as z:
            model = z.read("3D/3dmodel.model").decode()
        self.assertEqual(model.count("<object "), 3)                   # two bodies and the object of both
        # the printers' one material each: the pair is printed apart then
        single = build_jigs(self.design(printer="generic-single"), grids={})
        self.assertNotIn("materials", single)


class TestCatalog(Sample):
    """P3: your printers, saved once for every project; import and export."""

    def test_add_change_default_export_import(self):
        r = PR.add({"id": "lab-x1c", "name": "Lab X1C", "preset": "bambu-x1c", "addons": ["bambu-ams"],
                    "inventory": ["petg", "pa-cf"]})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["default"], "lab-x1c")
        self.assertTrue(os.path.exists(os.path.join(self.home, "printer_catalog.json")))
        self.assertFalse(PR.add({"id": "lab-x1c", "preset": "bambu-x1c"})["ok"])           # the id is taken
        bad = PR.add({"id": "clash", "preset": "prusa-core-one-plus", "addons": ["prusa-indx-4", "prusa-ht-hotend"]})
        self.assertFalse(bad["ok"])
        e = PR.edit_entry({"id": "mk4", "preset": "prusa-mk4s"}, "heads[].nozzle", "hardened, high_flow")
        e = PR.edit_entry(e, "chamber.enclosed", "yes")
        self.assertTrue(PR.add(e)["ok"])
        mk4 = PR.your_printers()["mk4"]
        self.assertTrue(mk4["hardened"] and mk4["enclosed"])
        self.assertTrue(PR.set_default("mk4"))
        self.assertEqual(PR.default_printer()["id"], "mk4")
        path = os.path.join(self.tmp, "mine.json")
        self.assertEqual(PR.export(path), 2)
        with open(path) as fh:
            recs = json.load(fh)["records"]
        self.assertTrue(all("heads" in x and "preset" not in x for x in recs))      # whole parameter sets
        self.assertTrue(PR.remove("lab-x1c") and PR.remove("mk4"))
        self.assertEqual(PR.your_printers(), {})
        r = PR.import_file(path)
        self.assertEqual(sorted(r["added"]), ["lab-x1c", "mk4"])
        self.assertEqual(PR.your_printers()["lab-x1c"]["tools"], 4)

    def test_calibration_goes_to_your_printer(self):
        from pcbtestkit import coupons as CP
        PR.add({"id": "mine", "preset": "prusa-mk4s"})
        CP.calibrate("mine", ["mate_clearance_mm=0.31"])
        self.assertEqual(PR.your_printers()["mine"]["calibration"]["mate_clearance_mm"], 0.31)
        self.assertEqual(self.design().cfg["jig"]["mate_clearance_mm"], 0.31)


class TestBestPrinter(Sample):
    """P4: the best printer of your catalog for the board, and why."""

    def test_the_one_that_meets_the_needs(self):
        PR.add({"id": "plain", "preset": "prusa-mk4s", "inventory": ["pla", "petg"]})
        PR.add({"id": "tc", "preset": "prusa-core-one-plus", "addons": ["prusa-indx-4", "indx-hardened-nozzles"],
                "inventory": ["petg", "pa-cf", "tpu-95a"]})
        PR.add({"id": "tiny", "preset": "bambu-a1-mini", "inventory": ["petg"]})
        d = self.design()
        ch = PR.choose(d)
        self.assertEqual(ch["chosen"], "tc", ch["candidates"])
        self.assertEqual(ch["materials"], {"rigid": "petg", "heat": "pa-cf"})
        self.assertEqual(sorted(ch["tools"].values()), ["T0", "T1"])
        self.assertTrue(any("PA-CF" in w for w in ch["why"]), ch["why"])
        plain = next(c for c in ch["candidates"] if c["id"] == "plain")
        self.assertTrue(any("inserts" in w for w in plain["lacks"]), plain)
        self.assertEqual(PR.for_design(d)["id"], "tc")                          # auto uses it
        self.assertEqual(PR.for_design(self.design(printer="plain"))["id"], "plain")
        rep = PR.report(d)
        self.assertEqual((rep["id"], rep["how"]), ("tc", "the best of your 3 printers for this board"))
        # equals: the simpler printer
        PR.add({"id": "tc8", "preset": "prusa-core-one-plus", "addons": ["prusa-indx-8", "indx-hardened-nozzles"],
                "inventory": ["petg", "pa-cf", "tpu-95a"]})
        self.assertEqual(PR.choose(self.design())["chosen"], "tc")

    def test_a_board_too_big_for_a_bed(self):
        need = PR.board_needs(self.design())
        tiny = PR.compose("bambu-a1-mini", [])[0]
        r = PR.rate(dict(tiny, bed_mm=[60, 60, 100]), need)
        self.assertFalse(r["ok"])
        self.assertIn("does not fit", r["lacks"][0])


class TestPrinterTools(Sample):
    """P6: an agent builds a printer from a few questions and its own research, checks it and adds it."""

    def test_the_tools(self):
        from pcbtestkit.agent import Workspace
        ws = Workspace(None, persist=False)
        r = ws.call("list_printers", {"brand": "prusa"})
        self.assertTrue(r["ok"], r)
        self.assertIn("default_setup", r)
        self.assertTrue(any(m["id"] == "prusa-core-one-plus" for m in r["models"]))
        self.assertEqual(ws.call("list_printers", {"brand": "nope"})["error"]["code"], "UNKNOWN_BRAND")
        pr = ws.call("get_printer_parameters", {"preset": "bambu-h2d"})
        self.assertIn("heads[].slots", [row[0] for row in pr["rows"]])
        self.assertEqual(pr["preset"]["head_change"], "multi_extruder")
        mine = {"id": "lab-h2d", "name": "Lab H2D", "preset": "bambu-h2d", "addons": ["bambu-h2d-ams-2"],
                "inventory": ["petg", "pa-cf", "tpu-95a"], "set": {"chamber.max_c": 60}}
        ck = ws.call("check_printer", {"printer": mine})
        self.assertTrue(ck["ok"] and ck["tools"] == 5, ck)
        self.assertEqual(ws.call("check_printer", {"printer": dict(mine, set={"heads[].nozzle": "gold"})})["error"]
                         ["code"], "BAD_PARAMETER")
        self.assertTrue(ws.call("add_printer", {"printer": mine, "dry_run": True})["dry_run"])
        self.assertEqual(PR.your_printers(), {})
        self.assertTrue(ws.call("add_printer", {"printer": mine})["ok"])
        self.assertEqual(PR.your_printers()["lab-h2d"]["chamber"]["max_c"], 60.0)
        ws2 = Workspace(self.pcb, persist=False)
        ch = ws2.call("choose_printer")
        self.assertEqual(ch["chosen"], "lab-h2d")
        self.assertTrue(ws2.call("set_printer", {"printer": "lab-h2d", "dry_run": True})["ok"])
        self.assertEqual(ws2.call("set_printer", {"printer": "prusa-core-one-plus",
                                                  "addons": ["prusa-indx-4", "prusa-ht-hotend"]})["error"]["code"],
                         "BAD_ADDONS")
        self.assertTrue(ws.call("remove_printer", {"id": "lab-h2d"})["ok"])


class TestPrinterCli(Sample):
    def cli(self, *args):
        from pcbtestkit.cli import main
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(list(args))
        return code, buf.getvalue()

    def test_add_list_choose(self):
        code, out = self.cli("printers", "list")
        self.assertIn("default setup", out)
        code, out = self.cli("printers", "add", "--preset", "bambu-x1c", "--addons", "bambu-ams", "--id", "x1c",
                             "--param", "chamber.max_c=40")
        self.assertEqual(code, 0, out)
        code, out = self.cli("printers", "check", "--preset", "prusa-core-one-plus", "--addons",
                             "prusa-indx-4,prusa-ht-hotend")
        self.assertEqual(code, 1)
        code, out = self.cli("printers", "presets", "qidi")
        self.assertIn("qidi-plus4", out)
        code, out = self.cli("printers", "choose", self.pcb)
        self.assertIn("for the jigs", out)
        code, out = self.cli("printers", "params")
        self.assertIn("heads[].flexible_slots", out)


class TestSmoothWalls(unittest.TestCase):
    """S1: staircases straightened into smooth contours; only material taken away; watertight at the same size."""

    @staticmethod
    def disk(n=40, r=13.3, hi=400, lo=100):
        c = n / 2.0
        return [[lo if (i + 0.5 - c) ** 2 + (j + 0.5 - c) ** 2 <= r * r else hi for i in range(n)] for j in range(n)]

    def surface(self, tris):
        """Height of the top faces at a point (the highest face over it)."""
        tops = [t for t in tris if abs(t[0][2] - t[1][2]) < 1e-9 and abs(t[0][2] - t[2][2]) < 1e-9]

        def at(x, y):
            best = None
            for a, b, c in tops:
                d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
                if abs(d) < 1e-12:
                    continue
                l1 = ((b[1] - c[1]) * (x - c[0]) + (c[0] - b[0]) * (y - c[1])) / d
                l2 = ((c[1] - a[1]) * (x - c[0]) + (a[0] - c[0]) * (y - c[1])) / d
                if l1 >= -1e-9 and l2 >= -1e-9 and 1 - l1 - l2 >= -1e-9 and (best is None or a[2] > best):
                    best = a[2]
            return best
        return at

    def test_a_round_pocket(self):
        from pcbtestkit import smooth as SM
        from pcbtestkit.jig import heightmap_mesh, mesh_check
        H, n, res = self.disk(), 40, 0.25
        w = SM.warp(H, n, n)
        self.assertGreater(len(w), 20)
        self.assertTrue(all(abs(d[0]) <= SM.LIMIT + 1e-9 and abs(d[1]) <= SM.LIMIT + 1e-9 for d in w.values()))
        plain, smooth = heightmap_mesh(H, n, n, res), heightmap_mesh(H, n, n, res, w)
        self.assertTrue(mesh_check(smooth)["watertight"])
        self.assertLessEqual(len(smooth), len(plain) * 1.1)                    # about the same size
        self.assertLess(mesh_check(smooth)["volume_mm3"], mesh_check(plain)["volume_mm3"])
        before, after = self.surface(plain), self.surface(smooth)
        for k in range(1500):                                                  # only material is taken away
            x, y = (k * 0.6180339 % 1.0) * n * res, (k * 0.7548776 % 1.0) * n * res
            a, b = before(x, y), after(x, y)
            if a is not None and b is not None:
                self.assertLessEqual(b, a + 1e-9, (x, y))
        # a kept cell never loses area: the wall kept, nothing moves (the pocket kept, the wall still gives way)
        wall = [bytearray(1 if H[j][i] == 400 else 0 for i in range(n)) for j in range(n)]
        self.assertEqual(SM.warp(H, n, n, wall), {})
        pocket = [bytearray(1 if H[j][i] == 100 else 0 for i in range(n)) for j in range(n)]
        self.assertEqual(SM.warp(H, n, n, pocket), w)
        L = SM.low_map(H, n, n, w)
        self.assertTrue(all(L[j][i] <= H[j][i] for j in range(n) for i in range(n)))

    def test_a_45_degree_wall_becomes_straight_a_straight_wall_stays(self):
        from pcbtestkit import smooth as SM
        n = 30
        H = [[400 if i + j >= n else 100 for i in range(n)] for j in range(n)]
        w = SM.warp(H, n, n)
        tips = [(x, y) for (x, y) in w if H[min(y, n - 1)][min(x, n - 1)] == 400]
        self.assertTrue(tips)
        self.assertTrue(all(abs(d[0]) > 0.4 and abs(d[1]) > 0.4 for d in w.values()), w)     # tips onto the line
        R = [[400 if i >= 12 or (i >= 11 and j >= 25) else 100 for i in range(n)] for j in range(n)]
        self.assertEqual({v for v in SM.warp(R, n, n) if v[1] < 22}, set())   # a long wall with a step stays put

    def test_the_jigs(self):
        from pcbtestkit.jig import build_jigs
        tmp = tempfile.mkdtemp(prefix="pcbtk14s_")
        try:
            proj = os.path.join(tmp, "s")
            make_sample.main(proj)
            pcb = os.path.join(proj, "sample_sensor.kicad_pcb")
            out = {}
            for on in (False, True):
                d = Design.load(pcb, overrides={"jig": {"smooth": on}, "printer": "generic-single"})
                f = os.path.join(tmp, "o%d" % on)
                os.makedirs(f)
                out[on] = build_jigs(d, os.path.join(f, "j.stl"), None, None, os.path.join(f, "p.stl"), None,
                                     file_for=lambda t, e, f=f: os.path.join(f, "%s.%s" % (t, e)))
            off, on = out[False], out[True]
            self.assertEqual(off["smooth"]["corners_moved"], 0)
            self.assertGreater(on["smooth"]["corners_moved"], 100)
            self.assertLessEqual(on["smooth"]["max_shift_mm"], 0.1135)
            for j in (on, on["placement"]):
                self.assertTrue(j["mesh"]["watertight"], j["mesh"])
            self.assertLessEqual(on["mesh"]["triangles"], off["mesh"]["triangles"] * 1.05)
            self.assertLess(on["mesh"]["volume_mm3"], off["mesh"]["volume_mm3"])
            self.assertTrue(on["fit"]["ok"], on["fit"]["summary"])
            self.assertTrue(on["fit"]["smooth"]["touching_kept"])
            self.assertEqual(on["fit"]["touching"], off["fit"]["touching"])
            self.assertTrue(on["hinge"].get("one_piece"))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestPrintersWindow(unittest.TestCase):
    """P7: the Printers window exists and the board's Printer page opens it (opened for real by tools/ui_smoke.py)."""

    def test_the_window_and_the_button(self):
        with open(os.path.join(ROOT, "plugin", "printers_dialog.py"), encoding="utf-8") as fh:
            src = fh.read()
        for must in ("class PrintersDialog", "Advanced parameters", "Import...", "Export...", "Make default",
                     "save_catalog"):
            self.assertIn(must, src)
        with open(os.path.join(ROOT, "plugin", "board_settings.py"), encoding="utf-8") as fh:
            bs = fh.read()
        self.assertIn('label="Printers..."', bs)
        self.assertIn("PrintersDialog", bs)
        with open(os.path.join(ROOT, "tools", "ui_smoke.py"), encoding="utf-8") as fh:
            self.assertIn("printers_window", fh.read())


class TestFitAgainstThePrinter(Sample):
    """V1.4: the fit judged against the printer that prints the jig: its accuracy, the material's shrink, the chances
    to bind and to rattle."""

    def test_the_printers_accuracy(self):
        from pcbtestkit import material as M
        p, err = PR.compose("prusa-core-one-plus")
        self.assertFalse(err)
        t = PR.tolerance(p, M.get("petg"))
        self.assertEqual((t["xy_mm"], t["z_mm"], t["shrink_pct"]), (0.1, 0.1, 0.4))        # CoreXY, half a 0.2 layer
        p2, _ = PR.compose("prusa-core-one-plus", over={"accuracy": {"xy_mm": 0.3, "layer_mm": 0.3},
                                                         "heads": [{"nozzle_mm": 0.6}]})
        t2 = PR.tolerance(p2, M.get("abs"))
        self.assertEqual((t2["xy_mm"], t2["z_mm"], t2["shrink_pct"]), (0.3, 0.15, 0.7))
        p3, _ = PR.compose("prusa-core-one-plus", over={"motion": {"kinematics": "bedslinger"},
                                                         "heads": [{"nozzle_mm": 0.6}]})
        self.assertAlmostEqual(PR.tolerance(p3)["xy_mm"], 0.15 + 0.05)                     # a wider nozzle too
        self.assertEqual(PR.tolerance(p3, {"id": "x", "family": "pla", "shrink_pct": 1.5})["shrink_pct"], 1.5)
        self.assertEqual(PR.parse_value("accuracy.xy_mm", "0.12"), 0.12)
        with self.assertRaises(ValueError):
            PR.parse_value("accuracy.xy_mm", "5")
        self.assertTrue(PR.fit_tolerance(self.design())["xy_mm"] > 0)

    def test_the_bands_and_verdicts_move_with_the_printer(self):
        """A part with 0.25 mm of side play: snug on a printer accurate to 0.1 mm, tight (may bind) on one accurate to
        0.3 mm. The jig rests on the part's top (0.1 mm above it: snug either way). The chances are seeded."""
        from pcbtestkit import fitmap as FM
        self.assertEqual(FM.printer_bands(0.1), (0.1, 0.3, 0.6))
        field = {"nx": 10, "ny": 10, "res": 0.5, "cells": {j * 10 + i: (0.1, "U1") for j in range(10) for i in range(10)},
                 "intentional": {}}
        play = {"U1": {"x+": 0.25, "x-": 0.3, "y+": 0.4, "y-": 0.35}}
        good = {"xy_mm": 0.1, "z_mm": 0.1, "shrink_pct": 0.4}
        bad = {"xy_mm": 0.3, "z_mm": 0.15, "shrink_pct": 0.4}
        b = FM.DEFAULT_BANDS
        a = FM.part_stats(field, b, {}, play, 0.15, tol=good, half={"U1": 2.0})["U1"]
        c = FM.part_stats(field, b, {}, play, 0.15, tol=bad, half={"U1": 2.0})["U1"]
        self.assertEqual((a["verdict"], a["side_band"]), ("snug", "snug"))
        self.assertTrue(c["verdict"].startswith("tight"))
        self.assertEqual(a["bind_pct"], 0.0)
        self.assertGreater(c["bind_pct"], 0.0)
        self.assertEqual(FM.part_stats(field, b, {}, play, 0.15, tol=bad, half={"U1": 2.0})["U1"], c)
        self.assertEqual(FM.fit_chances(0.6, 0.5, 2.0, good, "J1"), FM.fit_chances(0.6, 0.5, 2.0, good, "J1"))
        self.assertEqual(FM.fit_chances(0.6, 0.5, 2.0, good, "J1")[1], 100.0)               # always rattles
        self.assertEqual(FM.fit_chances(0.0, 0.5, 2.0, good, "J1")[0], 0.0)     # resting on its top never binds
        fixed = FM.part_stats(field, b, {}, play, 0.15)["U1"]
        self.assertEqual(fixed["verdict"], "snug")                                      # as in 1.3
        self.assertNotIn("bind_pct", fixed)
        self.assertEqual(FM.band_colors(FM.printer_bands(0.1), "printer")[0], "#F0E442")
        self.assertTrue(FM.band_labels(FM.printer_bands(0.1), "printer")[0].startswith("tight"))

    @slow
    def test_the_jig_and_the_guide(self):
        from pcbtestkit import jig as J
        from pcbtestkit import guide as G
        d = self.design()
        jig = J.build_jigs(d, grids={})
        sn = (jig.get("fit") or {}).get("snug") or {}
        self.assertEqual(sn.get("judged"), "printer")
        self.assertEqual(len(sn["side_bands"]), 3)
        self.assertTrue(sn["tolerance"]["why"])
        self.assertTrue(all("bind_pct" in x for x in sn["holding"].values() if x["verdict"] != "intentional room"))
        html = G.snug_section(jig, {})
        self.assertIn("Binds", html)
        self.assertIn("judged against the printer", html)
        secs = sn.get("sections") or []                   # V1.1: the cuts agree with the pockets' clearance
        self.assertTrue(secs, sn.get("sections_error"))
        low = float(d.cfg["jig"]["hold_clearance_mm"])
        sides = [v for sec in secs for gp in sec["gaps"] for v in gp["side_min_mm"] if v is not None]
        self.assertTrue(sides)
        self.assertGreaterEqual(min(sides), low - 0.01)
        self.assertIn("Cut through the closed jigs", html)
        self.assertIn("<th>Left (mm)</th>", html)
        d2 = self.design(jig={"fit_bands": "fixed"})
        jig2 = J.build_jigs(d2, grids={})
        self.assertNotIn("judged", (jig2.get("fit") or {}).get("snug") or {})



class TestSectionSweep(unittest.TestCase):
    """V1.1: true cuts through the closed jigs, measured: a box in a pocket with known gaps."""

    def setUp(self):
        class B:
            thickness = 1.6

        class V:
            board = B()

        class M:
            pass
        self.view = V()
        self.Q = 100
        nx, ny, res, support = 40, 12, 0.25, 5.0
        base = 1.6 + support
        x0, x1, y0, y1, z0, z1 = 3.1, 6.95, 1.1, 1.9, 1.6, 3.0     # the part: a box
        P = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
        quads = [(0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5)]
        tris = []
        for a, b, c, d in quads:
            tris += [P[a] + P[b] + P[c], P[a] + P[c] + P[d]]
        m = M()
        m.tris = tris
        self.meshes = {"X1": m}
        # the jig: a pocket over cells 11..28 (x 2.75 .. 7.25) 0.2 above the box; walls down to the board elsewhere
        H = [[int(round((base - (3.2 if 11 <= i <= 28 else 1.6)) * self.Q)) for i in range(nx)] for _ in range(ny)]
        self.g = {"H": H, "nx": nx, "ny": ny, "res": res, "ox": 0.0, "oy": 0.0, "support": support}

    def test_the_gaps_in_the_cut(self):
        from pcbtestkit import fitmap as FM
        sec = FM.section(self.view, self.g, self.meshes, ["X1"], self.Q, 5)     # y 1.25 .. 1.5: through the box
        gp = sec["gaps"][0]
        self.assertEqual(gp["ref"], "X1")
        self.assertAlmostEqual(gp["vertical_min_mm"], 0.2, places=3)
        self.assertAlmostEqual(gp["side_min_mm"][0], 3.1 - 2.75, places=3)     # to the left wall
        self.assertAlmostEqual(gp["side_min_mm"][1], 7.25 - 6.95, places=3)    # to the right wall
        self.assertIsNone(FM.section(self.view, self.g, self.meshes, ["X1"], self.Q, 10))   # misses the part
        svg = FM.section_svg(sec, FM.DEFAULT_BANDS, lambda x: x)
        self.assertTrue(svg.startswith("<svg") and svg.endswith("</svg>"))
        self.assertIn(">X1</text>", svg)
        self.assertNotIn("nan", svg.lower())
        self.assertIn("<td>0.35</td><td>0.30</td>", FM.section_rows_html(sec, lambda x: x))

    def test_the_rows_worth_cutting(self):
        from pcbtestkit import fitmap as FM
        fld = FM.holding_field(self.view, self.g, self.meshes, ["X1"], self.Q)
        stats = FM.part_stats(fld, FM.DEFAULT_BANDS, {}, {"X1": {"x+": 0.3, "x-": 0.35}})
        rows = FM.section_rows(fld, stats)
        self.assertTrue(rows)
        self.assertIn("X1", rows[0][1])
        self.assertTrue(4 <= rows[0][0] <= 7)                                   # through the box (y 1.1 .. 1.9)
        secs = FM.sections(self.view, self.g, self.meshes, ["X1"], self.Q, fld, stats)
        self.assertEqual(len(secs), 1)                                          # the others are not 2 mm away
        self.assertTrue(secs[0]["why"].startswith("through X1"))


class TestDistances(unittest.TestCase):
    """V1.2: every held part's true 3D distance to the holding jig, above it and beside it."""

    T, Q, RES = 1.6, 100, 0.25

    def field(self, top=2.0):
        """A jig over a board: 0.5 mm above the board everywhere, a pocket over x, y 1.75 .. 4.25 mm with its ceiling
        ``top`` mm above the board (a 2 x 2 mm box stands in it at 2 .. 4: 0.25 mm of room at its sides)."""
        from pcbtestkit import fitdist as FD
        n, base = 24, self.T + 3.0                          # 6 x 6 mm; the jig's top 3 mm above the board
        under = [[(self.T + top) if 7 <= i <= 16 and 7 <= j <= 16 else (self.T + 0.5) for i in range(n)]
                 for j in range(n)]
        g = {"H": [[int(round((base - z) * self.Q)) for z in row] for row in under], "nx": n, "ny": n,
             "res": self.RES, "ox": 0.0, "oy": 0.0, "support": 3.0}
        return FD.JigField(g, self.Q, self.T)

    def box(self, x0, y0, z0, x1, y1, z1):
        c = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
        out = []
        for q in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)):
            out += [c[q[0]] + c[q[1]] + c[q[2]], c[q[0]] + c[q[2]] + c[q[3]]]
        return out

    def test_a_box_in_its_pocket(self):
        from pcbtestkit import fitdist as FD
        t = self.T
        m = FD.part_distances(self.field(), self.box(2.0, 2.0, t, 4.0, 4.0, t + 2.0), t)
        self.assertEqual(m["min_mm"], 0.0)                 # the jig rests on it
        self.assertEqual(m["where"], "above")
        self.assertAlmostEqual(m["beside_mm"], 0.25, places=3)     # the wall, beside it: not the ceiling's edge
        self.assertTrue(all(d is not None and d >= 0.0 for d in m["d"]))
        self.assertTrue(max(max(abs(tr[k] - tr[k + 3]) for k in range(3)) for tr in m["tris"]) <= 1.0 + 1e-9)

    def test_into_the_jig_and_the_leads(self):
        from pcbtestkit import fitdist as FD
        t = self.T
        lead = self.box(2.9, 2.9, t - 3.0, 3.1, 3.1, t + 0.2)        # through the board, under it
        m = FD.part_distances(self.field(top=1.9), self.box(2.0, 2.0, t, 4.0, 4.0, t + 2.0) + lead, t,
                              keep_below=True)
        self.assertAlmostEqual(m["min_mm"], -0.1, places=3)        # 0.1 mm into the jig
        self.assertEqual(m["where"], "inside")
        under = [m["d"][3 * n + k] for n, tr in enumerate(m["tris"]) for k in range(3) if tr[3 * k + 2] < t - 0.01]
        self.assertTrue(under and all(d is None for d in under))   # the lead under the board is never measured
        up, down = FD.cut_at(lead, t)
        self.assertTrue(all(min(tr[2], tr[5], tr[8]) >= t - 1e-9 for tr in up))
        self.assertTrue(all(max(tr[2], tr[5], tr[8]) <= t + 1e-9 for tr in down))
        self.assertEqual(FD.step_of(-0.005), 0)            # touching, not inside
        self.assertEqual(FD.step_of(-0.05), -1)

    def test_the_worst_fitting_and_their_colours(self):
        from pcbtestkit import fitdist as FD
        from pcbtestkit import fitmap as FM
        from pcbtestkit.jig import worst_fitting
        stats = {"A": {"verdict": "snug"}, "B": {"verdict": "snug"}, "C": {"verdict": "loose: consider a flexible "
                 "liner"}, "D": {"verdict": "interference"}, "E": {"verdict": "intentional room"},
                 "F": {"verdict": "loose: consider a flexible liner"}, "G": {"verdict": "tight: may bind on this "
                 "printer"}}
        near = {"A": {"min_mm": 0.0, "beside_mm": 0.3}, "B": {"min_mm": 0.0, "beside_mm": 0.16},
                "C": {"min_mm": 0.6, "beside_mm": 0.2}, "D": {"min_mm": -0.2, "beside_mm": 0.1},
                "E": {"min_mm": 0.0, "beside_mm": 2.0}, "F": {"min_mm": 0.0, "beside_mm": 1.4},
                "G": {"min_mm": 0.0, "beside_mm": 0.05}}
        self.assertEqual(worst_fitting(stats, near), ["D", "G", "F", "C", "B"])      # not E: its room is on purpose
        self.assertEqual(worst_fitting(stats, near, 2), ["D", "G"])
        bands = (0.2, 0.5, 1.0)                            # the stills use the legend's colours, nothing between
        cols = [tuple(c / 255.0 for c in FM._rgb(h)) for h in FM.band_colors(bands)]
        pal = FD.palette(bands)
        self.assertTrue(set(pal) <= set(cols))
        for k, lim in enumerate(FD.STEPS):
            self.assertEqual(pal[k], cols[FM.band_of(lim, bands)], lim)


class TestCutViewer(Sample):
    """V1.6: the guide's cut viewer: the scene packed, the viewer's core (under Node where it is), the guide."""

    def test_the_scene_packed_and_back(self):
        from pcbtestkit import cutview as CV

        def box(x0, y0, z0, x1, y1, z1):
            c = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
            out = []
            for q in ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)):
                out += [(c[q[0]], c[q[1]], c[q[2]]), (c[q[0]], c[q[2]], c[q[3]])]
            return out
        scene = [{"name": "X1", "kind": "part", "role": "part", "ref": "X1", "tris": box(100.123, -80.5, 1.6, 110, -70, 4.2)
                  + [((1, 1, 1), (1, 1, 1), (2, 2, 2))]},                       # a degenerate one: left out
                 {"name": "holding jig", "kind": "jig", "role": "holding", "ref": "", "tris": box(95, -85, 0, 115, -65, 9)}]
        data = CV.pack(scene)
        self.assertEqual(data["format"], CV.FORMAT)
        back = {b["name"]: b for b in CV.unpack(json.loads(json.dumps(data)))}
        self.assertEqual(len(back["X1"]["tris"]), 12)
        self.assertEqual(len(back["X1"]["points"]), 8)                         # welded
        xs = sorted({round(p[0], 3) for p in back["X1"]["points"]})
        self.assertEqual(xs, [100.12, 110.0])                                   # in 0.01 mm steps
        self.assertEqual(back["holding jig"]["role"], "holding")
        # V1.2: a gap per point, measured and unmeasured points (a lead under the board) never welded together
        sq = box(0, 0, 0, 1, 1, 1)
        gaps = [0.3, None, -0.2] * len(sq)
        data = CV.pack([{"name": "X2", "kind": "part", "role": "part", "ref": "X2", "tris": sq, "d": gaps,
                         "room": True}])
        x2 = CV.unpack(json.loads(json.dumps(data)))[0]
        self.assertTrue(x2["room"])
        self.assertEqual(sorted(set(x2["gaps"]), key=str), sorted({0.3, None, -1.0}, key=str))
        at = {}
        for p, gp in zip(x2["points"], x2["gaps"]):
            at.setdefault(tuple(round(v, 3) for v in p), set()).add(gp is None)
        self.assertTrue(any(k == {True, False} for k in at.values()))          # the same corner, kept apart
        self.assertEqual(CV.gap_code(None), 255)
        self.assertEqual(CV.gap_code(-0.5), 0)
        self.assertEqual(CV.gap_code(0.0), 1)
        self.assertEqual(CV.gap_code(9.0), 254)

    def test_the_viewers_core(self):
        from pcbtestkit import cutview as CV
        self.assertNotIn("</script", CV.CUT_JS.lower())
        node = shutil.which("node")
        if not node:
            self.skipTest("no Node.js here: the viewer's core is checked where it is")
        import subprocess
        tmp = tempfile.mkdtemp(prefix="cut", dir=self.tmp)
        js, harness = os.path.join(tmp, "cut.js"), os.path.join(tmp, "harness.js")
        with open(js, "w", encoding="utf-8") as fh:
            fh.write(CV.CUT_JS)
        with open(harness, "w", encoding="utf-8") as fh:
            fh.write(NODE_HARNESS)
        r = subprocess.run([node, harness, js], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(set(out["gap"].values()), {1.0})                      # 1 mm to the walls, every way
        self.assertEqual(out["inside"], [True, False])
        self.assertEqual(out["filled"], 100 * 20)                              # 10 x 2 mm at 10 px per mm
        self.assertEqual(out["gaps"], [["above", 0.5], ["left", 0.3], ["right", 0.4]])

    @slow
    def test_the_guide_has_it_and_can_leave_it_out(self):
        import base64
        import hashlib
        import re
        from pcbtestkit import cutview as CV
        from pcbtestkit import pipeline
        out = os.path.join(self.tmp, "cut_out")
        pipeline.run_pipeline(self.design(), out, outputs={"visuals": False, "video": False})
        with open(os.path.join(out, "sample_sensor-guide.html"), encoding="utf-8") as fh:
            html = fh.read()
        sha = base64.b64encode(hashlib.sha256(CV.CUT_JS.encode("utf-8")).digest()).decode()
        self.assertIn("script-src 'sha256-%s'" % sha, html)
        self.assertIn("<script>%s</script>" % CV.CUT_JS, html)
        self.assertFalse(re.search(r"\son[a-z]+=", html))                    # no inline handlers
        m = re.search(r"<script type='application/json' id='pcbtk-cut-data'>(.*?)</script>", html, re.S)
        data = json.loads(m.group(1))
        kinds = {b["kind"] for b in data["bodies"]}
        self.assertEqual(kinds, {"board", "part", "jig"})
        self.assertEqual({b["role"] for b in data["bodies"] if b["kind"] == "jig"}, {"holding", "placement"})
        self.assertEqual(data["start"]["axis"], "y")
        self.assertIsNotNone(data["start"]["at"])                              # through the part with least room
        self.assertTrue(os.path.exists(os.path.join(out, "sample_sensor-cut-view.json")))
        near = data["fit"]["nearest"]                                           # V1.2: coloured by their gap
        held = {b["ref"] for b in data["bodies"] if "g" in b}
        self.assertTrue(held)
        self.assertEqual(set(near), held)
        low = 0.15                                                              # jig.hold_clearance_mm
        for ref, n in near.items():
            self.assertGreaterEqual(n["min_mm"], -0.01, ref)                    # nothing reaches into the jig
            if n["beside_mm"] is not None:
                self.assertGreaterEqual(n["beside_mm"], low - 0.02, ref)        # the room beside it, as made
        self.assertEqual(len(data["fit"]["colors"]), len(data["fit"]["bands"]) + 1)
        self.assertIn("Beside it, 3D (mm)", html)
        with open(os.path.join(out, "sample_sensor-jig-fit.json"), encoding="utf-8") as fh:
            fit = json.load(fh)
        self.assertEqual(set(fit["jigs"]["hand_top"]["distance"]), held)
        stills = fit["jigs"]["hand_top"].get("stills") or {}                   # the worst-fitting parts in 3D
        self.assertTrue(stills and len(stills) <= 5 and set(stills) <= held)
        for ref, f in stills.items():
            with open(os.path.join(out, f), "rb") as fh:
                self.assertEqual(fh.read(8), b"\x89PNG\r\n\x1a\n")
            self.assertIn("%s (" % ref, html)
        self.assertIn("The parts that fit worst, in 3D", html)
        out2 = os.path.join(self.tmp, "cut_out2")
        pipeline.run_pipeline(self.design(outputs={"cut_view": False}), out2, outputs={"visuals": False, "video": False})
        with open(os.path.join(out2, "sample_sensor-guide.html"), encoding="utf-8") as fh:
            html2 = fh.read()
        self.assertNotIn("pcbtk-cut-data", html2)
        self.assertIn("script-src 'none'", html2)
        self.assertFalse(os.path.exists(os.path.join(out2, "sample_sensor-cut-view.json")))


NODE_HARNESS = r"""
const core = require(process.argv[2]);
function box(x0, y0, z0, x1, y1, z1) {
  const P = [x0,y0,z0, x1,y0,z0, x1,y1,z0, x0,y1,z0, x0,y0,z1, x1,y0,z1, x1,y1,z1, x0,y1,z1];
  const I = [0,2,1, 0,3,2, 4,5,6, 4,6,7, 0,1,5, 0,5,4, 1,2,6, 1,6,5, 2,3,7, 2,7,6, 3,0,4, 3,4,7];
  return {P: new Float32Array(P), I: new Uint16Array(I), box: [x0, y0, z0, x1, y1, z1]};
}
function merge(a, b) {
  const n = a.P.length / 3, P = new Float32Array(a.P.length + b.P.length), I = new Uint16Array(a.I.length + b.I.length);
  P.set(a.P); P.set(b.P, a.P.length); I.set(a.I); for (let k = 0; k < b.I.length; k++) I[a.I.length + k] = b.I[k] + n;
  return {P, I, box: a.box.map((v, k) => k < 3 ? Math.min(v, b.box[k]) : Math.max(v, b.box[k]))};
}
const part = box(0, 0, 0, 10, 10, 2);
const jig = merge(merge(box(-4, -4, 0, -1, 14, 4), box(11, -4, 0, 14, 14, 4)),
                  merge(box(-1, -4, 0, 11, -1, 4), box(-1, 11, 0, 11, 14, 4)));
const out = {gap: {}};
for (const axis of ["x", "y", "z"]) for (const flip of [false, true]) {
  const fr = core.frame(axis, flip), c = (axis === "z" ? 1.0 : 5.0) + 1e-4;
  out.gap[axis + (flip ? "-" : "+")] = +core.nearest(core.slice(part, c, fr), core.slice(jig, c, fr))[0].toFixed(4);
}
const sp = core.slice(part, 5.0001, core.frame("y", false));
out.inside = [core.inside(sp, 5, 1), core.inside(sp, 12, 1)];
let filled = 0;
core.spans(sp, {s: 10, ox: 10, oy: 40}, 140, 60).forEach(r => { if (r) for (let k = 0; k + 1 < r.length; k += 2) filled += Math.ceil(r[k + 1] - 0.5) - Math.ceil(r[k] - 0.5); });
out.filled = filled;
const p2 = [0,0,10,0, 10,0,10,2, 10,2,0,2, 0,2,0,0];
const j2 = {name: "holding jig", segs: [-0.3,0,-0.3,3, -0.3,3,10.4,3, 10.4,3,10.4,0, 4,2.5,6,2.5]};
out.gaps = core.gaps(p2, [j2], true).map(g => [g.what, +g.d[0].toFixed(3)]);
console.log(JSON.stringify(out));
"""

if __name__ == "__main__":
    unittest.main()
