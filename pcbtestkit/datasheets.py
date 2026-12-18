"""A datasheet for every output (A9): someone who only has the output folder can read what each item is and its
specifications without opening the source or the guide.

Every product of a run gets one (``datasheets/<file>.html`` and the same content as ``datasheets/<file>.json``):

- every **printed part** (STL): what it is and where it is used, its size, volume, mass, material and print
  settings, its fits and tolerances, the checks it passed, how long it lasts, what it costs, the files that belong
  to it;
- every **paste stencil** (STL, with its SVG and Gerber);
- every **printer bed** (3MF): the parts on it, material, grams, hours;
- every **KiCad project** (the fixture board; station boards in an environment build), far more extensively: the
  board and its stack-up, the fab class it needs and the fabs that make it, copper and drill statistics, holes and
  mounting, every pogo pin with its net and target, the connector pinout and measurement channels, the supplies,
  the bill of materials, assembly, ordering (the kicad-cli commands), rated life, costs and the files.

``datasheets/index.html`` lists them; ``MANIFEST.json`` (next to the guide) lists every file of the folder with its
kind, size, SHA-256 and datasheet. Everything comes from the same results as the files it describes, never typed in
by hand; no absolute path and no time stamp is written (a regeneration only changes what changed).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import struct
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import htmlkit as K

DS_DIR = "datasheets"
DS_REV = 2
MANIFEST = "MANIFEST.json"

Row = Tuple[str, str]


def _f(v: Any, nd: int = 1) -> str:
    try:
        return ("%." + str(nd) + "f") % float(v)
    except (TypeError, ValueError):
        return str(v)


def _mm(v: Any, nd: int = 1) -> str:
    return _f(v, nd) + " mm"


def _size(xs: Sequence[float], nd: int = 1) -> str:
    return " x ".join(_f(x, nd) for x in xs) + " mm"


# --------------------------------------------------------------------------------------------------------------- #
# what a file is
# --------------------------------------------------------------------------------------------------------------- #
def stl_stats(path: str) -> Dict[str, Any]:
    """Size, volume and the area facing down above the bed (where a slicer may want supports), in one pass."""
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 84 or data[:5].lower() == b"solid" and b"facet" in data[:400]:
        return {}
    n = struct.unpack("<I", data[80:84])[0]
    if 84 + 50 * n > len(data):
        return {}
    x0 = y0 = z0 = float("inf")
    x1 = y1 = z1 = float("-inf")
    vol = 0.0
    down = 0.0
    down_hi = 0.0
    for rec in struct.iter_unpack("<12fH", data[84:84 + 50 * n]):
        ax, ay, az, bx, by, bz, cx, cy, cz = rec[3:12]
        x0, x1 = min(x0, ax, bx, cx), max(x1, ax, bx, cx)
        y0, y1 = min(y0, ay, by, cy), max(y1, ay, by, cy)
        z0, z1 = min(z0, az, bz, cz), max(z1, az, bz, cz)
        vol += (ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)) / 6.0
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nz = ux * vy - uy * vx
        if nz < 0:
            nx_, ny_ = uy * vz - uz * vy, uz * vx - ux * vz
            area = 0.5 * math.sqrt(nx_ * nx_ + ny_ * ny_ + nz * nz)
            if -nz > 1.4 * area and min(az, bz, cz) > z0 + 0.3:     # facing down (within ~45 deg), off the bed
                down += area
                down_hi = max(down_hi, max(az, bz, cz) - z0)
    if not n:
        return {}
    return {"triangles": n, "size_mm": [round(x1 - x0, 2), round(y1 - y0, 2), round(z1 - z0, 2)],
            "volume_mm3": round(abs(vol), 0), "overhang_mm2": round(down, 0), "overhang_height_mm": round(down_hi, 2)}


ROLES: List[Tuple[str, Dict[str, Any]]] = [
    (r"^paste-nest-(top|bottom)$", {"kind": "printed", "title": "Paste-print nest ({0} side)",
     "what": "Holds every board of the batch flush with its frame while the paste is printed: the stencil lies flat "
             "on board and frame, and drops over the frame's two pins. The SMD parts go on in it too.",
     "step": "SMD phase: paste, place, before the reflow", "layer_mm": 0.2}),
    (r"^stencil-(top|bottom)$", {"kind": "stencil", "title": "Printed paste stencil ({0} side)",
     "what": "A printed solder-paste stencil from the board's own paste layer, with a stiff frame and two holes that "
             "drop over the paste-print nest's pins. Spread the paste along one edge, pull it across with a card, "
             "lift straight up.", "step": "SMD phase: printing the paste", "layer_mm": 0.1}),
    (r"^placer-(smd|tht)-(top|bottom)-slides$", {"kind": "printed", "title": "Drop-in placer slide block ({0}, {1})",
     "what": "The block of the drop-in placer: a chute per part ending in a funnel just above its pads (or holes), "
             "an underside that clears the paste and every other part, rails on top for the shuttle or gate.",
     "step": "Placing the parts of a whole board or batch at once"}),
    (r"^placer-(smd|tht)-(top|bottom)-shuttle$", {"kind": "printed", "title": "Drop-in placer shuttle ({0}, {1})",
     "what": "The magazine placer's shuttle: a pocket under every magazine, a little shallower than its part, "
             "carries the bottom part of every stack over its chute; a tongue squeezes the return spring; pressed by "
             "its button end.", "step": "Placing one board's parts per press"}),
    (r"^placer-(smd|tht)-(top|bottom)-magazines$", {"kind": "printed",
     "title": "Drop-in placer magazine plate ({0}, {1})",
     "what": "A tube per part position, each holding a stack of that part (one for every board of the batch), with a "
             "flared mouth and a slit to see and push out what is left; it rests on the block's side rails on two "
             "pins.", "step": "Loading the magazine placer"}),
    (r"^placer-(smd|tht)-(top|bottom)-tray$", {"kind": "printed", "title": "Drop-in placer tray ({0}, {1})",
     "what": "A slot per part per board, the part's outline plus the load clearance, referenced beside every slot; "
             "it sits on the block's rails on two pins.", "step": "Loading the drop-in placer"}),
    (r"^placer-(smd|tht)-(top|bottom)-gate$", {"kind": "printed", "title": "Drop-in placer gate ({0}, {1})",
     "what": "The plate under the tray: closed it carries every part; pulled (detent by detent for a sequential or "
             "per-board release) its holes line up with the slots and the parts fall into their chutes.",
     "step": "Releasing the parts"}),
    (r"^placer-(smd|tht)-(top|bottom)-base$", {"kind": "printed", "title": "Drop-in placer base adapter ({0}, {1})",
     "what": "Holds the board under a placer where no nest or placement jig does.", "step": "Placing the parts"}),
    (r"^placer-(smd|tht)-(top|bottom)-rod$", {"kind": "printed", "title": "Clearing strip ({0}, {1} placer)",
     "what": "A thin flexible strip with a paddle, printed flat: lift the placer off the board and push it up a chute "
             "from the funnel's exit (it bends up an angled slide) to free a stuck part.",
     "step": "If a part gets stuck in the placer", "layer_mm": 0.1}),
    (r"^fixture(-top|-bottom)?-nest$", {"kind": "printed", "title": "Fixture nest{0}",
     "what": "Every board's nest on the fixture: rails the board slides in on, sprung standoffs that hold it above "
             "the pogo pins until the clamp presses it down.", "step": "Testing a board"}),
    (r"^fixture(-top|-bottom)?-press-plate$", {"kind": "printed", "title": "Fixture press plate{0}",
     "what": "Spreads the toggle clamp's force over the board so every pogo pin is pressed evenly.",
     "step": "Testing a board"}),
    (r"^fixture(-top|-bottom)?-clamp-adapter$", {"kind": "printed", "title": "Toggle clamp adapter{0}",
     "what": "Mounts the bought toggle clamp on the fixture plate at the right height over the nest.",
     "step": "Building the fixture"}),
    (r"^jig-placement$", {"kind": "printed", "title": "Placement jig",
     "what": "Holds the board with its pass's parts placed (leads through their holes) before the holding jig goes "
             "on; registers on the holding jig.", "step": "Hand-soldering: placing the parts"}),
    (r"^jig-(top|bottom)-placement$", {"kind": "printed", "title": "Placement jig ({0} side)",
     "what": "Holds the board with its pass's parts placed before the holding jig goes on.",
     "step": "Hand-soldering the {0} side"}),
    (r"^jig$", {"kind": "printed", "title": "Holding (soldering) jig",
     "what": "Holds every part of the pass in its pocket while the board is turned over and soldered from the "
             "other side.", "step": "Hand-soldering"}),
    (r"^jig-(top|bottom)$", {"kind": "printed", "title": "Holding (soldering) jig ({0} side)",
     "what": "Holds every part of the pass in its pocket while the board is soldered.",
     "step": "Hand-soldering the {0} side"}),
    (r"^jig(-top|-bottom)?-hinged$", {"kind": "printed", "title": "Hinged jig pair, one piece{0}",
     "what": "The placement jig, the holding jig and the hinge between them as one print, lying unfolded: the "
             "knuckles come off the printer already around the pin printed with them, so the pair folds at once and "
             "cannot come apart. Print it flat as it lies, without supports.",
     "step": "Hand-soldering: placing the parts, covering them and turning the board over"}),
    (r"^jig(-top|-bottom)?-hinged-(.+)$", {"kind": "printed", "title": "Hinged jig pair, its {1} body{0}",
     "what": "The parts of the one-piece hinged pair in another material (a heat-resistant zone around a hot part, "
             "a flexible liner): printed in the same job by its own tool, lying where they belong in the pair (the "
             "3MF of the same name has every body).",
     "step": "Hand-soldering: placing the parts, covering them and turning the board over"}),
    (r"^jig(-top|-bottom)?-latch-lever$", {"kind": "printed", "title": "Latch lever{0}",
     "what": "The briefcase latch's lever: it hooks over the placement jig's keeper and holds the folded pair shut "
             "while it is turned over.", "step": "Hand-soldering: turning the board over"}),
    (r"^jig(-top|-bottom)?-pin$", {"kind": "printed", "title": "Hinge pin{0}",
     "what": "The pin that joins the two jigs on their hinge when they are printed apart (or use a steel rod of the "
             "same diameter).", "step": "Hand-soldering"}),
    (r"^jig-(.+)$", {"kind": "printed", "title": "Jig body ({0})",
     "what": "A body of a multi-material jig (see the jig's materials list): printed in its own material, or "
             "inserted, cast or cut as the strategy says.", "step": "Hand-soldering"}),
]


def role_of(name: str, fname: str) -> Optional[Dict[str, Any]]:
    """The role of an output file from its name (``<board>-<suffix>.<ext>``)."""
    stem, ext = os.path.splitext(fname)
    if not stem.startswith(name + "-"):
        return None
    suffix = stem[len(name) + 1:]
    if ext.lower() == ".3mf" and re.match(r"^bed-\d+$", suffix):
        return {"kind": "bed", "title": "Printer bed %s" % suffix.split("-")[1], "groups": ()}
    if ext.lower() == ".kicad_pcb" and re.match(r"^fixture(-top|-bottom)?$", suffix):
        side = suffix[len("fixture"):].strip("-")
        return {"kind": "pcb", "title": "Test fixture board" + (" (%s side)" % side if side else ""), "groups": ()}
    if ext.lower() != ".stl":
        return None
    for pat, info in ROLES:
        m = re.match(pat, suffix)
        if m:
            g = [x or "" for x in m.groups()]
            gtxt = [x.upper() if x in ("smd", "tht") else (" (%s side)" % x.strip("-") if x.startswith("-") else x)
                    for x in g]
            out = dict(info)
            for k in ("title", "step", "what"):
                if k in out:
                    out[k] = out[k].format(*gtxt) if gtxt else out[k]
            out["groups"] = tuple(g)
            return out
    return None


# --------------------------------------------------------------------------------------------------------------- #
# the context every datasheet draws on
# --------------------------------------------------------------------------------------------------------------- #
class Ctx:
    def __init__(self, design, spec, plan, fixture, jig, paths: Dict[str, str], out_dir: str):
        from . import material as M
        from . import printer as PR
        self.design, self.spec, self.plan, self.fixture, self.jig = design, spec or {}, plan or {}, fixture, jig
        self.paths, self.out = paths, out_dir
        self.name = design.board.name
        cfg = design.cfg
        self.prof = PR.for_design(design)
        mats = (cfg.get("jig") or {}).get("materials") or {}
        self.rigid = M.get(str(mats.get("rigid") or (self.prof.get("inventory") or ["petg"])[0])) or M.get("petg") or {}
        self.kit = getattr(design, "kit_costs", None) or {}
        self.cur = self.kit.get("currency", "EUR")
        from . import costs as KC
        try:
            self.T = KC.tables(cfg, getattr(design, "project_dir", "") or "")
        except Exception:  # noqa: BLE001
            self.T = None
        self.placers = getattr(design, "placers", None) or []
        self.stencils = getattr(design, "stencils", None) or []
        self.beds = getattr(design, "beds", None) or {}
        self.gen = (self.spec.get("generator") or "PCB TestKit")
        self.src_sha = _sha_file(design.board.path)[:12] if os.path.exists(design.board.path) else ""
        self.rev = str((self.spec.get("board") or {}).get("revision") or "")
        self.images = {os.path.basename(v): v for v in paths.values() if isinstance(v, str) and v.endswith(".png")}

    def rel(self, path: str) -> str:
        """A file of the output folder as seen from the datasheets folder."""
        return os.path.relpath(path, os.path.join(self.out, DS_DIR)).replace(os.sep, "/")

    def money(self, r: Any) -> str:
        from . import costs as KC
        try:
            return KC.money(r, self.cur)
        except Exception:  # noqa: BLE001
            return str(r)


def _sha_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# --------------------------------------------------------------------------------------------------------------- #
# printed parts
# --------------------------------------------------------------------------------------------------------------- #
def _jig_record(ctx: Ctx, fname: str) -> Optional[Dict[str, Any]]:
    """The jig JSON record (holding or placement, any pass) that wrote this STL."""
    jig = ctx.jig or {}
    cands = [jig] + list((jig.get("extra") or {}).values())
    for j in cands:
        if os.path.basename(str(j.get("stl") or "")) == fname:
            return j
        pl = j.get("placement") or {}
        if os.path.basename(str(pl.get("stl") or "")) == fname:
            return dict(pl, _placement=True)
    return None


def _placer_record(ctx: Ctx, kind: str, side: str) -> Optional[Dict[str, Any]]:
    return next((p for p in ctx.placers if p.get("kind") == kind and p.get("side") == side), None)


def printed_sheet(ctx: Ctx, path: str, role: Dict[str, Any]) -> Dict[str, Any]:
    from . import costs as KC
    from . import wear as WR
    fname = os.path.basename(path)
    st = stl_stats(path)
    mat = ctx.rigid
    layer = float(role.get("layer_mm") or 0.2)
    secs: List[Dict[str, Any]] = []
    secs.append({"title": "What it is", "text": role.get("what", ""), "rows": [
        ("Used for", role.get("step", "")), ("File", fname)]})
    dims: List[Row] = []
    if st:
        dims += [("Size (X x Y x Z, as printed)", _size(st["size_mm"])), ("Volume", "%.1f cm3" % (st["volume_mm3"] / 1000.0)),
                 ("Triangles", "%d" % st["triangles"])]
    g = role.get("groups") or ()
    rec = None
    checks: List[Row] = []
    fits: List[Row] = []
    if role["title"].startswith(("Holding", "Placement", "Jig body")):
        rec = _jig_record(ctx, fname)
        if rec:
            if rec.get("jig_size_mm"):
                dims.append(("Jig size (from the jig plan)", _size(rec["jig_size_mm"])))
            for k, lab in (("support_height_mm", "Board rests at"), ("pcb_rest_height_mm", "Board rests at"),
                           ("floor_mm", "Floor under the pockets"), ("lead_clearance_mm", "Room for the leads"),
                           ("resolution_mm", "Model resolution")):
                if rec.get(k) is not None:
                    fits.append((lab, _mm(rec[k], 2)))
            if rec.get("pockets"):
                fits.append(("Pockets", "%d (one per part held; sizes in the table below)" % len(rec["pockets"])))
            if rec.get("posts"):
                fits.append(("Locating posts", ", ".join("%s %s" % (p.get("hole", ""), _mm(p.get("diameter_mm"), 1))
                                                       for p in rec["posts"])))
            pr = rec.get("pair") or {}
            if pr:
                fits.append(("Registration with its partner", "%s (%s)" % (pr.get("registration", ""),
                                                                          pr.get("mode", ""))))
            m = rec.get("mesh") or {}
            if m:
                checks.append(("Mesh", "watertight" if m.get("watertight") else "%s unmatched edges" %
                               m.get("unmatched_edges")))
            fit = rec.get("fit") or (ctx.jig or {}).get("fit") or {}
            if fit.get("parts_checked"):
                checks.append(("Fit check", "%d parts checked against their 3D shapes; collisions: %s" % (
                    fit["parts_checked"], fit.get("holding_collisions") or fit.get("collisions") or "none")))
            if (ctx.jig or {}).get("batch") and not rec.get("_placement"):
                b = ctx.jig["batch"]
                fits.append(("Boards per jig", "%s (%s x %s)" % (b.get("boards_per_jig"), b.get("cols"),
                                                                b.get("rows"))))
    elif role["title"].startswith(("Drop-in placer", "Clearing strip")):
        pl = _placer_record(ctx, g[0], g[1]) if len(g) >= 2 else None
        if pl:
            ck = pl.get("checks") or {}
            for k, lab in (("sweep", "Chutes apart"), ("angle", "Every slide at least its angle"),
                           ("landing", "Every exit on its spot within its allowance"), ("clearance", "Clears the paste"),
                           ("one_at_a_time", "One part per pocket"), ("gate", "Gate opens each step's slots only"),
                           ("registration", "Sits on the board's mounting holes"), ("clean_out", "Every chute can be cleared"),
                           ("bed", "Fits the printer bed")):
                if isinstance(ck.get(k), dict) and "ok" in ck[k]:
                    checks.append((lab, "yes" if ck[k]["ok"] else "NO: see the jig JSON"))
            mg = pl.get("magazine") or {}
            if mg:
                fits += [("Shuttle travel", _mm(mg.get("travel_mm"))), ("Boards per stack", str(mg.get("boards"))),
                         ("Print layer height", _mm(mg.get("layer_mm") or 0.1, 2) + " (the pockets are whole layers)"),
                         ("Return spring", str(mg.get("spring", "")))]
                layer = float(mg.get("layer_mm") or 0.1)
                for m_ in mg.get("magazines") or []:
                    fits.append(("Magazine %s (%s)" % (m_.get("ref"), m_.get("value")),
                                 "%d parts, pocket %s for a %s part, exit gap %s" % (
                                     int(m_.get("depth") or 0), _mm(m_.get("pocket_mm"), 2), _mm(m_.get("part_mm"), 2),
                                     _mm(m_.get("exit_mm"), 2))))
            gt = pl.get("gate") or {}
            if gt.get("detents_mm"):
                fits.append(("Gate detents", ", ".join(_mm(x) for x in gt["detents_mm"])))
            co = pl.get("clean_out") or {}
            if co.get("rod_mm") and fname.endswith("-rod.stl"):
                r_ = co["rod_mm"]
                fits.append(("Strip", "%s wide, %s thick, %s long" % (_mm(r_[0]), _mm(r_[1]), _mm(r_[2], 0))))
            fits.append(("Height over the board", _mm(pl.get("height_mm"))))
            fits.append(("Parts it places", ", ".join(x["ref"] for x in pl.get("slid") or [])))
            mm_ = (pl.get("mesh") or {})
            for k, v in mm_.items():
                if fname.endswith("-%s.stl" % k) and isinstance(v, dict):
                    checks.append(("Mesh", "watertight" if v.get("watertight") else "%s unmatched edges" %
                                   v.get("unmatched_edges")))
    elif role["title"].startswith("Paste-print nest"):
        ex = ((ctx.jig or {}).get("extra") or {}).get("nest_%s" % (g[0] if g else "top")) or {}
        if ex.get("jig_size_mm"):
            dims.append(("Nest size", _size(ex["jig_size_mm"])))
        if ex.get("pcb_rest_height_mm") is not None:
            fits.append(("Board rests at", _mm(ex["pcb_rest_height_mm"], 2) + " (flush with the frame)"))
        if ex.get("stencil_pins"):
            fits.append(("Stencil pins", "%d, %s diameter, %s tall" % (len(ex["stencil_pins"]), _mm(3.0), _mm(2.0))))
        m = ex.get("mesh") or {}
        if m:
            checks.append(("Mesh", "watertight" if m.get("watertight") else "%s unmatched edges" %
                           m.get("unmatched_edges")))
    elif role["title"].startswith(("Fixture", "Toggle")):
        nest = (ctx.fixture or {}).get("nest") or {}
        h = nest.get("heights") or {}
        for k, lab in (("work", "Working height (board on the pins)"), ("rest", "Rest height (board above the pins)"),
                       ("travel", "Travel"), ("plate", "Plate")):
            if h.get(k) is not None:
                fits.append((lab, _mm(h[k], 2)))
        sp = nest.get("spring") or {}
        if sp:
            fits.append(("Standoff spring", "free %s, solid %s" % (_mm(sp.get("free_mm")), _mm(sp.get("solid_mm")))))
        for k, v in (nest.get("mesh") or {}).items():
            if fname.endswith({"nest": "-nest.stl", "press": "-press-plate.stl", "adapter": "-clamp-adapter.stl"}
                              .get(k, "-")) and isinstance(v, dict):
                checks.append(("Mesh", "watertight" if v.get("watertight", True) else "not watertight"))
    # material, print, mass, cost
    vol = float(st.get("volume_mm3") or 0.0)
    pm: List[Row] = [("Material", "%s (%s)" % (mat.get("name", "PETG"), "or any rigid filament that holds %d C" %
                                               int(mat.get("max_service_c") or 60)))]
    if ctx.T and vol:
        it = KC.printed(ctx.T, fname, vol, mat)
        pm += [("Mass", "%.0f g (%.0f to %.0f g with the walls and infill a slicer chooses)" % (
            it["grams"][1], it["grams"][0], it["grams"][2])),
               ("Print time", "about %.1f h (%.1f to %.1f h)" % (it["print_h"][1], it["print_h"][0], it["print_h"][2])),
               ("Cost", ctx.money(it["total"]))]
    pm += [("Layer height", _mm(layer, 2)), ("Walls / infill", "4 walls, 40 % infill" if role.get("kind") != "stencil"
                                             else "100 % (solid)"),
           ("Orientation", "as in the file: its flat face on the bed"),
           ("Nozzle / bed", "%s C / %s C" % ((mat.get("print") or {}).get("nozzle_c", "-"),
                                           (mat.get("print") or {}).get("bed_c", "-")))]
    if st:
        pm.append(("Supports", "none needed" if st["overhang_mm2"] < 25 else
                   "about %.0f mm2 faces down above the bed (up to %s): bridges or supports as the slicer decides" % (
                       st["overhang_mm2"], _mm(st["overhang_height_mm"]))))
    life: List[Row] = [("Rated life", "about %d cycles in %s (wear counter in the runner)" % (
        WR.JIG_LIFE.get(str(mat.get("family") or mat.get("id") or "petg"), 5000), mat.get("name", "PETG")))]
    secs.append({"title": "Dimensions", "rows": dims})
    if fits:
        secs.append({"title": "Fits and tolerances", "rows": fits})
    secs.append({"title": "Material and printing", "rows": pm})
    if checks:
        secs.append({"title": "Checks passed", "rows": checks})
    if rec and rec.get("pockets"):
        secs.append({"title": "Pockets", "table": {"head": ["Part", "Type", "Size (mm)", "Depth (mm)", "Turned"],
                                                    "rows": [[p.get("ref", ""), p.get("type", ""),
                                                              _size(p.get("size_mm") or [], 1), _f(p.get("depth_mm"), 1),
                                                              _f(p.get("rotation_deg"), 0)] for p in rec["pockets"]]}})
    secs.append({"title": "Life and care", "rows": life + [
        ("Care", "keep it below %d C; clean flux and paste off with isopropyl alcohol" % int(
            mat.get("max_service_c") or 60))]})
    stem = os.path.splitext(fname)[0]
    rel_files = [fname] + [os.path.basename(v) for k, v in ctx.paths.items() if isinstance(v, str) and
                           os.path.splitext(os.path.basename(v))[0] == stem and not v.endswith(".stl")]
    img = ctx.images.get(stem + ".png")
    return {"kind": "printed" if role.get("kind") != "stencil" else "stencil", "title": role["title"],
            "summary": role.get("what", "").split(":")[0].split(".")[0] + ".", "files": rel_files,
            "sections": secs, "image": img, "facts": {"size_mm": st.get("size_mm"), "volume_mm3": st.get("volume_mm3"),
                                                       "material": mat.get("id"), "layer_mm": layer}}


def stencil_sheet(ctx: Ctx, path: str, role: Dict[str, Any]) -> Dict[str, Any]:
    out = printed_sheet(ctx, path, role)
    side = (role.get("groups") or ("top",))[0]
    rec = next((s for s in ctx.stencils if s.get("side") == side), None) or {}
    if not rec.get("pads"):                          # from the paste layer itself
        try:
            from . import stencil as STN
            from .sides import view
            pads = len(STN.openings(view(ctx.design, side)))
            nb = len(((ctx.jig or {}).get("extra") or {}).get("nest_%s" % side, {}).get("boards") or []) or \
                int(((ctx.jig or {}).get("batch") or {}).get("batch_count") or 1)
            rec = dict(rec, pads=pads, boards=nb, openings=pads * nb)
        except Exception:  # noqa: BLE001
            pass
        rec.setdefault("files", {k: f for k, f in (("svg", "%s-paste-%s.svg" % (ctx.name, side)),
                                                     ("gerber", "%s-paste-%s.gbr" % (ctx.name, side)))
                                 if os.path.exists(os.path.join(ctx.out, f))})
    a = ctx.design.cfg.get("assembly") or {}
    rows: List[Row] = [("Thickness", _mm(rec.get("thickness_mm") or a.get("stencil_print_mm", 0.2), 2)),
                       ("Openings shrunk by", _mm(a.get("stencil_shrink_mm", 0.02), 2) + " per side (a printed "
                                                                                       "stencil is thicker than steel)"),
                       ("Openings", "%s (%s pads x %s boards)" % (rec.get("openings", "-"), rec.get("pads", "-"),
                                                                  rec.get("boards", "-"))),
                       ("From", "KiCad's %s layer, with each pad's paste margin and ratio" % (
                           "F.Paste" if side == "top" else "B.Paste")),
                       ("Registration", "two holes over the paste-print nest's pins"),
                       ("Steel alternative", "order a laser-cut steel stencil from the Gerber (better below 0.65 mm "
                                             "pitch)")]
    out["sections"].insert(1, {"title": "Stencil", "rows": rows})
    files = rec.get("files") or {}
    out["files"] += [files[k] for k in ("svg", "gerber") if files.get(k) and files[k] not in out["files"]]
    return out


def bed_sheet(ctx: Ctx, path: str, role: Dict[str, Any]) -> Dict[str, Any]:
    fname = os.path.basename(path)
    bed = next((b for b in (ctx.beds.get("beds") or []) if b.get("file") == fname), None) or {}
    rows: List[Row] = [("Printer", str((ctx.beds.get("printer") or ctx.prof.get("name") or ""))),
                       ("Bed", _size(ctx.beds.get("bed_mm") or ctx.prof.get("bed_mm") or [], 0)),
                       ("Materials", ", ".join(bed.get("materials") or [])), ("Mass", "%.0f g" % float(bed.get("grams") or 0)),
                       ("Print time", "about %.1f h" % float(bed.get("print_h") or 0)),
                       ("Too big for the bed", "yes: print it on a bigger printer" if bed.get("too_big") else "no")]
    return {"kind": "bed", "title": role["title"], "summary": "One printer bed, ready to slice: %s." % ", ".join(
        bed.get("parts") or [])[:200], "files": [fname],
            "sections": [{"title": "What it is", "text": "A 3MF with these parts placed on one bed of your printer, "
                                                          "grouped by material; open it in your slicer.", "rows": rows},
                         {"title": "Parts on it", "table": {"head": ["Part"], "rows": [[p] for p in bed.get("parts") or []]}}],
            "facts": {"grams": bed.get("grams"), "print_h": bed.get("print_h")}}


# --------------------------------------------------------------------------------------------------------------- #
# KiCad projects
# --------------------------------------------------------------------------------------------------------------- #
def pcb_facts(path: str) -> Dict[str, Any]:
    """Everything a datasheet states about a KiCad board, from the file itself."""
    from .pcb import load_board
    pro = os.path.splitext(path)[0] + ".kicad_pro"
    b = load_board(path, pro_path=pro if os.path.exists(pro) else None)
    bb = b.outline_bbox()
    pads = [p for fp in b.footprints for p in fp.pads]
    pth = [p for p in pads if p.kind == "thru_hole" and p.drill > 0]
    npth = [p for p in pads if p.kind == "np_thru_hole"]
    drills: Dict[float, int] = {}
    for p in pth:
        drills[round(p.drill, 2)] = drills.get(round(p.drill, 2), 0) + 1
    for v in b.vias:
        drills[round(v.drill, 2)] = drills.get(round(v.drill, 2), 0) + 1
    widths = sorted({round(t.width, 3) for t in b.tracks})
    bom: Dict[Tuple[str, str], List[str]] = {}
    for fp in b.footprints:
        if not fp.ref or fp.exclude_from_bom or fp.board_only:
            continue
        bom.setdefault((fp.value, fp.lib_id), []).append(fp.ref)
    smd = sum(1 for fp in b.footprints if fp.is_smd)
    return {"board": b, "w": round(bb.w, 2), "h": round(bb.h, 2), "area_cm2": round(bb.w * bb.h / 100.0, 1),
            "thickness": b.thickness, "layers": list(b.copper_layers), "copper_um": round(b.copper_thickness_mm * 1000, 0),
            "finish": b.copper_finish, "stackup": b.stackup, "nets": len([n for n in b.nets.values() if n]),
            "tracks": len(b.tracks), "track_m": round(sum(t.length for t in b.tracks) / 1000.0, 3),
            "widths": widths, "vias": len(b.vias), "via_sizes": sorted({(round(v.size, 2), round(v.drill, 2))
                                                                         for v in b.vias}),
            "zones": [(z.net, ",".join(getattr(z, "layers", []) or [getattr(z, "layer", "")])) for z in b.zones],
            "pth": len(pth), "npth": [(round(p.x, 2), round(p.y, 2), round(p.drill, 2), p.ref) for p in npth],
            "drills": sorted(drills.items()), "footprints": len(b.footprints), "smd": smd,
            "bom": sorted(((v, lib, sorted(refs)) for (v, lib), refs in bom.items()), key=lambda r: (r[1], r[0])),
            "rules": b.rules, "netclasses": b.netclasses, "title_block": b.title_block}


def fab_class(path: str) -> Dict[str, Any]:
    """The fab class the board needs and which fabs make it (the DUT's own class-system check, run on this board)."""
    try:
        from .project import Design
        from .spec import _tech_section
        return _tech_section(Design.load(path))
    except Exception as e:  # noqa: BLE001 - a datasheet never fails the run
        return {"error": repr(e)}


def pcb_sheet(ctx: Optional[Ctx], path: str, title: str, purpose: str, extra: Optional[Dict[str, Any]] = None
              ) -> Dict[str, Any]:
    """The datasheet of a KiCad project (``extra``: a fixture's or a station's own data, see :func:`fixture_extra`)."""
    from . import costs as KC
    fx = pcb_facts(path)
    tech = fab_class(path)
    extra = extra or {}
    fname = os.path.basename(path)
    stem = os.path.splitext(fname)[0]
    secs: List[Dict[str, Any]] = []
    secs.append({"title": "What it is", "text": purpose, "rows": [
        ("Board file", fname), ("Project", stem + ".kicad_pro"), ("Made by", extra.get("generator", "PCB TestKit")),
        ("Made from", extra.get("source", "-"))]})
    su = []
    for layer in fx["stackup"] or []:
        if isinstance(layer, dict) and layer.get("type") not in (None, ""):
            su.append([str(layer.get("name", "")), str(layer.get("type", "")),
                       _f(layer.get("thickness"), 3) if layer.get("thickness") not in (None, "") else "-",
                       str(layer.get("material") or layer.get("color") or "")])
    req = (tech.get("required") or {}) if isinstance(tech, dict) else {}
    board_rows: List[Row] = [
        ("Outline", "%s x %s mm (%s cm2)" % (_f(fx["w"]), _f(fx["h"]), _f(fx["area_cm2"]))),
        ("Thickness", _mm(fx["thickness"], 2)), ("Copper layers", "%d (%s)" % (len(fx["layers"]), ", ".join(fx["layers"]))),
        ("Base copper", "%d um" % int(fx["copper_um"])), ("Finish", fx["finish"] or "any (HASL lead-free or ENIG)"),
        ("Fab class needed", "%s%s" % (req.get("class") or "-", (" (%s)" % tech.get("name")) if tech.get("name") else "")),
        ("Fits the fab's standard service", "yes" if req.get("fits") else "see the overview below")]
    secs.append({"title": "Board", "rows": board_rows})
    if su:
        secs.append({"title": "Stack-up", "table": {"head": ["Layer", "Type", "Thickness (mm)", "Material / colour"],
                                                    "rows": su}})
    meas = ((tech.get("primary") or {}).get("measured") or {}) if isinstance(tech, dict) else {}
    cu: List[Row] = [("Nets", str(fx["nets"])), ("Footprints", "%d (%d SMD)" % (fx["footprints"], fx["smd"])),
                     ("Tracks", "%d, %.3f m in all" % (fx["tracks"], fx["track_m"]) if fx["tracks"] else
                      extra.get("no_tracks", "none routed")),
                     ("Track widths", ", ".join(_mm(w, 3) for w in fx["widths"]) or "-"),
                     ("Vias", "%d%s" % (fx["vias"], (" (" + ", ".join("%s / %s" % (_mm(s, 2), _mm(d, 2))
                                                                     for s, d in fx["via_sizes"]) + " pad / drill)")
                                        if fx["via_sizes"] else "")),
                     ("Copper zones", ", ".join("%s on %s" % (n or "no net", l) for n, l in fx["zones"]) or "none"),
                     ("Plated holes", str(fx["pth"])), ("Unplated holes", str(len(fx["npth"])))]
    for k, lab in (("drill_pth", "Smallest plated drill"), ("drill_npth", "Smallest unplated drill"),
                   ("ring_pth_outer", "Smallest annular ring"), ("aspect_ratio", "Drill aspect ratio"),
                   ("track_width", "Narrowest track"), ("clearance", "Smallest clearance")):
        if meas.get(k) is not None:
            cu.append((lab, _mm(meas[k], 3) if k != "aspect_ratio" else _f(meas[k], 2)))
    secs.append({"title": "Copper and drills", "rows": cu})
    if fx["drills"]:
        secs.append({"title": "Drill table", "table": {"head": ["Drill (mm)", "Holes"],
                                                        "rows": [[_f(d, 2), str(c)] for d, c in fx["drills"]]}})
    if fx["npth"]:
        secs.append({"title": "Mounting and locating holes (unplated)", "table": {
            "head": ["Footprint", "X (mm)", "Y (mm)", "Drill (mm)"],
            "rows": [[r, _f(x, 2), _f(y, 2), _f(d, 2)] for x, y, d, r in fx["npth"]]}})
    if isinstance(tech, dict) and tech.get("overview"):
        secs.append({"title": "Fabs that make it", "table": {
            "head": ["Fab / system", "Class needed", "Makes it", "Why not", "Data"],
            "rows": [[str(o.get("name") or o.get("system")), str(o.get("class") or "-"),
                      "yes" if o.get("fits") else "no", ", ".join(o.get("blockers") or []) or "-",
                      str(o.get("status", ""))] for o in tech["overview"][:16]]}})
    for s in extra.get("sections") or []:
        secs.append(s)
    if fx["bom"]:
        secs.append({"title": "Bill of materials (on the board)", "table": {
            "head": ["Qty", "Value", "Footprint", "References"],
            "rows": [[str(len(refs)), v, lib, ", ".join(refs)] for v, lib, refs in fx["bom"]]}})
    order: List[Row] = [
        ("Gerbers", "kicad-cli pcb export gerbers -o gerbers/ %s" % fname),
        ("Drill files", "kicad-cli pcb export drill -o gerbers/ %s" % fname),
        ("Pick and place", "kicad-cli pcb export pos --side both -o %s-pos.csv %s" % (stem, fname)),
        ("Design rule check", "kicad-cli pcb drc %s (or KiCad's DRC dialog)" % fname),
        ("Order", "%s, %s copper layers, %s thick, class %s" % (
            "the fab of your choice", len(fx["layers"]), _mm(fx["thickness"], 2), req.get("class") or "standard"))]
    if ctx is not None and ctx.T:
        try:
            order.append(("Board cost (5 pieces, rough)", ctx.money(KC.fab_price(ctx.T, fx["area_cm2"],
                                                                              len(fx["layers"]), qty=5))))
        except Exception:  # noqa: BLE001
            pass
    secs.append({"title": "Ordering", "rows": order})
    for s in extra.get("after") or []:
        secs.append(s)
    files = [fname] + [f for f in (stem + ".kicad_pro",) if os.path.exists(          # (.kicad_prl: your own view
        os.path.join(os.path.dirname(path), f))] + list(extra.get("files") or [])       # settings, not shared)
    return {"kind": "pcb", "title": title, "summary": purpose.split(".")[0] + ".", "files": files, "sections": secs,
            "image": extra.get("image"), "facts": {"outline_mm": [fx["w"], fx["h"]], "thickness_mm": fx["thickness"],
                                                   "layers": len(fx["layers"]), "nets": fx["nets"],
                                                   "class": req.get("class"), "vias": fx["vias"],
                                                   "tracks": fx["tracks"]}}


def fixture_extra(ctx: Ctx) -> Dict[str, Any]:
    """The fixture board's own data: sites, every pogo pin, the connector, channels, supplies, nest, life, costs."""
    from . import wear as WR
    plan, fx = ctx.plan, ctx.fixture or {}
    pogo = plan.get("pogo") or {}
    fam = str(pogo.get("family") or "")
    sec: List[Dict[str, Any]] = []
    sites = fx.get("sites") or []
    bt = fx.get("batch") or {}
    fac = plan.get("facility") or {}
    sec.append({"title": "Test fixture", "rows": [
        ("Board under test", "%s%s" % (ctx.name, (" rev " + ctx.rev) if ctx.rev else "")),
        ("Boards per fixture", "%d (%s x %s, %s apart)" % (len(sites) or 1, bt.get("cols", 1), bt.get("rows", 1),
                                                          _mm(fx.get("site_spacing_mm") or bt.get("spacing_mm") or 0))),
        ("Pogo pins", "%d, %s family, %s" % (int(fx.get("pogo_count") or len(plan.get("probes") or [])), fam or "-",
                                            "in press-fit receptacles" if pogo.get("mount") == "receptacle" else
                                            "soldered in")),
        ("Probe pitch / drill", "%s / %s" % (_mm(pogo.get("pitch_mm"), 2), _mm(pogo.get("drill_mm"), 2))),
        ("Probed from", "the %s side%s" % (plan.get("probe_side", "bottom"), (" (%s)" % plan.get("probe_side_reason"))
                                           if plan.get("probe_side_reason") else "")),
        ("Test environment", "%s%s" % (fac.get("name") or fac.get("id") or "Raspberry Pi runner", "".join(
            " via " + ", ".join(str(c.get("name", c)) if isinstance(c, dict) else str(c) for c in fac["connectors"][:2])
            for _ in [0] if isinstance(fac.get("connectors"), list) and fac["connectors"]))),
        ("Fits the plate", "yes" if fx.get("plate_fit", True) else "no: see the fixture JSON"),
        ("Rated life", "%d cycles per pogo pin (%s), counted by the runner" % (WR.POGO_LIFE.get(fam, 100000), fam))]})
    probes = plan.get("probes") or []
    if probes:
        sec.append({"title": "Pogo pins (every site the same; site 1 shown)", "table": {
            "head": ["Pin", "DUT net", "Role", "X (mm)", "Y (mm)", "Target (mm)", "Tip", "Channel", "Header pin",
                     "Expected"],
            "rows": [[p.get("id", ""), p.get("net", ""), p.get("role", ""), _f(p.get("x"), 2), _f(p.get("y"), 2),
                      _f(p.get("target_mm"), 2), str(p.get("tip") or ""), str(p.get("channel") or ""),
                      str(p.get("header_pin") or ""),
                      ("%s V (%s to %s)" % (_f((p.get("expected") or {}).get("nominal_v"), 2),
                                            _f((p.get("expected") or {}).get("min_v"), 2),
                                            _f((p.get("expected") or {}).get("max_v"), 2)))
                      if (p.get("expected") or {}).get("nominal_v") is not None else "-"]
                     for p in probes]}})
    hdr = (fx.get("central_header") or {})
    if hdr.get("pins"):
        sec.append({"title": "Connector %s pinout" % hdr.get("ref", ""), "table": {
            "head": ["Pin", "Signal", "Net", "Site"],
            "rows": [[str(p.get("pin")), str(p.get("signal") or ""), str(p.get("net") or ""), str(p.get("site") or "")]
                     for p in hdr["pins"]]}})
    cm = fx.get("channel_map") or []
    if cm:
        sec.append({"title": "Measurement channels", "table": {
            "head": ["Site", "Channel", "Header", "Pin", "DUT net", "Divider"],
            "rows": [[str(c.get("site")), c.get("channel", ""), c.get("header", ""), str(c.get("pin")),
                      c.get("dut_net", ""), ("1:%s" % _f(c.get("divider_ratio"), 2)) if c.get("divider_ratio") else "-"]
                     for c in cm]}})
    sup = plan.get("supply") or {}
    if sup:
        sec.append({"title": "Supplies", "rows": [(str(k).replace("_", " "), json.dumps(v) if isinstance(v, (dict, list))
                                                   else str(v)) for k, v in sup.items()][:12]})
    nest = fx.get("nest") or {}
    if nest.get("enabled"):
        h = nest.get("heights") or {}
        sec.append({"title": "Nest and clamp", "rows": [
            ("Style", "%s (%s entry), %s clamp" % (nest.get("style"), nest.get("entry"), nest.get("clamp"))),
            ("Working / rest height", "%s / %s" % (_mm(h.get("work"), 2), _mm(h.get("rest"), 2))),
            ("Pin travel", _mm(h.get("travel"), 2))]})
        if nest.get("bom"):
            sec.append({"title": "Nest and clamp parts (per site)", "table": {
                "head": ["Qty", "Part"], "rows": [[str(b.get("qty")), str(b.get("part"))] for b in nest["bom"]]}})
    rt = fx.get("routing") or {}
    if rt:
        sec.append({"title": "Routing", "rows": [(str(k).replace("_", " "), str(v)) for k, v in rt.items()
                                                 if not isinstance(v, (dict, list))][:12]})
    after = [{"title": "Assembly", "list": [
        "Order the board (see Ordering) and check it against this sheet.",
        "Press a %s receptacle into each of the %d probe holes, from the %s side, flush with the board." % (
            fam, len(probes) * max(1, len(sites)), "top"),
        "Insert the pogo pins: the tip in the table for each pin.",
        "Solder the header and the divider resistors (bill of materials).",
        "Mount the nest posts, the nest and the toggle clamp (nest parts list)." if nest.get("enabled") else
        "Fit guide pins in the GUIDE holes.",
        "Plug it into the test environment and run python3 pcbtest_runner.py selftest."]}]
    files = [f for f in ("%s-fixture-probes.csv" % ctx.name, "%s-fixture.json" % ctx.name, "%s-testplan.json" % ctx.name)
             if os.path.exists(os.path.join(ctx.out, f))]
    md = os.path.join(ctx.out, "pcbtestkit-models")
    if os.path.isdir(md):
        files += ["pcbtestkit-models/" + f for f in sorted(os.listdir(md))]
    img = next((ctx.paths.get(k) for k in ("img_fixture_iso",) if ctx.paths.get(k)), None)
    vis = os.path.join(ctx.out, "visuals", "fixture_iso.png")
    if not img and os.path.exists(vis):
        img = vis
    return {"sections": sec, "after": after, "files": files, "image": img, "generator": ctx.gen,
            "no_tracks": "none routed: this run left the fixture unrouted (--no-route); route it in KiCad or run again",
            "source": "%s.kicad_pcb (sha256 %s)%s" % (ctx.name, ctx.src_sha, (" rev " + ctx.rev) if ctx.rev else "")}


# --------------------------------------------------------------------------------------------------------------- #
# writing it
# --------------------------------------------------------------------------------------------------------------- #
def page(item: Dict[str, Any], ctx_name: str, gen: str, image_rel: Optional[str]) -> str:
    h = [K.head("%s: datasheet" % item["title"], item.get("summary", ""), script=True),
         K.hero("Datasheet - %s" % ctx_name, item["title"], item.get("summary", ""),
                pills=[(item["kind"].upper(), "info")] + [(f, "") for f in item.get("files", [])[:4]],
                actions=[(item["pdf"], "PDF", True)] if item.get("pdf") else ()),
         "<main id='content' class='wrapx'>"]
    if image_rel:
        h.append("<figure class='media'><img src='%s' alt='%s' style='max-width:100%%'></figure>" % (
            K.esc(image_rel), K.esc(item["title"])))
    for s in item["sections"]:
        h.append("<section><h2>%s</h2>" % K.esc(s["title"]))
        if s.get("text"):
            h.append("<p>%s</p>" % K.esc(s["text"]))
        if s.get("rows"):
            h.append("<table><tbody>%s</tbody></table>" % "".join(
                "<tr><th scope='row'>%s</th><td>%s</td></tr>" % (K.esc(a), K.esc(b)) for a, b in s["rows"]))
        if s.get("list"):
            h.append("<ol>%s</ol>" % "".join("<li>%s</li>" % K.esc(x) for x in s["list"]))
        t = s.get("table")
        if t and t.get("rows"):
            h.append("<div class='wrap'><table class='sortable'><thead><tr>%s</tr></thead><tbody>%s</tbody></table>"
                     "</div>" % ("".join("<th>%s</th>" % K.esc(c) for c in t["head"]),
                                 "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % K.esc(c) for c in r) for r in t["rows"])))
        h.append("</section>")
    h.append("<section><h2>Files</h2><ul>%s</ul><p class='small muted'><a href='index.html'>All datasheets</a>"
             "</p></section>" % "".join("<li><a href='../%s'><code>%s</code></a></li>" % (K.esc(f), K.esc(f))
                                        for f in item.get("files", [])))
    h.append(K.footer(gen, script=True))
    return "".join(h)


def _slug(fname: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", fname)


def build(design, spec, plan, fixture, jig, paths: Dict[str, str], out_dir: str) -> Dict[str, Any]:
    """Write ``datasheets/`` for every product in ``out_dir``. Returns {"index", "items": [{file, datasheet, kind,
    title}], "by_file": {file: datasheet}}; never raises (a datasheet that fails is listed with its error)."""
    ctx = Ctx(design, spec, plan, fixture, jig, paths, out_dir)
    ddir = os.path.join(out_dir, DS_DIR)
    os.makedirs(ddir, exist_ok=True)
    items: List[Dict[str, Any]] = []
    errors: List[str] = []
    for fname in sorted(os.listdir(out_dir)):
        path = os.path.join(out_dir, fname)
        if not os.path.isfile(path):
            continue
        role = role_of(ctx.name, fname)
        if not role:
            continue
        try:
            if role["kind"] == "pcb":
                side = role["title"].endswith("side)")
                item = pcb_sheet(ctx, path, role["title"], (
                    "The pogo-pin test fixture for %s: a KiCad board with a probe under every test point of every "
                    "board of the batch, the connector to the test environment, the measurement dividers and the "
                    "nest and clamp mounting.%s" % (ctx.name, " This is the fixture for one side of a board probed "
                                                              "from both." if side else "")), fixture_extra(ctx))
            elif role["kind"] == "bed":
                item = bed_sheet(ctx, path, role)
            elif role["kind"] == "stencil":
                item = stencil_sheet(ctx, path, role)
            else:
                item = printed_sheet(ctx, path, role)
        except Exception as e:  # noqa: BLE001 - one bad datasheet must not cost the others
            errors.append("%s: %r" % (fname, e))
            continue
        item["file"] = fname
        _prepare(item, ctx.name, ctx.gen, ctx.rev, ctx.rel)
        items.append(item)
    pdf = _pdfs(design, items, ddir, ctx.name, ctx.rev, ctx.gen)
    for item in items:
        _write_item(ddir, item, ctx.name, ctx.gen)
    index = os.path.join(ddir, "index.html")
    with open(index, "w", encoding="utf-8") as fh:
        fh.write(index_page(items, ctx.name, ctx.gen, errors + pdf.get("errors", []), pdf.get("book"),
                            pdf.get("style", "")))
    by_file: Dict[str, str] = {}
    for it in items:
        for f in it.get("files", []):
            by_file.setdefault(f, "%s/%s.html" % (DS_DIR, it["id"]))
    return {"index": index, "items": [{"file": it["file"], "datasheet": "%s/%s.html" % (DS_DIR, it["id"]),
                                       "json": "%s/%s.json" % (DS_DIR, it["id"]),
                                       "pdf": ("%s/%s" % (DS_DIR, it["pdf"])) if it.get("pdf") else None,
                                       "kind": it["kind"], "title": it["title"]} for it in items],
            "by_file": by_file, "errors": errors + pdf.get("errors", []),
            "book": os.path.join(ddir, pdf["book"]) if pdf.get("book") else None,
            "style": pdf.get("style", ""), "style_warnings": pdf.get("warnings", [])}


def _prepare(item: Dict[str, Any], name: str, gen: str, rev: str, rel) -> None:
    """The datasheet's id, revision and picture (``_image``: its path; ``image``: relative to the datasheets)."""
    item["id"] = _slug(item["file"])
    item["rev"] = DS_REV
    item["board"], item["generator"], item["revision"] = name, gen, rev
    img = item.pop("image", None)
    item["_image"] = img if img and os.path.exists(img) else None
    item["image"] = rel(img) if item["_image"] else None


def _pdfs(design, items: List[Dict[str, Any]], ddir: str, name: str, rev: str, gen: str,
          book: bool = True) -> Dict[str, Any]:
    """Every datasheet as a PDF in the board's datasheet style, and the book (``datasheets.pdf`` in the config)."""
    cfg = getattr(design, "cfg", None) or {}
    if not (cfg.get("datasheets") or {}).get("pdf", True) or not items:
        return {}
    try:
        from . import datasheet_pdf as DP
        st, warns, src = DP.style_for(design)
        if not book:
            st["book"]["enabled"] = False
        res = DP.write(items, ddir, name, rev, gen, st, warns)
    except Exception as e:  # noqa: BLE001 - a PDF never costs the datasheets
        return {"errors": ["PDF datasheets: %r" % e]}
    for it in items:
        it["pdf"] = res["pdfs"].get(it["id"])
    res["style"] = src
    return res


def _write_item(ddir: str, item: Dict[str, Any], name: str, gen: str) -> None:
    with open(os.path.join(ddir, item["id"] + ".html"), "w", encoding="utf-8") as fh:
        fh.write(page(item, name, gen, item.get("image")))
    with open(os.path.join(ddir, item["id"] + ".json"), "w", encoding="utf-8") as fh:
        json.dump({k: v for k, v in item.items() if not k.startswith("_")}, fh, indent=1, sort_keys=True,
                  default=str)


def station_sheet(path: str, station: Dict[str, Any], generator: str = "PCB TestKit") -> Optional[str]:
    """The datasheet of a test station's KiCad board (an environment build), next to it in ``datasheets/``: the
    board, what the station offers, the socket every fixture plugs into (pin by pin, from the board itself), the
    plate and its holes, the parts to fit. Returns the page's path (None if it could not be made)."""
    try:
        from .pcb import load_board
        res = station.get("resources") or {}
        b = load_board(path)
        socket_rows = []
        for fp in sorted(b.footprints, key=lambda f: f.ref):
            if not fp.ref.startswith("J"):
                continue
            for pd in sorted(fp.pads, key=lambda q: (len(q.number), q.number)):
                if pd.net:
                    socket_rows.append([fp.ref, pd.number, pd.net])
        offer: List[Row] = [("Analog inputs", str(res.get("ain", 0))), ("Switched supplies", str(res.get("vout", 0))),
                            ("Digital lines", str(res.get("dio", 0)))]
        for bus, n in sorted((res.get("buses") or {}).items()):
            if n:
                offer.append((bus.upper() if bus != "ethernet" else "Ethernet", str(n)))
        pw, ph = (station.get("plate_mm") or [0, 0])[:2]
        extra = {"generator": generator, "source": "the test environment's needs (its boards)",
                 "no_tracks": "none: the socket's pins are named by net, the parts show what to fit (route it in "
                              "KiCad if you build the electronics on it)",
                 "sections": [{"title": "What the station offers", "rows": offer + [
                     ("Plate (every fixture's outline)", "%s x %s mm" % (_f(pw), _f(ph))),
                     ("GND", "every %s pins on the socket" % station.get("gnd_every", 6))]}]
                 + ([{"title": "Socket pinout (every fixture plugs in here)", "table": {
                     "head": ["Socket", "Pin", "Signal"], "rows": socket_rows}}] if socket_rows else []),
                 "after": [{"title": "Assembly", "list": [
                     "Order the board (see Ordering).",
                     "Fit the parts in the bill of materials: they show what the station's electronics are; the "
                     "socket's signals are named by net.",
                     "Screw it on the station's base on its mounting holes; every fixture is screwed down on the same "
                     "holes and plugs into the socket.",
                     "Edit it in KiCad if you like: the next run reads the socket and holes back from the board."]}]}
        item = pcb_sheet(None, path, "Test station board: %s" % station.get("title", station.get("name", "")),
                         "The top of a test station: its outline is the plate every fixture copies, its holes are "
                         "where every fixture is screwed down, and its socket carries every analog input, supply, "
                         "bus and digital line of the station, named by net.", extra)
        item["file"] = os.path.basename(path)
        ddir = os.path.join(os.path.dirname(path), DS_DIR)
        os.makedirs(ddir, exist_ok=True)
        sname = str(station.get("name", ""))
        _prepare(item, sname, generator, "", lambda p_: os.path.relpath(p_, ddir).replace(os.sep, "/"))
        pdf = _pdfs(_StyleOnly(os.path.dirname(os.path.abspath(path))), [item], ddir, sname, "", generator,
                    book=False)
        _write_item(ddir, item, sname, generator)
        with open(os.path.join(ddir, "index.html"), "w", encoding="utf-8") as fh:
            fh.write(index_page([item], sname, generator, pdf.get("errors", []), None, pdf.get("style", ""),
                                manifest=False))
        return os.path.join(ddir, item["id"] + ".html")
    except Exception:  # noqa: BLE001 - a datasheet never stops a station build
        return None


class _StyleOnly:
    """What :func:`_pdfs` needs of a design, for a station board (an environment build): the datasheet style in its
    folder or up to three folders above it (the environment's), else the one for every project, else the default."""

    def __init__(self, folder: str):
        from .datasheet_pdf import STYLE_FILE
        self.cfg: Dict[str, Any] = {}
        self.project_dir = ""
        for _ in range(4):
            if os.path.isfile(os.path.join(folder, STYLE_FILE)):
                self.project_dir = folder
                break
            folder = os.path.dirname(folder)


def index_page(items: List[Dict[str, Any]], name: str, gen: str, errors: Sequence[str], book: Optional[str] = None,
               style: str = "", manifest: bool = True) -> str:
    """The list of the datasheets (``manifest``: the folder has a MANIFEST.json to link to; a station's has none)."""
    order = {"pcb": 0, "printed": 1, "stencil": 2, "bed": 3}
    items = sorted(items, key=lambda it: (order.get(it["kind"], 9), it["title"]))
    pdfs = any(it.get("pdf") for it in items)
    rows = "".join("<tr><td><a href='%s.html'>%s</a></td><td>%s</td><td><code>%s</code></td><td>%s</td>%s</tr>" % (
        K.esc(it["id"]), K.esc(it["title"]), K.esc(it["kind"]), K.esc(it["file"]), K.esc(it.get("summary", "")),
        ("<td><a href='%s'>PDF</a></td>" % K.esc(it["pdf"]) if it.get("pdf") else "<td></td>") if pdfs else "")
        for it in items)
    h = [K.head("%s: datasheets" % name, "A datasheet for every output", script=True),
         K.hero("Datasheets", name, "A datasheet for every board and printed part this run made: what it is, its "
                                         "specifications, how it is made and checked.",
                stats=[(sum(1 for i in items if i["kind"] == "pcb"), "KiCad projects", ""),
                       (sum(1 for i in items if i["kind"] in ("printed", "stencil")), "printed parts", ""),
                       (sum(1 for i in items if i["kind"] == "bed"), "printer beds", "")],
                actions=[(book, "All datasheets in one PDF", True)] if book else ()),
         "<main id='content' class='wrapx'>",
         "<div class='wrap'><table class='sortable'><thead><tr><th>Datasheet</th><th>Kind</th><th>File</th>"
         "<th>What it is</th>%s</tr></thead><tbody>%s</tbody></table></div>" % ("<th>PDF</th>" if pdfs else "", rows)]
    if pdfs:
        h.append("<p class='small muted'>The PDFs use %s. Give them your own look (page, fonts, colours, logo, "
                 "letterhead, header and footer): <code>python3 -m pcbtestkit datasheet-style init</code> writes a "
                 "starter style.</p>" % ("the datasheet style " + K.esc(style) if style and style != "default"
                                         else "the default datasheet style"))
    if errors:
        h.append("<div class='callout warn'><p>Not made: %s</p></div>" % K.esc("; ".join(errors)))
    if manifest:
        h.append("<p class='small muted'>Every file of the folder, with its size and SHA-256: <a href='../%s'>%s</a>."
                 "</p>" % (MANIFEST, MANIFEST))
    h.append(K.footer(gen, script=True))
    return "".join(h)


KINDS = [(r"\.kicad_(pcb|pro|prl)$", "kicad"), (r"\.stl$", "stl"), (r"\.3mf$", "3mf"), (r"\.gbr$", "gerber"),
         (r"\.pdf$", "pdf"),
         (r"\.svg$", "svg"), (r"\.scad$", "openscad"), (r"\.png$", "image"), (r"\.mp4$", "video"),
         (r"\.html$", "page"), (r"\.json$", "data"), (r"\.csv$", "table"), (r"\.wrl$", "3d-model"),
         (r"\.py$", "program"), (r"\.(md|txt)$", "text")]


def refresh_manifest(out_dir: str) -> Optional[str]:
    """``MANIFEST.json`` again (keeping its datasheet links) after files of the folder changed: a station or
    environment build puts breadcrumbs into every board's guide and report after the board's run. None if the
    folder has no manifest."""
    path = os.path.join(out_dir, MANIFEST)
    try:
        with open(path, encoding="utf-8") as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        return None
    by_file = {f["path"]: f["datasheet"] for f in old.get("files", []) if isinstance(f, dict) and f.get("datasheet")}
    return write_manifest(out_dir, by_file)


def write_manifest(out_dir: str, by_file: Optional[Dict[str, str]] = None) -> str:
    """``MANIFEST.json``: every file of the output folder (relative path, kind, bytes, SHA-256, datasheet)."""
    files = []
    for root, dirs, names in os.walk(out_dir):
        dirs[:] = sorted(d for d in dirs if d not in ("scenes",))
        for n in sorted(names):
            p = os.path.join(root, n)
            rel = os.path.relpath(p, out_dir).replace(os.sep, "/")
            if rel == MANIFEST:
                continue
            kind = next((k for pat, k in KINDS if re.search(pat, n, re.I)), "file")
            rec = {"path": rel, "kind": kind, "bytes": os.path.getsize(p), "sha256": _sha_file(p)}
            if by_file and by_file.get(rel):
                rec["datasheet"] = by_file[rel]
            files.append(rec)
    path = os.path.join(out_dir, MANIFEST)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"schema": "pcbtestkit-manifest/1", "files": files}, fh, indent=1)
    return path
