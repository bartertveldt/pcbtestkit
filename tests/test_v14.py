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

if __name__ == "__main__":
    unittest.main()
