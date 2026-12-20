"""Woven interfaces: the finite-element model of the weave, the design charts, the optimiser that picks each
interface's weave, and weaving every printed zone of a multi-material jig."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAST = os.environ.get("PCBTESTKIT_FAST", "") not in ("", "0")
slow = unittest.skipIf(FAST, "slow test: left out with PCBTESTKIT_FAST=1")


def _grid(nx, ny, nz, f):
    return [[[f(i, j, k) for i in range(nx)] for j in range(ny)] for k in range(nz)]


def _bar(E, nu, mat, nx=2, ny=2, nz=4, delta=0.01, sign=1.0):
    """A 1 x 1 x 4 bar pulled (or pushed) along Z, free to narrow."""
    from pcbtestkit.interlock_fe import Block
    B = Block([0.5] * nx, [0.5] * ny, [1.0] * nz, _grid(nx, ny, nz, mat))
    fx = {}
    for i in range(nx + 1):
        for j in range(ny + 1):
            fx[((i, j, 0), 2)] = 0.0
            fx[((i, j, nz), 2)] = sign * delta
    for j in range(ny + 1):
        for k in range(nz + 1):
            fx[((0, j, k), 0)] = 0.0
    for i in range(nx + 1):
        for k in range(nz + 1):
            fx[((i, 0, k), 1)] = 0.0
    return B, fx


class TestSolver(unittest.TestCase):
    """The stdlib finite-element solver against exact answers."""

    def test_uniaxial_bar(self):
        from pcbtestkit.interlock_fe import solve
        B, fx = _bar(1000.0, 0.3, lambda i, j, k: 0)
        r = solve(B, [(1000.0, 0.3)], fx)
        self.assertAlmostEqual(r["traction"], 1000.0 * 0.01 / 4, places=9)
        self.assertAlmostEqual(r["peaks"][0]["across_layers"], 1.0, places=6)

    def test_layers_in_series_and_in_parallel(self):
        from pcbtestkit.interlock_fe import solve
        B, fx = _bar(1000.0, 0.0, lambda i, j, k: 0 if k < 2 else 1)
        r = solve(B, [(1000.0, 0.0), (10.0, 0.0)], fx)
        self.assertAlmostEqual(r["traction"], 0.01 / (2 / 1000.0 + 2 / 10.0), places=6)   # springs in series
        B, fx = _bar(1000.0, 0.3, lambda i, j, k: 0 if i < 1 else 1)
        r = solve(B, [(1000.0, 0.3), (10.0, 0.3)], fx)
        self.assertAlmostEqual(r["traction"], (1000.0 + 10.0) / 2 * 0.01 / 4, places=6)   # side by side

    def test_cantilever_bends_like_a_beam(self):
        """One element through the thickness: the incompatible modes keep bending right (a plain brick locks)."""
        from pcbtestkit.interlock_fe import Block, solve
        B = Block([1.0] * 10, [1.0], [1.0], _grid(10, 1, 1, lambda i, j, k: 0), axis_order=(1, 2, 0))
        fx = {}
        for j in range(2):
            for k in range(2):
                for c in range(3):
                    fx[((0, j, k), c)] = 0.0
                fx[((10, j, k), 2)] = 0.01
        r = solve(B, [(1000.0, 0.0)], fx, load_face=(0, 1), load_dir=2)
        self.assertAlmostEqual(r["traction"] / (3 * 1000.0 / 12.0 * 0.01 / 1000.0), 1.0, delta=0.01)

    def test_contact_pushes_but_never_pulls(self):
        from pcbtestkit.interlock_fe import solve
        props = [(1000.0, 0.3), (10.0, 0.3)]
        B, fx = _bar(1000.0, 0.3, lambda i, j, k: 0 if k < 2 else 1)
        pulled = solve(B, props, fx, bonded=False)
        self.assertLess(pulled["traction"], 1e-3 * solve(B, props, fx)["traction"])        # opens: no force
        B, fx = _bar(1000.0, 0.3, lambda i, j, k: 0 if k < 2 else 1, sign=-1.0)
        pushed = solve(B, props, fx, bonded=False)
        self.assertGreater(pushed["traction"], 0.9 * 0.01 / (2 / 1000.0 + 2 / 10.0))       # closed: carries it

    def test_uniform_cells_give_the_exact_moduli(self):
        """One material in the weave's cell: a pull gives the confined modulus, a shear (whole period, periodic
        ends) the shear modulus, over the cell's height."""
        from pcbtestkit.interlock_fe import NU_RIGID, analyse
        E, nu = 1000.0, NU_RIGID
        H = 2.0 + 2 * 0.12 * 2.0
        r = analyse("floor", 0.5, 0.12, 1, 1.0, "pull", True)
        self.assertAlmostEqual(r["stiffness"], E * (1 - nu) / ((1 + nu) * (1 - 2 * nu)) / H,
                               delta=1e-6 * r["stiffness"])
        r = analyse("floor", 0.5, 0.12, 1, 1.0, "shear", True)
        self.assertAlmostEqual(r["stiffness"], E / (2 * (1 + nu)) / H, delta=1e-6 * r["stiffness"])

    def test_a_woodpile_holds_by_shape_alone(self):
        """With the bond broken, a floor weave still carries a pull and a shear; a wall weave holds even one period
        deep, as its bars are in ITIL's interlocked order (with the other order, as a grid may fall, that layer is a
        flat joint and it comes apart); two periods deep it holds."""
        from pcbtestkit.interlock_fe import analyse
        for load in ("pull", "shear"):
            b = analyse("floor", 0.5, 0.12, 1, 80.0, load, True)
            d = analyse("floor", 0.5, 0.12, 1, 80.0, load, False)
            self.assertGreater(d["stiffness"], 0.05 * b["stiffness"], load)
        b = analyse("wall", 0.5, 0.12, 1, 2.5, "pull", True)
        self.assertGreater(analyse("wall", 0.5, 0.12, 1, 2.5, "pull", False)["stiffness"], 0.03 * b["stiffness"])
        from pcbtestkit.interlock_fe import cell_itil, conditions, solve
        props = [(1000.0, 0.36), (400.0, 0.36)]
        k = {}
        for inter in (True, False):
            blk, _band = cell_itil(1.0, 1.0, 1.0, 1.0, 0.24, 0.24, interlocked=inter)
            fx, lf, ld = conditions(blk, "wall", "pull")
            k[inter] = solve(blk, props, fx, ties=set(), load_face=lf, load_dir=ld)["traction"]
        self.assertLess(k[False], 1e-3 * k[True])
        b = analyse("wall", 0.5, 0.12, 2, 2.5, "pull", True)
        self.assertGreater(analyse("wall", 0.5, 0.12, 2, 2.5, "pull", False)["stiffness"], 0.03 * b["stiffness"])

    def test_bead_averages_do_not_depend_on_the_mesh(self):
        from pcbtestkit.interlock_fe import analyse
        a = analyse("wall", 0.5, 0.15, 1, 80.0, "pull", True, ne=2)
        b = analyse("wall", 0.5, 0.15, 1, 80.0, "pull", True, ne=3)
        for m in (0, 1):
            for c, v in a["peaks"][m].items():
                self.assertAlmostEqual(v, b["peaks"][m][c], delta=0.08 * max(1.0, v), msg=(m, c))


class TestCharts(unittest.TestCase):
    """The shipped charts are what the model gives (a few entries recomputed)."""

    def test_charts_match_the_model(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "interlock_charts.py"), "--check", "-n", "3"],
                           cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_lookup_hits_the_grid_points(self):
        from pcbtestkit import interlock_opt as IO
        C = IO.charts()
        ax = C["axes"]
        n_e, n_d, n_r = len(ax["eta"]), len(ax["depth"]), len(ax["ratio"])
        ip, ie, idd, ir = 2, 3, 1, 5
        want = C["charts"]["wall.pull.bonded"][((ip * n_e + ie) * n_d + idd) * n_r + ir]
        got = IO.lookup("wall.pull.bonded", ax["phi"][ip], ax["eta"][ie], ax["depth"][idd], ax["ratio"][ir])
        for g, w in zip(got, want):
            self.assertAlmostEqual(g, w, places=9)


class TestOptimiser(unittest.TestCase):
    """The weave the optimiser picks follows the mechanics."""

    def mats(self):
        from pcbtestkit import material as M
        return {k: M.get(k) for k in ("petg", "tpu-95a", "pa-cf", "esd-petg")}

    def test_a_poor_bond_is_held_by_shape(self):
        from pcbtestkit import interlock_opt as IO
        m = self.mats()
        plan = IO.design(m["petg"], m["pa-cf"], "poor", 0.25, 0.2, 4)
        best = plan["candidates"][0]
        self.assertEqual(plan["plain_min"], 0.0)               # plain contact: nothing holds it once printed
        self.assertGreater(best["min"], 0.5)                   # the weave holds by its shape
        self.assertIn("held by shape", best["governs"])
        self.assertEqual(best["held"], best["min"])

    def test_a_wall_holds_by_shape_one_period_deep(self):
        """With the bars in ITIL's interlocked order a wall weave holds by its shape even one period deep, straight
        or diagonal (a grid that falls the other way pulls apart: TestToFailure)."""
        from pcbtestkit import interlock_opt as IO
        m = self.mats()
        for kind in ("wall", "wall_diag"):
            one = IO.capacity(m["pa-cf"], m["petg"], "poor", 0.5, 0.12, 1, kind, "pull")
            self.assertGreater(one["mpa"], 1.0, kind)
            self.assertIn("held by shape", one["governs"])

    def test_the_weaker_material_gets_the_wider_beams(self):
        """Two materials alike but for strength, held by shape: the weaker one gets the wider beams; the same
        material twice: (near) equal beams."""
        from pcbtestkit import interlock_opt as IO
        m = self.mats()
        weak = dict(m["petg"], id="weak", name="weak", tensile_mpa=25)
        best = IO.design(m["petg"], weak, "poor", 0.25, 0.2, 4)["candidates"][0]
        self.assertGreater(best["wb"], best["wa"], best)
        same = IO.design(m["petg"], dict(m["petg"], id="petg2"), "poor", 0.25, 0.2, 4)["candidates"][0]
        self.assertLessEqual(abs(same["wa"] - same["wb"]), 1, same)

    def test_room_limits_the_depth(self):
        from pcbtestkit import interlock_opt as IO
        m = self.mats()
        tight = IO.design(m["petg"], m["tpu-95a"], "good", 0.25, 0.2, 4, room={"floor": 0.45, "wall": 1.1})
        for c in tight["candidates"][:5]:
            self.assertLessEqual(c["depth_fits"]["floor"] * c["group_mm"], 0.45 + 1e-9, c)
            self.assertLessEqual(c["depth_fits"]["wall"] * (c["wa"] + c["wb"]) * 0.25 / 2, 1.1 + 1e-9, c)
        free = IO.design(m["petg"], m["tpu-95a"], "good", 0.25, 0.2, 4)
        self.assertGreaterEqual(free["candidates"][0]["min"], tight["candidates"][0]["min"])

    def test_pins_are_kept(self):
        from pcbtestkit import interlock_opt as IO
        m = self.mats()
        plan = IO.design(m["petg"], m["tpu-95a"], "good", 0.25, 0.2, 4, pins={"w": 5, "layers": 2, "depth": 2})
        self.assertEqual({(c["wa"], c["wb"], c["layers"], c["depth"]) for c in plan["candidates"]}, {(5, 5, 2, 2)})

    def test_settings_pin_only_what_is_set(self):
        from pcbtestkit.interlock import settings
        self.assertEqual(settings({}, 0.4, 0.25)["pins"], {})
        st = settings({"beam_width_mm": 1.2, "beam_layers": 3, "depth_cells": 1}, 0.4, 0.25)
        self.assertEqual(st["pins"], {"w": 5, "layers": 3, "depth": 1})


class TestWeave(unittest.TestCase):
    """Asymmetric beams and the one-sided weave around a zone that must stay whole."""

    def block(self):
        from pcbtestkit.layered import Layered
        L = Layered(60, 40, 0.25, ["petg", "pa-cf"])
        for j in range(40):
            for i in range(60):
                inside = 20 <= i < 40 and 12 <= j < 28
                L.cols[j][i] = [(0, 240, 0), (240, 600, 1 if inside else 0)]
        return L

    def test_unequal_beams(self):
        from pcbtestkit.interlock import settings, weave
        from pcbtestkit.layered import connected
        from pcbtestkit.layered import Layered
        L = Layered(60, 40, 0.25, ["rigid", "flex"])
        for j in range(40):
            for i in range(60):
                L.cols[j][i] = [(0, 320, 0), (320, 640, 1)]
        v0 = sum(L.volumes().values())
        r = weave(L, 0, 1, settings({}, 0.4, 0.25), designs=[{"wa": 4, "wb": 6, "hz": 40, "depth": 2}])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["beam_mm"], [1.0, 1.5])
        self.assertAlmostEqual(sum(L.volumes().values()), v0, places=6)
        self.assertEqual((connected(L, 0), connected(L, 1)), (1, 1))

    def test_one_sided_weave_keeps_the_zone_whole(self):
        from pcbtestkit.interlock import room, settings, weave
        L = self.block()
        zone = {(i, j) for j in range(12, 28) for i in range(20, 40)}
        before = {c: list(L.cols[c[1]][c[0]]) for c in zone}
        sp = room(L, 0, 1, zone, zone)
        self.assertGreater(sp["wall"], 0.0)
        r = weave(L, 0, 1, settings({}, 0.4, 0.25), zone, designs=[{"wa": 4, "wb": 4, "hz": 40, "depth": 1}],
                  protect=zone)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["one_sided"])
        for c in zone:      # nothing of the body entered the zone (its beams may go down into the body below it)
            self.assertTrue(all(m == 1 for _a, b, m in L.cols[c[1]][c[0]] if b > 240), (c, L.cols[c[1]][c[0]]))
        self.assertTrue(any(L.cols[c[1]][c[0]] != before[c] for c in zone))         # it reached down
        outside = [(i, j) for j in range(40) for i in range(60) if (i, j) not in zone]
        self.assertTrue(any(m == 1 for (i, j) in outside for _a, _b, m in L.cols[j][i]))   # the zone reached out


def _thin_cells(L, cols0, m, f, z_lo, z_hi, hz, z0):
    """Cells of material ``m`` that a weave left narrower than f cells (in no f x f square of m) in some layer group
    between z_lo and z_hi, and that were not that thin before (``cols0``: the columns before). Independent of the
    weave's own check: each group read at its middle height."""
    def at(cols, i, j, z):
        if not (0 <= i < L.nx and 0 <= j < L.ny):
            return None
        for a, b, mm in cols[j][i]:
            if a <= z < b:
                return mm
        return None

    def ok(cols, z):
        good = set()
        for j in range(L.ny - f + 1):
            for i in range(L.nx - f + 1):
                if all(at(cols, i + di, j + dj, z) == m for di in range(f) for dj in range(f)):
                    good.update((i + di, j + dj) for di in range(f) for dj in range(f))
        return good
    out = []
    k = (z_lo - z0) // hz
    while z0 + k * hz < z_hi:
        z = z0 + k * hz + hz // 2
        now = {(i, j) for j in range(L.ny) for i in range(L.nx) if at(L.cols, i, j, z) == m}
        bad = now - ok(L.cols, z)
        if bad:
            before = ok(cols0, z)
            out += [(i, j, z) for i, j in bad if at(cols0, i, j, z) != m or (i, j) in before]
        k += 1
    return out


class TestPrinterLimits(unittest.TestCase):
    """The weave is sized to the printer: each material's beams to the nozzle of its own tool, nothing narrower
    than one line of it left in any layer, the layer groups whole layers of the printer's layer height."""

    def test_limits_of_a_nozzle(self):
        from pcbtestkit.interlock import limits
        self.assertEqual((limits(0.4, 0.25)["w"], limits(0.4, 0.25)["f"]), (4, 2))      # 1.0 mm beams, 0.5 mm
        self.assertEqual((limits(0.6, 0.25)["w"], limits(0.6, 0.25)["f"]), (5, 3))      # 1.25 mm, 0.75 mm
        self.assertEqual(limits(0.4, 0.25, 1.3)["w"], 6)                                  # the calibrated beam

    def test_each_material_gets_its_own_narrowest_beam(self):
        from pcbtestkit import interlock_opt as IO, material as M
        plan = IO.design(M.get("petg"), M.get("tpu-95a"), "good", 0.25, 0.2, (4, 5))
        wa = {c["wa"] for c in plan["candidates"]}
        wb = {c["wb"] for c in plan["candidates"]}
        self.assertEqual((min(wa), max(wa), min(wb), max(wb)), (4, 8, 5, 10))
        pinned = IO.design(M.get("petg"), M.get("tpu-95a"), "good", 0.25, 0.2, (4, 5), pins={"w": 4})
        self.assertEqual({(c["wa"], c["wb"]) for c in pinned["candidates"]}, {(4, 5)})   # never below the printer

    def test_layer_groups_are_whole_printer_layers(self):
        from pcbtestkit.interlock import settings
        st = settings({}, 0.4, 0.25, None, 0.15)
        self.assertAlmostEqual(st["layer_mm"], 0.15)
        self.assertEqual(st["hz"] % 15, 0)
        self.assertAlmostEqual(settings({"layer_mm": 0.1}, 0.4, 0.25, None, 0.15)["layer_mm"], 0.1)   # pinned

    def test_a_weave_leaves_nothing_thinner_than_a_line(self):
        import copy
        from pcbtestkit.interlock import limits, settings, weave
        from pcbtestkit.layered import Layered
        # a diamond-shaped flexible insert in a rigid block, the flexible tool with a 0.6 mm nozzle: its slanted
        # edges cut a straight woodpile into slivers wherever nothing trims them
        L = Layered(48, 48, 0.25, ["rigid", "flex"])
        for j in range(48):
            for i in range(48):
                inside = abs(i - 23.5) + abs(j - 23.5) <= 17
                L.cols[j][i] = [(0, 300, 0), (300, 640, 1)] if inside else [(0, 640, 0)]
        cols0 = copy.deepcopy(L.cols)
        la, lb = limits(0.4, 0.25), limits(0.6, 0.25)
        st = dict(settings({}, 0.4, 0.25, None, 0.2), f=(la["f"], lb["f"]))
        r = weave(L, 0, 1, st, designs=[{"wa": la["w"], "wb": lb["w"], "hz": 20, "depth": 2}])
        self.assertTrue(r["ok"], r)
        self.assertGreater(r["thin_dropped"], 0)                  # it had something to undo here
        z0 = int(round(r["z_offset_mm"] * 100))
        for m, f in ((0, la["f"]), (1, lb["f"])):
            self.assertEqual(_thin_cells(L, cols0, m, f, 0, 640, 20, z0), [], L.materials[m])


class TestDovetails(unittest.TestCase):
    """Beams that cross a wall get a dovetail: narrow in their own body, wider in the other, so a wall one beam deep
    holds by its shape too."""

    def test_a_dovetail_holds_a_wall_one_beam_deep(self):
        from pcbtestkit.interlock_fe import analyse
        bt = analyse("wall", 0.5, 0.12, 1, 80.0, "pull", True, taper=0.1)
        dt = analyse("wall", 0.5, 0.12, 1, 80.0, "pull", False, taper=0.1)
        self.assertGreater(dt["stiffness"], 0.03 * bt["stiffness"])

    def test_the_pattern(self):
        from pcbtestkit.interlock import _pattern
        a, b, pa, pb, s = 0, 1, 4, 5, 2
        per = pa + pb + 2 * s

        def width(side):
            return sum(1 for j in range(per) if _pattern(0, j, 0, pa, pb, False, a, b, s, side) == a)
        self.assertEqual((width(a), width(b), width(None)), (pa, pa + 2 * s, pa + s))
        # the neck lies within the head: the head cannot pass it
        neck = {j for j in range(per) if _pattern(0, j, 0, pa, pb, False, a, b, s, a) == a}
        head = {j for j in range(per) if _pattern(0, j, 0, pa, pb, False, a, b, s, b) == a}
        self.assertTrue(neck < head)
        self.assertEqual(min(neck) - min(head), s)
        self.assertEqual(max(head) - max(neck), s)
        # no shoulder: the woodpile, whatever the side
        self.assertEqual([_pattern(0, j, 0, pa, pb, False, a, b) for j in range(9)],
                         [_pattern(0, j, 0, pa, pb, False, a, b, 0, a) for j in range(9)])

    def pocket(self):
        from pcbtestkit.layered import Layered
        L = Layered(64, 64, 0.25, ["petg", "tpu-95a"])
        for j in range(64):
            for i in range(64):
                inside = 16 <= i < 48 and 16 <= j < 48
                L.cols[j][i] = [(0, 400, 0), (400, 1000, 1)] if inside else [(0, 1000, 0)]
        return L

    def test_a_pocket_gets_dovetails_across_its_walls(self):
        import copy
        from pcbtestkit.interlock import settings, weave
        from pcbtestkit.layered import connected
        L = self.pocket()
        cols0 = copy.deepcopy(L.cols)
        v0 = L.volumes()
        st = dict(settings({}, 0.4, 0.25, None, 0.2), f=(2, 2))
        r = weave(L, 0, 1, st, designs=[{"wa": 4, "wb": 4, "hz": 40, "depth": 1, "s": 2}])
        self.assertTrue(r["ok"], r)
        self.assertGreater(r["dovetails"], 0)
        self.assertEqual(r["shoulder_mm"], 0.5)
        self.assertAlmostEqual(sum(L.volumes().values()), sum(v0.values()), places=6)
        self.assertEqual((connected(L, 0), connected(L, 1)), (1, 1))
        z0 = int(round(r["z_offset_mm"] * 100))
        for m in (0, 1):
            self.assertEqual(_thin_cells(L, cols0, m, 2, 0, 1000, 40, z0), [], L.materials[m])
        # across the front wall (j = 16), in a layer whose beams run across it: the rigid material's beams are
        # narrower on its own side than on the other (a dovetail); the floor's beams stay straight
        widths = {}
        for k in range(int((1000 - z0) / 40)):
            z = z0 + k * 40 + 20
            if z < 440:
                continue
            row_own = [L.material_at(30, j, z) for j in (12, 13)]
            row_other = [L.material_at(30, j, z) for j in (18, 19)]
            if None in row_own + row_other:
                continue
            own = sum(1 for i in range(18, 46) if L.material_at(i, 13, z) == 0)
            other = sum(1 for i in range(18, 46) if L.material_at(i, 18, z) == 0)
            if 0 < own < 28 and 0 < other < 28:
                widths[k] = (own, other)
        self.assertTrue(widths, "no layer with beams across the front wall")
        for k, (own, other) in widths.items():
            self.assertGreater(other, own, k)

    def test_shoulders_are_at_least_a_line(self):
        from pcbtestkit import interlock_opt as IO
        from pcbtestkit import material as M
        a, b = M.get("petg"), M.get("pa-cf")
        plain = IO.design(a, b, "fair", 0.25, 0.2, (4, 4), {"floor": 3.0, "wall": 2.25, "strip": 0})
        self.assertEqual({c["s"] for c in plain["candidates"]}, {0})
        r = IO.design(a, b, "fair", 0.25, 0.2, (4, 4), {"floor": 3.0, "wall": 2.25, "strip": 0}, f_min=(2, 3))
        shoulders = {c["s"] for c in r["candidates"]}
        self.assertIn(0, shoulders)
        self.assertTrue(shoulders - {0})
        for c in r["candidates"]:
            if c["s"]:
                self.assertGreaterEqual(c["s"], 3)
                self.assertLessEqual(c["s"] / float(c["wa"] + c["wb"] + 2 * c["s"]), IO.MAX_TAPER + 1e-9)

    def test_no_dovetails_with_a_flexible_material(self):
        """A flexible head squeezes through its neck (ITIL, 2022): PETG with TPU gets straight beams only."""
        from pcbtestkit import interlock_opt as IO
        from pcbtestkit import material as M
        r = IO.design(M.get("petg"), M.get("tpu-95a"), "fair", 0.25, 0.2, (4, 4),
                      {"floor": 3.0, "wall": 2.25, "strip": 0}, f_min=(2, 3))
        self.assertEqual({c["s"] for c in r["candidates"]}, {0})


class TestOuterFaces(unittest.TestCase):
    """Drawing a multi-material jig: only the faces on air (a weave inside adds nothing to draw)."""

    def test_outer_faces_close_the_jig_and_skip_the_weave(self):
        from pcbtestkit.interlock import settings, weave
        from pcbtestkit.jig import mesh_check
        from pcbtestkit.layered import Layered
        L = Layered(40, 30, 0.25, ["rigid", "flex"])
        for j in range(30):
            for i in range(40):
                L.cols[j][i] = [(0, 320, 0), (320, 640, 1)] if 8 <= i < 32 and 6 <= j < 24 else [(0, 640, 0)]
        before = sum(len(L.mesh(m, outer=True)) for m in (0, 1))
        self.assertTrue(weave(L, 0, 1, settings({}, 0.4, 0.25))["ok"])
        full = [t for m in (0, 1) for t in L.mesh(m)]
        outer = [t for m in (0, 1) for t in L.mesh(m, outer=True)]
        self.assertLess(len(outer), len(full) / 2)
        self.assertEqual(len(outer), before)                  # the weave added nothing to draw
        chk = mesh_check(outer)
        self.assertTrue(chk["watertight"])
        self.assertAlmostEqual(chk["volume_mm3"], sum(L.volumes().values()), places=3)


@slow
class TestJigWeaves(unittest.TestCase):
    """A jig with a heat zone and liners: every printed zone with room is woven, the heat zone one-sided, and the
    rules (heat included) still pass."""

    def test_heat_zone_and_liners_are_woven(self):
        import shutil
        import tempfile
        sys.path.insert(0, os.path.join(ROOT, "examples"))
        import make_sample
        from pcbtestkit.jig import build_jigs
        from pcbtestkit.project import Design
        tmp = tempfile.mkdtemp(prefix="pcbtkweave_")
        old = os.environ.get("PCBTESTKIT_HOME")
        os.environ["PCBTESTKIT_HOME"] = os.path.join(tmp, "home")
        try:
            make_sample.main(os.path.join(tmp, "s"))
            pcb = os.path.join(tmp, "s", "sample_sensor.kicad_pcb")
            # the default printer has the four tools a heat zone needs (rigid, liner, cast, PA-CF); two have no room
            d = Design.load(pcb, overrides={"jig": {
                "multi_material": {"allow": True},
                "needs": {"C2": {"flex": {}}, "U1": {"retain": {}}}}})
            grids = {}
            m = build_jigs(d, check=False, grids=grids)["materials"]
            self.assertTrue(m.get("ok", True) and not m.get("errors"), m.get("errors"))
            # pictures and videos draw the jig unwoven: the same outside, far fewer faces in a frame cut open
            from pcbtestkit.animate import JigMesh
            g = grids["holding"]
            self.assertIsNotNone(g.get("overlay_plain"))
            self.assertNotEqual(g["overlay_plain"], g["overlay"])
            woven = dict(g)
            woven.pop("overlay_plain")
            fw = JigMesh.from_grid(woven)._closed_bodies()
            fp = JigMesh.from_grid(g)._closed_bodies()
            count = lambda b: len(b[0][1]) + sum(len(x[1]) for x in b[1])
            self.assertLess(count(fp), count(fw) / 4)
            by = {(x["ref"], x["need"]): x for x in m["interlocks"]}
            heat = [x for k, x in by.items() if k[1] == "heat"]
            self.assertTrue(heat, by.keys())
            self.assertTrue(any(x["beams"] and x["one_sided"] for x in heat), heat)
            for x in m["interlocks"]:
                if x["beams"]:
                    self.assertIn("strength", x)
                    self.assertGreater(x["strength"]["mpa"], 0.0)
                    if x["bond"] == "poor":
                        self.assertIsNone(x["strength"]["gain"])          # plain contact holds nothing
        finally:
            if old is None:
                os.environ.pop("PCBTESTKIT_HOME", None)
            else:
                os.environ["PCBTESTKIT_HOME"] = old
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()


class TestResearchRules(unittest.TestCase):
    """The rules taken from published tests, where the first-failure model cannot see the effect itself."""

    def test_the_upper_bound(self):
        """ITIL eq. 1: 1 / (1/sa + 1/sb), with the strengths the model fails each material at."""
        from pcbtestkit import interlock_opt as IO
        from pcbtestkit import material as M
        a, b = M.get("petg"), M.get("pa-cf")
        self.assertAlmostEqual(IO.upper_bound(a, b), 1.0 / (1.0 / 50.0 + 1.0 / 80.0), places=6)
        r = IO.design(M.get("petg"), M.get("tpu-95a"), "fair", 0.25, 0.2, (4, 4),
                      {"floor": 1.0, "wall": 1.0, "strip": 0})
        self.assertLess(r["candidates"][0]["min"], r["upper_mpa"])      # nothing beats the bound

    def test_a_flexible_pair_gets_a_long_transition(self):
        """PETG and TPU: a weave reaching 2 mm across goes first when one scores within 10 % of the best."""
        from pcbtestkit import interlock_opt as IO
        from pcbtestkit import material as M
        r = IO.design(M.get("petg"), M.get("tpu-95a"), "fair", 0.25, 0.2, (4, 4),
                      {"floor": 1.0, "wall": 1.0, "strip": 0})
        self.assertTrue(r["flexible"])
        best = r["candidates"][0]
        if any(c["long"] for c in r["candidates"]):
            self.assertGreaterEqual(best["transition_mm"], IO.FLEX_TRANSITION_MM - 1e-9)
            self.assertGreaterEqual(best["score"], IO.FLEX_SCORE)
        rigid = IO.design(M.get("petg"), M.get("pa-cf"), "fair", 0.25, 0.2, (4, 4),
                          {"floor": 1.0, "wall": 1.0, "strip": 0})
        self.assertFalse(rigid["flexible"])
        self.assertFalse(any(c["long"] for c in rigid["candidates"]))

    def test_the_orientation_follows_the_transition(self):
        from pcbtestkit.interlock import settings
        st = settings({}, 0.4, 0.25)
        self.assertTrue(st["auto_orientation"])
        pinned = settings({"orientation_deg": 45}, 0.4, 0.25)
        self.assertFalse(pinned["auto_orientation"])
        self.assertTrue(pinned["diagonal"])


class TestToFailure(unittest.TestCase):
    """The weave loaded past its first failure (interlock_nl), checked against published tests, and the architecture
    those tests point to: ITIL's interlocked bars and diagonal beams."""

    @staticmethod
    def _itil_materials():
        import math as _m
        sh = 1.0 / _m.sqrt(3.0)

        def S(t, z):
            return {"in_plane": t, "across_layers": z, "layer_shear": sh * z, "in_plane_shear": sh * t}
        # Kuipers et al., "ITIL", Additive Manufacturing 50 (2022), table 1: PLA and PP yield in and across layers
        return [(3500.0, 0.36), (220.0, 0.45)], [S(47.0, 33.0), S(10.5, 10.6)]

    def test_itil_benchmark(self):
        """ITIL's optimum straight cells (their table 2; PP does not bond to PLA): within 25 % of their finite-element
        results, and below the upper bound 1 / (1/47 + 1/10.5) = 8.6 MPa. Their tests reached 6 to 7 MPa."""
        from pcbtestkit.interlock_nl import progressive
        props, sts = self._itil_materials()
        for L, hf, wb, va, fe in ((3.6, 0.8, 2.58, 2.67, 6.17), (1.8, 0.6, 2.05, 1.35, 5.59)):
            r = progressive("itil", (0.6, wb, va, L - va, hf, 0.2), 0.0, 1, props, sts, 0.0, bonded=False)
            self.assertLess(abs(r["ultimate"] - fe), 0.25 * fe, (L, r["ultimate"]))
            self.assertLess(r["ultimate"], 8.6)

    def test_past_the_first_failure(self):
        """A rigid pair whose bond lets go first still carries more by its shape and the bond faces that hold."""
        from pcbtestkit import interlock_fe as FE
        from pcbtestkit import interlock_opt as IO
        from pcbtestkit import material as M
        from pcbtestkit.interlock_nl import progressive
        a, b = M.get("pa-cf"), M.get("petg")
        ratio = a["modulus_mpa"] / b["modulus_mpa"]
        props = [(a["modulus_mpa"], FE.NU_RIGID), (b["modulus_mpa"], FE.poisson_soft(ratio))]
        r = progressive("floor", [0.5, 0.5], 0.5, 1, props, [IO.strengths(a), IO.strengths(b)],
                        IO.bond_strength(a, b, "fair"))
        self.assertEqual(r["events"][0], "bond")
        self.assertGreater(r["ultimate"], 1.2 * r["first"])
        self.assertGreater(r["work"], 0.0)

    def test_a_wall_that_slides_apart_carries_nothing(self):
        """Without the bond, the bars in the grid's order leave a flat joint: it slides apart, reported as 0 MPa (not
        the meaningless strength of a cell held only by the solver's open springs)."""
        from pcbtestkit import interlock_fe as FE
        from pcbtestkit import interlock_nl as NL
        props, sts = self._itil_materials()
        orig = FE.cell_itil
        try:
            FE.cell_itil = lambda *x, **kw: orig(*x, **dict(kw, interlocked=False))
            r = NL.progressive("itil", (0.8, 0.8, 0.8, 0.8, 0.4, 0.4), 0.0, 1, props, sts, 0.0, bonded=False)
        finally:
            FE.cell_itil = orig
        self.assertEqual((r["ultimate"], r["events"]), (0.0, ["slides apart"]))

    def test_a_diagonal_wall_is_built_diagonal(self):
        """The builder makes the diagonal weave the optimiser picks: where the band edge cuts a 45-degree beam its
        end narrows to a point, and those tips are trimmed back to a printable square end instead of unravelling
        the beams (which left too little to pass the reach check, so it fell back to straight beams)."""
        from pcbtestkit import interlock as I
        from pcbtestkit.layered import Layered
        res = 0.1
        L = Layered(40, 80, res, ["pa-cf", "petg"])
        for j in range(80):
            for i in range(40):
                L.cols[j][i] = [(0, 320, 0 if i < 20 else 1)]
        st = I.settings({"boundary_avoidance_cells": 1, "orientation_deg": 45}, 0.4, res)
        rep = I.weave(L, 0, 1, st, designs=[{"wa": 6, "wb": 8, "hz": 40, "depth": 1, "s": 0, "diagonal": True}])
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["orientation"], "diagonal")
        self.assertGreaterEqual(min(rep["reach"]), 0.3)

    def test_a_diagonal_wall_holds_by_shape_one_period_deep(self):
        from pcbtestkit.interlock_fe import analyse
        b = analyse("wall_diag", 0.5, 0.16, 1, 40.0, "pull", True)
        d = analyse("wall_diag", 0.5, 0.16, 1, 40.0, "pull", False)
        self.assertGreater(d["stiffness"], 0.05 * b["stiffness"])

    def test_the_builder_puts_the_bars_in_the_interlocked_order(self):
        """Beside a wall the bar next to each body is the other material's, wherever the wall falls on the grid."""
        from pcbtestkit.interlock import settings, weave
        from pcbtestkit.layered import Layered, connected
        for wall_at in (30, 32):
            L = Layered(60, 40, 0.25, ["petg", "pa-cf"])
            for j in range(40):
                for i in range(60):
                    L.cols[j][i] = [(0, 600, 0 if i < wall_at else 1)]
            st = settings({"orientation_deg": 0, "boundary_avoidance_cells": 0}, 0.4, 0.25)
            r = weave(L, 0, 1, st, designs=[{"wa": 4, "wb": 4, "hz": 40, "depth": 1, "diagonal": False}])
            self.assertTrue(r["ok"], r)
            self.assertEqual(r["orientation"], "x/y")
            self.assertEqual((connected(L, 0), connected(L, 1)), (1, 1))

            def at(i, j, z):
                return next(m for z0, z1, m in L.cols[j][i] if z0 <= z < z1)
            z = 40 + 20 + int(round(r["z_offset_mm"] * 100))      # the middle of group 1: beams along Y
            self.assertEqual([at(i, 20, z) for i in range(wall_at - 4, wall_at)], [1] * 4, wall_at)
            self.assertEqual([at(i, 20, z) for i in range(wall_at, wall_at + 4)], [0] * 4, wall_at)

    def test_the_cache(self):
        import tempfile
        from pcbtestkit import interlock_nl as NL
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("PCBTESTKIT_CACHE")
            os.environ["PCBTESTKIT_CACHE"] = tmp
            try:
                calls = []
                for _ in range(2):
                    v = NL.cached("t", {"x": 1}, lambda: calls.append(1) or {"y": 2})
                self.assertEqual((v, len(calls)), ({"y": 2}, 1))
            finally:
                if old is None:
                    os.environ.pop("PCBTESTKIT_CACHE")
                else:
                    os.environ["PCBTESTKIT_CACHE"] = old
