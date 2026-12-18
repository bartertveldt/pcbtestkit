"""Printer calibration coupons (A1): small test prints that measure a printer's real fits, so the jigs' sliding fits,
hinges, liners, interlocks and latches are made for that printer.

    pcbtestkit jig coupons [--printer ID] [--out DIR] [--kinds fit,hinge,squeeze,interlock,snap,shore,slide]
    pcbtestkit printers calibrate ID --set mate_clearance_mm=0.2 hinge_clearance_mm=0.3 squeeze_mm=0.15

Each coupon is an STL with its values engraved; ``coupons.json`` says what to try and which value to record. The
recorded values go into the printer profile's ``calibration`` (``~/.pcbtestkit/printers/<id>.json``) and replace the
defaults for every project printed on it, unless a project sets the value itself.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

Q = 100
KINDS = ("fit", "hinge", "squeeze", "interlock", "snap", "shore", "slide")
# calibration keys and the jig settings they replace
CALIBRATES = {"mate_clearance_mm": "mate_clearance_mm", "hinge_clearance_mm": "hinge_clearance_mm",
              "squeeze_mm": "squeeze_mm", "snap_force_n_per_mm": "snap_force_n_per_mm",
              "slide_exit_clearance_mm": "slide_exit_clearance_mm", "slide_min_angle_deg": "slide_min_angle_deg",
              "interlock_beam_mm": "interlock_beam_mm"}


def _grid(w: float, h: float, base: float, res: float = 0.25):
    nx, ny = int(round(w / res)), int(round(h / res))
    return [[int(round(base * Q))] * nx for _ in range(ny)], nx, ny, res


def _disc(H, nx, ny, res, cx, cy, r, z):
    for j in range(max(0, int((cy - r) / res) - 1), min(ny, int((cy + r) / res) + 2)):
        for i in range(max(0, int((cx - r) / res) - 1), min(nx, int((cx + r) / res) + 2)):
            if math.hypot((i + 0.5) * res - cx, (j + 0.5) * res - cy) <= r:
                H[j][i] = int(round(z * Q))


def _rect(H, nx, ny, res, x0, y0, x1, y1, z):
    for j in range(max(0, int(y0 / res)), min(ny, int(math.ceil(y1 / res)))):
        for i in range(max(0, int(x0 / res)), min(nx, int(math.ceil(x1 / res)))):
            H[j][i] = int(round(z * Q))


def _label(H, nx, ny, res, text, x0, y0, x1, y1):
    from .engrave import stamp
    lv = H[int((y0 + y1) / 2 / res)][int((x0 + x1) / 2 / res)]
    stamp(H, nx, ny, res, text, 3.0, 40, [lv], None, (int(x0 / res), int(y0 / res), int(x1 / res), int(y1 / res)))


def _write(path: str, H, nx, ny, res, name: str, extra=()) -> Dict[str, Any]:
    from .jig import heightmap_mesh, mesh_check, write_stl
    tris = heightmap_mesh(H, nx, ny, res)
    for m in extra:
        v, f = m
        tris += [(v[a], v[b], v[c]) for a, b, c in f]
    write_stl(path, tris, "PCB TestKit coupon %s" % name)
    return mesh_check(tris)


def _have(mod: str) -> bool:
    try:
        __import__("pcbtestkit." + mod)
        return True
    except ImportError:
        return False


def make(out_dir: str, printer: Optional[Dict[str, Any]] = None, kinds: Sequence[str] = KINDS,
         materials: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Write the coupons into ``out_dir``: {"files", "instructions", "printer"}."""
    os.makedirs(out_dir, exist_ok=True)
    mats = dict({"rigid": "petg", "flexible": "tpu-95a"}, **(materials or {}))
    files: Dict[str, str] = {}
    ins: List[Dict[str, Any]] = []
    pid = (printer or {}).get("id", "generic-single")
    if "fit" in kinds:
        clr = [0.10, 0.15, 0.20, 0.25, 0.35]
        H, nx, ny, res = _grid(64.0, 18.0, 3.0)
        for k, c in enumerate(clr):
            _disc(H, nx, ny, res, 8.0 + 12.0 * k, 9.0, 2.0, 8.0)          # 4 mm pins, 5 mm tall
        f1 = os.path.join(out_dir, "coupon-fit-pins.stl")
        _write(f1, H, nx, ny, res, "fit pins")
        H, nx, ny, res = _grid(64.0, 26.0, 4.0)
        for k, c in enumerate(clr):
            _disc(H, nx, ny, res, 8.0 + 12.0 * k, 9.0, 2.0 + c, 0.0)       # through holes, clearance c
            _label(H, nx, ny, res, "%02d" % int(round(c * 100)), 2.0 + 12.0 * k, 16.0, 14.0 + 12.0 * k, 25.0)
        f2 = os.path.join(out_dir, "coupon-fit-sockets.stl")
        _write(f2, H, nx, ny, res, "fit sockets")
        files.update(fit_pins=f1, fit_sockets=f2)
        ins.append({"coupon": "fit", "try": "Push each pin into the socket above it (the number is the clearance in "
                                            "hundredths of a millimetre).",
                    "record": "mate_clearance_mm", "how": "the smallest clearance that slides in by hand without force "
                                                         "and does not rock", "values": clr})
    if "hinge" in kinds:
        from . import hinge as Hg
        clr = [0.25, 0.35, 0.45]
        meshes = []
        for k, c in enumerate(clr):
            y = 12.0 * k
            for s in range(3):
                own = s % 2
                x0 = s * (8.0 + c)
                v0 = 0.0 if own == 0 else 0.0
                meshes.append(Hg.holed_prism(x0, x0 + 8.0, (y, v0, y + 9.0, 9.0), (y + 4.5, 4.5, 1.5 + c), "x"))
        f = os.path.join(out_dir, "coupon-hinge.stl")
        H, nx, ny, res = _grid(1.0, 1.0, 0.0)
        from .jig import mesh_check, write_stl
        tris = [tri for m in meshes for tri in Hg.tris(m)] + Hg.tris(Hg.cylinder(0.0, 30.0, 40.0, 4.5, 1.45, "x"))
        write_stl(f, tris, "PCB TestKit coupon hinge")
        files["hinge"] = f
        ins.append({"coupon": "hinge", "try": "Push a 3 mm pin (or the printed one) through each row of knuckles; "
                                              "the rows have 0.25, 0.35 and 0.45 mm between knuckles and round the pin.",
                    "record": "hinge_clearance_mm", "how": "the smallest that turns freely without play", "values": clr})
    if "squeeze" in kinds:
        sq = [0.10, 0.15, 0.20, 0.30]
        part, liner = 8.0, 1.2
        H, nx, ny, res = _grid(60.0, 20.0, 6.0)
        for k in range(len(sq)):
            x = 4.0 + 14.0 * k
            _rect(H, nx, ny, res, x, 4.0, x + part + 2 * liner, 4.0 + part + 2 * liner, 1.0)
        f1 = os.path.join(out_dir, "coupon-squeeze-frame-%s.stl" % mats["rigid"])
        _write(f1, H, nx, ny, res, "squeeze frame")
        H, nx, ny, res = _grid(60.0, 20.0, 0.0)
        for k, s_ in enumerate(sq):
            x = 4.0 + 14.0 * k
            _rect(H, nx, ny, res, x, 4.0, x + part + 2 * liner, 4.0 + part + 2 * liner, 5.0)
            inner = part - 2 * s_
            off = (part + 2 * liner - inner) / 2.0
            _rect(H, nx, ny, res, x + off, 4.0 + off, x + off + inner, 4.0 + off + inner, 0.0)
        f2 = os.path.join(out_dir, "coupon-squeeze-liners-%s.stl" % mats["flexible"])
        _write(f2, H, nx, ny, res, "squeeze liners")
        H, nx, ny, res = _grid(10.0, 10.0, 0.0)
        _rect(H, nx, ny, res, 1.0, 1.0, 1.0 + part, 1.0 + part, 6.0)
        f3 = os.path.join(out_dir, "coupon-squeeze-dummy-part.stl")
        _write(f3, H, nx, ny, res, "dummy part")
        files.update(squeeze_frame=f1, squeeze_liners=f2, squeeze_dummy=f3)
        ins.append({"coupon": "squeeze", "try": "Press the %s liners into the frame, then the dummy part into each "
                                                "liner (squeeze 0.10, 0.15, 0.20 and 0.30 mm, left to right)." %
                                                mats["flexible"],
                    "record": "squeeze_mm", "how": "the liner that holds the part without play and lets it in by "
                                                   "hand", "values": sq})
    if "interlock" in kinds and _have("interlock"):
        from .interlock import pull_coupon
        f1 = os.path.join(out_dir, "coupon-interlock-%s.stl" % mats["rigid"])
        f2 = os.path.join(out_dir, "coupon-interlock-%s.stl" % mats["flexible"])
        meta = pull_coupon(f1, f2)
        files.update(interlock_rigid=f1, interlock_flexible=f2)
        ins.append({"coupon": "interlock", "try": "Print both bodies together (two materials), then pull the bar apart "
                                                  "by hand: beams of %s mm." % ", ".join("%g" % b for b in meta["beams"]),
                    "record": "interlock_beam_mm", "how": "the narrowest beam that does not let go",
                    "values": meta["beams"]})
    if "snap" in kinds:
        H, nx, ny, res = _grid(50.0, 30.0, 3.0)
        th = [1.5, 2.0, 2.5]
        for k, t_ in enumerate(th):
            y = 3.0 + 9.0 * k
            _rect(H, nx, ny, res, 2.0, y, 40.0, y + 6.0, 3.0 + t_)       # a beam of thickness t (printed flat)
            _rect(H, nx, ny, res, 38.0, y, 40.0, y + 6.0, 3.0 + t_ + 1.0)   # its hook
        f = os.path.join(out_dir, "coupon-snap.stl")
        _write(f, H, nx, ny, res, "snap beams")
        files["snap"] = f
        ins.append({"coupon": "snap", "try": "Hang a known weight on each hook (1.5, 2.0 and 2.5 mm beams, 38 mm "
                                             "long) until it lets go.",
                    "record": "snap_force_n_per_mm", "how": "the force per millimetre of hook depth that a beam held",
                    "values": th})
    if "shore" in kinds:
        H, nx, ny, res = _grid(66.0, 22.0, 0.0)
        for k, lab in enumerate(("SOLID", "50", "30")):
            _rect(H, nx, ny, res, 2.0 + 22.0 * k, 2.0, 20.0 + 22.0 * k, 20.0, 4.0)
            _label(H, nx, ny, res, lab, 3.0 + 22.0 * k, 12.0, 19.0 + 22.0 * k, 19.0)
        f = os.path.join(out_dir, "coupon-shore-%s.stl" % mats["flexible"])
        _write(f, H, nx, ny, res, "shore sampler")
        files["shore"] = f
        ins.append({"coupon": "shore", "try": "Print the three pads in %s: solid, 50 %% and 30 %% gyroid infill (as "
                                              "labelled), and press each with a thumb." % mats["flexible"],
                    "record": None, "how": "pick the feel you want for 'soft' (flex preset soft = 30 % gyroid)",
                    "values": ["solid", "50%", "30%"]})
    if "slide" in kinds and _have("slides"):
        from .slides import slide_coupon
        f = os.path.join(out_dir, "coupon-slide.stl")
        meta = slide_coupon(f)
        files["slide"] = f
        ins.append({"coupon": "slide", "try": "Drop a 0805 chip, a SOT-23 and an SOIC-8 down each chute (angles %s "
                                              "degrees) and check where they land on the marked pads." % ", ".join(
                                                  "%g" % a for a in meta["angles"]),
                    "record": "slide_min_angle_deg", "how": "the flattest chute every part still slides down",
                    "values": meta["angles"]})
    rep = {"printer": pid, "materials": mats, "files": {k: os.path.basename(v) for k, v in files.items()},
           "instructions": ins,
           "record_with": "pcbtestkit printers calibrate %s --set %s" % (pid, " ".join(
               "%s=<value>" % i["record"] for i in ins if i.get("record")))}
    with open(os.path.join(out_dir, "coupons.json"), "w", encoding="utf-8") as fh:
        json.dump(rep, fh, indent=1)
    return rep


def calibrate(printer_id: str, items: Sequence[str]) -> Dict[str, Any]:
    """Store measured values in the printer profile's calibration (a copy in ~/.pcbtestkit/printers/)."""
    from . import datalib as DL
    from . import printer as PR
    lib, _w = PR.load()
    cat = PR.catalog()
    entry = next((e for e in cat["printers"] if e["id"] == printer_id), None)
    if printer_id not in lib and entry is None:
        raise ValueError("no printer %r (pcbtestkit printers list)" % printer_id)
    prof = DL.public(entry if entry is not None else lib[printer_id])
    cal = dict(prof.get("calibration") or {})
    for it in items:
        k, _, v = it.partition("=")
        k = k.strip()
        if k not in CALIBRATES:
            raise ValueError("unknown calibration %r (%s)" % (k, ", ".join(CALIBRATES)))
        try:
            cal[k] = float(v)
        except ValueError:
            raise ValueError("%s must be a number" % k)
    prof["calibration"] = cal
    if entry is not None:                          # one of your printers: its catalog entry keeps the values
        entry["calibration"] = cal
        PR.save_catalog(cat)
        return cal
    d = DL.folders("printers")[1]
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, printer_id + ".json"), "w", encoding="utf-8") as fh:
        json.dump(prof, fh, indent=2)
        fh.write("\n")
    return cal


def apply(cfg: Dict[str, Any], user: Dict[str, Any], project_dir: str = "") -> List[str]:
    """Put the printer's calibrated values into the jig settings the project leaves at their defaults. Returns
    the keys it set."""
    from . import printer as PR
    try:
        cal = PR.resolve(cfg, project_dir, user).get("calibration") or {}
    except Exception:  # noqa: BLE001
        return []
    ujig = (user or {}).get("jig") or {}
    done = []
    for k, jk in CALIBRATES.items():
        if k in cal and jk not in ujig:
            cfg.setdefault("jig", {})[jk] = float(cal[k])
            done.append(jk)
    return done
