"""1.4.0: Blender as a render engine (R2.1), the engine choice saved as your default (R3), render time estimates (R3.1).

Blender itself is not needed: a stand-in program speaks the same protocol (meshes once, one request per picture) and
writes plain pictures; blender_scene.py (the script Blender runs) is run against a stand-in of Blender's Python API.
"""
import json
import math
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbtestkit import blender as B  # noqa: E402
from pcbtestkit import kicad_writer as W  # noqa: E402
from pcbtestkit import meshrender as MR  # noqa: E402
from pcbtestkit import rendertime as RT  # noqa: E402
from pcbtestkit.visuals import Renderer, model_footprint, remember_render_choice, render_choice, scene_model  # noqa: E402

FAKE = r'''
import json, os, struct, sys, zlib
args = sys.argv[1:]
if "--version" in args:
    print("Blender 9.9.9 (stand-in)")
    sys.exit(0)
log = os.environ.get("FAKE_BLENDER_LOG")
mode = os.environ.get("FAKE_BLENDER_MODE", "ok")
if mode == "nostart":
    sys.exit(1)
job = json.load(open(args[args.index("--") + 1], encoding="utf-8"))

def say(o):
    sys.stdout.write("PCBTK " + json.dumps(o) + "\n")
    sys.stdout.flush()

def note(o):
    if log:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(o) + "\n")

def png(path, w, h):
    raw = b"".join(b"\x00" + b"\x80\x90\xa0" * w for _ in range(h))
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                 chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))

note({"op": "start", "job": job})
say({"ok": True, "ready": True, "version": "9.9.9", "engine": job["engine"]})
for line in sys.stdin:
    req = json.loads(line)
    op = req.get("op")
    if op == "quit":
        note({"op": "quit"})
        say({"ok": True})
        break
    if op == "mesh":
        size = os.path.getsize(req["file"])
        want = sum(12 * g["nv"] + 12 * g["nt"] for g in req["groups"])
        note({"op": "mesh", "name": req["name"], "size_ok": size == want, "groups": len(req["groups"])})
        say({"ok": size == want, "error": None if size == want else "size %d != %d" % (size, want)})
    elif op == "frame":
        if mode == "crash":
            sys.exit(3)
        note({"op": "frame", "png": req["png"], "objects": req["objects"], "camera": req["camera"]})
        png(req["png"], req["w"], req["h"])
        say({"ok": True, "seconds": 0.01, "engine": job["engine"]})
    else:
        note({"op": op, "names": req.get("names")})
        say({"ok": True})
'''


def fake_blender(folder):
    py = os.path.join(folder, "fake_blender.py")
    with open(py, "w", encoding="utf-8") as fh:
        fh.write(FAKE)
    if os.name == "nt":
        exe = os.path.join(folder, "blender.bat")
        with open(exe, "w", encoding="utf-8") as fh:
            fh.write('@"%s" "%s" %%*\r\n' % (sys.executable, py))
    else:
        exe = os.path.join(folder, "blender")
        with open(exe, "w", encoding="utf-8") as fh:
            fh.write("#!%s\n" % sys.executable + FAKE)
        os.chmod(exe, 0o755)
    return exe


def block(z0=0.0, h=4.0, s=4.0):
    v = [(x, y, z) for z in (z0, z0 + h) for y in (-s / 2, s / 2) for x in (-s / 2, s / 2)]
    f = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return v, f


def scene(folder, blocks):
    sd = os.path.join(folder, "scenes")
    os.makedirs(sd, exist_ok=True)
    items = [W.gr_rect(100, 100, 200, 160, "Edge.Cuts", 0.1)]
    for name, x, y in blocks:
        v, f = block()
        items.append(model_footprint(name.upper(), x, y, scene_model(sd, "m_" + name, [(v, f, (0.9, 0.5, 0.1))])))
    p = os.path.join(folder, "scene.kicad_pcb")
    with open(p, "w") as fh:
        fh.write(W.board([], items, thickness=1.6))
    return p


class _Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pcbtk_bl_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        keys = ("PCBTESTKIT_HOME", "PCBTESTKIT_BLENDER", "PCBTESTKIT_NO_KICAD_3D", "PCBTESTKIT_RENDERER",
                "FAKE_BLENDER_LOG", "FAKE_BLENDER_MODE", "PCBTESTKIT_NO_GPU")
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
        os.environ["PCBTESTKIT_NO_KICAD_3D"] = "1"          # the board as a slab: fast, the same everywhere
        os.environ["PCBTESTKIT_NO_GPU"] = "1"               # the processor's renderer: the same everywhere
        self.log = os.path.join(self.tmp, "blender.log")
        os.environ["FAKE_BLENDER_LOG"] = self.log

    def ops(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log, encoding="utf-8") as fh:
            return [json.loads(ln) for ln in fh if ln.strip()]


class TestBlenderHost(_Env):
    def test_found_by_the_environment_variable_and_settings(self):
        exe = fake_blender(self.tmp)
        os.environ["PCBTESTKIT_BLENDER"] = exe
        self.assertEqual(B.find_blender(), exe)
        self.assertIn("9.9.9", B.blender_version(exe))
        st = B.status()
        self.assertTrue(st["found"])
        self.assertEqual(st["download"], B.DOWNLOAD_URL)
        os.environ["PCBTESTKIT_BLENDER"] = os.path.join(self.tmp, "nothing-here")
        self.assertIsNone(B.find_blender())
        self.assertFalse(B.status()["found"])
        os.environ.pop("PCBTESTKIT_BLENDER")
        from pcbtestkit import settings
        settings.save({"blender_path": exe})
        self.assertEqual(B.find_blender(), exe)

    def test_presets_and_settings(self):
        self.assertEqual(B.job_settings("basic")["engine"], "eevee")
        hi = B.job_settings("high")
        self.assertEqual((hi["engine"], hi["denoise"]), ("cycles", True))
        self.assertLess(B.job_settings("basic")["samples"], B.job_settings("best")["samples"])
        j = B.job_settings("standard", {"engine": "cycles", "samples": 300, "denoise": False, "device": "cpu"})
        self.assertEqual((j["engine"], j["samples"], j["denoise"], j["device"]), ("cycles", 300, False, "cpu"))
        self.assertEqual(B.job_settings("standard", {"engine": "cycles"})["samples"], 128)
        self.assertEqual(B.job_settings("standard", {"device": "warp"})["device"], "auto")
        self.assertEqual(len(B.job_settings("best")["bg_top"]), 3)

    def test_the_camera_sees_what_kicads_camera_sees(self):
        """Blender's camera (its matrix, field of view or scale) projects every point where the built-in renderer's
        KiCad camera does, so a picture is framed the same whichever engine draws it."""
        cases = [{"side": "top"}, {"side": "top", "perspective": True},
                 {"side": "top", "rotate": "-40,0,25", "perspective": True, "pan": "0,1,0"},
                 {"side": "top", "rotate": "-40,0,25", "perspective": True, "pivot": "2,1,0.5", "zoom": 1.5},
                 {"side": "bottom", "rotate": "-40,0,155", "perspective": True}, {"side": "bottom"}]
        pts = [(110.0, -110.0, 1.8), (190.0, -150.0, 16.8), (130.0, -120.0, -10.4)]
        for kw in cases:
            cam = MR.Camera(800, 500, (100.0, 100.0, 200.0, 160.0), 1.6, **kw)
            c = B.camera_request(cam)
            m = c["matrix"]
            rot = [[m[0], m[1], m[2]], [m[4], m[5], m[6]], [m[8], m[9], m[10]]]
            pos = (m[3], m[7], m[11])
            for row in rot:                                   # a rotation: Blender takes it as it is
                self.assertAlmostEqual(sum(v * v for v in row), 1.0, places=6)
            for p in pts:
                d = [p[i] - pos[i] for i in range(3)]
                cs = [sum(rot[i][j] * d[i] for i in range(3)) for j in range(3)]   # world -> camera: R^T
                if kw.get("perspective"):
                    f = 250.0 / math.tan(math.radians(c["fov_y_deg"]) / 2.0)
                    x, y = 400.0 + f * cs[0] / -cs[2], 250.0 - f * cs[1] / -cs[2]
                else:
                    k = 500.0 / c["ortho_scale"]
                    x, y = 400.0 + cs[0] * k, 250.0 - cs[1] * k
                xs, ys, _n, _v = cam.project(list(p))
                self.assertAlmostEqual(x, xs[0], places=4, msg=kw)
                self.assertAlmostEqual(y, ys[0], places=4, msg=kw)
                self.assertLess(cs[2], 0.0, msg=kw)          # in front of the camera
            self.assertEqual(len(c["light"]), 3)

    def test_meshes_are_packed_for_blender(self):
        ms = [MR.Mesh([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2], (1.0, 0.5, 0.0), 0.5),
              MR.Mesh([], [], (0, 0, 0)), MR.Mesh([0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0], [0, 1, 2, 1, 3, 2], (0, 1, 0))]
        p = os.path.join(self.tmp, "m.bin")
        groups = B.pack_meshes(ms, p)
        self.assertEqual([(g["nv"], g["nt"]) for g in groups], [(3, 1), (4, 2)])
        self.assertEqual(os.path.getsize(p), 12 * 3 + 12 * 1 + 12 * 4 + 12 * 2)
        self.assertEqual(groups[0]["alpha"], 0.5)


class TestBlenderRenders(_Env):
    def test_meshes_sent_once_then_one_request_per_picture(self):
        os.environ["PCBTESTKIT_BLENDER"] = fake_blender(self.tmp)
        board = scene(self.tmp, [("a", 120, 120), ("b", 170, 140)])
        rd = Renderer(self.tmp, 320, 200, quality="standard", renderer="blender", blender={"samples": 12})
        pngs = [os.path.join(self.tmp, "p%d.png" % i) for i in range(3)]
        for i, png in enumerate(pngs):
            self.assertTrue(rd.render(board, png, rotate="-40,0,%d" % (20 + 5 * i), perspective=True))
        rd.note_batch(pngs, 1.5)
        rd.close()
        ops = self.ops()
        self.assertEqual(ops[0]["op"], "start")
        self.assertEqual(ops[0]["job"]["samples"], 12)
        self.assertEqual(ops[0]["job"]["engine"], "eevee")
        meshes = [o for o in ops if o["op"] == "mesh"]
        frames = [o for o in ops if o["op"] == "frame"]
        self.assertEqual(len(frames), 3)
        self.assertTrue(all(o["size_ok"] for o in meshes))
        self.assertEqual(len(meshes), len({n for f in frames for n, _a in f["objects"]}))   # each mesh once
        self.assertLessEqual(len(meshes), 3)                 # the slab and the two blocks' model (one file each)
        self.assertEqual(ops[-1]["op"], "quit")
        self.assertEqual({rd.drawn_by[os.path.basename(p)] for p in pngs}, {"blender"})
        self.assertNotEqual(frames[0]["camera"]["matrix"], frames[1]["camera"]["matrix"])
        rate, measured = RT.per_picture("blender", "standard", 320, 200)
        self.assertTrue(measured)
        self.assertAlmostEqual(rate, 0.5, places=3)          # 1.5 s for 3 pictures
        rd.write_log(os.path.join(self.tmp, "render.log"))
        with open(os.path.join(self.tmp, "render.log"), encoding="utf-8") as fh:
            self.assertIn("drawn by Blender", fh.read())

    def test_without_blender_the_built_in_renderer_draws(self):
        os.environ["PCBTESTKIT_BLENDER"] = os.path.join(self.tmp, "no-blender")
        board = scene(self.tmp, [("a", 120, 120)])
        rd = Renderer(self.tmp, 160, 100, quality="basic", renderer="blender")
        self.assertTrue(rd.available)
        png = os.path.join(self.tmp, "p.png")
        self.assertTrue(rd.render(board, png))
        self.assertEqual(rd.drawn_by["p.png"], "builtin")
        self.assertTrue(any("not installed" in ln and B.DOWNLOAD_URL in ln for ln in rd.log))
        rd.close()

    def test_a_blender_that_fails_is_not_asked_again(self):
        os.environ["PCBTESTKIT_BLENDER"] = fake_blender(self.tmp)
        os.environ["FAKE_BLENDER_MODE"] = "crash"
        board = scene(self.tmp, [("a", 120, 120)])
        rd = Renderer(self.tmp, 160, 100, quality="basic", renderer="blender")
        for i in range(2):
            self.assertTrue(rd.render(board, os.path.join(self.tmp, "p%d.png" % i)))
        rd.close()
        self.assertEqual(rd.drawn_by["p0.png"], "builtin")
        self.assertEqual(rd.drawn_by["p1.png"], "builtin")
        self.assertEqual(len([o for o in self.ops() if o["op"] == "start"]), 1)
        self.assertTrue(any("Blender could not draw" in ln for ln in rd.log))

    def test_side_views_go_to_another_renderer(self):
        os.environ["PCBTESTKIT_BLENDER"] = fake_blender(self.tmp)
        rd = Renderer(self.tmp, 160, 100, quality="basic", renderer="blender")
        self.assertIsNone(rd._render_blender(scene(self.tmp, []), os.path.join(self.tmp, "s.png"), "front", None, 1.0,
                                             None, None, "basic", False, None, None))
        self.assertFalse(getattr(rd, "blender_broken", False))
        rd.close()


class TestEngineChoice(_Env):
    def test_auto_follows_the_saved_default(self):
        self.assertEqual(render_choice({"visuals": {"renderer": "auto"}})["renderer"], "auto")
        remember_render_choice("blender", {"engine": "cycles", "samples": 64})
        rc = render_choice({"visuals": {"renderer": "auto"}})
        self.assertEqual((rc["renderer"], rc["from"]), ("blender", "default"))
        self.assertEqual(rc["blender"]["engine"], "cycles")
        rc = render_choice({"visuals": {"renderer": "auto", "blender": {"engine": "eevee"}}})
        self.assertEqual(rc["blender"]["engine"], "eevee")        # the board's own settings first
        self.assertEqual(render_choice({"visuals": {"renderer": "kicad"}})["renderer"], "kicad")
        self.assertEqual(render_choice(None)["renderer"], "blender")
        remember_render_choice("auto")
        self.assertEqual(render_choice(None)["renderer"], "auto")

    def test_the_config_has_blender_settings(self):
        from pcbtestkit.config import DEFAULTS
        vb = DEFAULTS["visuals"]["blender"]
        self.assertEqual(set(vb), {"engine", "samples", "denoise", "device"})
        self.assertIn(vb["engine"], B.ENGINES)
        self.assertIn(vb["device"], B.DEVICES)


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


class _Any:
    """Blender's Python API, as far as blender_scene.py needs it: anything goes, nothing is drawn."""

    def __init__(self, *a, **k):
        self.__dict__["_d"] = {}

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        d = self.__dict__["_d"]
        if name not in d:
            d[name] = _Any()
        return d[name]

    def __setattr__(self, name, value):
        self.__dict__["_d"][name] = value

    def __call__(self, *a, **k):
        return _Any()

    def __getitem__(self, k):
        return _Any()

    def __iter__(self):
        return iter([])

    def __contains__(self, k):
        return True

    def get(self, *a):
        return _Any()


class TestBlenderScript(_Env):
    def test_the_script_answers_every_request(self):
        """blender_scene.py run against a stand-in of bpy: a mesh, a frame, forget and quit are all answered."""
        sys.path.insert(0, os.path.join(ROOT, "pcbtestkit"))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, "pcbtestkit"))
        import importlib
        bpy = _Any()
        made = []

        def render(write_still=False):
            made.append(bpy.context.scene.render.filepath)
        bpy.ops.render.render = render
        mathutils = _Any()
        mathutils.Matrix = lambda rows: list(rows)
        with mock.patch.dict(sys.modules, {"bpy": bpy, "mathutils": mathutils}):
            bs = importlib.import_module("blender_scene")
            job = os.path.join(self.tmp, "job.json")
            with open(job, "w") as fh:
                json.dump(B.job_settings("high"), fh)
            mesh = os.path.join(self.tmp, "m0.bin")
            groups = B.pack_meshes([MR.Mesh([0, 0, 0, 1, 0, 0, 0, 1, 0], [0, 1, 2], (1, 0, 0), 0.4)], mesh)
            cam = B.camera_request(MR.Camera(64, 40, (0, 0, 10, 10), 1.6, perspective=True))
            reqs = [{"op": "mesh", "name": "m0", "file": mesh, "groups": groups},
                    {"op": "frame", "png": os.path.join(self.tmp, "f.png"), "w": 64, "h": 40, "camera": cam,
                     "light": cam["light"], "objects": [["m0", None], ["m0", [1, 0, 0, 5, 0, 1, 0, 0, 0, 0, 1, 0]]]},
                    {"op": "forget", "names": ["m0"]}, {"op": "what"}, {"op": "quit"}]
            out = []
            with mock.patch.object(sys, "argv", ["blender", "--", job]), \
                    mock.patch.object(sys, "stdin", [json.dumps(r) + "\n" for r in reqs]), \
                    mock.patch.object(bs, "say", out.append):
                bs.main()
            sys.modules.pop("blender_scene", None)
        self.assertTrue(out[0]["ok"] and out[0]["ready"])
        self.assertEqual(out[0]["engine"], "cycles")
        self.assertEqual(out[1], {"ok": True, "triangles": 1})
        self.assertTrue(out[2]["ok"], out[2])
        self.assertEqual(out[2]["engine"], "cycles")
        self.assertTrue(out[3]["ok"])
        self.assertFalse(out[4]["ok"])
        self.assertTrue(out[5].get("bye"))
        self.assertEqual(len(made), 1)


if __name__ == "__main__":
    unittest.main()
