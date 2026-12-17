"""Blender as a render engine (R2.1, 1.4.0): one Blender process per run draws every picture and frame from meshes.

The scene board of a picture is read as meshes the way the built-in renderer reads it (:func:`meshrender.scene_parts`:
the board alone and every part's model exported by KiCad once, the toolkit's own models from their files). Every mesh
is sent to Blender once (a binary file per mesh), then every picture is one line: which meshes, where, and KiCad's
camera (:class:`meshrender.Camera`), so a picture looks the same whichever engine drew it. Blender runs
``blender_scene.py`` in its own Python (nothing of PCB TestKit is imported there).

Blender is found by ``PCBTESTKIT_BLENDER``, the path saved in ~/.pcbtestkit/settings.json (``blender_path``), the
``blender`` command, or where its installers put it. Nothing is downloaded: without Blender the built-in renderer
draws instead (the run says so). The four presets (R2): draft and standard with Eevee, best with Eevee and more
samples, ray traced with Cycles (denoised); ``visuals.blender`` sets the engine, samples, denoising and device.
"""
from __future__ import annotations

import glob
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from array import array
from typing import Any, Dict, List, Optional, Sequence, Tuple

DOWNLOAD_URL = "https://www.blender.org/download/"
PREFIX = "PCBTK "
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blender_scene.py")

# R2's presets with Blender: the video's and the pictures' quality names (basic = draft, high = ray traced)
PRESETS: Dict[str, Dict[str, Any]] = {
    "basic": {"engine": "eevee", "samples": 8, "denoise": False},
    "standard": {"engine": "eevee", "samples": 32, "denoise": False},
    "best": {"engine": "eevee", "samples": 64, "denoise": False},
    "high": {"engine": "cycles", "samples": 128, "denoise": True},
    "ultra": {"engine": "cycles", "samples": 512, "denoise": True},
}
ENGINES = ("auto", "eevee", "cycles")
DEVICES = ("auto", "gpu", "cpu")


def _candidates() -> List[str]:
    out: List[str] = []
    w = shutil.which("blender")
    if w:
        out.append(w)
    if sys.platform == "darwin":
        out += ["/Applications/Blender.app/Contents/MacOS/Blender",
                os.path.expanduser("~/Applications/Blender.app/Contents/MacOS/Blender")]
    elif os.name == "nt":
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
            out += sorted(glob.glob(os.path.join(base, "Blender Foundation", "Blender*", "blender.exe")), reverse=True)
        store = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", "blender.exe")
        out.append(store)
    else:
        out += ["/usr/bin/blender", "/usr/local/bin/blender", "/snap/bin/blender"]
        out += sorted(glob.glob(os.path.expanduser("~/blender*/blender")), reverse=True)
        out += sorted(glob.glob("/opt/blender*/blender"), reverse=True)
    return out


def find_blender() -> Optional[str]:
    """The Blender program on this computer, or None (see the module's description for where it is looked for)."""
    env = os.environ.get("PCBTESTKIT_BLENDER")
    if env:
        return env if os.path.isfile(env) else None
    try:
        from . import settings
        saved = settings.load().get("blender_path")
    except Exception:  # noqa: BLE001 - a broken settings file: look further
        saved = None
    for p in ([saved] if saved else []) + _candidates():
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


_VERSIONS: Dict[Tuple[str, float], str] = {}


def blender_version(exe: str) -> str:
    """"Blender 4.2.1" (asked once per program file), "" when it does not answer."""
    try:
        key = (exe, os.path.getmtime(exe))
    except OSError:
        return ""
    if key not in _VERSIONS:
        try:
            r = subprocess.run([exe, "-b", "--factory-startup", "--version"], capture_output=True, timeout=120,
                               **_quiet())
            out = r.stdout.decode("utf-8", "replace") if isinstance(r.stdout, bytes) else (r.stdout or "")
            line = next((ln.strip() for ln in out.splitlines() if ln.strip().startswith("Blender")), "")
        except (OSError, subprocess.SubprocessError):
            line = ""
        _VERSIONS[key] = line
    return _VERSIONS[key]


def _quiet() -> Dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return {}


def job_settings(quality: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """What Blender renders with for ``quality``: the preset, then ``visuals.blender`` (engine, samples, denoise,
    device) where it is set."""
    from .meshrender import BG_BOTTOM, BG_TOP
    job = dict(PRESETS.get(quality) or PRESETS["standard"])
    c = cfg or {}
    eng = str(c.get("engine") or "auto").lower()
    if eng in ("eevee", "cycles"):
        if eng != job["engine"]:
            job["samples"] = 128 if eng == "cycles" else 32
        job["engine"] = eng
    try:
        n = int(c.get("samples") or 0)
    except (TypeError, ValueError):
        n = 0
    if n > 0:
        job["samples"] = max(1, min(4096, n))
    if "denoise" in c and c.get("denoise") is not None:
        job["denoise"] = bool(c.get("denoise"))
    dev = str(c.get("device") or "auto").lower()
    job["device"] = dev if dev in DEVICES else "auto"
    job["bg_top"], job["bg_bottom"] = list(BG_TOP), list(BG_BOTTOM)
    return job


def camera_request(cam: Any) -> Dict[str, Any]:
    """KiCad's camera (a :class:`meshrender.Camera`) as Blender's: its 4 x 4 world matrix (row by row), the field of
    view or the orthographic scale, and the two lights' directions in the world. The built-in renderer's view space
    (x right, y up, z towards the viewer) is Blender's camera space, so the camera sits at (0, 0, dist) there."""
    from .meshrender import _KEY
    r = cam.r                                        # world -> view rotation, row by row
    rt = [r[0], r[3], r[6], r[1], r[4], r[7], r[2], r[5], r[8]]     # its inverse (view -> world)
    sx, sy = cam.shift
    lx, ly, lz = cam.look
    p = (-sx, -sy, cam.dist)                         # the camera in view space (the pan moves the scene the other way)
    pos = (rt[0] * p[0] + rt[1] * p[1] + rt[2] * p[2] + lx,
           rt[3] * p[0] + rt[4] * p[1] + rt[5] * p[2] + ly,
           rt[6] * p[0] + rt[7] * p[1] + rt[8] * p[2] + lz)

    def world(d: Sequence[float]) -> List[float]:
        return [rt[0] * d[0] + rt[1] * d[1] + rt[2] * d[2], rt[3] * d[0] + rt[4] * d[1] + rt[5] * d[2],
                rt[6] * d[0] + rt[7] * d[1] + rt[8] * d[2]]
    m = [rt[0], rt[1], rt[2], pos[0], rt[3], rt[4], rt[5], pos[1], rt[6], rt[7], rt[8], pos[2], 0.0, 0.0, 0.0, 1.0]
    out: Dict[str, Any] = {"matrix": m, "clip": [max(0.05, cam.dist * 0.002), cam.dist * 40.0 + 1000.0],
                           "light": world(_KEY), "back": world((0.25, -0.2, 1.0))}
    if cam.persp:
        out["fov_y_deg"] = 2.0 * math.degrees(math.atan((cam.h / 2.0) / cam.f))
    else:
        out["ortho"] = True
        out["ortho_scale"] = cam.h / cam.k            # the height seen, in mm (Blender: sensor fit vertical)
    return out


def pack_meshes(meshes: Sequence[Any], path: str) -> List[Dict[str, Any]]:
    """Write meshes (:class:`meshrender.Mesh`) to ``path`` for Blender: every group's vertices as float32 x, y, z,
    then its triangles as uint32 indices, little-endian. Returns the groups' descriptions."""
    groups: List[Dict[str, Any]] = []
    with open(path, "wb") as fh:
        for m in meshes:
            nv, nt = len(m.v) // 3, len(m.f) // 3
            if nv == 0 or nt == 0:
                continue
            fv, fi = array("f", m.v[:3 * nv]), array("I", m.f[:3 * nt])
            if sys.byteorder != "little":
                fv.byteswap()
                fi.byteswap()
            fh.write(fv.tobytes())
            fh.write(fi.tobytes())
            groups.append({"rgb": [round(float(c), 4) for c in m.rgb], "alpha": round(float(m.alpha), 4),
                           "nv": nv, "nt": nt})
    return groups


class BlenderError(RuntimeError):
    pass


class Session:
    """One Blender process: meshes sent once, then one request per picture. Safe to use from several threads (one
    picture at a time: Blender itself uses every core or the GPU)."""

    def __init__(self, exe: str, job: Dict[str, Any], work_dir: str, log: Optional[List[str]] = None):
        self.exe, self.job, self.log = exe, job, log if log is not None else []
        self.dir = tempfile.mkdtemp(prefix="blender_", dir=work_dir if os.path.isdir(work_dir) else None)
        self.proc: Optional[subprocess.Popen] = None
        self.names: Dict[str, str] = {}               # mesh key -> its name in Blender
        self.used: Dict[str, int] = {}                # mesh key -> the last picture that used it
        self.pictures = 0
        self.lock = threading.Lock()
        self.info: Dict[str, Any] = {}
        self._lines: List[str] = []
        self._cv = threading.Condition()
        self.dead = False

    # -- the process --------------------------------------------------------------------------------------------- #
    def start(self) -> None:
        jf = os.path.join(self.dir, "job.json")
        with open(jf, "w", encoding="utf-8") as fh:
            json.dump(self.job, fh)
        err = open(os.path.join(self.dir, "blender.log"), "wb")
        try:
            self.proc = subprocess.Popen([self.exe, "-b", "--factory-startup", "-noaudio", "--python-exit-code", "1",
                                          "-P", SCRIPT, "--", jf], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=err, cwd=self.dir, **_quiet())
        finally:
            err.close()
        threading.Thread(target=self._reader, daemon=True).start()
        ans = self._answer(timeout=300.0)
        if not ans.get("ok"):
            raise BlenderError(ans.get("error") or "Blender did not start")
        self.info = ans
        self.log.append("Blender %s started (%s)" % (ans.get("version", "?"), ans.get("engine", "?")))

    def _reader(self) -> None:
        assert self.proc is not None and self.proc.stdout is not None
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            if line.startswith(PREFIX):
                with self._cv:
                    self._lines.append(line[len(PREFIX):])
                    self._cv.notify_all()
        with self._cv:
            self.dead = True
            self._cv.notify_all()

    def _answer(self, timeout: float) -> Dict[str, Any]:
        end = time.time() + timeout
        with self._cv:
            while not self._lines:
                left = end - time.time()
                if self.dead or left <= 0:
                    raise BlenderError("Blender %s" % ("stopped" if self.dead else "did not answer in %.0f s" % timeout))
                self._cv.wait(min(left, 1.0))
            line = self._lines.pop(0)
        try:
            ans = json.loads(line)
        except ValueError:
            raise BlenderError("Blender's answer could not be read: %r" % line[:200])
        for n in ans.get("notes") or []:
            self.log.append("Blender: %s" % n)
        return ans

    def _ask(self, req: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        if self.proc is None:
            self.start()
        assert self.proc is not None and self.proc.stdin is not None
        try:
            self.proc.stdin.write((json.dumps(req) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except (OSError, ValueError) as e:
            raise BlenderError("Blender stopped: %r" % e)
        return self._answer(timeout)

    # -- meshes and pictures ------------------------------------------------------------------------------------- #
    def _mesh(self, key: str, meshes: Sequence[Any]) -> Optional[str]:
        name = self.names.get(key)
        if name is None:
            name = "m%d" % len(self.names)
            path = os.path.join(self.dir, name + ".bin")
            groups = pack_meshes(meshes, path)
            if not groups:
                self.names[key] = ""
                return None
            ans = self._ask({"op": "mesh", "name": name, "file": path, "groups": groups}, timeout=600.0)
            try:
                os.remove(path)
            except OSError:
                pass
            if not ans.get("ok"):
                raise BlenderError(ans.get("error") or "Blender could not load a mesh")
            self.names[key] = name
        self.used[key] = self.pictures
        return name or None

    def picture(self, png: str, w: int, h: int, cam: Any, parts: Sequence[Tuple[str, Sequence[Any], Any]],
                timeout: float = 1800.0) -> Dict[str, Any]:
        """Draw ``parts`` ((key, meshes, 3 x 4 placement or None)) seen by ``cam`` into ``png``."""
        with self.lock:
            if self.dead:
                raise BlenderError("Blender stopped")
            objects = []
            for key, ms, a in parts:
                name = self._mesh(key, ms)
                if name:
                    objects.append([name, list(a) if a is not None else None])
            req = {"op": "frame", "png": os.path.abspath(png), "w": int(w), "h": int(h),
                   "camera": camera_request(cam), "objects": objects}
            req["light"] = req["camera"]["light"]
            ans = self._ask(req, timeout)
            self.pictures += 1
            self._forget()
            if not ans.get("ok"):
                raise BlenderError(ans.get("error") or "Blender could not draw %s" % os.path.basename(png))
            return ans

    def _forget(self) -> None:
        """Meshes of one frame only (the clay, a part in motion): dropped from Blender when no picture used them for
        a while, so a long video does not fill its memory."""
        old = [k for k, n in self.used.items() if self.pictures - n > 8 and self.names.get(k)]
        if len(self.names) < 200 or not old:
            return
        names = [self.names.pop(k) for k in old]
        for k in old:
            self.used.pop(k, None)
        try:
            self._ask({"op": "forget", "names": names}, timeout=120.0)
        except BlenderError:
            pass

    def close(self) -> None:
        p, self.proc = self.proc, None
        if p is not None:
            try:
                if not self.dead and p.stdin is not None:
                    p.stdin.write(b'{"op": "quit"}\n')
                    p.stdin.flush()
                p.wait(timeout=30)
            except (OSError, ValueError, subprocess.SubprocessError):
                try:
                    p.kill()
                    p.wait(timeout=10)
                except (OSError, subprocess.SubprocessError):
                    pass
            for fh in (p.stdin, p.stdout):
                try:
                    if fh is not None:
                        fh.close()
                except OSError:
                    pass
        shutil.rmtree(self.dir, ignore_errors=True)


def status() -> Dict[str, Any]:
    """Is Blender here? {"found", "path", "version", "download"} for the windows and ``pcbtestkit doctor``."""
    exe = find_blender()
    return {"found": bool(exe), "path": exe, "version": blender_version(exe) if exe else "", "download": DOWNLOAD_URL}
