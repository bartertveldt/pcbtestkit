"""The toolkit's own renderer (R1, 1.3.2): a scene board drawn from meshes, without KiCad's 3D viewer.

``kicad-cli pcb render`` has to load every 3D model of a scene itself, and some PCs do not draw the models the toolkit
writes (the jigs, the placers, the nests): a PC that is locked, asleep or closed, a path KiCad cannot open. This
renderer takes the same scene board and the same camera and draws it itself:

- the board, its parts and every library model: KiCad's GLB export of the scene (``kicad-cli pcb export glb``, no
  display needed), once per scene, cached;
- every VRML model (the toolkit's own meshes and older library models): read here and placed exactly the way KiCad
  places them (:func:`pcbtestkit.models3d._apply_model_transform`, the footprint's position, angle and side);
- KiCad's camera, measured: ``side`` (top / bottom), ``rotate`` (X tilt, Y, Z turn), ``zoom``, ``pan``, ``pivot``,
  ``perspective`` (45 degrees, the camera 1.25 x the board's longest side from the board's centre at mid-thickness;
  orthographic shows 1.0355 x that side), so a picture looks the same whichever renderer drew it;
- a scanline z-buffer at twice the size, scaled down for smooth edges; flat shading with a key light and a head light;
  KiCad's default background.

Standard library only. Frame: KiCad's 3D frame in mm (X = board x, Y = -board y, Z up from the board's bottom face).
"""
from __future__ import annotations

import hashlib
import math
import os
import re
import struct
import subprocess
import tempfile
import threading
import zlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

VH_K, DIST_K, FOV, PAN_K = 1.0355, 1.25, 45.0, 0.078
BG_TOP, BG_BOTTOM = (204, 204, 229), (102, 102, 127)          # KiCad's default 3D background
GLB_FLAGS = ["--include-soldermask", "--include-silkscreen", "--include-pads", "--include-tracks"]
MESH_REV = 1


class Mesh:
    """Triangles: ``v`` flat [x, y, z, ...], ``f`` flat vertex indices (three per triangle), one colour. R4:
    ``metal`` and ``rough`` (glTF's metallic and roughness, None: not given), ``linear`` (the colour is in linear
    light, as glTF stores a STEP model's colours; else sRGB, as KiCad writes the board's own)."""
    __slots__ = ("v", "f", "rgb", "alpha", "metal", "rough", "linear")

    def __init__(self, v: List[float], f: List[int], rgb: Tuple[float, float, float], alpha: float = 1.0,
                 metal: Optional[float] = None, rough: Optional[float] = None, linear: bool = False):
        self.v, self.f, self.rgb, self.alpha = v, f, rgb, alpha
        self.metal, self.rough, self.linear = metal, rough, linear


# --------------------------------------------------------------------------------------------------------------- #
# reading meshes
# --------------------------------------------------------------------------------------------------------------- #
_vrml_cache: Dict[str, List[Mesh]] = {}


def read_vrml(path: str) -> List[Mesh]:
    """The shapes of a VRML 2 file with their colours, in the model's frame in mm (KiCad: 1 unit = 0.1 inch). The
    scene graph is followed: Transform nodes (nested, as KiCad's board export places every part's model) and shapes
    used again by name (DEF / USE)."""
    return read_vrml_keyed(path)[1]


def read_vrml_keyed(path: str) -> Tuple[str, List[Mesh]]:
    """(the file's content hash, :func:`read_vrml`'s meshes). Kept by content: a video writes the same model again
    for every frame under another name, and it is read (and drawn by the GPU renderer, R4) once."""
    import hashlib
    with open(path, "rb") as fh:
        data = fh.read()
    key = hashlib.sha1(data).hexdigest()
    got = _vrml_cache.get(key)
    if got is None:
        got = vrml_meshes(data.decode("latin-1"))
        if len(_vrml_cache) > 64:
            _vrml_cache.clear()
        _vrml_cache[key] = got
    return key, got


_TOK = re.compile(r'"(?:[^"\\]|\\.)*"|[{}\[\]]|[^\s{}\[\],"#]+|#[^\n]*')
_GROUPS = ("Transform", "Group", "Collision", "Anchor", "Billboard", "Switch", "LOD")


class _Node:
    __slots__ = ("kind", "f")

    def __init__(self, kind: str):
        self.kind, self.f = kind, {}


def _vrml_tree(text: str) -> List[Any]:
    """The top-level nodes of a VRML 2 file (fields: numbers as lists of floats, nodes as _Node)."""
    toks = [t for t in _TOK.findall(text) if not t.startswith("#")]
    n = len(toks)
    defs: Dict[str, Any] = {}
    pos = 0

    def node(i: int) -> Tuple[Any, int]:
        """The node at toks[i] (DEF name Kind {...} | USE name | Kind {...})."""
        name = None
        if toks[i] == "USE":
            return defs.get(toks[i + 1]), i + 2
        if toks[i] == "DEF":
            name, i = toks[i + 1], i + 2
        nd = _Node(toks[i])
        i += 1
        if i < n and toks[i] == "{":
            i += 1
            while i < n and toks[i] != "}":
                fname = toks[i]
                i += 1
                if fname in ("ROUTE", "PROTO", "EXTERNPROTO"):
                    continue
                val, i = value(i)
                nd.f[fname] = val
            i += 1
        if name:
            defs[name] = nd
        return nd, i

    def is_node(i: int) -> bool:
        t = toks[i]
        return t in ("DEF", "USE") or (i + 1 < n and toks[i + 1] == "{" and t[:1].isalpha())

    def value(i: int) -> Tuple[Any, int]:
        if toks[i] == "[":
            i += 1
            items: List[Any] = []
            nums: List[float] = []
            while i < n and toks[i] != "]":
                if is_node(i):
                    nd, i = node(i)
                    items.append(nd)
                    continue
                try:
                    nums.append(float(toks[i]))
                except ValueError:
                    pass
                i += 1
            return (items if items else nums), i + 1
        if is_node(i):
            return node(i)
        if toks[i] == "NULL":
            return None, i + 1
        nums = []
        while i < n:
            try:
                nums.append(float(toks[i]))
            except ValueError:
                if toks[i] in ("TRUE", "FALSE") and not nums:
                    return toks[i] == "TRUE", i + 1
                if toks[i].startswith('"') and not nums:
                    return toks[i][1:-1], i + 1
                break
            i += 1
        return nums, i

    tops = []
    while pos < n:
        if is_node(pos):
            nd, pos = node(pos)
            tops.append(nd)
        else:
            pos += 1
    return tops


def _axis_rot(r: Sequence[float]) -> List[List[float]]:
    x, y, z, a = (list(r) + [0.0, 0.0, 1.0, 0.0])[:4]
    ln = math.sqrt(x * x + y * y + z * z) or 1.0
    x, y, z = x / ln, y / ln, z / ln
    c, s, k = math.cos(a), math.sin(a), 1.0 - math.cos(a)
    return [[c + x * x * k, x * y * k - z * s, x * z * k + y * s],
            [y * x * k + z * s, c + y * y * k, y * z * k - x * s],
            [z * x * k - y * s, z * y * k + x * s, c + z * z * k]]


def _xf_of(nd: "_Node") -> List[float]:
    """A Transform node's 3 x 4 map: T x C x R x SR x S x -SR x -C (VRML97)."""
    def v3(name, d):
        v = nd.f.get(name)
        return (list(v) + list(d))[:3] if isinstance(v, list) and len(v) >= 3 else list(d)
    t, c, s = v3("translation", (0, 0, 0)), v3("center", (0, 0, 0)), v3("scale", (1, 1, 1))
    r = nd.f.get("rotation") if isinstance(nd.f.get("rotation"), list) else [0, 0, 1, 0]
    so = nd.f.get("scaleOrientation") if isinstance(nd.f.get("scaleOrientation"), list) else [0, 0, 1, 0]
    R, SR = _axis_rot(r), _axis_rot(so)
    SRt = [[SR[j][i] for j in range(3)] for i in range(3)]
    S = [[s[0], 0, 0], [0, s[1], 0], [0, 0, s[2]]]
    L = _mm(_mm(_mm(R, SR), S), SRt)
    # p' = T + C + L (p - C)
    off = [t[k] + c[k] - sum(L[k][j] * c[j] for j in range(3)) for k in range(3)]
    return [L[0][0], L[0][1], L[0][2], off[0], L[1][0], L[1][1], L[1][2], off[1], L[2][0], L[2][1], L[2][2], off[2]]


def vrml_meshes(text: str, unit: float = 2.54) -> List[Mesh]:
    """Every shape of a VRML 2 text, placed by its Transform nodes, in mm (``unit`` mm per file unit)."""
    out: List[Mesh] = []
    ident = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0]

    def colour(shape: "_Node") -> Tuple[Tuple[float, float, float], float]:
        app = shape.f.get("appearance")
        mat = app.f.get("material") if isinstance(app, _Node) else None
        if not isinstance(mat, _Node):
            return (0.6, 0.6, 0.6), 1.0
        d = mat.f.get("diffuseColor")
        rgb = (d[0], d[1], d[2]) if isinstance(d, list) and len(d) >= 3 else (0.6, 0.6, 0.6)
        tr = mat.f.get("transparency")
        return rgb, 1.0 - (tr[0] if isinstance(tr, list) and tr else 0.0)

    def shape(nd: "_Node", a: List[float]) -> None:
        g = nd.f.get("geometry")
        if not isinstance(g, _Node) or g.kind != "IndexedFaceSet":
            return
        co = g.f.get("coord")
        pts = co.f.get("point") if isinstance(co, _Node) else None
        idx = g.f.get("coordIndex")
        if not isinstance(pts, list) or not isinstance(idx, list) or not pts or not idx:
            return
        nv = len(pts) // 3
        v: List[float] = []
        a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11 = a
        for i in range(0, nv * 3, 3):
            x, y, z = pts[i], pts[i + 1], pts[i + 2]
            v += ((a0 * x + a1 * y + a2 * z + a3) * unit, (a4 * x + a5 * y + a6 * z + a7) * unit,
                  (a8 * x + a9 * y + a10 * z + a11) * unit)
        f: List[int] = []
        face: List[int] = []
        for k in idx + [-1.0]:
            k = int(k)
            if k >= 0:
                face.append(k)
                continue
            if len(face) >= 3 and max(face) < nv:
                b0 = face[0]
                for q in range(1, len(face) - 1):
                    f += (b0, face[q], face[q + 1])
            face = []
        if f:
            rgb, alpha = colour(nd)
            out.append(Mesh(v, f, rgb, alpha))

    def walk(nd: Any, a: List[float], depth: int) -> None:
        if not isinstance(nd, _Node) or depth > 64:
            return
        if nd.kind == "Shape":
            shape(nd, a)
            return
        if nd.kind in _GROUPS:
            here = _compose(a, _xf_of(nd)) if nd.kind == "Transform" else a
            kids = nd.f.get("children")
            if nd.kind in ("Switch", "LOD"):
                kids = nd.f.get("choice") or nd.f.get("level") or kids
                if nd.kind == "Switch":
                    w = nd.f.get("whichChoice")
                    k = int(w[0]) if isinstance(w, list) and w else -1
                    kids = [kids[k]] if isinstance(kids, list) and 0 <= k < len(kids) else []
                elif isinstance(kids, list) and kids:
                    kids = kids[:1]
            if isinstance(kids, _Node):
                kids = [kids]
            for k in kids or []:
                walk(k, here, depth + 1)

    for top in _vrml_tree(text):
        walk(top, ident, 0)
    return out


_glb_cache: Dict[Tuple[str, float, int], List[Mesh]] = {}


def read_glb(path: str) -> List[Mesh]:
    """Every mesh of a binary glTF file KiCad exported, with its material colour, in KiCad's 3D frame (mm)."""
    import json
    from .parts3d import _accessor, _mat_mul, _node_matrix
    st = os.stat(path)
    key = (os.path.abspath(path), st.st_mtime, st.st_size)
    if key in _glb_cache:
        return _glb_cache[key]
    with open(path, "rb") as fh:
        data = fh.read()
    magic, _ver, length = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        raise ValueError("not a binary glTF file")
    off, js, blob = 12, None, b""
    while off + 8 <= min(length, len(data)):
        clen, ctype = struct.unpack_from("<II", data, off)
        chunk = data[off + 8:off + 8 + clen]
        off += 8 + clen
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8"))
        elif ctype == 0x004E4942:
            blob = chunk
    if js is None:
        raise ValueError("glTF file without JSON")
    nodes, meshes = js.get("nodes", []), js.get("meshes", [])
    mats = js.get("materials", [])
    out: List[Mesh] = []

    def colour(mi: Optional[int]) -> Tuple[Tuple[float, float, float], float]:
        if mi is None or mi >= len(mats):
            return (0.6, 0.6, 0.6), 1.0
        c = (mats[mi].get("pbrMetallicRoughness") or {}).get("baseColorFactor") or [0.6, 0.6, 0.6, 1.0]
        return (float(c[0]), float(c[1]), float(c[2])), float(c[3]) if len(c) > 3 else 1.0

    def pbr(mi: Optional[int]) -> Tuple[Optional[float], Optional[float], bool]:
        """(metallic, roughness, linear): KiCad writes its board's materials with both factors and in sRGB; a STEP
        model's colours come without them, in linear light (glTF's own)."""
        if mi is None or mi >= len(mats):
            return None, None, False
        p = mats[mi].get("pbrMetallicRoughness") or {}
        if "metallicFactor" in p or "roughnessFactor" in p:
            return float(p.get("metallicFactor", 0.0)), float(p.get("roughnessFactor", 0.5)), False
        return None, None, True

    def walk(ni: int, m: List[float]) -> None:
        nd = nodes[ni]
        w = _mat_mul(m, _node_matrix(nd))
        if "mesh" in nd:
            for prim in meshes[nd["mesh"]].get("primitives", []):
                if prim.get("mode", 4) != 4 or "POSITION" not in prim.get("attributes", {}):
                    continue
                pos = _accessor(js, blob, prim["attributes"]["POSITION"])
                idx = _accessor(js, blob, prim["indices"]) if "indices" in prim else list(range(len(pos) // 3))
                v: List[float] = []
                for k in range(0, len(pos) - 2, 3):
                    x, y, z = pos[k], pos[k + 1], pos[k + 2]
                    gx = w[0] * x + w[1] * y + w[2] * z + w[3]
                    gy = w[4] * x + w[5] * y + w[6] * z + w[7]
                    gz = w[8] * x + w[9] * y + w[10] * z + w[11]
                    v += (gx * 1000.0, -gz * 1000.0, gy * 1000.0)       # glTF Y up -> KiCad 3D (Z up, Y = -y)
                rgb, alpha = colour(prim.get("material"))
                out.append(Mesh(v, [int(i) for i in idx[:len(idx) // 3 * 3]], rgb, alpha, *pbr(prim.get("material"))))
        for c in nd.get("children", []):
            walk(c, w)

    ident = [1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    scenes = js.get("scenes") or [{"nodes": list(range(len(nodes)))}]
    for root in scenes[js.get("scene", 0)].get("nodes", []):
        walk(root, ident)
    if len(_glb_cache) > 16:
        _glb_cache.clear()
    _glb_cache[key] = out
    return out


# --------------------------------------------------------------------------------------------------------------- #
# a scene board's meshes
# --------------------------------------------------------------------------------------------------------------- #
def _cache_dir() -> str:
    from .settings import home
    return os.path.join(home(), "cache", "meshrender")


def export_glb(text: str, src_dir: str, log: Optional[List[str]] = None, flags: Optional[List[str]] = None,
               key: Optional[str] = None) -> Optional[str]:
    """KiCad's GLB export of a board (its text), with solder mask, silkscreen, pads and tracks (``flags``: others);
    cached by content (or ``key``, what the export depends on) and KiCad's version. None without kicad-cli or when
    the export fails."""
    from .kicad_cli import QUIET, find_kicad_cli, kicad_version
    cli = find_kicad_cli()
    if not cli or os.environ.get("PCBTESTKIT_NO_KICAD_3D"):
        return None
    flags = GLB_FLAGS if flags is None else flags
    data = text.encode("utf-8")
    basis = data if key is None else key.encode("utf-8")
    hk = hashlib.sha1(basis + ("|%s|%d|%s" % (kicad_version(cli), MESH_REV, " ".join(flags))).encode())
    out = os.path.join(_cache_dir(), hk.hexdigest()[:24] + ".glb")
    if os.path.exists(out):
        return out
    with _EXPORT_LOCK:                                   # frames rendered at once wait for one export of a file
        lock = _EXPORT_LOCKS.setdefault(out, threading.Lock())
    with lock:
        if os.path.exists(out):
            return out
        return _export(cli, data, flags, out, log)


_EXPORT_LOCK = threading.Lock()
_EXPORT_LOCKS: Dict[str, Any] = {}


def _export(cli: str, data: bytes, flags: List[str], out: str, log: Optional[List[str]]) -> Optional[str]:
    from .kicad_cli import QUIET
    os.makedirs(os.path.dirname(out), exist_ok=True)
    # every export in a folder of its own: kicad-cli writes its scratch files ($tempfile$.bin.tmp) under fixed names
    # in the working folder, so two exports at once in one folder spoil each other (the paths in ``text`` are absolute)
    work = tempfile.mkdtemp(prefix="glb-", dir=os.path.dirname(out))
    tmp = os.path.join(work, "export.glb")
    src = os.path.join(work, "board.kicad_pcb")
    try:
        with open(src, "wb") as fh:
            fh.write(data)
        r = subprocess.run([cli, "pcb", "export", "glb", "--force"] + flags + ["-o", tmp, src],
                           capture_output=True, timeout=900, cwd=work, **QUIET)
        ok = r.returncode == 0 and os.path.getsize(tmp) > 20
        if not ok and log is not None:
            err = r.stderr or r.stdout or b""
            log.append("KiCad's 3D export failed: %s" % (err.decode("utf-8", "replace") if isinstance(err, bytes)
                                                          else err).strip()[-200:])
    except (OSError, subprocess.SubprocessError) as e:
        ok = False
        if log is not None:
            log.append("KiCad's 3D export failed: %s" % e)
    if ok:
        os.replace(tmp, out)
    import shutil
    shutil.rmtree(work, ignore_errors=True)
    return out if ok else None


# --------------------------------------------------------------------------------------------------------------- #
# R2: meshes exported once. The board without its parts once per board, every part's model once (on its own, at the
# origin), then placed here for every picture and frame: no KiCad run per frame.
# --------------------------------------------------------------------------------------------------------------- #
_PARSED: Dict[str, List["Mesh"]] = {}             # a GLB file -> its meshes, read once per process
_PARSED_LOCK = threading.Lock()
_MODEL_FAIL: Dict[str, float] = {}                # model files KiCad could not export (by mtime): not tried again


def glb_meshes(path: str) -> List["Mesh"]:
    """The meshes of a GLB file, read once per process."""
    with _PARSED_LOCK:
        got = _PARSED.get(path)
    if got is None:
        got = read_glb(path)
        with _PARSED_LOCK:
            if len(_PARSED) > 400:
                _PARSED.clear()
            _PARSED[path] = got
    return got


# A video's frames are scene boards that differ from the one before in a few blocks (the parts that moved): each
# top-level block (a footprint, a drawing, the setup) is parsed once, kept by its text, and the bare board (without
# the scene's parts) is put together from the blocks too
_TOP_BLOCK = re.compile(r"\n(?=\t\(|  \()")
_BLOCKS: Dict[str, Tuple[list, bool]] = {}              # block text -> (its parsed forms, a scene part)
_BLOCKS_LOCK = threading.Lock()


def scene_board(text: str) -> Tuple[Optional[list], Optional[str]]:
    """(the board's text parsed, its bare text as :func:`_bare_text` gives it) from blocks parsed before where it
    can; (None, None) when the text is not laid out one top-level block per line (then parse it whole)."""
    from . import sexpr as S
    i0 = text.find("(kicad_pcb")
    i1 = text.rfind(")")
    if i0 < 0 or i1 <= i0 or text[:i0].strip() or text[i1 + 1:].strip():
        return None, None
    pieces = _TOP_BLOCK.split(text[i0 + len("(kicad_pcb"):i1])
    root: list = ["kicad_pcb"]
    bare: List[str] = []
    try:
        for p in pieces:
            got = _BLOCKS.get(p)
            if got is None:
                forms = S.parse("(_ " + p + "\n)")[1:]
                body = p.lstrip()
                scene = (len(forms) == 1 and isinstance(forms[0], list) and forms[0][:1] in (["footprint"], ["module"])
                         and '"PCBTestKit:Scene"' in body[:200])
                got = (forms, scene)
                with _BLOCKS_LOCK:
                    if len(_BLOCKS) > 20000:
                        _BLOCKS.clear()
                    _BLOCKS[p] = got
            root.extend(got[0])
            if got[1]:
                body = p.strip()
                k = p.find(body)
                bare.append(p[:k] + p[k + len(body):])
            else:
                bare.append(p)
    except S.SexprError:
        return None, None
    return root, text[:i0] + "(kicad_pcb" + "\n".join(bare) + text[i1:]


def _bare_text(text: str) -> str:
    """A board's text without the toolkit's scene footprints (they only carry a model: a jig, the DUT, a part that
    moves): the same for every frame of a shot, whatever moves in it. The parts' models go with the export's flags."""
    from .visuals import footprint_spans
    out, pos = [], 0
    for s0, e0, _ref in footprint_spans(text):
        body = text[s0:e0]
        out.append(text[pos:s0])
        pos = e0
        if '"PCBTestKit:Scene"' not in body[:200]:
            out.append(body)
    out.append(text[pos:])
    return "".join(out)


def board_glb(text: str, src_dir: str, log: Optional[List[str]] = None, bare: Optional[str] = None
              ) -> Optional[str]:
    """KiCad's export of the board alone (body, copper, mask, silkscreen; no parts), once per board. ``bare``: the
    board's text without the scene's parts, when it is known already."""
    from .parts3d import board_for_export
    return export_glb(board_for_export(bare if bare is not None else _bare_text(text), src_dir, ["*"]), src_dir,
                      log, GLB_FLAGS + ["--no-components"])


def _inverse(a: List[float]) -> List[float]:
    m = [[a[0], a[1], a[2]], [a[4], a[5], a[6]], [a[8], a[9], a[10]]]
    det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0]) +
           m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    if abs(det) < 1e-12:
        raise ValueError("a model placement that cannot be undone")
    inv = [[(m[(c + 1) % 3][(r + 1) % 3] * m[(c + 2) % 3][(r + 2) % 3] -
             m[(c + 1) % 3][(r + 2) % 3] * m[(c + 2) % 3][(r + 1) % 3]) / det for c in range(3)] for r in range(3)]
    t = (a[3], a[7], a[11])
    ti = [-(inv[r][0] * t[0] + inv[r][1] * t[1] + inv[r][2] * t[2]) for r in range(3)]
    return [inv[0][0], inv[0][1], inv[0][2], ti[0], inv[1][0], inv[1][1], inv[1][2], ti[1],
            inv[2][0], inv[2][1], inv[2][2], ti[2]]


def _compose(a: List[float], b: List[float]) -> List[float]:
    """a after b (3 x 4 affine maps)."""
    out = []
    for r in range(3):
        for c in range(4):
            v = sum(a[r * 4 + k] * b[k * 4 + c] for k in range(3))
            out.append(v + (a[r * 4 + 3] if c == 3 else 0.0))
    return out


def model_meshes(path: str, log: Optional[List[str]] = None) -> Optional[Tuple[str, List["Mesh"], List[float]]]:
    """A part's 3D model (a STEP file, say) as KiCad exports it, on its own at the origin: (its key, the meshes, the
    map that takes them back to the model's own frame). Exported once (cached by the file and KiCad's version); None
    when KiCad cannot export it here."""
    from . import kicad_writer as W
    from .pcb import load_board
    from .visuals import model_footprint
    try:
        st = os.stat(path)
    except OSError:
        return None
    if _MODEL_FAIL.get(path) == st.st_mtime:
        return None
    mk = (path, st.st_size, st.st_mtime_ns)                 # a video asks for the same models in every frame
    if mk in _MODEL_KEPT:
        return _MODEL_KEPT[mk]
    got = _model_meshes(path, st, log)
    if got is not None:
        if len(_MODEL_KEPT) > 256:
            _MODEL_KEPT.clear()
        _MODEL_KEPT[mk] = got
    return got


_MODEL_KEPT: Dict[Tuple[str, int, int], Tuple[str, List["Mesh"], List[float]]] = {}


def _model_meshes(path: str, st: Any, log: Optional[List[str]]) -> Optional[Tuple[str, List["Mesh"], List[float]]]:
    from . import kicad_writer as W
    from .pcb import load_board
    from .visuals import model_footprint
    text = W.board([], [W.gr_rect(-1, -1, 1, 1, "Edge.Cuts", 0.1),
                        model_footprint("M", 0.0, 0.0, path.replace("\\", "/"))])
    glb = export_glb(text, os.path.dirname(path), log, ["--no-board-body"],
                     "model|%s|%d|%d" % (path.replace("\\", "/"), st.st_size, int(st.st_mtime)))
    if not glb:
        _MODEL_FAIL[path] = st.st_mtime
        return None
    b = load_board(path + ".kicad_pcb", text=text)
    fp = b.footprints[0]
    a0 = _affine(fp, fp.models[0], float(b.thickness or 1.6))
    return "glb|" + glb, glb_meshes(glb), _inverse(a0)


def _affine(fp: Any, m: Any, t: float) -> List[float]:
    """The model-to-KiCad-3D map of one footprint model as a 3 x 4 matrix (KiCad's own placement, evaluated)."""
    from .parts3d import _model_to_board

    def f(p):
        x, y, z = _model_to_board(fp, m, t, p)
        return x, -y, z
    o, ex, ey, ez = f((0.0, 0.0, 0.0)), f((1.0, 0.0, 0.0)), f((0.0, 1.0, 0.0)), f((0.0, 0.0, 1.0))
    return [ex[0] - o[0], ey[0] - o[0], ez[0] - o[0], o[0],
            ex[1] - o[1], ey[1] - o[1], ez[1] - o[1], o[1],
            ex[2] - o[2], ey[2] - o[2], ez[2] - o[2], o[2]]


def _apply(mesh: Mesh, a: List[float]) -> Mesh:
    v, out = mesh.v, []
    a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11 = a
    for k in range(0, len(v), 3):
        x, y, z = v[k], v[k + 1], v[k + 2]
        out += (a0 * x + a1 * y + a2 * z + a3, a4 * x + a5 * y + a6 * z + a7, a8 * x + a9 * y + a10 * z + a11)
    return Mesh(out, mesh.f, mesh.rgb, mesh.alpha, mesh.metal, mesh.rough, mesh.linear)


def _box(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float, rgb, alpha: float = 1.0) -> Mesh:
    v = [x for z in (z0, z1) for y in (y0, y1) for x0_ in ((x0, y, z), (x1, y, z)) for x in x0_]
    f = [0, 2, 1, 1, 2, 3, 4, 5, 6, 5, 7, 6, 0, 1, 4, 1, 5, 4, 2, 6, 3, 3, 6, 7, 0, 4, 2, 2, 4, 6, 1, 3, 5, 3, 7, 5]
    return Mesh(v, f, rgb, alpha)


Part = Tuple[str, List["Mesh"], Optional[List[float]]]   # (what the meshes are, the meshes, where they go: None = there)


PASTE_RGB = (0.70, 0.70, 0.72)          # KiCad's solder paste: a light grey over the pads (sRGB)


def _pad_outline(shape: str, w: float, h: float, rratio: float, seg: int = 5) -> List[Tuple[float, float]]:
    """A pad's outline in its own frame (counter-clockwise, Y up): a rectangle with rounded corners, whose radius is
    the shape's (none for a rectangle, a trapezoid or a custom pad's anchor; the ratio for a rounded rectangle; half
    the short side for a circle or an oval)."""
    short = min(w, h)
    r = {"roundrect": max(0.0, min(0.5, rratio)) * short, "circle": short / 2.0, "oval": short / 2.0}.get(shape, 0.0)
    if r <= 1e-6:
        return [(w / 2, h / 2), (-w / 2, h / 2), (-w / 2, -h / 2), (w / 2, -h / 2)]
    if shape == "circle":
        seg = 6
    out: List[Tuple[float, float]] = []
    for k, (sx, sy) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        cx, cy = sx * max(0.0, w / 2 - r), sy * max(0.0, h / 2 - r)
        for i in range(seg + 1):
            a = (k + i / float(seg)) * math.pi / 2.0
            out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return out


def paste_part(b: Any, board_meshes: Sequence[Mesh], t: float) -> Optional[Tuple[str, List[Mesh], None]]:
    """KiCad's 3D view draws the solder paste on every pad that has it; its 3D export leaves it out. The paste of the
    board's pads (each pad's own margin, else its footprint's, else the board's) as a flat light grey mesh a side,
    just over the export's own pads. None where no pad has paste or the export has no copper."""
    top = bot = None
    for m in board_meshes:
        if (m.metal or 0.0) < 0.5 or not m.v:
            continue
        zs = m.v[2::3]
        hi, lo = max(zs), min(zs)
        if hi <= t + 0.3 and hi > t / 2.0:
            top = hi if top is None else max(top, hi)
        if lo >= -0.3 and lo < t / 2.0:
            bot = lo if bot is None else min(bot, lo)
    sides: Dict[str, Tuple[List[float], List[int]]] = {"top": ([], []), "bottom": ([], [])}
    for fp in getattr(b, "footprints", []):
        for pd in fp.pads:
            if pd.kind != "smd":
                continue
            lay = set(pd.layers)
            on = [sd for sd, name in (("top", "F.Paste"), ("bottom", "B.Paste")) if name in lay or "*.Paste" in lay]
            if not on:
                continue
            mg = next((v for v in (pd.paste_margin, fp.paste_margin, b.paste_margin) if v is not None), 0.0)
            ra = next((v for v in (pd.paste_ratio, fp.paste_ratio, b.paste_ratio) if v is not None), 0.0)
            grow = float(mg) + float(ra) * min(pd.w, pd.h)
            w, h = pd.w + 2 * grow, pd.h + 2 * grow
            if w <= 0.01 or h <= 0.01:
                continue
            ring = _pad_outline(pd.shape, w, h, pd.rratio)
            c, s_ = math.cos(math.radians(pd.angle)), math.sin(math.radians(pd.angle))
            for sd in on:
                z = top if sd == "top" else bot
                if z is None:
                    continue
                z += 0.012 if sd == "top" else -0.012
                v, f = sides[sd]
                i0 = len(v) // 3
                v += [pd.x, -pd.y, z]
                for lx, ly in ring:
                    v += [pd.x + lx * c - ly * s_, -pd.y + lx * s_ + ly * c, z]
                n = len(ring)
                for k in range(n):
                    a, b2 = i0 + 1 + k, i0 + 1 + (k + 1) % n
                    f += [i0, a, b2] if sd == "top" else [i0, b2, a]
    meshes = [Mesh(v, f, PASTE_RGB, 1.0, 0.0, 0.55) for v, f in sides.values() if f]
    if not meshes:
        return None
    h = hashlib.sha1()
    for m in meshes:
        h.update(struct.pack("<%df" % len(m.v), *m.v))
    return ("paste|" + h.hexdigest(), meshes, None)


def _with_paste(key: str, meshes: List[Mesh], b: Any, t: float) -> Tuple[str, List[Mesh], None]:
    """The board's part with its paste in it (one model: a ray tracer tests one model over the board, not two)."""
    paste = paste_part(b, meshes, t)
    return (key, meshes, None) if paste is None else (key + "|" + paste[0], meshes + paste[1], None)


def scene_meshes(board_path: str, log: Optional[List[str]] = None, kicad: bool = True
                 ) -> Tuple[List[Mesh], Tuple[float, float, float, float], float]:
    """(meshes, board edge box (x0, y0, x1, y1) in board coordinates, thickness) of a scene board."""
    parts, box, t = scene_parts(board_path, log, kicad)
    out: List[Mesh] = []
    for _key, ms, a in parts:
        out += ms if a is None else [_apply(x, a) for x in ms]
    return out, box, t


def scene_parts(board_path: str, log: Optional[List[str]] = None, kicad: bool = True
                ) -> Tuple[List[Part], Tuple[float, float, float, float], float]:
    """A scene board as parts: (key, meshes in their own frame, the affine map that places them or None), the board
    edge box (x0, y0, x1, y1) in board coordinates and its thickness. The same key is the same meshes, in every
    frame: the board alone, every library model, every model file of the toolkit (R2)."""
    from .models3d import resolve_model_path
    from .parts3d import board_for_export
    from .pcb import load_board
    with open(board_path, "r", encoding="utf-8") as fh:
        text = fh.read()
    root, bare_text = scene_board(text)
    b = load_board(board_path, text=None if root is not None else text, root=root)
    t = float(b.thickness or 1.6)
    bb = b.outline_bbox()
    if not bb.valid:
        xs = [fp.x for fp in b.footprints] or [0.0]
        ys = [fp.y for fp in b.footprints] or [0.0]
        box = (min(xs) - 10, min(ys) - 10, max(xs) + 10, max(ys) + 10)
    else:
        box = (bb.x0, bb.y0, bb.x1, bb.y1)
    pdir = os.path.dirname(os.path.abspath(board_path))
    parts: List[Part] = []
    mine: List[str] = []                                  # the model references read here (left out of the export)
    others: List[Tuple[Any, Any, str]] = []               # every other model (STEP): exported on its own, once (R2)
    for fp in b.footprints:                               # every VRML model that is there: read and placed here
        for m in fp.models:
            if m.hide:
                continue
            path = resolve_model_path(m.path, pdir)
            if (not path or not os.path.isfile(path)) and not os.path.isabs(m.path) and os.path.isfile(m.path):
                path = os.path.abspath(m.path)            # relative to the current folder, as KiCad finds it too
            if path and os.path.isfile(path) and not path.lower().endswith(".wrl"):
                others.append((fp, m, path))
                continue
            if not path or not path.lower().endswith(".wrl") or not os.path.isfile(path):
                continue                                  # (a missing .wrl: KiCad's export uses its STEP model)
            mine.append(m.path)
            try:
                digest, got = read_vrml_keyed(path)
            except (OSError, ValueError) as e:
                if log is not None:
                    log.append("model %s not read: %s" % (os.path.basename(path), e))
                continue
            if not got and log is not None:
                log.append("model %s has no shapes" % os.path.basename(path))
            parts.append(("wrl|" + digest, got, _affine(fp, m, t)))
    glb, names = None, []
    if kicad and not os.environ.get("PCBTESTKIT_WHOLE_SCENE_EXPORT"):
        # R2: the board alone, once per board; every other model on its own, once; placed here
        placed: Optional[List[Part]] = []
        bare = board_glb(text, pdir, log, bare_text)
        todo = sorted({path for _fp, _m, path in others})
        got_all: Dict[str, Any] = {}
        if bare and len(todo) > 1:                       # the first time: every model exported at once
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=min(8, len(todo))) as ex:
                got_all = dict(zip(todo, ex.map(lambda q: model_meshes(q, log), todo)))
        for fp, m, path in others if bare else []:
            one = got_all[path] if path in got_all else model_meshes(path, log)
            if one is None:
                if log is not None:
                    log.append("%s could not be made on its own: KiCad draws the whole scene instead" %
                               os.path.basename(path))
                placed = None
                break
            key, ms, back = one
            placed.append((key, ms, _compose(_affine(fp, m, t), back)))
        if bare and placed is not None:
            try:
                return [_with_paste("glb|" + bare, glb_meshes(bare), b, t)] + placed + parts, box, t
            except (OSError, ValueError, KeyError, IndexError, struct.error) as e:
                if log is not None:
                    log.append("KiCad's 3D export of the bare board not read: %r" % e)
    if kicad:                                             # the board and every other model: KiCad's own export
        import glob as _glob
        names = sorted(set(_glob.escape(p.replace("\\", "/").rsplit("/", 1)[-1]) for p in mine))
        glb = export_glb(board_for_export(text, pdir, names), pdir, log)
    for attempt in (0, 1):
        if not glb:
            break
        try:
            parts.insert(0, _with_paste("glb|" + glb, read_glb(glb), b, t))
            break
        except (OSError, ValueError, KeyError, IndexError, struct.error) as e:
            try:                                          # a spoiled cache file: made once more
                os.remove(glb)
            except OSError:
                pass
            glb = export_glb(board_for_export(text, pdir, names), pdir, log) if attempt == 0 else None
            if not glb and log is not None:
                log.append("KiCad's 3D export not read: %r" % e)
    if not glb:                                           # no KiCad: the board as a plain green slab
        parts.insert(0, ("slab|%.3f|%.3f|%.3f|%.3f|%.3f" % (box[0], box[1], box[2], box[3], t),
                         [_box(box[0], -box[3], 0.0, box[2], -box[1], t, (0.08, 0.26, 0.15))], None))
    return parts, box, t


# --------------------------------------------------------------------------------------------------------------- #
# KiCad's camera
# --------------------------------------------------------------------------------------------------------------- #
def _rx(a: float):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return [[1.0, 0.0, 0.0], [0.0, c, -s], [0.0, s, c]]


def _ry(a: float):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return [[c, 0.0, s], [0.0, 1.0, 0.0], [-s, 0.0, c]]


def _rz(a: float):
    c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
    return [[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]]


def _mm(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _triple(s: Optional[str]) -> Tuple[float, float, float]:
    if not s:
        return 0.0, 0.0, 0.0
    v = [float(x) for x in str(s).split(",")] + [0.0, 0.0, 0.0]
    return v[0], v[1], v[2]


class Camera:
    """kicad-cli's camera (measured): the view of a board of edge box ``box`` (board coordinates)."""

    def __init__(self, w: int, h: int, box: Tuple[float, float, float, float], thickness: float, side: str = "top",
                 rotate: Optional[str] = None, zoom: float = 1.0, perspective: bool = False,
                 pan: Optional[str] = None, pivot: Optional[str] = None):
        if side not in ("top", "bottom"):
            raise ValueError("the built-in renderer draws the top and bottom views only, not %s" % side)
        rx, ry, rz = _triple(rotate)
        r = _mm(_mm(_rx(rx), _ry(ry)), _rz(-rz if side == "bottom" else rz))
        if side == "bottom":
            r = _mm(r, _ry(180.0))
        self.r = [r[0][0], r[0][1], r[0][2], r[1][0], r[1][1], r[1][2], r[2][0], r[2][1], r[2][2]]
        lmax = max(box[2] - box[0], box[3] - box[1], 1.0)
        zoom = zoom or 1.0
        pv = _triple(pivot)
        self.look = ((box[0] + box[2]) / 2.0 + 10.0 * pv[0], -(box[1] + box[3]) / 2.0 + 10.0 * pv[1],
                     thickness / 2.0 + 10.0 * pv[2])
        pn = _triple(pan)
        self.shift = (PAN_K * lmax * pn[0], PAN_K * lmax * pn[1])
        self.w, self.h, self.persp = w, h, bool(perspective)
        self.dist = DIST_K * lmax / zoom
        self.f = (h / 2.0) / math.tan(math.radians(FOV / 2.0))
        self.k = h / (VH_K * lmax / zoom)

    def project(self, v: List[float], ss: int = 1) -> Tuple[List[float], List[float], List[float], List[float]]:
        """Screen x, y (pixels, ``ss`` times the size), nearness (larger = nearer) and the view-space vertices."""
        r0, r1, r2, r3, r4, r5, r6, r7, r8 = self.r
        lx, ly, lz = self.look
        sx0, sy0 = self.shift
        cx, cy = self.w * ss / 2.0, self.h * ss / 2.0
        persp, dist, f, k = self.persp, self.dist, self.f * ss, self.k * ss
        xs: List[float] = []
        ys: List[float] = []
        ns: List[float] = []
        vv: List[float] = []
        for i in range(0, len(v), 3):
            x, y, z = v[i] - lx, v[i + 1] - ly, v[i + 2] - lz
            ax = r0 * x + r1 * y + r2 * z + sx0
            ay = r3 * x + r4 * y + r5 * z + sy0
            az = r6 * x + r7 * y + r8 * z
            vv += (ax, ay, az)
            if persp:
                d = dist - az
                if d < 1e-3:
                    d = 1e-3
                s = f / d
                xs.append(cx + ax * s)
                ys.append(cy - ay * s)
                ns.append(1.0 / d)
            else:
                xs.append(cx + ax * k)
                ys.append(cy - ay * k)
                ns.append(az + 1.0e5)
        return xs, ys, ns, vv


# --------------------------------------------------------------------------------------------------------------- #
# drawing
# --------------------------------------------------------------------------------------------------------------- #
_KEY = (-0.38, 0.56, 0.74)


def _shade(rgb, nx: float, ny: float, nz: float) -> Tuple[int, int, int]:
    ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    nx, ny, nz = nx / ln, ny / ln, nz / ln
    if nz < 0:                                    # two-sided: the face turned to the camera
        nx, ny, nz = -nx, -ny, -nz
    key = nx * _KEY[0] + ny * _KEY[1] + nz * _KEY[2]
    i = 0.30 + 0.55 * (key if key > 0 else 0.0) + 0.22 * nz
    i = 1.0 if i > 1.0 else i
    return (int(min(255, rgb[0] * 255 * i)), int(min(255, rgb[1] * 255 * i)), int(min(255, rgb[2] * 255 * i)))


def _raster(xs, ys, ns, f, tid0, zbuf, ibuf, W, H, blend=None):
    """Scanline z-buffer of the triangles ``f`` (vertex indices into xs, ys, ns). ``blend``: (img, rgb, alpha, tids)
    draws see-through instead (no depth written)."""
    ceil = math.ceil
    tid = tid0
    for q in range(0, len(f), 3):
        ia, ib, ic = f[q], f[q + 1], f[q + 2]
        ax, ay, az = xs[ia], ys[ia], ns[ia]
        bx, by, bz = xs[ib], ys[ib], ns[ib]
        cx, cy, cz = xs[ic], ys[ic], ns[ic]
        if ay > by:
            ax, ay, az, bx, by, bz = bx, by, bz, ax, ay, az
        if ay > cy:
            ax, ay, az, cx, cy, cz = cx, cy, cz, ax, ay, az
        if by > cy:
            bx, by, bz, cx, cy, cz = cx, cy, cz, bx, by, bz
        tid += 1
        if cy < 0 or ay >= H or cy - ay < 1e-9:
            continue
        if (ax < 0 and bx < 0 and cx < 0) or (ax >= W and bx >= W and cx >= W):
            continue
        y0 = int(ceil(ay - 0.5))
        y1 = int(ceil(cy - 0.5)) - 1
        if y0 < 0:
            y0 = 0
        if y1 > H - 1:
            y1 = H - 1
        dac = cy - ay
        for y in range(y0, y1 + 1):
            py = y + 0.5
            t = (py - ay) / dac
            xl, zl = ax + (cx - ax) * t, az + (cz - az) * t
            if py < by:
                d = by - ay
                if d < 1e-9:
                    continue
                t2 = (py - ay) / d
                xr, zr = ax + (bx - ax) * t2, az + (bz - az) * t2
            else:
                d = cy - by
                if d < 1e-9:
                    continue
                t2 = (py - by) / d
                xr, zr = bx + (cx - bx) * t2, bz + (cz - bz) * t2
            if xl > xr:
                xl, xr, zl, zr = xr, xl, zr, zl
            x0 = int(ceil(xl - 0.5))
            x1 = int(ceil(xr - 0.5)) - 1
            if x0 < 0:
                x0 = 0
            if x1 > W - 1:
                x1 = W - 1
            if x0 > x1:
                continue
            dz = (zr - zl) / (xr - xl) if xr - xl > 1e-9 else 0.0
            z = zl + (x0 + 0.5 - xl) * dz
            row = y * W
            if blend is None:
                for i in range(row + x0, row + x1 + 1):
                    if z > zbuf[i]:
                        zbuf[i] = z
                        ibuf[i] = tid - 1
                    z += dz
            else:
                img, rgb, al = blend[0], blend[1][tid - 1 - tid0], blend[2]
                ia_ = 1.0 - al
                for i in range(row + x0, row + x1 + 1):
                    if z > zbuf[i]:
                        j = i * 3
                        img[j] = int(img[j] * ia_ + rgb[0] * al)
                        img[j + 1] = int(img[j + 1] * ia_ + rgb[1] * al)
                        img[j + 2] = int(img[j + 2] * ia_ + rgb[2] * al)
                    z += dz
    return tid


def _normals(f, vv) -> List[Tuple[float, float, float]]:
    out = []
    for q in range(0, len(f), 3):
        a, b, c = f[q] * 3, f[q + 1] * 3, f[q + 2] * 3
        ux, uy, uz = vv[b] - vv[a], vv[b + 1] - vv[a + 1], vv[b + 2] - vv[a + 2]
        wx, wy, wz = vv[c] - vv[a], vv[c + 1] - vv[a + 1], vv[c + 2] - vv[a + 2]
        out.append((uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx))
    return out


def _down2(img: bytearray, ww: int, hh: int) -> bytearray:
    """Half the size, every 2 x 2 block averaged (byte-parallel on whole rows)."""
    w, h = ww // 2, hh // 2
    out = bytearray(w * h * 3)
    rl = ww * 3
    fe = int.from_bytes(b"\xfe" * rl, "little")
    fe_h = int.from_bytes(b"\xfe" * w, "little")
    for y in range(h):
        a = int.from_bytes(img[2 * y * rl:(2 * y + 1) * rl], "little")
        b = int.from_bytes(img[(2 * y + 1) * rl:(2 * y + 2) * rl], "little")
        v = ((a & b) + (((a ^ b) & fe) >> 1)).to_bytes(rl, "little")
        o = y * w * 3
        for ch in range(3):
            e = int.from_bytes(v[ch:w * 6:6], "little")
            d = int.from_bytes(v[ch + 3:w * 6:6], "little")
            out[o + ch:o + w * 3:3] = ((e & d) + (((e ^ d) & fe_h) >> 1)).to_bytes(w, "little")
    return out


def draw(meshes: Sequence[Mesh], cam: Camera, ss: int = 2) -> bytearray:
    """The picture (RGB, cam.w x cam.h) of the meshes."""
    from array import array
    W, H = cam.w * ss, cam.h * ss
    n = W * H
    zbuf = array("d", bytes(8 * n))
    ibuf = array("i", b"\xff" * (4 * n))                 # -1: the background
    cols: List[bytes] = []
    see = []
    tid = 0
    for m in meshes:
        if not m.f:
            continue
        xs, ys, ns, vv = cam.project(m.v, ss)
        nrm = _normals(m.f, vv)
        if m.alpha < 0.98:
            see.append((m, xs, ys, ns, nrm))
            continue
        cols += [bytes(_shade(m.rgb, *nn)) for nn in nrm]
        tid = _raster(xs, ys, ns, m.f, tid, zbuf, ibuf, W, H)
    img = bytearray(n * 3)
    cols.append(b"\x00\x00\x00")                          # [-1]: this row's background
    for y in range(H):
        t = y / max(1, H - 1)
        cols[-1] = bytes(int(BG_TOP[c] + (BG_BOTTOM[c] - BG_TOP[c]) * t) for c in range(3))
        img[y * W * 3:(y + 1) * W * 3] = b"".join(map(cols.__getitem__, ibuf[y * W:(y + 1) * W]))
    for m, xs, ys, ns, nrm in see:                         # see-through meshes over what they cover
        shaded = [_shade(m.rgb, *nn) for nn in nrm]
        _raster(xs, ys, ns, m.f, 0, zbuf, None, W, H, blend=(img, shaded, max(0.0, min(1.0, m.alpha))))
    return _down2(img, W, H) if ss == 2 else img


def write_png(path: str, rgb: bytes, w: int, h: int) -> None:
    from .pdfdoc import _deflate_up

    def chunk(t: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + t + body + struct.pack(">I", zlib.crc32(t + body) & 0xFFFFFFFF)
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", _deflate_up(bytes(rgb), h, w * 3)) + chunk(b"IEND", b""))
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def render(board: str, png: str, w: int, h: int, side: str = "top", rotate: Optional[str] = None,
           zoom: float = 1.0, perspective: bool = False, pan: Optional[str] = None, pivot: Optional[str] = None,
           ss: int = 2, log: Optional[List[str]] = None, kicad: bool = True) -> bool:
    """Draw the scene board ``board`` into ``png`` the way ``kicad-cli pcb render`` would frame it."""
    info: List[str] = []
    parts, box, t = scene_parts(board, info, kicad=kicad)
    meshes: List[Mesh] = []
    for _key, ms, a in parts:
        meshes += ms if a is None else [_apply(x, a) for x in ms]
    cam = Camera(w, h, box, t, side, rotate, zoom, perspective, pan, pivot)
    write_png(png, draw(meshes, cam, ss), w, h)
    if log is not None:
        log.extend(info)
        log.append("built-in %s: %d meshes, %d triangles, board %s, %.0f x %.0f mm" % (
            os.path.basename(png), len(meshes), sum(len(m.f) // 3 for m in meshes),
            "as a plain slab" if any(k.startswith("slab|") for k, _m, _a in parts) else "from KiCad's 3D export",
            box[2] - box[0], box[3] - box[1]))
    return True
