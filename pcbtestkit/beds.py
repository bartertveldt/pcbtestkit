"""Bed packing (A2): every printable part of a build on as few printer beds as possible.

The parts are the board's jigs (both of every pass, multi-material bodies printed together as one), the paste-print
nests, the fixture's nests, press plates and clamp adapters (one per fixture site), liners printed apart, casting
cores, the hinge's lever and pin, and the drop-in placers. They are grouped by the materials they are printed in,
then packed shelf by shelf (largest first, turned a quarter where that fits better) on the printer's bed
(``printer.bed_mm``, 5 mm apart). Every bed is one 3MF (``<board>-bed-<n>.3mf``: each part placed on the bed by a
transform, its material named) with its grams and print time (the cost model's middle values), listed in
``<board>-beds.json`` and the guide's "Printing" section. A part bigger than the bed gets a bed of its own and says
so. ``outputs.bed_3mf: false`` lists the beds without writing the 3MFs.
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

GAP = 5.0


def _zentry(name: str) -> zipfile.ZipInfo:
    """A 3MF entry with a fixed time stamp: the same model gives the same bytes on every run (A8, MANIFEST.json)."""
    zi = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    return zi


def _read(path: str):
    from .visuals import read_stl
    return read_stl(path)


def collect(design, paths: Dict[str, str], jig: Optional[Dict[str, Any]], placers: Sequence[Dict[str, Any]],
            fixture: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every printable part: {"label", "bodies": [(file, material id)], "qty"}."""
    from . import material as M
    from . import printer as PR
    prof = PR.for_design(design)
    rigid = str(((design.cfg.get("jig") or {}).get("materials") or {}).get("rigid") or
                (prof.get("inventory") or ["pla"])[0])
    out: List[Dict[str, Any]] = []
    seen = set()

    def add(label: str, bodies: List[Tuple[str, str]], qty: int = 1) -> None:
        bodies = [(f, m) for f, m in bodies if f and os.path.exists(f)]
        if not bodies or tuple(bodies) in seen:
            return
        seen.add(tuple(bodies))
        for f, _m in bodies:
            seen.add(((f, _m),))
        out.append({"label": label, "bodies": bodies, "qty": max(1, int(qty))})
    folder = os.path.dirname(paths.get("jig_stl") or paths.get("spec") or "") or "."

    def jig_bodies(j: Dict[str, Any], stl: Optional[str]) -> List[Tuple[str, str]]:
        m = j.get("materials") or {}
        bodies = m.get("bodies") or []
        if m.get("strategy") == "multi_tool" and bodies:
            return [(os.path.join(folder, b["stl"]), b["material"]) for b in bodies if b.get("how") == "print" and
                    b.get("stl")]
        return [(stl, rigid)] if stl else []
    def one_piece(j: Dict[str, Any]) -> List[Tuple[str, str]]:
        """The one-piece hinged pair's bodies: the rigid print, and (1.4.0) its other materials' bodies."""
        hp = j.get("hinge") or {}
        fs = hp.get("files") or {}
        if not fs.get("one_piece"):
            return []
        mats = hp.get("one_piece_materials") or [rigid]
        out = [(os.path.join(folder, fs["one_piece"]), rigid)]
        for k, f in enumerate(fs.get("one_piece_bodies") or []):
            out.append((os.path.join(folder, f), mats[k + 1] if k + 1 < len(mats) else rigid))
        return out
    skip = ("one_piece", "one_piece_3mf", "one_piece_bodies")
    if jig:
        whole = one_piece(jig)
        if whole:                                     # 1.3.2: the hinged pair as one print
            add("Hinged jig pair, one piece (%s side)" % jig.get("side", "top"), whole)
        else:
            add("Holding jig (%s side)" % jig.get("side", "top"), jig_bodies(jig, paths.get("jig_stl")))
        for b in (jig.get("materials") or {}).get("bodies") or []:
            if b.get("how") == "separate" and b.get("stl"):
                add("Liner (%s)" % b["name"], [(os.path.join(folder, b["stl"]), b["material"])])
        for f in ((jig.get("materials") or {}).get("files") or {}).get("cores") or []:
            add("Casting core", [(os.path.join(folder, f), rigid)])
        if not whole:
            add("Placement jig (%s side)" % jig.get("side", "top"), [(paths.get("jig_place_stl"), rigid)])
        for key, ej in sorted((jig.get("extra") or {}).items()):
            if key.startswith("nest_"):
                add("Paste-print nest (%s side)" % key[5:], [(paths.get("jig_%s_stl" % key) or ej.get("stl"), rigid)])
            else:
                side = key.split("_", 1)[-1]
                w2 = one_piece(ej)
                if w2:
                    add("Hinged jig pair, one piece (%s side)" % side, w2)
                else:
                    add("Holding jig (%s side)" % side, jig_bodies(ej, paths.get("jig_%s_stl" % key)))
                    add("Placement jig (%s side)" % side, [(paths.get("jig_%s_place_stl" % key), rigid)])
                for k, f in ((ej.get("hinge") or {}).get("files") or {}).items():
                    if k not in skip:
                        add("Hinge %s (%s side)" % (k, side), [(os.path.join(folder, f), rigid)])
        for k, f in ((jig.get("hinge") or {}).get("files") or {}).items():
            if k not in skip:
                add("Hinge %s" % k, [(os.path.join(folder, f), rigid)])
    for k, f in sorted(paths.items()):
        if k.startswith("nest_") and k.endswith("_stl") and k not in ("nest_stl", "nest_press_stl", "nest_adapter_stl"):
            add("Paste-print nest (%s side)" % k[5:-4], [(f, rigid)])
    sites = len((fixture or {}).get("sites") or [1])
    for k, lab in (("nest_stl", "Fixture nest"), ("nest_press_stl", "Fixture press plate"),
                   ("nest_adapter_stl", "Fixture clamp adapter")):
        if paths.get(k):
            add(lab, [(paths[k], rigid)], sites)
    for pl in placers or []:
        for part in ("slides", "tray", "gate", "base", "shuttle", "magazines", "rod"):
            f = (pl.get("files") or {}).get(part)
            if f:
                add("Drop-in placer %s (%s %s)" % (part, pl.get("kind", "").upper(), pl.get("side", "")),
                    [(os.path.join(folder, f), rigid)])
    del M
    return out


def _bbox(tris) -> Tuple[float, float, float, float, float, float]:
    xs = [p[0] for t in tris for p in t]
    ys = [p[1] for t in tris for p in t]
    zs = [p[2] for t in tris for p in t]
    return min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)


def pack(items: List[Dict[str, Any]], bed: Sequence[float]) -> List[Dict[str, Any]]:
    """Shelf packing per material set. Every item needs "w", "h" (mm); returns beds [{"materials", "parts": [{item,
    x, y, turned}], "too_big"}]."""
    bx, by = float(bed[0]), float(bed[1])
    groups: Dict[Tuple[str, ...], List[Dict[str, Any]]] = {}
    for it in items:
        for _q in range(it["qty"]):
            groups.setdefault(tuple(sorted({m for _f, m in it["bodies"]})), []).append(it)
    beds: List[Dict[str, Any]] = []
    for mats, its in sorted(groups.items()):
        its = sorted(its, key=lambda it: -max(it["w"], it["h"]))
        open_: List[Dict[str, Any]] = []
        for it in its:
            w, h = it["w"], it["h"]
            fits = [(a, b, t) for a, b, t in ((w, h, False), (h, w, True)) if a <= bx + 1e-6 and b <= by + 1e-6]
            if not fits:
                beds.append({"materials": list(mats), "parts": [{"item": it, "x": 0.0, "y": 0.0, "turned": False}],
                             "too_big": True})
                continue
            placed = False
            for cur in open_ + [None]:                       # first fit over the beds of this material, then a new one
                if cur is None:
                    cur = {"materials": list(mats), "parts": [], "too_big": False, "shelf_y": 0.0, "shelf_h": 0.0,
                           "x": 0.0}
                    open_.append(cur)
                    beds.append(cur)
                for a, b, t in sorted(fits, key=lambda f: -f[0]):     # the long side along the shelf first
                    if cur["x"] + a <= bx + 1e-6 and cur["shelf_y"] + b <= by + 1e-6:
                        cur["parts"].append({"item": it, "x": cur["x"], "y": cur["shelf_y"], "turned": t})
                        cur["x"] += a + GAP
                        cur["shelf_h"] = max(cur["shelf_h"], b)
                        placed = True
                        break
                    ny = cur["shelf_y"] + cur["shelf_h"] + GAP
                    if a <= bx + 1e-6 and ny + b <= by + 1e-6:
                        cur["shelf_y"], cur["x"], cur["shelf_h"] = ny, 0.0, b
                        cur["parts"].append({"item": it, "x": 0.0, "y": ny, "turned": t})
                        cur["x"] = a + GAP
                        placed = True
                        break
                if placed:
                    break
        for b_ in beds:
            for k in ("shelf_y", "shelf_h", "x"):
                b_.pop(k, None)
    return beds


def write_bed_3mf(path: str, bed: Dict[str, Any], lib: Dict[str, Dict[str, Any]], title: str) -> None:
    """One bed: every body its own mesh object (base material by name), every part one build item placed by a
    transform (a quarter turn where packed so)."""
    buf = io.StringIO()
    w = buf.write
    mats = sorted({m for p in bed["parts"] for _f, m in p["item"]["bodies"]})
    w('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
      'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n')
    w(' <metadata name="Title">%s</metadata>\n <metadata name="Application">PCB TestKit</metadata>\n' % escape(title))
    w(' <resources>\n  <basematerials id="1">\n')
    for m in mats:
        rec = lib.get(m) or {"name": m, "color": "#888888"}
        col = str(rec.get("color") or "#888888")
        w('   <base name=%s displaycolor=%s/>\n' % (quoteattr(rec.get("name", m)),
                                                   quoteattr(col.upper() + "FF" if len(col) == 7 else col)))
    w('  </basematerials>\n')
    oid = 2
    items = []
    cache: Dict[str, int] = {}
    for p in bed["parts"]:
        it = p["item"]
        ids = []
        for f, m in it["bodies"]:
            if f in cache:
                ids.append(cache[f])
                continue
            tris = it["_tris"][f]
            w('  <object id="%d" type="model" name=%s pid="1" pindex="%d">\n   <mesh>\n    <vertices>\n' % (
                oid, quoteattr("%s - %s" % (it["label"], (lib.get(m) or {}).get("name", m))), mats.index(m)))
            idx: Dict[Tuple[float, float, float], int] = {}
            tri_ix = []
            for t in tris:
                t3 = []
                for v in t:
                    v = (round(v[0], 4), round(v[1], 4), round(v[2], 4))
                    k = idx.get(v)
                    if k is None:
                        k = idx[v] = len(idx)
                        w('     <vertex x="%.4f" y="%.4f" z="%.4f"/>\n' % v)
                    t3.append(k)
                tri_ix.append(t3)
            w('    </vertices>\n    <triangles>\n')
            for t3 in tri_ix:
                w('     <triangle v1="%d" v2="%d" v3="%d"/>\n' % tuple(t3))
            w('    </triangles>\n   </mesh>\n  </object>\n')
            cache[f] = oid
            ids.append(oid)
            oid += 1
        if len(ids) > 1:
            w('  <object id="%d" type="model" name=%s>\n   <components>\n' % (oid, quoteattr(it["label"])))
            for i in ids:
                w('    <component objectid="%d"/>\n' % i)
            w('   </components>\n  </object>\n')
            top = oid
            oid += 1
        else:
            top = ids[0]
        x0, y0, z0, x1, y1, _z1 = it["_bbox"]
        if p["turned"]:                       # x' = -y, y' = x, then onto its place
            m = (0, 1, 0, -1, 0, 0, 0, 0, 1, p["x"] + y1, p["y"] - x0, -z0)
        else:
            m = (1, 0, 0, 0, 1, 0, 0, 0, 1, p["x"] - x0, p["y"] - y0, -z0)
        items.append('  <item objectid="%d" transform="%s"/>\n' % (top, " ".join("%.4f" % v for v in m)))
    w(' </resources>\n <build>\n%s </build>\n</model>\n' % "".join(items))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(_zentry("[Content_Types].xml"),
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                   'relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.'
                   '3dmanufacturing-3dmodel+xml"/></Types>\n')
        z.writestr(_zentry("_rels/.rels"),
                   '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" '
                   'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>\n')
        z.writestr(_zentry("3D/3dmodel.model"), buf.getvalue())


def plan_and_write(design, paths: Dict[str, str], jig, placers, fixture, out_dir: str, name: str,
                   write_3mf: bool = True) -> Dict[str, Any]:
    """Collect, pack and write every bed; returns the beds.json content (file names, not paths)."""
    from . import costs as K
    from . import material as M
    from . import printer as PR
    from .jig import mesh_check
    prof = PR.for_design(design)
    bed = [float(v) for v in (prof.get("bed_mm") or [220, 220])[:2]]
    lib = M.library(design.cfg, getattr(design, "project_dir", "") or "")
    T = K.tables(design.cfg, getattr(design, "project_dir", "") or "")
    items = collect(design, paths, jig, placers, fixture)
    for it in items:
        it["_tris"] = {}
        bb = None
        vol = {}
        for f, m in it["bodies"]:
            tris = _read(f)
            it["_tris"][f] = tris
            b = _bbox(tris)
            bb = b if bb is None else (min(bb[0], b[0]), min(bb[1], b[1]), min(bb[2], b[2]), max(bb[3], b[3]),
                                       max(bb[4], b[4]), max(bb[5], b[5]))
            vol[m] = vol.get(m, 0.0) + abs(mesh_check(tris)["volume_mm3"])
        it["_bbox"] = bb
        it["w"], it["h"] = bb[3] - bb[0], bb[4] - bb[1]
        it["volume"] = vol
    beds = pack(items, bed)
    out = []
    for n, b in enumerate(beds, 1):
        grams, hours = 0.0, 0.0
        for p in b["parts"]:
            for m, v in p["item"]["volume"].items():
                pr = K.printed(T, p["item"]["label"], v, lib.get(m) or {"id": m})
                grams += pr["grams"][1]
                hours += pr["print_h"][1]
        f = "%s-bed-%d.3mf" % (name, n)
        if write_3mf:
            write_bed_3mf(os.path.join(out_dir, f), b, lib, "%s bed %d" % (name, n))
        out.append({"bed": n, "materials": [(lib.get(m) or {}).get("name", m) for m in b["materials"]],
                    "parts": [p["item"]["label"] + (" (turned)" if p["turned"] else "") for p in b["parts"]],
                    "grams": round(grams, 0), "print_h": round(hours, 1), "too_big": b["too_big"],
                    "file": f if write_3mf else None})
    doc = {"bed_mm": bed, "printer": prof.get("id"), "beds": out, "parts": len(items),
           "note": "grams and hours are the cost model's middle values (pricing tables); the slicer has the real ones"}
    with open(os.path.join(out_dir, "%s-beds.json" % name), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1)
    return doc


def guide_html(doc: Dict[str, Any], esc) -> str:
    if not doc or not doc.get("beds"):
        return ""
    rows = "".join("<tr><td class='r'>%d</td><td>%s</td><td class='small'>%s</td><td class='r'>%.0f</td>"
                   "<td class='r'>%.1f</td><td>%s</td></tr>" % (
                       b["bed"], esc(", ".join(b["materials"])), esc("; ".join(b["parts"])) +
                       (" <b>(bigger than the bed: print it on its own or split it)</b>" if b["too_big"] else ""),
                       b["grams"], b["print_h"], ("<code>%s</code>" % esc(b["file"])) if b.get("file") else "-")
                   for b in doc["beds"])
    tot_g = sum(b["grams"] for b in doc["beds"])
    tot_h = sum(b["print_h"] for b in doc["beds"])
    return ("<section id='printing'><h2>Printing</h2><p>Every printed part on %d bed%s of %.0f x %.0f mm, grouped by "
            "material: about %.0f g and %.1f h of printing. Each bed is one 3MF with the parts in place.</p>"
            "<table class='sortable'><tr><th class='r' data-num>Bed</th><th>Material</th><th>Parts</th>"
            "<th class='r' data-num>Grams</th><th class='r' data-num>Hours</th><th>File</th></tr>%s</table>"
            "<p class='small muted'>%s.</p></section>" % (
                len(doc["beds"]), "" if len(doc["beds"]) == 1 else "s", doc["bed_mm"][0], doc["bed_mm"][1], tot_g, tot_h,
                rows, esc(doc["note"][:1].upper() + doc["note"][1:])))
