"""Photoreal visuals with KiCad's own 3D renderer (kicad-cli pcb render, KiCad 8+).

Scenes are ordinary .kicad_pcb files: a copy of the DUT or fixture board plus
"board only" footprints that carry extra 3D models (the solder jig mesh, the
DUT exported as VRML, pogo pins). Rendering them with kicad-cli gives:

  dut_iso / dut_top / dut_bottom      the board itself
  fixture_iso                          fixture PCB with pogo pins
  fixture_dut_exploded / _seated       DUT above / on the pins (clamped)
  fixture_dut_loaded                   DUT in its nest above the pins, clamp open (fixtures with nests)
  jig_iso                              the printed jig on its own
  jig_exploded / jig_assembled         parts in the jig, PCB above / seated
  jig2_print .. jig2_solder            two-jig workflow, one still per step (from the video's scenes)

The explainer video's motion shots are rendered by :mod:`pcbtestkit.animate` from the same scenes.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import kicad_writer as W
from .kicad_cli import QUIET, find_kicad_cli, sexpr_path

MM_PER_UNIT = 2.54          # KiCad reads VRML models in 0.1 inch units

Shape = Tuple[List[Tuple[float, float, float]], List[Tuple[int, ...]], Tuple[float, float, float]]


# --------------------------------------------------------------------------- #
# VRML
# --------------------------------------------------------------------------- #
SPLIT_FACES = 120000        # faces per VRML shape: very large meshes are split so kicad-cli loads them (B8)


def _closed(faces: Sequence[Tuple[int, ...]]) -> bool:
    edges: Dict[Tuple[int, int], int] = {}
    for f in faces:
        for k in range(len(f)):
            a, b = f[k], f[(k + 1) % len(f)]
            key = (a, b) if a < b else (b, a)
            edges[key] = edges.get(key, 0) + 1
    return bool(edges) and all(v == 2 for v in edges.values())


def orient_outward(verts: Sequence[Tuple[float, float, float]], faces: Sequence[Tuple[int, ...]]) -> List[Tuple[int, ...]]:
    """A closed mesh's faces wound so they point outwards (KiCad's ray tracer draws a face only from the side it
    points to): after any transform, mirrored ones included, the signed volume says which way they point (B8)."""
    if not faces or not _closed(faces):
        return list(faces)
    vol = 0.0
    for f in faces:
        a = verts[f[0]]
        for k in range(1, len(f) - 1):
            b, c = verts[f[k]], verts[f[k + 1]]
            vol += (a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) +
                    a[2] * (b[0] * c[1] - b[1] * c[0]))
    return [tuple(reversed(f)) for f in faces] if vol < 0 else list(faces)


def _split(verts, faces, limit: int):
    """A shape cut into pieces of at most ``limit`` faces, each with only the vertices it uses."""
    if len(faces) <= limit:
        yield verts, faces
        return
    for k in range(0, len(faces), limit):
        chunk = faces[k:k + limit]
        idx: Dict[int, int] = {}
        vs = []
        out = []
        for f in chunk:
            g = []
            for i in f:
                if i not in idx:
                    idx[i] = len(vs)
                    vs.append(verts[i])
                g.append(idx[i])
            out.append(tuple(g))
        yield vs, out


def wrl_text(shapes: Sequence[Shape], shininess: float = 0.3, split: int = SPLIT_FACES) -> str:
    s = 1.0 / MM_PER_UNIT
    out = ["#VRML V2.0 utf8\n"]
    for verts, faces, col in shapes:          # col (r, g, b) or (r, g, b, transparency)
        faces = orient_outward(verts, faces)
        for vs, fs in _split(verts, faces, split):
            out.append("Shape { appearance Appearance { material Material { diffuseColor %.3f %.3f %.3f "
                       "specularColor 0.25 0.25 0.25 shininess %.2f%s } }\n" % (
                           col[0], col[1], col[2], shininess, " transparency %.2f" % col[3] if len(col) > 3 else ""))
            out.append(" geometry IndexedFaceSet { solid FALSE creaseAngle 0.6 coord Coordinate { point [\n")
            out.append(",\n".join("%.4f %.4f %.4f" % (x * s, y * s, z * s) for x, y, z in vs))
            out.append(" ] }\n coordIndex [\n")
            out.append(",\n".join(",".join(str(i) for i in f) + ",-1" for f in fs))
            out.append(" ] } }\n")
    return "".join(out)


def replace_file(path: str, data: str, encoding: str = "ascii", tries: int = 6) -> None:
    """Write a file atomically, retrying a moment when Windows still holds the old one (a viewer, a virus scanner)."""
    import time as _t
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding=encoding) as fh:
        fh.write(data)
    for k in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if k == tries - 1:
                raise
            _t.sleep(0.25 * (k + 1))


def write_wrl(path: str, shapes: Sequence[Shape], shininess: float = 0.3) -> str:
    replace_file(path, wrl_text(shapes, shininess))
    return path


def scene_model(folder: str, stem: str, shapes: Sequence[Shape], shininess: float = 0.3) -> str:
    """A scene model written under a name with its content's hash, so a renderer can never serve an older mesh of
    the same name from a cache (B8). Returns its path (written once per content)."""
    import hashlib
    text = wrl_text(shapes, shininess)
    path = os.path.join(folder, "%s-%s.wrl" % (stem, hashlib.sha1(text.encode()).hexdigest()[:10]))
    if not os.path.exists(path):
        replace_file(path, text)
    return path


def cylinder(cx: float, cy: float, z0: float, z1: float, r0: float, r1: Optional[float] = None, n: int = 20) -> Tuple[list, list]:
    r1 = r0 if r1 is None else r1
    verts, faces = [], []
    for i in range(n):
        a = 2 * math.pi * i / n
        verts.append((cx + r0 * math.cos(a), cy + r0 * math.sin(a), z0))
        verts.append((cx + r1 * math.cos(a), cy + r1 * math.sin(a), z1))
    for i in range(n):
        j = (i + 1) % n
        faces.append((2 * i, 2 * j, 2 * j + 1, 2 * i + 1))
    b = len(verts)
    verts += [(cx, cy, z0), (cx, cy, z1)]
    for i in range(n):
        j = (i + 1) % n
        faces.append((b, 2 * j, 2 * i))
        faces.append((b + 1, 2 * i + 1, 2 * j + 1))
    return verts, faces


GOLD, NICKEL, STEEL = (0.83, 0.64, 0.18), (0.78, 0.78, 0.80), (0.62, 0.64, 0.68)


def pogo_shapes(drill: float, height: float, tip: str = "spear") -> List[Shape]:
    """Receptacle + barrel + plunger + tip; z = 0 is the fixture's top surface, the tip ends at ``height``."""
    rr = drill / 2 * 0.98
    rb = rr * 0.72
    rp = rr * 0.42
    out: List[Shape] = []
    for (z0, z1, r0, r1, col) in ((-6.0, 0.9, rr, rr, GOLD),            # receptacle (press-fit sleeve)
                                  (0.9, 1.25, rr * 1.12, rr * 1.12, GOLD),  # collar
                                  (1.25, height * 0.55, rb, rb, NICKEL),     # barrel
                                  (height * 0.55, height - 0.6, rp, rp, STEEL)):  # plunger
        v, f = cylinder(0, 0, z0, z1, r0, r1)
        out.append((v, f, col))
    if tip == "crown":
        for k in range(4):
            a = math.pi / 2 * k
            v, f = cylinder(0.22 * rp * math.cos(a) * 3, 0.22 * rp * math.sin(a) * 3, height - 0.6, height, rp * 0.45, 0.05, 8)
            out.append((v, f, STEEL))
    else:
        v, f = cylinder(0, 0, height - 0.6, height, rp, 0.04)
        out.append((v, f, STEEL))
    return out


def read_stl(path: str) -> List[Tuple[Tuple[float, float, float], ...]]:
    with open(path, "rb") as fh:
        data = fh.read()
    n = struct.unpack("<I", data[80:84])[0]
    tris = []
    for i in range(n):
        rec = struct.unpack("<12fH", data[84 + 50 * i: 84 + 50 * (i + 1)])
        tris.append((tuple(rec[3:6]), tuple(rec[6:9]), tuple(rec[9:12])))
    return tris


def jig_scene_shapes(stl_path: str, origin_x: float, origin_y: float, support_mm: float, color=(0.95, 0.55, 0.12)) -> List[Shape]:
    """Jig mesh expressed in the DUT's 3D frame (PCB flipped onto the jig = 180 deg about X).

    Jig coords (X, Y, Z) -> board 3D model coords relative to a footprint at (origin_x, origin_y):
    x3 = X, y3 = -Y (board y down), z3 = support - Z (support plane touches the PCB top surface).
    """
    idx: Dict[Tuple[float, float, float], int] = {}
    verts: List[Tuple[float, float, float]] = []
    faces: List[Tuple[int, ...]] = []
    for tri in read_stl(stl_path):
        f = []
        for (x, y, z) in tri:
            p = (round(x, 4), round(-y, 4), round(support_mm - z, 4))
            if p not in idx:
                idx[p] = len(verts)
                verts.append(p)
            f.append(idx[p])
        faces.append(tuple(f))
    return [(verts, faces, color)]


def material_shapes(jig: Dict[str, Any], folder: str, origin_x: float, origin_y: float, support_mm: float
                    ) -> List[Shape]:
    """The other bodies of a multi-material jig (E5: liners, heat zones, labels), each in its material's colour."""
    out: List[Shape] = []
    from . import material as M
    for b in ((jig.get("materials") or {}).get("bodies") or [])[1:]:
        f = os.path.join(folder, b.get("stl") or "")
        if not b.get("stl") or not os.path.exists(f):
            continue
        col = str((M.get(b["material"]) or {}).get("color") or "#3b7dd8")
        rgb = tuple(int(col[k:k + 2], 16) / 255.0 for k in (1, 3, 5)) if len(col) == 7 else (0.23, 0.49, 0.85)
        out += jig_scene_shapes(f, origin_x, origin_y, support_mm, rgb)
    return out


# --------------------------------------------------------------------------- #
# Board text surgery (keeps the original file intact, only appends / hides)
# --------------------------------------------------------------------------- #
def _block_end(text: str, start: int) -> int:
    depth, i, n = 0, start, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    return n


def footprint_spans(text: str) -> List[Tuple[int, int, str]]:
    out = []
    for m in re.finditer(r"\(\s*(footprint|module)\s", text):
        s = m.start()
        e = _block_end(text, s)
        body = text[s:e]
        r = re.search(r'\(property\s+"?Reference"?\s+"([^"]*)"', body) or re.search(r'\(fp_text\s+reference\s+"?([^"\s)]*)', body)
        out.append((s, e, r.group(1) if r else ""))
    return out


def hide_models(text: str, refs: Sequence[str]) -> str:
    """Return board text with the 3D models of ``refs`` hidden."""
    want = set(refs)
    pieces, last = [], 0
    for s, e, ref in footprint_spans(text):
        if ref not in want:
            continue
        body = text[s:e]
        body = re.sub(r'(\(model\s+"[^"]*")', r'\1 (hide yes)', body)
        pieces.append(text[last:s])
        pieces.append(body)
        last = e
    pieces.append(text[last:])
    return "".join(pieces)


def append_items(text: str, items: List[list]) -> str:
    from .sexpr import dumps
    end = text.rstrip().rfind(")")
    add = "".join("\t" + dumps(it, 1).lstrip() + "\n" for it in items)
    return text[:end] + add + text[end:]


def model_footprint(ref: str, x: float, y: float, model_path: str, offset=(0.0, 0.0, 0.0), rotate=(0.0, 0.0, 0.0),
                    angle: float = 0.0, scale=(1.0, 1.0, 1.0)) -> list:
    if model_path and not model_path.startswith("$") and not os.path.isabs(model_path):
        model_path = os.path.abspath(model_path)     # a relative output folder: KiCad and meshrender both find it
    fp = W.footprint("PCBTestKit:Scene", x, y, ref, "scene", [], angle=angle,
                     attr=("board_only", "exclude_from_pos_files", "exclude_from_bom"), hide_ref=True)
    fp.append(["model", model_path, ["offset", ["xyz", offset[0], offset[1], offset[2]]],
               ["scale", ["xyz", scale[0], scale[1], scale[2]]], ["rotate", ["xyz", rotate[0], rotate[1], rotate[2]]]])
    for it in fp:
        if isinstance(it, list) and it and it[0] == "property" and it[1] == "Value":
            it.append(["hide", W.Sym("yes")])
    return fp


# --------------------------------------------------------------------------- #
# Renderer
# --------------------------------------------------------------------------- #
# kicad-cli always renders with KiCad's ray tracer; its "basic" quality just turns shadows, ambient occlusion and
# anti-aliasing off, and "high" turns everything on (soft shadows, reflections, refractions: about 10x slower).
# These presets sit in between. They run kicad-cli with --quality user and a private settings folder
# (KICAD_CONFIG_HOME) holding a copy of your kicad_common.json (path variables) and these ray-tracing switches,
# so your own KiCad settings are never touched. Seconds per 1280 x 720 frame on an 8-core laptop, 8 frames at a
# time: basic 0.42, standard 0.77, best 1.6, high 4.7.
# Refractions stay on (one sample): KiCad's ray tracer draws a see-through material (the press plate, the clay shots'
# holding jig) only with them; they cost time only where something is see-through (the board's solder mask is made
# opaque for the animation).
RAYTRACE_PRESETS: Dict[str, Dict[str, Any]] = {
    "standard": {"raytrace_shadows": True, "raytrace_nrsamples_shadows": 1, "raytrace_post_processing": True,
                 "raytrace_refractions": True, "raytrace_nrsamples_refractions": 1},
    "best": {"raytrace_shadows": True, "raytrace_nrsamples_shadows": 1, "raytrace_post_processing": True,
             "raytrace_anti_aliasing": True, "raytrace_procedural_textures": True, "raytrace_refractions": True,
             "raytrace_nrsamples_refractions": 1},
}
_RAYTRACE_OFF = {"raytrace_shadows": False, "raytrace_backfloor": False, "raytrace_refractions": False,
                 "raytrace_reflections": False, "raytrace_post_processing": False, "raytrace_procedural_textures": False,
                 "raytrace_anti_aliasing": False}
LOG_NOTES = ("reused ", "built-in ", "GPU renderer: ")    # render.log's notes, not problems (not warnings)
QUALITIES = ("basic", "standard", "best", "high", "ultra")    # ultra: the GPU renderer's (R4); KiCad draws high


def kicad_user_config_dir(version: str) -> Optional[str]:
    """KiCad's own settings folder for ``version`` ("10.0"), where kicad_common.json and 3d_viewer.json live."""
    env = os.environ.get("KICAD_CONFIG_HOME")
    if env:
        cands = [os.path.join(env, version), env]
    elif sys.platform == "darwin":
        cands = [os.path.expanduser("~/Library/Preferences/kicad/%s" % version)]
    elif os.name == "nt":
        cands = [os.path.join(os.environ.get("APPDATA", ""), "kicad", version)]
    else:
        cands = [os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "kicad", version)]
    return next((c for c in cands if os.path.isdir(c)), None)


def model_dirs(version: str = "10.0") -> Dict[str, str]:
    """The 3D model library folders this computer has, by path variable (KICAD10_3DMODEL_DIR, ...): set in the
    environment, in KiCad's own settings (kicad_common.json), or where KiCad installs them."""
    out: Dict[str, str] = {}
    for k, v in os.environ.items():
        if re.match(r"^KICAD\d*_3DMODEL_DIR$", k) and v and os.path.isdir(v):
            out[k] = v
    cfg = kicad_user_config_dir(version)
    if cfg:
        try:
            with open(os.path.join(cfg, "kicad_common.json"), encoding="utf-8") as fh:
                vars_ = ((json.load(fh).get("environment") or {}).get("vars") or {})
            for k, v in vars_.items():
                if re.match(r"^KICAD\d*_3DMODEL_DIR$", str(k)) and v and os.path.isdir(str(v)):
                    out.setdefault(str(k), str(v))
        except (OSError, ValueError, AttributeError):
            pass
    if not out:
        major = version.split(".")[0]
        cands = []
        if sys.platform == "darwin":
            cands = ["/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels",
                     "/Volumes/KiCad/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"]
        elif os.name == "nt":
            pf = os.environ.get("ProgramFiles", "C:\\Program Files")
            cands = [os.path.join(pf, "KiCad", "%s.0" % major, "share", "kicad", "3dmodels"),
                     os.path.join(pf, "KiCad", version, "share", "kicad", "3dmodels")]
        else:
            cands = ["/usr/share/kicad/3dmodels", "/usr/local/share/kicad/3dmodels"]
        for c in cands:
            if os.path.isdir(c):
                out["KICAD%s_3DMODEL_DIR" % major] = c
                break
    return out


RENDER_REV = 1          # A8: bumped when a picture of the same scene should look different (the cache is then stale)
HASHES = ".render-hashes.json"


# A video asks for thousands of pictures: the hashes are kept in memory per folder (read again only when the file
# changed under us) and written at most once a second, and by flush_hashes when the renderer closes
_HASH_LOCK = threading.Lock()
_HASH_MEM: Dict[str, Dict[str, Any]] = {}          # folder -> {"d": hashes, "mtime": the file's, "dirty", "wrote"}


def _hash_mtime(folder: str) -> float:
    try:
        return os.path.getmtime(os.path.join(folder, HASHES))
    except OSError:
        return -1.0


def _hash_entry(folder: str) -> Dict[str, Any]:
    folder = os.path.abspath(folder)
    e = _HASH_MEM.get(folder)
    mt = _hash_mtime(folder)
    if e is None or (not e["dirty"] and mt != e["mtime"]):
        try:
            with open(os.path.join(folder, HASHES), encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            d = {}
        e = _HASH_MEM[folder] = {"d": d, "mtime": mt, "dirty": False, "wrote": 0.0}
    return e


def render_hashes(folder: str) -> Dict[str, str]:
    with _HASH_LOCK:
        return dict(_hash_entry(folder)["d"])


def _write_hashes(folder: str, e: Dict[str, Any]) -> None:
    tmp = os.path.join(folder, HASHES + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(e["d"], fh, indent=0, sort_keys=True)
        os.replace(tmp, os.path.join(folder, HASHES))
        e["mtime"], e["dirty"], e["wrote"] = _hash_mtime(folder), False, time.time()
    except OSError:
        pass


def remember_render(folder: str, name: str, key: str) -> None:
    folder = os.path.abspath(folder)
    with _HASH_LOCK:
        e = _hash_entry(folder)
        e["d"][name] = key
        e["dirty"] = True
        if time.time() - e["wrote"] > 1.0:
            _write_hashes(folder, e)


def flush_hashes() -> None:
    """Write every folder's picture hashes that are not written yet."""
    with _HASH_LOCK:
        for folder, e in _HASH_MEM.items():
            if e["dirty"]:
                _write_hashes(folder, e)


import atexit as _atexit  # noqa: E402
_atexit.register(flush_hashes)


def strip_png_times(path: str) -> bool:
    """A8: drop the time and text chunks a PNG writer adds (tIME, tEXt, zTXt, iTXt), so the same picture is the
    same bytes on every run. Returns whether the file changed."""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return False
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    out = [data[:8]]
    i, changed = 8, False
    while i + 8 <= len(data):
        n = struct.unpack(">I", data[i:i + 4])[0]
        typ = data[i + 4:i + 8]
        chunk = data[i:i + 12 + n]
        if typ in (b"tIME", b"tEXt", b"zTXt", b"iTXt"):
            changed = True
        else:
            out.append(chunk)
        i += 12 + n
        if typ == b"IEND":
            break
    if changed:
        try:
            with open(path, "wb") as fh:
                fh.write(b"".join(out))
        except OSError:
            return False
    return changed


RENDERERS = ("auto", "kicad", "builtin", "blender")


def render_choice(cfg: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Who draws a board's pictures (R3): its ``visuals.renderer``; "auto" is the engine saved as your default
    (``render`` in ~/.pcbtestkit/settings.json), else KiCad with the built-in renderer where KiCad does not draw.
    Returns {"renderer", "blender" (Blender's settings), "from"} ("board", "default" or "auto")."""
    vc = ((cfg or {}).get("visuals") or {}) if isinstance(cfg, dict) else {}
    mode = str(vc.get("renderer") or "auto").lower()
    blender = dict(vc.get("blender") or {}) if isinstance(vc.get("blender"), dict) else {}
    src = "board"
    if mode == "auto":
        src = "auto"
        try:
            from . import settings
            saved = settings.load().get("render")
        except Exception:  # noqa: BLE001 - a broken settings file: the automatic choice
            saved = None
        if isinstance(saved, dict) and str(saved.get("renderer") or "") in RENDERERS[1:]:
            mode, src = str(saved["renderer"]), "default"
            for k, v in (saved.get("blender") or {}).items():
                blender.setdefault(k, v)
    return {"renderer": mode if mode in RENDERERS else "auto", "blender": blender, "from": src}


def remember_render_choice(renderer: str, blender: Optional[Dict[str, Any]] = None) -> None:
    """Save the engine (and Blender's settings) as the default for every board whose renderer is "auto" (R3)."""
    from . import settings
    d = settings.load()
    if renderer in RENDERERS[1:]:
        d["render"] = {"renderer": renderer, "blender": dict(blender or {})}
    else:
        d.pop("render", None)
    settings.save(d)


def gpu_servers() -> int:
    """How many GPU renderer processes draw side by side: each spends most of a frame on the processor (reading the
    scene, writing the picture) and little on the GPU, so about one per core, leaving one for the frames' scenes.
    PCBTESTKIT_GPU_SERVERS sets it."""
    try:
        n = int(os.environ.get("PCBTESTKIT_GPU_SERVERS") or 0)
    except ValueError:
        n = 0
    return max(1, n or min(8, (os.cpu_count() or 2) - 1))


class Renderer:
    """Every picture of a run: ``kicad-cli pcb render`` or the toolkit's own mesh renderer (R1,
    :mod:`pcbtestkit.meshrender`) or Blender (R2.1, :mod:`pcbtestkit.blender`). ``renderer``: auto (KiCad, the
    built-in renderer where KiCad does not draw the toolkit's own meshes), kicad, builtin, blender (the built-in
    renderer where Blender is not installed or fails); the PCBTESTKIT_RENDERER environment variable overrides it.
    ``blender``: Blender's settings (``visuals.blender``). Call :meth:`close` when done (Blender keeps running)."""

    def __init__(self, out_dir: str, width: int = 1600, height: int = 1000, quality: str = "high",
                 renderer: str = "auto", blender: Optional[Dict[str, Any]] = None):
        self.cli = find_kicad_cli()
        self.out = out_dir
        self.w, self.h, self.quality = width, height, quality
        mode = str(os.environ.get("PCBTESTKIT_RENDERER") or renderer or "auto").lower()
        self.mode = mode if mode in RENDERERS else "auto"
        self.blender_cfg: Dict[str, Any] = dict(blender or {})
        self._blender: Dict[str, Any] = {}                  # quality -> its Blender session (one process each)
        self._blender_lock = threading.Lock()
        self.blender_exe: Optional[str] = None
        if self.mode == "blender":
            from .blender import find_blender
            self.blender_exe = find_blender()
            if not self.blender_exe:
                from .blender import DOWNLOAD_URL
                self.log_early = ["Blender was chosen but is not installed here (%s): the built-in renderer draws "
                                  "instead" % DOWNLOAD_URL]
        self.drawn: Dict[str, Tuple[str, str, int, int]] = {}   # picture path -> (engine, quality, w, h) (R3.1)
        self._batches: List[Tuple[str, str, int, int, int, float]] = []
        self.kicad_ok: Optional[Dict[str, bool]] = None      # the probe: does KiCad draw the toolkit's meshes here?
        self._probe_lock = threading.Lock()
        self.drawn_by: Dict[str, str] = {}                  # picture file -> "kicad" | "builtin"
        self.scene_dir = os.path.join(out_dir, "scenes")
        os.makedirs(self.scene_dir, exist_ok=True)
        self.log: List[str] = list(getattr(self, "log_early", []))
        # KiCad caches every 3D model it loads (by content). Scene meshes are throw-away, so they get a
        # private cache that is deleted with the scenes instead of filling the user's KiCad cache.
        self.env = dict(os.environ)
        self.env["KICAD_CACHE_HOME"] = os.path.join(self.scene_dir, "kicad_cache")
        # every KiCad version's 3D library variable points at the library this computer has: a scene or a fixture
        # board that says ${KICAD8_3DMODEL_DIR} still finds its models under KiCad 9 or 10 (B7)
        try:
            dirs = model_dirs()
            if dirs:
                lib = next(iter(dirs.values()))
                for k in range(6, 12):
                    self.env.setdefault("KICAD%d_3DMODEL_DIR" % k, lib)
        except Exception:  # noqa: BLE001 - never worth stopping a render for
            pass
        self._preset_env: Dict[str, Dict[str, str]] = {}
        self._gpu: Optional[bool] = None                       # the GPU engine: None until asked (R4)
        self._gpu_lock = threading.Lock()
        self._gpu_drew: Dict[str, bool] = {}
        self._file_digests: Dict[Tuple[str, int, int], bytes] = {}

    def env_for(self, quality: str) -> Dict[str, str]:
        """The environment kicad-cli runs in for ``quality``: a preset gets its private settings folder."""
        if quality not in RAYTRACE_PRESETS:
            return self.env
        if quality not in self._preset_env:
            from .kicad_cli import kicad_version
            m = re.search(r"(\d+)\.(\d+)", (kicad_version(self.cli) if self.cli else "") or "")
            ver = "%s.%s" % (m.group(1), m.group(2)) if m else "10.0"
            home = os.path.join(self.scene_dir, "kc_" + quality)       # short: Windows paths stay under 260 (B7)
            dst = os.path.join(home, ver)
            os.makedirs(dst, exist_ok=True)
            src = kicad_user_config_dir(ver)
            viewer: Dict[str, Any] = {}
            if src:
                if os.path.exists(os.path.join(src, "kicad_common.json")):      # path variables for 3D models
                    shutil.copy2(os.path.join(src, "kicad_common.json"), dst)
                try:
                    with open(os.path.join(src, "3d_viewer.json"), encoding="utf-8") as fh:
                        viewer = json.load(fh)
                except (OSError, ValueError):
                    viewer = {}
            render = dict(viewer.get("render") or {})
            render.update(_RAYTRACE_OFF)
            render.update(RAYTRACE_PRESETS[quality])
            viewer["render"] = render
            with open(os.path.join(dst, "3d_viewer.json"), "w", encoding="utf-8") as fh:
                json.dump(viewer, fh, indent=1)
            env = dict(self.env)
            env["KICAD_CONFIG_HOME"] = home
            self._preset_env[quality] = env
        return self._preset_env[quality]

    @property
    def available(self) -> bool:
        return bool(self.cli) or self.mode in ("builtin", "blender")

    # ------------------------------------------------------------------------------------------------------- #
    def own_meshes(self, board: str) -> bool:
        """Does the scene name 3D models the toolkit wrote (a jig, a placer, a nest: .wrl files of this run's output
        folder)?"""
        try:
            with open(board, "r", encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            return False
        out = os.path.abspath(self.out).replace("\\", "/").lower()
        bdir = os.path.dirname(os.path.abspath(board)).replace("\\", "/")
        for m in re.findall(r'\(model\s+"((?:[^"\\]|\\.)*)"', text):
            p = m.replace("\\\\", "\\").replace("\\", "/").replace("${KIPRJMOD}", bdir)
            if p.lower().endswith(".wrl") and ("pcbtestkit-models" in p or
                                               os.path.abspath(p).replace("\\", "/").lower().startswith(out)):
                return True
        return False

    def probe(self) -> Dict[str, bool]:
        """R1: render a small board with one of the toolkit's meshes on it (an orange block) with KiCad, here, once:
        {"board": KiCad drew the board, "meshes": it drew the toolkit's mesh}. A PC that is locked, asleep or closed,
        or a folder KiCad cannot open, fails it: the pictures are then drawn by the built-in renderer."""
        with self._probe_lock:
            if self.kicad_ok is not None:
                return self.kicad_ok
            res = {"board": False, "meshes": False}
            try:
                from .renderdoc import distinct_colours, jig_visible
                d = os.path.join(self.scene_dir, "probe")
                os.makedirs(d, exist_ok=True)
                v = [(x, y, z) for z in (0.0, 6.0) for y in (-6.0, 6.0) for x in (-6.0, 6.0)]
                f = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
                wrl = scene_model(d, "probe_block", [(v, f, (0.95, 0.55, 0.12))])
                pcb = os.path.join(d, "probe.kicad_pcb")
                with open(pcb, "w", encoding="utf-8") as fh:
                    fh.write(W.board([], [W.gr_rect(100, 100, 140, 125, "Edge.Cuts", 0.1),
                                          model_footprint("PROBE", 120, 112.5, wrl)]))
                png = os.path.join(d, "probe.png")
                if self._render(pcb, png, "top", ISO_TOP, 0.9, 320, 200, False, self.quality, False, None, False):
                    res["board"] = distinct_colours(png) > 20
                    res["meshes"] = res["board"] and jig_visible(png)[0]
            except Exception as e:  # noqa: BLE001 - a probe that fails says KiCad cannot be trusted here
                self.log.append("render probe failed: %r" % e)
            self.kicad_ok = res
            if not res["meshes"]:
                self.log.append("KiCad did not draw %s on this computer (a computer that is locked, asleep or "
                                "closed, or a folder KiCad cannot open): %s drawn by PCB TestKit's own renderer" % (
                                    "anything" if not res["board"] else "the toolkit's own 3D models (jigs, placers)",
                                    "every picture is" if not res["board"] else "the pictures that show them are"))
            return res

    def choose(self, board: str) -> str:
        """Which renderer draws this scene: the setting, and in auto mode what the probe found."""
        if self.mode == "blender":
            return "blender" if self.blender_exe and not getattr(self, "blender_broken", False) else "builtin"
        if self.mode != "auto":
            return self.mode
        if self.gpu():                                      # R4: the GPU engine is faster and draws everything
            return "builtin"
        if not self.cli:
            return "builtin"
        ok = self.probe()
        if not ok["board"] or (not ok["meshes"] and self.own_meshes(board)):
            return "builtin"
        return "kicad"

    def render(self, board: str, png: str, side: str = "top", rotate: Optional[str] = None, zoom: float = 1.0,
               w: Optional[int] = None, h: Optional[int] = None, floor: bool = False, quality: Optional[str] = None,
               perspective: bool = False, pan: Optional[str] = None, stackup_colors: bool = False,
               pivot: Optional[str] = None, renderer: Optional[str] = None) -> bool:
        """``pan`` moves the view in units of the board's size (useless for a close-up of a small scene board);
        ``pivot`` (cm from the board's centre, X, Y, Z) is the point the camera turns about and looks at.
        ``renderer``: kicad, builtin or blender for this picture (default: :meth:`choose`)."""
        use = renderer or self.choose(board)
        if use == "builtin" and side not in ("top", "bottom") and self.cli:
            use = "kicad"                                       # the built-in renderers draw top and bottom views
        if use == "kicad" and not self.cli:
            return False
        q = quality or self.quality

        def key_for(who: str) -> str:
            return self.scene_key(board, [side, rotate, zoom, w or self.w, h or self.h, floor, q, perspective, pan,
                                          stackup_colors, RAYTRACE_PRESETS.get(q)] + ([pivot] if pivot else []) +
                                  ([who] if who != "kicad" else []) +
                                  ([self._builtin_engine()] if who == "builtin" else []) +
                                  ([sorted(self.blender_cfg.items())] if who == "blender" else []))
        key = key_for(use)
        if key and not getattr(self, "no_reuse", False) and os.path.exists(png) and \
                render_hashes(os.path.dirname(png)).get(os.path.basename(png)) == key:
            self.log.append("reused %s (its scene did not change)" % os.path.basename(png))      # A8
            return True
        if use == "blender":
            ok = self._render_blender(board, png, side, rotate, zoom, w, h, q, perspective, pan, pivot)
            if ok is None:                              # Blender cannot draw this one: the next renderer
                use = "kicad" if self.cli and side not in ("top", "bottom") else "builtin"
                key = key and key_for(use)
        if use == "builtin":
            ok = self._render_builtin(board, png, side, rotate, zoom, w, h, q, perspective, pan, pivot)
            if ok and self._gpu_drew.pop(os.path.abspath(png), False):
                use = "gpu"                                     # (its own render times, R3.1)
        elif use == "kicad":
            ok = self._render(board, png, side, rotate, zoom, w, h, floor, q, perspective, pan, stackup_colors, pivot)
        if ok:
            self.drawn[os.path.abspath(png)] = (use, q, int(w or self.w), int(h or self.h))
            self.drawn_by[os.path.basename(png)] = use
            strip_png_times(png)
            if key:
                remember_render(os.path.dirname(png), os.path.basename(png), key)
        return ok

    def _blender_session(self, q: str) -> Any:
        from . import blender as B
        with self._blender_lock:
            s = self._blender.get(q)
            if s is None:
                s = B.Session(self.blender_exe or "", B.job_settings(q, self.blender_cfg), self.scene_dir, self.log)
                self._blender[q] = s
                import atexit
                atexit.register(s.close)
            return s

    def _render_blender(self, board, png, side, rotate, zoom, w, h, q, perspective, pan, pivot) -> Optional[bool]:
        """True / False, or None when Blender cannot draw this picture (a side view, Blender failed): the caller
        draws it with another renderer. A Blender that fails is not asked again in this run."""
        from . import blender as B
        from . import meshrender as MR
        if side not in ("top", "bottom"):
            return None
        try:
            info: List[str] = []
            parts, box, t = MR.scene_parts(board, info, kicad=bool(self.cli))
            cam = MR.Camera(w or self.w, h or self.h, box, t, side, rotate, zoom, perspective, pan, pivot)
            ans = self._blender_session(q).picture(png, w or self.w, h or self.h, cam, parts)
            self.log.extend(info)
            self.log.append("Blender %s: %s in %.1f s" % (ans.get("engine", "?"), os.path.basename(png),
                                                         float(ans.get("seconds") or 0.0)))
            return os.path.exists(png)
        except (B.BlenderError, OSError, ValueError) as e:
            self.blender_broken = True
            self.log.append("Blender could not draw %s (%s): the built-in renderer draws from here on" % (
                os.path.basename(png), e))
            return None

    def note_batch(self, pngs: Sequence[str], seconds: float) -> None:
        """R3.1: ``pngs`` were rendered at the same time in ``seconds``: this computer's speed, for the engine and
        quality that drew most of them (pictures taken from the cache do not count)."""
        got: Dict[Tuple[str, str, int, int], int] = {}
        for p in pngs:
            d = self.drawn.get(os.path.abspath(p))
            if d:
                got[d] = got.get(d, 0) + 1
        if got and seconds > 0:
            (eng, q, w, h), _n = max(got.items(), key=lambda kv: kv[1])
            self._batches.append((eng, q, w, h, sum(got.values()), seconds))

    def close(self) -> None:
        """Stop Blender and the GPU renderer (if they were started) and save the measured render times (R3.1)."""
        self.close_gpu()
        flush_hashes()
        with self._blender_lock:
            sessions, self._blender = list(self._blender.values()), {}
        for s in sessions:
            s.close()
        batches, self._batches = self._batches, []
        for eng, q, w, h, n, secs in batches:
            try:
                from . import rendertime
                rendertime.record(eng, q, w, h, n, secs)
            except Exception:  # noqa: BLE001 - only an estimate
                pass

    # -- the built-in renderer: the GPU engine (R4, :mod:`pcbtestkit.glrender`), else the pure-Python one ------ #
    def gpu(self) -> bool:
        """Can the GPU engine draw here? Started on first use: a pool of servers (one per two cores, up to four)
        so the frames of a video are drawn side by side. PCBTESTKIT_NO_GPU=1 turns it off."""
        with self._gpu_lock:
            if self._gpu is None:
                self._gpu = False
                if os.environ.get("PCBTESTKIT_NO_GPU"):
                    self.log.append("the GPU renderer is turned off (PCBTESTKIT_NO_GPU): the built-in renderer "
                                    "draws on the processor")
                    return False
                from . import glrender as GR
                try:
                    import tempfile
                    self._gpu_share = tempfile.mkdtemp(prefix="pcbtestkit-gl-")
                    first = GR.Server(log=self.log, share=self._gpu_share)
                except (GR.ServerError, OSError) as e:
                    self.log.append("no GPU renderer on this computer (%s): the built-in renderer draws on the "
                                    "processor" % e)
                    return False
                info = first.info
                if info.get("software") and not GR.software_ok():
                    first.close()
                    self.log.append("only a software OpenGL here (%s): the built-in renderer draws on the "
                                    "processor" % info.get("renderer"))
                    return False
                self.log.append("GPU renderer: %s, OpenGL %s" % (info.get("renderer"), info.get("version")))
                import queue
                self._gpu_free = queue.Queue()
                self._gpu_free.put(first)
                self._gpu_all = [first]
                self._gpu_max = gpu_servers()
                self._gpu = True
                import atexit
                atexit.register(self.close_gpu)
            return bool(self._gpu)

    def _gpu_server(self) -> Any:
        import queue
        try:
            return self._gpu_free.get_nowait()
        except queue.Empty:
            pass
        with self._gpu_lock:
            if len(self._gpu_all) < self._gpu_max:
                from . import glrender as GR
                try:
                    s = GR.Server(log=self.log, share=getattr(self, "_gpu_share", None))
                    self._gpu_all.append(s)
                    return s
                except (GR.ServerError, OSError):
                    self._gpu_max = len(self._gpu_all)
        return self._gpu_free.get()

    def close_gpu(self) -> None:
        servers, self._gpu_all = list(getattr(self, "_gpu_all", [])), []
        for s in servers:
            s.close()
        share, self._gpu_share = getattr(self, "_gpu_share", None), None
        if share:
            shutil.rmtree(share, ignore_errors=True)

    def _render_gpu(self, board, png, side, rotate, zoom, w, h, q, perspective, pan, pivot) -> Optional[bool]:
        """True / False, or None when the GPU engine cannot draw this picture (the caller draws it otherwise)."""
        from . import glrender as GR
        if side not in ("top", "bottom") or not self.gpu():
            return None
        s = self._gpu_server()
        try:
            ans = s.picture(board=board, png=png, w=int(w or self.w), h=int(h or self.h), side=side, rotate=rotate,
                            zoom=zoom, perspective=perspective, pan=pan, pivot=pivot, quality=q,
                            kicad=bool(self.cli))
        except GR.ServerError as e:
            with self._gpu_lock:
                if s in self._gpu_all:
                    self._gpu_all.remove(s)
                if not self._gpu_all:
                    self._gpu = False
            self.log.append("the GPU renderer failed on %s (%s)%s" % (
                os.path.basename(png), e, "" if self._gpu else ": the built-in renderer draws on the processor"))
            return None
        self._gpu_free.put(s)
        if not ans.get("ok"):
            self.log.append("the GPU renderer could not draw %s: %s" % (os.path.basename(png), ans.get("error")))
            return None
        self._gpu_drew[os.path.abspath(png)] = True
        return os.path.exists(png)

    def _builtin_engine(self) -> str:
        """What the built-in renderer is here, for the picture cache: the GPU engine's revision, or the processor."""
        from . import glrender as GR
        return "gpu%d" % GR.ENGINE_REV if self.gpu() else "cpu"

    def _render_builtin(self, board, png, side, rotate, zoom, w, h, q, perspective, pan, pivot) -> bool:
        from . import meshrender as MR
        ok = self._render_gpu(board, png, side, rotate, zoom, w, h, q, perspective, pan, pivot)
        if ok is not None:
            return ok
        try:
            return MR.render(board, png, w or self.w, h or self.h, side=side, rotate=rotate, zoom=zoom,
                             perspective=perspective, pan=pan, pivot=pivot, ss=2 if q in ("best", "high") else 1,
                             log=self.log, kicad=bool(self.cli))
        except Exception as e:  # noqa: BLE001 - a picture that cannot be drawn is left out, the run goes on
            self.log.append("built-in render of %s failed: %r" % (os.path.basename(png), e))
            return False

    def scene_key(self, board: str, args: Sequence[Any]) -> str:
        """A8: what a picture depends on: the board file, every 3D model it names (scene meshes by content, library
        models by path, size and time), the render arguments, the preset and kicad-cli's version. "" when it cannot
        be worked out (then the picture is always rendered)."""
        import hashlib
        try:
            from .kicad_cli import kicad_version
            if not hasattr(self, "_ver"):
                self._ver = (kicad_version(self.cli) or "") if self.cli else "builtin"
            hsh = hashlib.sha256()
            hsh.update(json.dumps([RENDER_REV, self._ver, list(args)], default=str).encode())
            with open(board, "rb") as fh:
                text = fh.read()
            hsh.update(text)
            for m in sorted(set(re.findall(rb'\(model\s+"([^"]+)"', text))):
                path = os.path.expandvars(m.decode("utf-8", "replace"))
                for k, v in self.env.items():
                    path = path.replace("${%s}" % k, v)
                if not os.path.isabs(path):
                    path = os.path.join(os.path.dirname(board), path)
                if os.path.exists(path):
                    st = os.stat(path)
                    if path.startswith(self.scene_dir) or st.st_size < 200000:
                        fk = (path, st.st_size, st.st_mtime_ns)          # each file hashed once while it is the same
                        dg = self._file_digests.get(fk)
                        if dg is None:
                            with open(path, "rb") as fh:
                                dg = hashlib.sha256(fh.read()).digest()
                            if len(self._file_digests) > 4096:
                                self._file_digests.clear()
                            self._file_digests[fk] = dg
                        hsh.update(dg)
                    else:
                        hsh.update(("%s|%d|%d" % (path, st.st_size, int(st.st_mtime))).encode())
                else:
                    hsh.update(b"missing:" + m)
            return hsh.hexdigest()
        except (OSError, ValueError):
            return ""

    def _render(self, board, png, side, rotate, zoom, w, h, floor, q, perspective, pan, stackup_colors,
                pivot=None) -> bool:
        if q == "ultra":                                    # KiCad's best is its high
            q = "high"
        args = [self.cli, "pcb", "render", "-o", png, "-w", str(w or self.w), "-h", str(h or self.h), "--side", side,
                "--quality", "user" if q in RAYTRACE_PRESETS else q, "--background", "opaque", "--zoom", "%g" % zoom]
        if rotate:
            args += ["--rotate", rotate]
        if floor:
            args.append("--floor")
        if perspective:
            args.append("--perspective")
        if pan:
            args += ["--pan", pan]
        if pivot:
            args += ["--pivot", pivot]
        if stackup_colors:                  # the board's own solder-mask / silkscreen colours (its stackup)
            args.append("--use-board-stackup-colors")
        dropped = None
        if os.environ.get("PCBTESTKIT_TEST_KICAD_DROPS_MESHES"):   # test hook: KiCad without the toolkit's meshes
            from .parts3d import board_for_export
            with open(board, "r", encoding="utf-8") as fh:
                text = fh.read()
            dropped = board[:-len(".kicad_pcb")] + "-nomesh.kicad_pcb"
            with open(dropped, "w", encoding="utf-8") as fh:
                fh.write(board_for_export(text, os.path.dirname(os.path.abspath(board)), ["*.wrl"]))
            board = dropped
        args.append(board)
        try:
            r = subprocess.run(args, capture_output=True, timeout=600, env=self.env_for(q), **QUIET)
        except (OSError, subprocess.SubprocessError) as e:
            self.log.append("render failed: %s" % e)
            return False
        finally:
            if dropped:
                try:
                    os.remove(dropped)
                except OSError:
                    pass
        ok = r.returncode == 0 and os.path.exists(png)
        if not ok:
            err = (r.stderr or r.stdout or b"")
            err = err.decode("utf-8", "replace") if isinstance(err, bytes) else err
            self.log.append("render failed for %s (exit %s): %s" % (os.path.basename(png), r.returncode, err[-300:]))
        return ok

    def fresh_cache(self) -> None:
        """Forget every cached 3D model (a picture missing its jig is rendered again from scratch)."""
        shutil.rmtree(self.env["KICAD_CACHE_HOME"], ignore_errors=True)
        self.no_reuse = True                     # and no picture is taken from the render cache either (A8)

    def write_log(self, path: str, missing: Sequence[str] = ()) -> None:
        """visuals/render.log: every renderer message, always written (B7)."""
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("PCB TestKit render log\nkicad-cli: %s\nrenderer: %s%s\n\n" % (
                    self.cli or "not found", self.mode, "" if self.kicad_ok is None else
                    " (KiCad drew the board: %s, the toolkit's 3D models: %s)" % (
                        "yes" if self.kicad_ok["board"] else "no", "yes" if self.kicad_ok["meshes"] else "no")))
                gpu = sorted(k for k, v in self.drawn_by.items() if v == "gpu")
                if gpu:
                    fh.write("drawn by PCB TestKit's own renderer on the GPU: %s\n\n" % ", ".join(gpu))
                mine = sorted(k for k, v in self.drawn_by.items() if v == "builtin")
                if mine:
                    fh.write("drawn by PCB TestKit's own renderer on the processor: %s\n\n" % ", ".join(mine))
                bl = sorted(k for k, v in self.drawn_by.items() if v == "blender")
                if bl:
                    fh.write("drawn by Blender (%s): %s\n\n" % (self.blender_exe, ", ".join(bl)))
                for ln in self.log:
                    fh.write(ln.rstrip() + "\n")
                if missing:
                    fh.write("\npictures left out (failed or missing their jig): %s\n" % ", ".join(missing))
        except OSError:
            pass

    def export_vrml(self, board: str, wrl: str, origin: Tuple[float, float]) -> bool:
        if not self.cli:
            return False
        args = [self.cli, "pcb", "export", "vrml", "--units", "tenths", "-f", "--user-origin",
                "%.4fx%.4fmm" % origin, "-o", wrl, board]
        try:
            r = subprocess.run(args, capture_output=True, timeout=900, env=self.env, **QUIET)
            return r.returncode == 0 and os.path.exists(wrl)
        except (OSError, subprocess.SubprocessError):
            return False


ISO_TOP = "-40,0,25"         # tilt towards the viewer, then turn
ISO_SIDE = "-62,0,25"         # lower, closer to the side: shows what stands between two boards
ISO_BOTTOM = "-40,0,155"      # seen from the board's bottom side: the jig lies underneath


def build_visuals(design, plan: Dict[str, Any], fixture: Optional[Dict[str, Any]], jig: Optional[Dict[str, Any]],
                  paths: Dict[str, str], out_dir: str, size: Tuple[int, int] = (1600, 1000)) -> Dict[str, Any]:
    """Render all stills. Returns {"images": {name: png path}, "log", "available"}."""
    vc = (design.cfg.get("visuals") or {}) if hasattr(design, "cfg") else {}
    if vc.get("width") and vc.get("height") and tuple(size) == (1600, 1000):
        size = (int(vc["width"]), int(vc["height"]))
    rc = render_choice(getattr(design, "cfg", None))
    rd = Renderer(out_dir, size[0], size[1], quality=str(vc.get("quality") or "best"), renderer=rc["renderer"],
                  blender=rc["blender"])
    res: Dict[str, Any] = {"images": {}, "log": rd.log, "available": rd.available}
    from .animate import default_workers
    workers = int(vc.get("workers") or 0) or default_workers()
    queue: List[Tuple[str, tuple, Dict[str, Any]]] = []      # stills to render, several at a time (see below)

    def later(name: str, *a, **k) -> None:
        queue.append((name, a, k))
    if not rd.available:
        rd.log.append("kicad-cli not found: 3D renders skipped")
        rd.close()
        rd.write_log(os.path.join(out_dir, "render.log"))
        return res
    img = res["images"]
    b = design.board
    bb = b.outline_bbox()
    sd = rd.scene_dir

    def P(name):
        return os.path.join(out_dir, name + ".png")

    # ---- the DUT itself -------------------------------------------------------------------
    for name, side, rot in (("dut_iso", "top", ISO_TOP), ("dut_top", "top", None), ("dut_bottom", "bottom", None)):
        later(name, b.path, P(name), side=side, rotate=rot)
    dut_wrl = os.path.join(sd, "dut.wrl")
    have_dut_wrl = rd.export_vrml(b.path, dut_wrl, (bb.cx, bb.cy))

    # ---- fixture ----------------------------------------------------------------------------
    if fixture and paths.get("fixture") and os.path.exists(paths["fixture"]):
        later("fixture_iso", paths["fixture"], P("fixture_iso"), rotate=ISO_TOP)
        if have_dut_wrl:
            with open(paths["fixture"], "r", encoding="utf-8") as fh:
                fx_text = fh.read().replace("${KIPRJMOD}", sexpr_path(os.path.dirname(os.path.abspath(paths["fixture"]))))
            clear = float(plan["pogo"].get("probe_clearance_mm", 6.0))
            from .testplan import fixture_side
            mirror = fixture_side(plan) == "top"
            rotate = (0.0, 180.0, 0.0) if mirror else (0.0, 0.0, 0.0)

            nest = fixture.get("nest") or {}

            def fixture_scene(lift: float, tag: str, pressed: bool = False) -> str:
                items = []
                for s in fixture.get("sites", []):
                    dx, dy = s["offset"]
                    items.append(model_footprint("DUT%d" % s["site"], bb.cx + dx, bb.cy + dy, dut_wrl,
                                                 offset=(0.0, 0.0, clear + b.thickness / 2 + lift), rotate=rotate))
                text = fx_text
                if nest.get("enabled"):                 # every nest pressed down and its clamp closed, or open
                    from .nest import scene_text
                    text = scene_text(fx_text, nest, b.name, sd, pressed, 0.0 if pressed else 95.0)
                path = os.path.join(sd, "fixture_scene_%s.kicad_pcb" % tag)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(append_items(text, items))
                return path

            # exploded: the board well above the pins and a lower camera, so the pogo pins show between the boards
            high = max(30.0, min(60.0, 0.3 * max(bb.w, bb.h)))
            shots = [("fixture_dut_exploded", high, ISO_SIDE, 0.72, False), ("fixture_dut_seated", 0.0, ISO_TOP, 0.8, True)]
            if nest.get("enabled"):                     # in its nest, above the pins, clamp open
                shots.insert(1, ("fixture_dut_loaded", float(nest["heights"]["travel"]), ISO_TOP, 0.8, False))
            for name, lift, rot, zoom, pressed in shots:
                later(name, fixture_scene(lift, name, pressed), P(name), rotate=rot, zoom=zoom)

    # ---- solder jig -----------------------------------------------------------------------------
    if jig and paths.get("jig_stl") and os.path.exists(paths["jig_stl"]):
        x0, y0, _, _ = jig["board_bbox_in_jig_mm"]
        ox, oy = bb.x0 - x0, bb.y0 - y0               # board coords of the jig frame origin
        support = float(jig["support_height_mm"])
        shapes = jig_scene_shapes(paths["jig_stl"], ox, oy, support)
        shapes += material_shapes(jig, os.path.dirname(paths["jig_stl"]), ox, oy, support)
        jig_wrl = scene_model(sd, "jig_scene", shapes)
        # jig alone, on a neutral plate
        jw, jl = jig["jig_size_mm"][0], jig["jig_size_mm"][1]
        plate = [W.gr_rect(ox - 2, oy - jl - 2, ox + jw + 2, oy + 2),
                 model_footprint("JIG", ox, oy, jig_wrl, offset=(0.0, 0.0, support), rotate=(180.0, 0.0, 0.0))]
        plate_path = os.path.join(sd, "jig_alone.kicad_pcb")
        with open(plate_path, "w", encoding="utf-8") as fh:
            fh.write(W.board([], plate, thickness=0.2))
        later("jig_iso", plate_path, P("jig_iso"), rotate=ISO_TOP, zoom=0.85)
        # the parts in the jig, the PCB above it / seated (outside the placer loop: every board has them)
        with open(b.path, "r", encoding="utf-8") as fh:
            dut_text = fh.read()
        parts = jig.get("parts_to_place", [])

        def jig_scene(gap: float, parts_in_jig: bool, tag: str) -> str:
            text = dut_text
            items = [model_footprint("JIG", ox, oy, jig_wrl, offset=(0.0, 0.0, gap))]
            if parts_in_jig and gap > 0:
                text = hide_models(text, parts)
                for ref in parts:
                    fp = b.by_ref.get(ref)
                    if fp is None:
                        continue
                    for m in fp.models:
                        if m.hide:
                            continue
                        items.append(model_footprint("P_" + ref, fp.x, fp.y, m.path,
                                                     offset=(m.offset[0], m.offset[1], m.offset[2] + gap),
                                                     rotate=m.rotate, angle=fp.angle, scale=m.scale))
            path = os.path.join(sd, "jig_scene_%s.kicad_pcb" % tag)
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(append_items(text, items))
            return path

        gap = max(15.0, support * 1.1, 0.16 * max(bb.w, bb.h))
        for name, g, inj in (("jig_exploded", gap, True), ("jig_assembled", 0.0, False)):
            later(name, jig_scene(g, inj, name), P(name), side="bottom", rotate=ISO_BOTTOM, zoom=0.75)
    # ---- drop-in placers (E10): each slide block alone on a plate, in the board's own frame ----------------------
    for pl_ in getattr(design, "placers", None) or []:
        stl_ = paths.get("placer_%s_%s_slides" % (pl_.get("kind"), pl_.get("side")))
        gr_ = pl_.get("grid") or {}
        if not stl_ or not os.path.exists(stl_) or not gr_:
            continue
        idx_: Dict[Tuple[float, float, float], int] = {}
        vs_: List[Tuple[float, float, float]] = []
        fs_: List[Tuple[int, ...]] = []
        for tri in read_stl(stl_):
            f_ = []
            for (x_, y_, z_) in tri:
                q_ = (round(x_, 4), round(y_, 4), round(z_, 4))
                if q_ not in idx_:
                    idx_[q_] = len(vs_)
                    vs_.append(q_)
                f_.append(idx_[q_])
            fs_.append(tuple(f_))
        wrl_ = scene_model(sd, "placer_%s_%s" % (pl_["kind"], pl_["side"]), [(vs_, fs_, (0.95, 0.55, 0.12))])
        ax0_, ay1_ = float(gr_["ax0"]), float(gr_["ay1"])
        w_, h_ = gr_["nx"] * gr_["res"], gr_["ny"] * gr_["res"]
        plate_ = [W.gr_rect(ax0_ - 2, ay1_ - h_ - 2, ax0_ + w_ + 2, ay1_ + 2),
                  model_footprint("PLACER", ax0_, ay1_, wrl_, offset=(0.0, 0.0, 0.0), rotate=(0.0, 0.0, 0.0))]
        pp_ = os.path.join(sd, "placer_%s_%s.kicad_pcb" % (pl_["kind"], pl_["side"]))
        with open(pp_, "w", encoding="utf-8") as fh:
            fh.write(W.board([], plate_, thickness=0.2))
        nm_ = "placer_%s_%s" % (pl_["kind"], pl_["side"])
        later(nm_, pp_, P(nm_), rotate=ISO_TOP, zoom=0.85)
    # every still above at once, ``workers`` kicad-cli calls at a time (each spends ~0.5 s starting before its
    # multi-threaded ray tracer runs, so several at once keep every core busy)
    from concurrent.futures import ThreadPoolExecutor, as_completed
    if rd.quality in RAYTRACE_PRESETS or rd.quality == "ultra":
        rd.env_for("high" if rd.quality == "ultra" else rd.quality)                      # its settings folder, once, before the threads start
    t_stills = time.time()
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(queue) or 1))) as ex:
        futs = {ex.submit(rd.render, *a, **k): name for name, a, k in queue}
        for fut in as_completed(futs):
            try:
                if fut.result():
                    img[futs[fut]] = P(futs[fut])
            except Exception as exc:  # a still that fails is left out of the guide
                rd.log.append("render %s failed: %r" % (futs[fut], exc))
    rd.note_batch([P(n) for n, _a, _k in queue], time.time() - t_stills)
    bpath = getattr(getattr(design, "board", None), "path", None)
    if bpath and queue:
        from . import rendertime
        rendertime.remember_frames(bpath, "stills", len(queue))
    res["missing"] = sorted(n for n, _a, _k in queue if n not in img)
    # B8, R1: a picture that should show a jig or a placer and does not (KiCad did not draw the toolkit's mesh, or
    # drew nothing) is drawn by the toolkit's own renderer; left out only if that cannot show it either
    jig_pics = [n for n, _a, _k in queue if n in ("jig_iso", "jig_exploded", "jig_assembled") or
                n.startswith("placer_")]
    if jig_pics:
        from .renderdoc import jig_visible
        bad = [n for n in jig_pics if n not in img or not jig_visible(img[n])[0]]
        if bad:
            rd.log.append("jig or placer not visible in %s: drawn by PCB TestKit's own renderer" % ", ".join(bad))
            reuse, rd.no_reuse = getattr(rd, "no_reuse", False), True
            for n in dict.fromkeys(bad):
                _name, a, k = next(q for q in queue if q[0] == n)
                if rd.render(*a, renderer="builtin", **k) and jig_visible(P(n))[0]:
                    img[n] = P(n)
                    if n in res["missing"]:
                        res["missing"].remove(n)
                    continue
                rd.log.append("jig still not visible in %s: the picture is left out (kept in visuals/left-out)" % n)
                img.pop(n, None)
                keep_aside(P(n))
                if n not in res["missing"]:
                    res["missing"].append(n)
            rd.no_reuse = reuse
        res["jig_checked"] = jig_pics
    if jig and paths.get("jig_stl") and os.path.exists(paths["jig_stl"]):
        # two-jig workflow: one still per step (print, fit the parts, holding jig on top, turned over, solder)
        if str(jig.get("workflow", "")) == "two_jig" and jig.get("placement"):
            try:
                from .animate import Shot, Stage, render_shots
                st = Stage(design, plan, fixture, jig, paths, rd, out_dir, size=size, quality=rd.quality)
                shot = st.step_stills()
                if shot is not None:
                    render_shots([shot], rd, workers)
                    from .renderdoc import jig_visible
                    bad = [j["png"] for j in shot.jobs if not os.path.exists(j["png"]) or not jig_visible(j["png"])[0]]
                    if bad:                              # B8, R1: drawn by the toolkit's own renderer, else left out
                        rd.log.append("jig not visible in %s: drawn by PCB TestKit's own renderer" % ", ".join(
                            os.path.basename(f) for f in bad))
                        redo = Shot(shot.name, shot.fps, shot.hold)
                        redo.jobs = [j for j in shot.jobs if j["png"] in bad]
                        mode, rd.mode = rd.mode, "builtin"
                        reuse, rd.no_reuse = getattr(rd, "no_reuse", False), True
                        try:
                            render_shots([redo], rd, workers)
                        finally:
                            rd.mode, rd.no_reuse = mode, reuse
                        shot.files = [j["png"] for j in shot.jobs if os.path.exists(j["png"])]
                    for f in shot.files:
                        n = os.path.splitext(os.path.basename(f))[0]
                        if not os.path.exists(f):
                            res["missing"].append(n)
                        elif f in bad and not jig_visible(f)[0]:
                            rd.log.append("jig still not visible in %s: the picture is left out (kept in "
                                          "visuals/left-out)" % n)
                            res["missing"].append(n)
                            keep_aside(f)
                        else:
                            img[n] = f
                rd.log.extend(st.log)
            except Exception as exc:  # the step stills are optional
                rd.log.append("jig step renders failed: %r" % exc)
    rd.close()
    rd.write_log(os.path.join(out_dir, "render.log"), res["missing"])
    return res


def keep_aside(png: str) -> None:
    """A picture left out of the guide (it does not show what it should) is kept in visuals/left-out, to look at."""
    if not os.path.exists(png):
        return
    d = os.path.join(os.path.dirname(png), "left-out")
    try:
        os.makedirs(d, exist_ok=True)
        os.replace(png, os.path.join(d, os.path.basename(png)))
    except OSError:
        try:
            os.remove(png)
        except OSError:
            pass


def clean_scenes(out_dir: str) -> None:
    shutil.rmtree(os.path.join(out_dir, "scenes"), ignore_errors=True)
