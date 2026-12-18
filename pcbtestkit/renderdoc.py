"""Renders that can be trusted (B7, B8): a PNG reader for the visibility check, the check itself, and the render
doctor (``pcbtestkit doctor renders``).

The visibility check counts the pixels of a jig's colour (the orange the scenes give every printed jig) in a
picture that should show one. A jig that is missing (a cached older mesh, a mesh kicad-cli did not load, faces
turned the wrong way, a path it could not read) leaves none, and the picture is rendered again with a fresh cache;
when the jig is still missing, the picture is left out and the guide and ``visuals/render.log`` say so. A board is
never shown without its jig.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from typing import Any, Dict, List, Optional, Tuple

JIG_HUE = (20.0, 42.0)          # the scenes' jig orange (0.95, 0.55, 0.12) is hue 31; shading keeps it in here
MIN_JIG_SHARE = 0.004           # a picture of a jig shows at least this share of jig-coloured pixels


# ----------------------------------------------------------------------------------------------------------- #
# A small PNG reader (8-bit RGB / RGBA / grey, not interlaced: what kicad-cli writes)
# ----------------------------------------------------------------------------------------------------------- #
def read_png(path: str) -> Tuple[int, int, int, bytes]:
    """(width, height, channels, raw pixel rows without filter bytes)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat = 8, []
    w = h = bits = ctype = inter = 0
    while pos < len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        if tag == b"IHDR":
            w, h, bits, ctype, _c, _f, inter = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            idat.append(body)
        elif tag == b"IEND":
            break
        pos += 12 + ln
    if bits != 8 or inter or ctype not in (0, 2, 4, 6):
        raise ValueError("unsupported PNG (bits %d, colour type %d, interlace %d)" % (bits, ctype, inter))
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(b"".join(idat))
    stride = w * ch
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        ft = raw[p]
        line = bytearray(raw[p + 1:p + 1 + stride])
        p += 1 + stride
        if ft == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 255
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif ft == 3:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif ft == 4:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                b, c = prev[i], (prev[i - ch] if i >= ch else 0)
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 255
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, ch, bytes(out)


def hue_share(path: str, hue: Tuple[float, float] = JIG_HUE, min_sat: float = 0.35, step: int = 2) -> float:
    """Share of pixels whose hue lies in ``hue`` (degrees) and whose saturation is at least ``min_sat``."""
    w, h, ch, px = read_png(path)
    if ch < 3:
        return 0.0
    hit = tot = 0
    for y in range(0, h, step):
        row = y * w * ch
        for x in range(0, w, step):
            i = row + x * ch
            r, g, b = px[i], px[i + 1], px[i + 2]
            mx, mn = max(r, g, b), min(r, g, b)
            tot += 1
            if mx < 40 or mx - mn < min_sat * mx:
                continue
            d = float(mx - mn)
            if mx == r:
                hh = 60.0 * (((g - b) / d) % 6)
            elif mx == g:
                hh = 60.0 * ((b - r) / d + 2)
            else:
                hh = 60.0 * ((r - g) / d + 4)
            if hue[0] <= hh <= hue[1]:
                hit += 1
    return hit / float(max(1, tot))


def distinct_colours(path: str, step: int = 7) -> int:
    w, h, ch, px = read_png(path)
    seen = set()
    for y in range(0, h, step):
        for x in range(0, w, step):
            i = (y * w + x) * ch
            seen.add(px[i:i + min(3, ch)])
            if len(seen) > 300:
                return len(seen)
    return len(seen)


def jig_visible(path: str) -> Tuple[bool, float]:
    """(the picture shows a jig, the share of jig-coloured pixels)."""
    try:
        s = hue_share(path)
    except (OSError, ValueError, zlib.error):
        return False, 0.0
    return s >= MIN_JIG_SHARE, round(s, 4)


# ----------------------------------------------------------------------------------------------------------- #
# The render doctor
# ----------------------------------------------------------------------------------------------------------- #
def _last(text: Any, n: int = 12) -> List[str]:
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return [ln for ln in (text or "").strip().splitlines()][-n:]


def _step(name: str, args: List[str], env: Optional[Dict[str, str]] = None, timeout: int = 300,
          cwd: Optional[str] = None) -> Dict[str, Any]:
    from .kicad_cli import QUIET
    t0 = time.time()
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout, env=env, cwd=cwd, **QUIET)
        return {"step": name, "command": args, "exit": r.returncode, "seconds": round(time.time() - t0, 1),
                "out": _last(r.stdout), "err": _last(r.stderr)}
    except (OSError, subprocess.SubprocessError) as e:
        return {"step": name, "command": args, "exit": None, "seconds": round(time.time() - t0, 1), "error": repr(e)}


def _test_boards(folder: str, lib_var: Optional[str]) -> Tuple[str, str, str]:
    """A one-part board with a library 3D model, and a scene board with a small jig mesh (orange) on it."""
    from . import kicad_writer as W
    from .visuals import scene_model
    model = "${%s}/Resistor_THT.3dshapes/R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal.wrl" % (lib_var or
                                                                                                  "KICAD8_3DMODEL_DIR")
    pads = [W.pad("1", "thru_hole", "circle", 0, 0, 1.6, 1.6, ["*.Cu", "*.Mask"], drill=0.8),
            W.pad("2", "thru_hole", "circle", 10.16, 0, 1.6, 1.6, ["*.Cu", "*.Mask"], drill=0.8)]
    items = [W.gr_rect(90, 90, 120, 110, "Edge.Cuts", 0.1),
             W.footprint("Resistor_THT:R_Axial", 100, 100, "R1", "10k", pads, attr=("through_hole",), models=[model])]
    lib = os.path.join(folder, "doctor-library-model.kicad_pcb")
    with open(lib, "w", encoding="utf-8") as fh:
        fh.write(W.board([], items, thickness=1.6))
    v = [(0, 0, 0), (20, 0, 0), (20, 14, 0), (0, 14, 0), (0, 0, 6), (20, 0, 6), (20, 14, 6), (0, 14, 6)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    wrl = scene_model(folder, "doctor_jig", [(v, f, (0.95, 0.55, 0.12))])
    from .visuals import model_footprint
    items2 = [W.gr_rect(90, 90, 120, 110, "Edge.Cuts", 0.1), model_footprint("JIG", 95, 107, wrl, offset=(0, 0, 1.6))]
    scene = os.path.join(folder, "doctor-scene-model.kicad_pcb")
    with open(scene, "w", encoding="utf-8") as fh:
        fh.write(W.board([], items2, thickness=1.6))
    return lib, scene, wrl


def run(out_dir: Optional[str] = None, keep: bool = False) -> Dict[str, Any]:
    """Every step a guide's pictures and the video need, run once, with its command, exit code and last lines:
    kicad-cli and its version, KiCad's settings folder, the 3D library path variables, a render of a library
    model and of a scene model (each checked to show its model), ffmpeg and KiCad's Python. Writes
    ``render-doctor.json`` in ``out_dir`` (default: a temporary folder, removed unless ``keep``)."""
    from .kicad_cli import find_kicad_cli, kicad_version
    from .video import find_ffmpeg, kicad_python
    from .visuals import Renderer, kicad_user_config_dir, model_dirs
    folder = out_dir or tempfile.mkdtemp(prefix="pcbtk-doctor-")
    os.makedirs(folder, exist_ok=True)
    rep: Dict[str, Any] = {"platform": platform.platform(), "python": sys.version.split()[0], "steps": [],
                           "problems": []}
    cli = find_kicad_cli()
    rep["kicad_cli"] = cli
    if not cli:
        rep["problems"].append("kicad-cli not found: install KiCad 8 or later, or put kicad-cli on the PATH")
    else:
        ver = kicad_version(cli) or ""
        rep["kicad_version"] = ver
        import re
        m = re.search(r"(\d+)\.(\d+)", ver)
        mv = "%s.%s" % (m.group(1), m.group(2)) if m else "10.0"
        rep["settings_folder"] = kicad_user_config_dir(mv)
        if not rep["settings_folder"]:
            rep["problems"].append("KiCad's settings folder for %s was not found (run KiCad once)" % mv)
        dirs = model_dirs(mv)
        rep["model_dirs"] = dirs
        if not dirs:
            rep["problems"].append("no 3D model library found: set KICAD%s_3DMODEL_DIR (KiCad: Preferences > "
                                   "Configure Paths)" % mv.split(".")[0])
        rd = Renderer(folder, 640, 400, quality="basic")
        lib_var = next(iter(dirs), None)
        lib, scene, _wrl = _test_boards(folder, lib_var)
        for name, board, check in (("library model", lib, "colours"), ("scene model", scene, "jig")):
            png = os.path.join(folder, "doctor-%s.png" % name.replace(" ", "-"))
            args = [cli, "pcb", "render", "-o", png, "-w", "640", "-h", "400", "--side", "top", "--quality", "basic",
                    "--background", "opaque", "--rotate", "-40,0,25", board]
            st = _step("render a %s" % name, args, rd.env_for("basic"))
            st["png"] = os.path.basename(png)
            st["exists"] = os.path.exists(png)
            if st["exists"]:
                if check == "jig":
                    ok, share = jig_visible(png)
                    st.update(shows_model=ok, jig_share=share)
                else:
                    st["shows_model"] = distinct_colours(png) > 20
            if not st.get("exists") or not st.get("shows_model"):
                rep["problems"].append("the %s render %s" % (name, "was not written" if not st["exists"] else
                                                             "does not show its model"))
            rep["steps"].append(st)
    # R4: the GPU renderer (a note, not a problem: without it the processor draws)
    from . import glrender as GR
    import time as _t
    t0 = _t.time()
    gp = GR.probe() if not os.environ.get("PCBTESTKIT_NO_GPU") else {"ok": False, "error": "PCBTESTKIT_NO_GPU is set"}
    gp["seconds"] = round(_t.time() - t0, 2)
    gp["log"] = GR.log_path()
    if gp.get("ok") and not gp.get("software"):
        try:
            png = os.path.join(folder, "doctor-gpu.png")
            lib, scene, _wrl = _test_boards(folder, None)
            s = GR.Server()
            try:
                ans = s.picture(board=scene, png=png, w=640, h=400, rotate="-40,0,25", quality="high",
                                kicad=bool(cli))
            finally:
                s.close()
            gp["picture"] = {"ok": bool(ans.get("ok")), "error": ans.get("error"), "png": os.path.basename(png),
                             "shows_model": bool(ans.get("ok")) and jig_visible(png)[0]}
        except Exception as e:  # noqa: BLE001 - reported
            gp["picture"] = {"ok": False, "error": repr(e)}
    rep["gpu"] = gp
    ff = find_ffmpeg()
    rep["ffmpeg"] = ff
    if ff:
        rep["steps"].append(_step("ffmpeg", [ff, "-hide_banner", "-version"], timeout=60))
    else:
        rep["problems"].append("ffmpeg not found: the video needs it (the pictures do not)")
    kp = kicad_python()
    rep["kicad_python"] = kp
    if kp:
        rep["steps"].append(_step("KiCad's Python with wx (captions)", [kp, "-c", "import wx, sys; print(wx.version(), "
                                                                               "sys.version.split()[0])"], timeout=120))
        # the way the background jobs and the captions start it: from another folder, without PYTHONPATH
        from .launch import module_cmd
        bare = {k: v for k, v in os.environ.items() if k.upper() != "PYTHONPATH"}
        rep["steps"].append(_step("KiCad's Python runs PCB TestKit (background jobs)",
                                  module_cmd(kp, "launch", ["--check"]), env=bare, timeout=120, cwd=folder))
    else:
        rep["problems"].append("KiCad's Python was not found: the video's captions need it (wxPython)")
    for st in rep["steps"]:
        if st.get("exit") not in (0,):
            rep["problems"].append("%s failed (exit %s): %s" % (st["step"], st.get("exit"), "; ".join(
                (st.get("err") or st.get("out") or [st.get("error", "")])[-2:])))
    if os.name == "nt":
        longest = max([len(os.path.join(folder, "scenes", "kc_best", "10.0", "3d_viewer.json"))] + [0])
        rep["windows"] = {"long_paths": longest > 240, "path_chars": longest}
        if longest > 240:
            rep["problems"].append("the project folder is so deep that KiCad's files pass 260 characters: move it closer "
                                   "to the drive's root, or turn on long paths in Windows")
    rep["ok"] = not rep["problems"]
    path = os.path.join(folder, "render-doctor.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, indent=1)
    rep["report"] = path
    if not keep and not out_dir:
        shutil.rmtree(folder, ignore_errors=True)
        rep["report"] = None
    return rep


def cli(args) -> int:
    rep = run(args.out, keep=bool(args.keep or args.out))
    if args.json:
        print(json.dumps(rep, indent=1, default=str))
    else:
        print("kicad-cli   %s %s" % (rep.get("kicad_cli") or "not found", rep.get("kicad_version", "")))
        print("settings    %s" % (rep.get("settings_folder") or "not found"))
        print("3D models   %s" % (", ".join("%s=%s" % kv for kv in (rep.get("model_dirs") or {}).items()) or "not found"))
        gp = rep.get("gpu") or {}
        if gp.get("ok"):
            pic = gp.get("picture") or {}
            print("GPU         %s, OpenGL %s%s%s" % (gp.get("renderer"), gp.get("version"),
                                                   " (software: the processor draws)" if gp.get("software") else "",
                                                   "" if not pic else "; ray traced test picture %s" % (
                                                       "shows its model" if pic.get("shows_model") else
                                                       "FAILED: %s" % (pic.get("error") or "no model in it"))))
        else:
            print("GPU         none (%s): the processor draws; details in %s" % (gp.get("error"), gp.get("log")))
        for st in rep["steps"]:
            print("%-34s exit %-4s %5.1f s%s" % (st["step"], st.get("exit"), st.get("seconds", 0.0),
                                                 ("  shows its model" if st.get("shows_model") else
                                                  "  DOES NOT SHOW ITS MODEL") if "shows_model" in st else ""))
        for p in rep["problems"]:
            print("problem: " + p)
        print("OK: renders work here" if rep["ok"] else "renders have problems (above)")
        if rep.get("report"):
            print("report: %s" % rep["report"])
    return 0 if rep["ok"] else 1
