"""The guide's cut viewer (1.4.0, V1.6): the board, its parts and the jigs to turn and to cut along X, Y or Z.

:func:`write` packs one pass's scene (:func:`pcbtestkit.jig.fit_scene`: the same board, parts and jigs as the fit-check
STLs, the jigs as printed, smooth walls too) into ``<board>-cut-view.json``: every body's vertices in 0.01 mm steps
and its triangles, base64. :func:`block` puts it in a page with the viewer: a data block (``type=application/json``,
never run) and :data:`CUT_JS`, the one script, allowed by its SHA-256 hash (:func:`pcbtestkit.htmlkit.csp`). The page
still loads nothing.

The viewer: a 3D view (WebGL; drag to turn, wheel to zoom) with everything in front of the cutting plane cut away,
and the section itself, true to scale (drag to pan, wheel to zoom): the jigs hatched, the board green, the parts dark,
magenta where a part and a jig overlap. Click a part in the section: its smallest gap to a jig in that cut, drawn.
Shift-drag: measure.
"""
from __future__ import annotations

import base64
import json
import math
import sys
from array import array
from typing import Any, Dict, List, Optional, Sequence

UNIT = 0.01                     # mm per step of the packed vertices
GAP_STEP = 0.02                 # mm per step of a vertex's packed gap (V1.2): 0 inside the jig, 255 none, else 1 + gap
BIG_PART = 30000                # a part with more triangles is welded on a coarser grid (0.05 mm)
FORMAT = "pcbtestkit-cut-1"


def _b64(a: array) -> str:
    if sys.byteorder != "little":
        a = array(a.typecode, a)
        a.byteswap()
    return base64.b64encode(a.tobytes()).decode("ascii")


def gap_code(d: Optional[float]) -> int:
    """A vertex's gap to the jig in one byte: 255 none (not measured), 0 inside the jig, else 1 + the gap in
    ``GAP_STEP`` steps (up to 5 mm)."""
    if d is None:
        return 255
    if d < -0.01:
        return 0
    return 1 + min(253, int(round(max(0.0, d) / GAP_STEP)))


def pack(scene: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """The bodies of a scene (:func:`pcbtestkit.jig.fit_scene`) as {"unit_mm", "origin", "bodies": [{"name", "kind",
    "role", "ref", "vb", "v", "ib", "i"}]}: vertices welded in ``UNIT`` steps from ``origin`` (U16 or U32), triangles
    as vertex indices (U16 or U32), both base64 little-endian. A body measured against the jig (V1.2) also has
    "g": a byte per vertex (:func:`gap_code`), and "room" when its room is on purpose."""
    pts = [p for b in scene for tr in b["tris"] for p in tr]
    if not pts:
        return {"format": FORMAT, "unit_mm": UNIT, "origin": [0.0, 0.0, 0.0], "bodies": []}
    origin = [math.floor(min(p[k] for p in pts)) for k in range(3)]
    span = max(max(p[k] for p in pts) - origin[k] for k in range(3))
    vb = "U16" if span / UNIT < 65000 else "U32"
    out = []
    for b in scene:
        step = 5 if (b["kind"] == "part" and len(b["tris"]) > BIG_PART) else 1
        idx: Dict[tuple, int] = {}
        v = array("H" if vb == "U16" else "I")
        f: List[int] = []
        ds = b.get("d")
        gc = array("B") if ds is not None else None
        for t, tr in enumerate(b["tris"]):
            qs = [tuple(int(round((p[k] - origin[k]) / UNIT / step)) * step for k in range(3)) for p in tr]
            if qs[0] == qs[1] or qs[1] == qs[2] or qs[0] == qs[2]:
                continue                                    # nothing left of it at this grid
            for c, q in enumerate(qs):
                # measured and unmeasured (under the board) points stay apart: a lead's colour stops at the face
                w = q if gc is None else q + (ds[3 * t + c] is None,)
                n = idx.get(w)
                if n is None:
                    n = idx[w] = len(idx)
                    v.extend(q)
                    if gc is not None:
                        gc.append(gap_code(ds[3 * t + c]))
                f.append(n)
        if not f:
            continue
        ib = "U16" if len(idx) < 65536 else "U32"
        body = {"name": b["name"], "kind": b["kind"], "role": b.get("role", b["kind"]), "ref": b.get("ref", ""),
                "vb": vb, "v": _b64(v), "ib": ib, "i": _b64(array("H" if ib == "U16" else "I", f)), "coarse": step > 1}
        if gc is not None:
            body["g"] = base64.b64encode(gc.tobytes()).decode("ascii")
            body["room"] = bool(b.get("room"))
        out.append(body)
    return {"format": FORMAT, "unit_mm": UNIT, "origin": origin, "bodies": out}


def unpack(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The bodies back as {"name", "kind", "role", "ref", "points": [(x, y, z)], "tris": [(i, j, k)]} (for tests and
    agents)."""
    out = []
    u, o = float(data["unit_mm"]), data["origin"]
    for b in data["bodies"]:
        v = array("H" if b["vb"] == "U16" else "I")
        v.frombytes(base64.b64decode(b["v"]))
        f = array("H" if b["ib"] == "U16" else "I")
        f.frombytes(base64.b64decode(b["i"]))
        if sys.byteorder != "little":
            v.byteswap()
            f.byteswap()
        pts = [(o[0] + v[n] * u, o[1] + v[n + 1] * u, o[2] + v[n + 2] * u) for n in range(0, len(v), 3)]
        one = {"name": b["name"], "kind": b["kind"], "role": b["role"], "ref": b["ref"], "points": pts,
               "tris": [(f[n], f[n + 1], f[n + 2]) for n in range(0, len(f), 3)]}
        if "g" in b:                                        # the gap per point: None, -1 inside, else mm
            one["gaps"] = [None if c == 255 else (-1.0 if c == 0 else round((c - 1) * GAP_STEP, 3))
                           for c in base64.b64decode(b["g"])]
            one["room"] = bool(b.get("room"))
        out.append(one)
    return out


def write(path: str, scene: Sequence[Dict[str, Any]], view: Any, side: str, focus: str = "",
          fit: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pack the scene to ``path`` (JSON) with where it opens: a cut across Y through ``focus`` (a part's reference;
    else the middle of the board). ``fit``: the jig's ``fit.snug`` (its bands, and every held part's nearest point
    to the jig, V1.2). Returns the data."""
    from . import parts3d as P3
    base = getattr(view, "_d", view)
    t = float(base.board.thickness)
    data = pack(scene)
    face = P3.to_kicad(base, "top", 0.0, 0.0, t)[2] if side == "top" else P3.to_kicad(base, "bottom", 0.0, 0.0, 0.0)[2]
    start = None
    for b in scene:
        if focus and b.get("ref") == focus and b["tris"]:
            ys = [p[1] for tr in b["tris"] for p in tr]
            start = {"axis": "y", "at": round((min(ys) + max(ys)) / 2.0, 3)}
    data.update(board=str(base.board.name), side=side, face_z=round(face, 4), out=1 if side == "top" else -1,
                start=start or {"axis": "y", "at": None})
    if fit and any("g" in b for b in data["bodies"]):       # V1.2: the parts coloured by their gap
        from . import fitmap as FM
        bands = [float(x) for x in (fit.get("bands") or FM.DEFAULT_BANDS)]
        data["fit"] = {"bands": bands, "labels": FM.band_labels(bands),
                       "colors": FM.band_colors(bands), "inside": FM.INTERFERENCE, "room": FM.INTENTIONAL,
                       "nearest": fit.get("distance") or {}}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, separators=(",", ":"))
    return data


def block(data_text: str, esc) -> str:
    """The viewer for a page: its controls, the two views, the data (``data_text``: the JSON of :func:`write`) and
    the script. Hidden until the script runs (the page's static drawings stay for everyone)."""
    data_text = data_text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return ("<style>%s</style><div id='pcbtk-cut' class='cutview' hidden>"
            "<div class='cv-bar'><span class='cv-l'>Cut across</span>"
            "<label><input type='radio' name='cv-axis' value='x'> X</label>"
            "<label><input type='radio' name='cv-axis' value='y' checked> Y</label>"
            "<label><input type='radio' name='cv-axis' value='z'> Z</label>"
            "<input type='range' id='cv-pos' min='0' max='2000' value='1000' aria-label='Where the cut is'>"
            "<label>at <input type='number' id='cv-mm' step='0.05' aria-label='Where the cut is, mm'> mm</label>"
            "<label><input type='checkbox' id='cv-flip'> from the other side</label></div>"
            "<div class='cv-bar'><span class='cv-l'>Show</span>"
            "<label><input type='checkbox' data-cv='holding' checked> holding jig</label>"
            "<label><input type='checkbox' data-cv='placement' checked> placement jig</label>"
            "<label><input type='checkbox' data-cv='board' checked> board</label>"
            "<label><input type='checkbox' data-cv='part' checked> parts</label>"
            "<label><input type='checkbox' id='cv-glass' checked> see-through jigs (3D)</label>"
            "<label><input type='checkbox' id='cv-cut3' checked> cut the 3D view</label>"
            "<label hidden><input type='checkbox' id='cv-gap' checked> parts coloured by their gap (3D)</label>"
            "<button type='button' id='cv-reset'>Reset the views</button></div>"
            "<div class='cv-panes'><div class='cv-pane'><canvas id='cv-3d' aria-label='The board, its parts and the jigs "
            "in 3D, cut'></canvas><p class='small muted'>Drag to turn, wheel to zoom.</p>"
            "<div class='legend small' id='cv-legend' hidden></div></div>"
            "<div class='cv-pane'><canvas id='cv-2d' aria-label='The cut, true to scale'></canvas>"
            "<p class='small muted'>Drag to move, wheel to zoom. Click a part: its gaps to the jigs in this cut "
            "(above it, left and right of it: the shortest distance in the cut, any direction). "
            "Shift-drag: measure.</p></div></div>"
            "<p class='small' id='cv-info' aria-live='polite'></p>"
            "<p class='small muted'>Hatched grey: the holding jig; hatched sand: the placement jig; green: the board; "
            "dark: the parts; magenta: a part and a jig overlap. x and y as in KiCad's PCB editor, heights from the "
            "board face the parts sit on.</p></div>"
            "<noscript><p class='small muted'>The cut viewer needs JavaScript; the drawings above show the same cuts."
            "</p></noscript>"
            "<script type='application/json' id='pcbtk-cut-data'>%s</script><script>%s</script>" % (
                CUT_CSS, data_text, CUT_JS))


CUT_CSS = (".cutview{margin:12px 0}.cv-bar{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;margin:6px 0}"
           ".cv-bar .cv-l{font-weight:600;min-width:6em}.cv-bar input[type=range]{flex:1 1 220px}"
           ".cv-bar input[type=number]{width:7em}.cv-panes{display:flex;flex-wrap:wrap;gap:12px}"
           ".cv-pane{flex:1 1 420px;min-width:0}.cv-pane canvas{width:100%;height:380px;display:block;"
           "border:1px solid rgba(128,128,128,.35);border-radius:6px;background:#f7f7f5;touch-action:none;"
           "cursor:grab}.cv-pane p{margin:4px 0}")

# The viewer. Runs only in the page (and its core in tests, under Node: no document there). No eval, no network.
CUT_JS = r"""(function () {
"use strict";
function bytes(s, kind) {
  var bin = atob(s), n = bin.length, buf = new ArrayBuffer(n), u8 = new Uint8Array(buf);
  for (var i = 0; i < n; i++) u8[i] = bin.charCodeAt(i);
  return kind === "U32" ? new Uint32Array(buf) : new Uint16Array(buf);
}
function unpack(D) {
  var U = D.unit_mm, O = D.origin;
  return D.bodies.map(function (b) {
    var q = bytes(b.v, b.vb), P = new Float32Array(q.length), box = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9];
    for (var k = 0; k < q.length; k += 3) {
      for (var a = 0; a < 3; a++) {
        var x = O[a] + q[k + a] * U; P[k + a] = x;
        if (x < box[a]) box[a] = x;
        if (x > box[a + 3]) box[a + 3] = x;
      }
    }
    var G = null;
    if (b.g) { var bin = atob(b.g); G = new Uint8Array(bin.length); for (var n = 0; n < bin.length; n++) G[n] = bin.charCodeAt(n); }
    return {name: b.name, kind: b.kind, role: b.role, ref: b.ref, P: P, I: bytes(b.i, b.ib), box: box, G: G, room: !!b.room};
  });
}
// A vertex's packed gap (cutview.gap_code): -9 not measured, -1 inside the jig, else mm.
function gap(c) { return c === 255 ? -9 : (c === 0 ? -1 : (c - 1) * 0.02); }
function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
function norm(a) { var l = Math.sqrt(dot(a, a)) || 1; return [a[0] / l, a[1] / l, a[2] / l]; }
// The cut across an axis: f the way we look (to the side that is kept), r right, u up on the screen.
function frame(axis, flip) {
  var ax = {x: 0, y: 1, z: 2}[axis], f = [0, 0, 0], u;
  f[ax] = axis === "z" ? (flip ? 1 : -1) : (flip ? -1 : 1);
  u = axis === "z" ? [0, 1, 0] : [0, 0, 1];
  return {ax: ax, f: f, u: u, r: cross(f, u), s: f[ax]};
}
// Where the plane p[ax] = c cuts a body: segments [h1, v1, h2, v2, ...] on the screen's axes, each turned so the
// body's material lies on the same side of every segment (from the faces' winding): filled by the nonzero rule.
function slice(body, c, fr) {
  var out = [], ax = fr.ax, P = body.P, I = body.I, r = fr.r, u = fr.u, f = fr.f;
  if (c < body.box[ax] || c > body.box[ax + 3]) return out;
  var pts = [0, 0, 0, 0, 0, 0], n;
  function cut(i, di, j, dj) {
    var t = di / (di - dj);
    pts[n++] = P[i] + (P[j] - P[i]) * t; pts[n++] = P[i + 1] + (P[j + 1] - P[i + 1]) * t;
    pts[n++] = P[i + 2] + (P[j + 2] - P[i + 2]) * t;
  }
  for (var t = 0; t < I.length; t += 3) {
    var a = I[t] * 3, b = I[t + 1] * 3, d = I[t + 2] * 3;
    var da = P[a + ax] - c, db = P[b + ax] - c, dd = P[d + ax] - c;
    var sa = da >= 0, sb = db >= 0, sd = dd >= 0;
    if (sa === sb && sb === sd) continue;
    n = 0;
    if (sa !== sb) cut(a, da, b, db);
    if (sb !== sd) cut(b, db, d, dd);
    if (sd !== sa && n < 6) cut(d, dd, a, da);
    if (n < 6) continue;
    var N = cross([P[b] - P[a], P[b + 1] - P[a + 1], P[b + 2] - P[a + 2]], [P[d] - P[a], P[d + 1] - P[a + 1], P[d + 2] - P[a + 2]]);
    var e = cross(f, N), dir = [pts[3] - pts[0], pts[4] - pts[1], pts[5] - pts[2]];
    var p1 = [pts[0], pts[1], pts[2]], p2 = [pts[3], pts[4], pts[5]];
    if (dot(dir, e) < 0) { var w = p1; p1 = p2; p2 = w; }
    out.push(dot(p1, r), dot(p1, u), dot(p2, r), dot(p2, u));
  }
  return out;
}
// The pixel spans inside segments (nonzero rule): rows[y] = [x0, x1, x0, x1, ...]; xf = {s, ox, oy}.
function spans(segs, xf, W, H) {
  var hits = new Array(H), s = xf.s, ox = xf.ox, oy = xf.oy, rows = new Array(H);
  for (var k = 0; k < segs.length; k += 4) {
    var x1 = ox + segs[k] * s, y1 = oy - segs[k + 1] * s, x2 = ox + segs[k + 2] * s, y2 = oy - segs[k + 3] * s;
    if (y1 === y2) continue;
    var w = y2 > y1 ? 1 : -1, ya = Math.min(y1, y2), yb = Math.max(y1, y2);
    var r0 = Math.max(0, Math.ceil(ya - 0.5)), r1 = Math.min(H - 1, Math.ceil(yb - 0.5) - 1);
    for (var y = r0; y <= r1; y++) {
      var x = x1 + (x2 - x1) * (y + 0.5 - y1) / (y2 - y1);
      (hits[y] || (hits[y] = [])).push([x, w]);
    }
  }
  for (var y = 0; y < H; y++) {
    var h = hits[y];
    if (!h) continue;
    h.sort(function (a, b) { return a[0] - b[0]; });
    var wn = 0, row = [];
    for (var i = 0; i < h.length; i++) {
      var was = wn; wn += h[i][1];
      if (was === 0 && wn !== 0) row.push(h[i][0]);
      else if (was !== 0 && wn === 0) row.push(h[i][0]);
    }
    if (row.length) rows[y] = row;
  }
  return rows;
}
// Is the point (h, v) inside the segments (nonzero)?
function inside(segs, h, v) {
  var wn = 0;
  for (var k = 0; k < segs.length; k += 4) {
    var v1 = segs[k + 1], v2 = segs[k + 3];
    if ((v1 <= v) === (v2 <= v)) continue;
    var x = segs[k] + (segs[k + 2] - segs[k]) * (v - v1) / (v2 - v1);
    if (x > h) wn += v2 > v1 ? 1 : -1;
  }
  return wn !== 0;
}
function segDist(a, b, c, d, e, f, g, h) {
  // segments (a,b)-(c,d) and (e,f)-(g,h): [distance, x1, y1, x2, y2]
  function ps(px, py, x1, y1, x2, y2) {
    var dx = x2 - x1, dy = y2 - y1, l = dx * dx + dy * dy, t = l ? ((px - x1) * dx + (py - y1) * dy) / l : 0;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    var qx = x1 + t * dx, qy = y1 + t * dy;
    return [Math.sqrt((px - qx) * (px - qx) + (py - qy) * (py - qy)), qx, qy];
  }
  var d1 = (c - a) * (f - b) - (d - b) * (e - a), d2 = (c - a) * (h - b) - (d - b) * (g - a);
  var d3 = (g - e) * (b - f) - (h - f) * (a - e), d4 = (g - e) * (d - f) - (h - f) * (c - e);
  if (((d1 > 0) !== (d2 > 0)) && ((d3 > 0) !== (d4 > 0))) {
    var t = d3 / (d3 - d4), x = a + (c - a) * t, y = b + (d - b) * t;
    return [0, x, y, x, y];
  }
  var r = ps(a, b, e, f, g, h), best = [r[0], a, b, r[1], r[2]];
  r = ps(c, d, e, f, g, h); if (r[0] < best[0]) best = [r[0], c, d, r[1], r[2]];
  r = ps(e, f, a, b, c, d); if (r[0] < best[0]) best = [r[0], r[1], r[2], e, f];
  r = ps(g, h, a, b, c, d); if (r[0] < best[0]) best = [r[0], r[1], r[2], g, h];
  return best;
}
// The smallest distance between two sets of segments: [distance, x1, y1, x2, y2] (from the first to the second).
function nearest(A, B) {
  var best = [Infinity, 0, 0, 0, 0];
  for (var i = 0; i < A.length; i += 4) {
    var ax0 = Math.min(A[i], A[i + 2]), ax1 = Math.max(A[i], A[i + 2]);
    var ay0 = Math.min(A[i + 1], A[i + 3]), ay1 = Math.max(A[i + 1], A[i + 3]);
    for (var j = 0; j < B.length; j += 4) {
      var bx0 = Math.min(B[j], B[j + 2]), bx1 = Math.max(B[j], B[j + 2]);
      var by0 = Math.min(B[j + 1], B[j + 3]), by1 = Math.max(B[j + 1], B[j + 3]);
      var gx = Math.max(0, bx0 - ax1, ax0 - bx1), gy = Math.max(0, by0 - ay1, ay0 - by1);
      if (gx * gx + gy * gy >= best[0] * best[0]) continue;
      var r = segDist(A[i], A[i + 1], A[i + 2], A[i + 3], B[j], B[j + 1], B[j + 2], B[j + 3]);
      if (r[0] < best[0]) best = r;
    }
  }
  return best;
}
// The parts of segments with lo <= h <= hi (h: across the screen), cut there.
function clipH(S, lo, hi) {
  var out = [];
  for (var k = 0; k < S.length; k += 4) {
    var a = S[k], b = S[k + 1], c = S[k + 2], d = S[k + 3], t0 = 0, t1 = 1, dh = c - a;
    if (dh === 0) { if (a >= lo && a <= hi) out.push(a, b, c, d); continue; }
    var ta = (lo - a) / dh, tb = (hi - a) / dh;
    t0 = Math.max(t0, Math.min(ta, tb)); t1 = Math.min(t1, Math.max(ta, tb));
    if (t0 > t1) continue;
    out.push(a + dh * t0, b + (d - b) * t0, a + dh * t1, b + (d - b) * t1);
  }
  return out;
}
// A part's gaps to the jigs in a cut across x or y: above it (any jig within its width), left and right of it (any
// jig beyond each side); across z only the smallest.
function gaps(part, jigs, vertical) {
  var h0 = Infinity, h1 = -Infinity, out = [];
  for (var k = 0; k < part.length; k += 2) { h0 = Math.min(h0, part[k]); h1 = Math.max(h1, part[k]); }
  function best(what, lo, hi) {
    var b = [Infinity, 0, 0, 0, 0], who = "";
    jigs.forEach(function (j) { var r = nearest(part, clipH(j.segs, lo, hi)); if (r[0] < b[0]) { b = r; who = j.name; } });
    if (b[0] < Infinity) out.push({what: what, d: b, jig: who});
  }
  if (!vertical) { best("smallest", -Infinity, Infinity); return out; }
  best("above", h0, h1);
  best("left", -Infinity, h0);
  best("right", h1, Infinity);
  return out;
}
var core = {unpack: unpack, frame: frame, slice: slice, spans: spans, inside: inside, nearest: nearest, clipH: clipH,
            gaps: gaps};
if (typeof document === "undefined") { if (typeof module !== "undefined") module.exports = core; return; }

// ------------------------------------------------------------------ the page
var root = document.getElementById("pcbtk-cut"), src = document.getElementById("pcbtk-cut-data");
if (!root || !src) return;
var D = JSON.parse(src.textContent), bodies = unpack(D);
if (!bodies.length) return;
root.hidden = false;
var BOX = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9];
bodies.forEach(function (b) { for (var a = 0; a < 3; a++) { BOX[a] = Math.min(BOX[a], b.box[a]); BOX[a + 3] = Math.max(BOX[a + 3], b.box[a + 3]); } });
var CEN = [(BOX[0] + BOX[3]) / 2, (BOX[1] + BOX[4]) / 2, (BOX[2] + BOX[5]) / 2];
var SIZE = Math.max(BOX[3] - BOX[0], BOX[4] - BOX[1], BOX[5] - BOX[2], 1);
var COL = {holding: [0.30, 0.42, 0.62], placement: [0.72, 0.55, 0.30], nest: [0.72, 0.55, 0.30],
           board: [0.18, 0.42, 0.26], part: [0.24, 0.24, 0.26]};
var FILL = {holding: [201, 205, 211], placement: [222, 210, 186], nest: [222, 210, 186], board: [47, 94, 61], part: [59, 59, 59]};
var show = {holding: true, placement: true, nest: true, board: true, part: true};
var st = {axis: "y", c: 0, flip: false, glass: true, cut3: true, gap: true};
function key(b) { return b.kind === "part" ? "part" : b.role; }
function visible(b) { return show[key(b)] !== false; }
var $ = function (id) { return document.getElementById(id); };
var pos = $("cv-pos"), mm = $("cv-mm"), info = $("cv-info");
function range() { var a = frame(st.axis, false).ax; return [BOX[a] - 0.5, BOX[a + 3] + 0.5]; }
// what the number box shows: x and y as in the PCB editor (its y runs down), z from the parts' board face
function toShown(c) { return st.axis === "y" ? -c : st.axis === "z" ? D.out * (c - D.face_z) : c; }
function fromShown(v) { return st.axis === "y" ? -v : st.axis === "z" ? D.face_z + D.out * v : v; }
function setCut(c, fromRange) {
  var R = range();
  st.c = Math.max(R[0], Math.min(R[1], c));
  if (!fromRange) pos.value = String(Math.round(2000 * (st.c - R[0]) / (R[1] - R[0])));
  mm.value = toShown(st.c).toFixed(2);
  sliced = null; meas = null; info.textContent = "";
  draw2(); draw3();
}
// ------------------------------------------------------------------ the section (2D)
var c2 = $("cv-2d"), g2 = c2.getContext("2d"), xf = null, sliced = null, meas = null, ruler = null, boxes = [];
function slices() {
  if (sliced) return sliced;
  var fr = frame(st.axis, st.flip), c = st.c + 1e-4;
  sliced = bodies.map(function (b) { return {b: b, segs: visible(b) ? slice(b, c, fr) : []}; });
  return sliced;
}
function fit() {
  var S = slices(), h0 = 1e9, h1 = -1e9, v0 = 1e9, v1 = -1e9, W = c2.width, H = c2.height;
  S.forEach(function (x) { for (var k = 0; k < x.segs.length; k += 2) { h0 = Math.min(h0, x.segs[k]); h1 = Math.max(h1, x.segs[k]); v0 = Math.min(v0, x.segs[k + 1]); v1 = Math.max(v1, x.segs[k + 1]); } });
  if (h0 > h1) { h0 = -SIZE / 2; h1 = SIZE / 2; v0 = -SIZE / 4; v1 = SIZE / 4; }
  var pad = 24 * dpr(), s = Math.min((W - 2 * pad) / Math.max(h1 - h0, 1e-3), (H - 2 * pad) / Math.max(v1 - v0, 1e-3));
  xf = {s: s, ox: W / 2 - s * (h0 + h1) / 2, oy: H / 2 + s * (v0 + v1) / 2};
}
function dpr() { return window.devicePixelRatio || 1; }
function size(cv) {
  var w = Math.max(200, Math.round(cv.clientWidth * dpr())), h = Math.max(150, Math.round(cv.clientHeight * dpr()));
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; return true; }
  return false;
}
function draw2() {
  if (size(c2) || !xf) fit();
  var W = c2.width, H = c2.height, S = slices(), img = g2.createImageData(W, H), px = img.data, jig = new Uint8Array(W * H);
  for (var i = 0; i < W * H; i++) { px[4 * i] = 247; px[4 * i + 1] = 247; px[4 * i + 2] = 245; px[4 * i + 3] = 255; }
  var order = ["holding", "placement", "nest", "board", "part"], hatch = Math.max(5, Math.round(6 * dpr()));
  order.forEach(function (k) {
    S.forEach(function (x) {
      if (key(x.b) !== k || !x.segs.length) return;
      var rows = spans(x.segs, xf, W, H), col = FILL[k], isJig = x.b.kind === "jig";
      for (var y = 0; y < H; y++) {
        var row = rows[y];
        if (!row) continue;
        for (var q = 0; q + 1 < row.length; q += 2) {
          var a = Math.max(0, Math.ceil(row[q] - 0.5)), b = Math.min(W - 1, Math.ceil(row[q + 1] - 0.5) - 1);
          for (var X = a; X <= b; X++) {
            var o = y * W + X, cc = col;
            if (isJig) { jig[o] = 1; if ((X + y) % hatch === 0) cc = [col[0] - 70, col[1] - 70, col[2] - 70]; }
            else if (k === "part" && jig[o]) cc = [204, 121, 167];
            px[4 * o] = cc[0]; px[4 * o + 1] = cc[1]; px[4 * o + 2] = cc[2];
          }
        }
      }
    });
  });
  g2.putImageData(img, 0, 0);
  g2.lineWidth = Math.max(1, dpr()); g2.strokeStyle = "rgba(20,20,20,0.85)";
  g2.beginPath();
  S.forEach(function (x) {
    var s = x.segs;
    for (var k = 0; k < s.length; k += 4) {
      g2.moveTo(xf.ox + s[k] * xf.s, xf.oy - s[k + 1] * xf.s); g2.lineTo(xf.ox + s[k + 2] * xf.s, xf.oy - s[k + 3] * xf.s);
    }
  });
  g2.stroke();
  labels(S);
  scalebar(W, H);
  boxes = [];
  if (meas) meas.forEach(function (g) {
    var d = g.d;
    dim(d[1], d[2], d[3], d[4], (g.what === "smallest" ? "" : g.what + " ") + (d[0] <= 0.0005 ? "0 (touching)" : d[0].toFixed(2) + " mm"),
        g.what === "above" || g.what === "smallest" ? "#0b57d0" : "#b06000");
  });
  if (ruler) dim(ruler[0], ruler[1], ruler[2], ruler[3], Math.hypot(ruler[2] - ruler[0], ruler[3] - ruler[1]).toFixed(2) + " mm", "#b3261e");
}
function labels(S) {
  var fs = Math.round(12 * dpr()), used = [];
  g2.font = "600 " + fs + "px sans-serif"; g2.textAlign = "center"; g2.textBaseline = "bottom";
  S.forEach(function (x) {
    if (x.b.kind !== "part" || !x.segs.length) return;
    var h0 = 1e9, h1 = -1e9, v1 = -1e9, s = x.segs;
    for (var k = 0; k < s.length; k += 2) { h0 = Math.min(h0, s[k]); h1 = Math.max(h1, s[k]); v1 = Math.max(v1, s[k + 1]); }
    var X = xf.ox + (h0 + h1) / 2 * xf.s, Y = xf.oy - v1 * xf.s - 4 * dpr(), w = g2.measureText(x.b.ref).width + 6 * dpr();
    for (var tries = 0; tries < 4 && used.some(function (u) { return Math.abs(u[0] - X) < (u[2] + w) / 2 && Math.abs(u[1] - Y) < fs; }); tries++) Y -= fs + 2;
    used.push([X, Y, w]);
    g2.fillStyle = "rgba(255,255,255,0.85)"; g2.fillRect(X - w / 2, Y - fs - 1, w, fs + 2);
    g2.fillStyle = "#111"; g2.fillText(x.b.ref, X, Y);
  });
}
function scalebar(W, H) {
  var want = 110 * dpr() / xf.s, steps = [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100], L = steps[0];
  steps.forEach(function (v) { if (v <= want) L = v; });
  var x0 = 14 * dpr(), y0 = H - 14 * dpr(), x1 = x0 + L * xf.s;
  g2.strokeStyle = "#111"; g2.lineWidth = 2 * dpr(); g2.beginPath(); g2.moveTo(x0, y0); g2.lineTo(x1, y0);
  g2.moveTo(x0, y0 - 5 * dpr()); g2.lineTo(x0, y0 + 1); g2.moveTo(x1, y0 - 5 * dpr()); g2.lineTo(x1, y0 + 1); g2.stroke();
  g2.font = Math.round(11 * dpr()) + "px sans-serif"; g2.fillStyle = "#111"; g2.textAlign = "left"; g2.textBaseline = "bottom";
  g2.fillText(L + " mm", x0, y0 - 6 * dpr());
}
function dim(h1, v1, h2, v2, text, colour) {
  var x1 = xf.ox + h1 * xf.s, y1 = xf.oy - v1 * xf.s, x2 = xf.ox + h2 * xf.s, y2 = xf.oy - v2 * xf.s;
  g2.strokeStyle = colour; g2.fillStyle = colour; g2.lineWidth = 2 * dpr();
  g2.beginPath(); g2.moveTo(x1, y1); g2.lineTo(x2, y2); g2.stroke();
  [[x1, y1], [x2, y2]].forEach(function (p) { g2.beginPath(); g2.arc(p[0], p[1], 3 * dpr(), 0, 7); g2.fill(); });
  var fs = Math.round(13 * dpr());
  g2.font = "700 " + fs + "px sans-serif"; g2.textAlign = "left"; g2.textBaseline = "middle";
  var tx = Math.max(x1, x2) + 8 * dpr(), ty = (y1 + y2) / 2, w = g2.measureText(text).width;
  for (var n = 0; n < 6 && boxes.some(function (b) { return tx < b[0] + b[2] && b[0] < tx + w && Math.abs(ty - b[1]) < fs + 4; }); n++) ty += fs + 6;
  boxes.push([tx, ty, w]);
  g2.fillStyle = "rgba(255,255,255,0.9)"; g2.fillRect(tx - 3, ty - fs / 2 - 2, w + 6, fs + 4);
  g2.fillStyle = colour; g2.fillText(text, tx, ty);
}
function at(e) {
  var r = c2.getBoundingClientRect(), X = (e.clientX - r.left) * dpr(), Y = (e.clientY - r.top) * dpr();
  return [X, Y, (X - xf.ox) / xf.s, (xf.oy - Y) / xf.s];
}
function where(h, v) {
  var fr = frame(st.axis, st.flip), p = [0, 0, 0];
  for (var a = 0; a < 3; a++) p[a] = (a === fr.ax ? st.c : 0) + h * fr.r[a] + v * fr.u[a];
  p[fr.ax] = st.c;
  return "x " + p[0].toFixed(2) + ", y " + (-p[1]).toFixed(2) + " mm, " + (D.out * (p[2] - D.face_z)).toFixed(2) + " mm from the board";
}
function pick(h, v) {
  var S = slices(), hit = null;
  S.forEach(function (x) { if (x.b.kind === "part" && x.segs.length && inside(x.segs, h, v)) hit = x; });
  if (!hit) { meas = null; info.textContent = "Here: " + where(h, v) + "."; draw2(); return; }
  var jigs = [], holding = [];                         // a part is measured against the jig that holds it
  S.forEach(function (x) {
    if (x.b.kind !== "jig" || !x.segs.length) return;
    jigs.push({name: x.b.name, segs: x.segs});
    if (x.b.role === "holding") holding.push(jigs[jigs.length - 1]);
  });
  if (holding.length) jigs = holding;
  var G = gaps(hit.segs, jigs, st.axis !== "z");
  if (!G.length) { meas = null; info.textContent = hit.b.ref + ": no jig in this cut." + nearestText(hit.b.ref); draw2(); return; }
  meas = G;
  info.textContent = hit.b.ref + " in this cut: " + G.map(function (g) {
    var d = g.d[0], v = d <= 0.0005 ? (g.what === "above" ? "the " + g.jig + " rests on it" : "touching the " + g.jig) : d.toFixed(3) + " mm to the " + g.jig;
    return (g.what === "smallest" ? "" : g.what + ": ") + v + " (at " + where(g.d[1], g.d[2]) + ")";
  }).join("; ") + "." + nearestText(hit.b.ref);
  draw2();
}
// V1.2: where a part comes nearest the holding jig anywhere on it (measured in 3D, not only in this cut)
function nearestText(ref) {
  var n = D.fit && D.fit.nearest && D.fit.nearest[ref];
  if (!n) return "";
  function at(p) { return " (at x " + p[0].toFixed(2) + ", y " + p[1].toFixed(2) + " mm, " + p[2].toFixed(2) + " mm from the board)"; }
  var out = " Anywhere on it: ";
  if (n.where === "inside") out += "it reaches " + (-n.min_mm).toFixed(3) + " mm into the holding jig" + at(n.at);
  else if (n.min_mm <= 0.0005) out += "the holding jig touches it " + (n.where === "above" ? "from above" : "at its side") + at(n.at);
  else out += "nearest the holding jig " + (n.where === "above" ? "above it" : "beside it") + ", " + n.min_mm.toFixed(3) + " mm" + at(n.at);
  if (n.beside_mm !== null && n.beside_mm !== undefined && n.where !== "beside")
    out += "; nearest beside it " + n.beside_mm.toFixed(3) + " mm" + at(n.beside_at);
  return out + ".";
}
var drag = null;
c2.addEventListener("pointerdown", function (e) {
  c2.setPointerCapture(e.pointerId);
  var p = at(e);
  drag = {x: p[0], y: p[1], ox: xf.ox, oy: xf.oy, moved: false, ruler: e.shiftKey, h: p[2], v: p[3]};
  if (e.shiftKey) ruler = [p[2], p[3], p[2], p[3]];
});
c2.addEventListener("pointermove", function (e) {
  if (!drag) return;
  var p = at(e);
  if (Math.abs(p[0] - drag.x) + Math.abs(p[1] - drag.y) > 4 * dpr()) drag.moved = true;
  if (drag.ruler) { ruler = [drag.h, drag.v, p[2], p[3]]; info.textContent = "Measured: " + Math.hypot(p[2] - drag.h, p[3] - drag.v).toFixed(3) + " mm."; }
  else { xf.ox = drag.ox + p[0] - drag.x; xf.oy = drag.oy + p[1] - drag.y; }
  draw2();
});
c2.addEventListener("pointerup", function (e) {
  if (drag && !drag.moved && !drag.ruler) { ruler = null; pick(drag.h, drag.v); }
  drag = null;
});
c2.addEventListener("wheel", function (e) {
  e.preventDefault();
  var p = at(e), k = Math.exp(-e.deltaY * 0.0015);
  xf.ox = p[0] - (p[0] - xf.ox) * k; xf.oy = p[1] - (p[1] - xf.oy) * k; xf.s *= k;
  draw2();
}, {passive: false});
// ------------------------------------------------------------------ the 3D view
var c3 = $("cv-3d"), gl = null, prog = null, loc = {}, cam = {yaw: -Math.PI / 2, pitch: 0.45, dist: SIZE * 1.9};
try { gl = c3.getContext("webgl", {antialias: true}) || c3.getContext("experimental-webgl"); } catch (e) { gl = null; }
function shader(type, text) { var s = gl.createShader(type); gl.shaderSource(s, text); gl.compileShader(s); return s; }
if (gl) {
  var vs = "attribute vec3 aP;attribute vec3 aN;attribute float aG;uniform mat4 uM;uniform vec4 uC;" +
    "varying vec3 vN;varying float vS;varying float vG;varying vec3 vW;" +
    "void main(){vN=aN;vG=aG;vW=aP;vS=dot(uC.xyz,aP)-uC.w;gl_Position=uM*vec4(aP,1.0);}";
  // the gap's colour per pixel (V1.2): the bands' colours, magenta inside the jig, grey stripes for room on purpose
  var fs = "#ifdef GL_FRAGMENT_PRECISION_HIGH\nprecision highp float;\n#else\nprecision mediump float;\n#endif\n" +
    "uniform vec3 uK;uniform float uA;uniform vec3 uL;uniform float uMode;uniform float uRoom;uniform int uBn;" +
    "uniform float uB[6];uniform vec3 uBc[7];uniform vec3 uIn;varying vec3 vN;varying float vS;varying float vG;varying vec3 vW;" +
    "vec3 band(float g){vec3 c=uBc[0];for(int i=0;i<6;i++){if(i<uBn&&g>uB[i])c=uBc[i+1];}return c;}" +
    "void main(){if(vS<0.0)discard;float d=abs(dot(normalize(vN),uL));vec3 k=uK;" +
    "if(uMode>0.5&&vG>-5.0){if(uRoom>0.5)k=mod(floor((vW.x+vW.y+vW.z)*1.5),2.0)<1.0?vec3(0.55):vec3(0.8);" +
    "else if(vG<0.0)k=uIn;else k=band(vG);}" +
    "gl_FragColor=vec4(k*(0.34+0.66*d),uA);}";
  prog = gl.createProgram();
  gl.attachShader(prog, shader(gl.VERTEX_SHADER, vs)); gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) gl = null;
}
if (gl) {
  ["aP", "aN", "aG"].forEach(function (n) { loc[n] = gl.getAttribLocation(prog, n); });
  ["uM", "uC", "uK", "uA", "uL", "uMode", "uRoom", "uBn", "uB", "uBc", "uIn"].forEach(function (n) { loc[n] = gl.getUniformLocation(prog, n); });
  bodies.forEach(function (b) {
    var P = b.P, I = b.I, G = b.G, out = new Float32Array(I.length * 7), o = 0;
    for (var t = 0; t < I.length; t += 3) {
      var a = I[t] * 3, q = I[t + 1] * 3, d = I[t + 2] * 3;
      var n = norm(cross([P[q] - P[a], P[q + 1] - P[a + 1], P[q + 2] - P[a + 2]], [P[d] - P[a], P[d + 1] - P[a + 1], P[d + 2] - P[a + 2]]));
      [a, q, d].forEach(function (v) {
        out[o++] = P[v] - CEN[0]; out[o++] = P[v + 1] - CEN[1]; out[o++] = P[v + 2] - CEN[2];
        out[o++] = n[0]; out[o++] = n[1]; out[o++] = n[2];
        out[o++] = G ? gap(G[v / 3]) : -9;
      });
    }
    b.buf = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b.buf); gl.bufferData(gl.ARRAY_BUFFER, out, gl.STATIC_DRAW);
    b.count = I.length;
  });
  var planeBuf = gl.createBuffer();
} else {
  c3.parentNode.querySelector("p").textContent = "This browser shows no 3D here (WebGL is off); the cut on the right works.";
}
function mul(a, b) {
  var o = new Array(16);
  for (var i = 0; i < 4; i++) for (var j = 0; j < 4; j++) { var s = 0; for (var k = 0; k < 4; k++) s += a[k * 4 + j] * b[i * 4 + k]; o[i * 4 + j] = s; }
  return o;
}
function hex(h) { return [parseInt(h.substr(1, 2), 16) / 255, parseInt(h.substr(3, 2), 16) / 255, parseInt(h.substr(5, 2), 16) / 255]; }
function bandUniforms() {
  var F = D.fit; if (!F) return;
  var B = F.bands.slice(0, 6), Bc = [];
  F.colors.slice(0, 7).forEach(function (h) { Bc.push.apply(Bc, hex(h)); });
  while (B.length < 6) B.push(1e9);
  while (Bc.length < 21) Bc.push(0, 0, 0);
  gl.uniform1i(loc.uBn, Math.min(6, F.bands.length)); gl.uniform1fv(loc.uB, new Float32Array(B));
  gl.uniform3fv(loc.uBc, new Float32Array(Bc)); gl.uniform3fv(loc.uIn, hex(F.inside));
}
function draw3() {
  if (!gl) return;
  size(c3);
  var W = c3.width, H = c3.height;
  gl.viewport(0, 0, W, H); gl.clearColor(0.97, 0.97, 0.96, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.enable(gl.DEPTH_TEST); gl.useProgram(prog);
  var cp = Math.cos(cam.pitch), eye = [cam.dist * cp * Math.cos(cam.yaw), cam.dist * cp * Math.sin(cam.yaw), cam.dist * Math.sin(cam.pitch)];
  var z = norm(eye), x = norm(cross([0, 0, 1], z)), y = cross(z, x);
  var V = [x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0, -dot(x, eye), -dot(y, eye), -dot(z, eye), 1];
  var n = cam.dist * 0.02, f = cam.dist * 4, t = 1 / Math.tan(0.6 / 2), asp = W / H;
  var Pm = [t / asp, 0, 0, 0, 0, t, 0, 0, 0, 0, (f + n) / (n - f), -1, 0, 0, 2 * f * n / (n - f), 0];
  gl.uniformMatrix4fv(loc.uM, false, new Float32Array(mul(Pm, V)));
  var L = norm([eye[0] + SIZE * 0.4, eye[1] - SIZE * 0.3, eye[2] + SIZE]);
  gl.uniform3fv(loc.uL, L);
  var fr = frame(st.axis, st.flip), cw = fr.s * (st.c - CEN[fr.ax]);
  var C = st.cut3 ? [fr.f[0], fr.f[1], fr.f[2], cw] : [0, 0, 0, -1];
  gl.enableVertexAttribArray(loc.aP); gl.enableVertexAttribArray(loc.aN); gl.enableVertexAttribArray(loc.aG);
  bandUniforms();
  function body(b, alpha) {
    gl.bindBuffer(gl.ARRAY_BUFFER, b.buf);
    gl.vertexAttribPointer(loc.aP, 3, gl.FLOAT, false, 28, 0); gl.vertexAttribPointer(loc.aN, 3, gl.FLOAT, false, 28, 12);
    gl.vertexAttribPointer(loc.aG, 1, gl.FLOAT, false, 28, 24);
    gl.uniform3fv(loc.uK, COL[key(b)]); gl.uniform1f(loc.uA, alpha); gl.uniform4fv(loc.uC, C);
    gl.uniform1f(loc.uMode, st.gap && b.G ? 1 : 0); gl.uniform1f(loc.uRoom, b.room ? 1 : 0);
    gl.drawArrays(gl.TRIANGLES, 0, b.count);
  }
  gl.disable(gl.BLEND); gl.depthMask(true);
  bodies.forEach(function (b) { if (visible(b) && (b.kind !== "jig" || !st.glass)) body(b, 1); });
  gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
  if (st.glass) bodies.forEach(function (b) { if (visible(b) && b.kind === "jig") body(b, 0.4); });
  // the cutting plane
  var a = fr.ax, i1 = (a + 1) % 3, i2 = (a + 2) % 3, m = 0.04 * SIZE, q = [];
  [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1], [0, 0], [1, 0], [1, 1], [0, 1]].forEach(function (k) {
    var p = [0, 0, 0];
    p[a] = st.c - CEN[a];
    p[i1] = (k[0] ? BOX[i1 + 3] + m : BOX[i1] - m) - CEN[i1];
    p[i2] = (k[1] ? BOX[i2 + 3] + m : BOX[i2] - m) - CEN[i2];
    q.push(p[0], p[1], p[2], fr.f[0], fr.f[1], fr.f[2]);
  });
  gl.bindBuffer(gl.ARRAY_BUFFER, planeBuf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(q), gl.DYNAMIC_DRAW);
  gl.disableVertexAttribArray(loc.aG); gl.vertexAttrib1f(loc.aG, -9);
  gl.vertexAttribPointer(loc.aP, 3, gl.FLOAT, false, 24, 0); gl.vertexAttribPointer(loc.aN, 3, gl.FLOAT, false, 24, 12);
  gl.uniform3fv(loc.uK, [0.95, 0.55, 0.15]); gl.uniform1f(loc.uA, 0.14); gl.uniform4fv(loc.uC, [0, 0, 0, -1]);
  gl.uniform1f(loc.uMode, 0);
  gl.drawArrays(gl.TRIANGLES, 0, 6);
  gl.uniform1f(loc.uA, 0.9); gl.drawArrays(gl.LINE_LOOP, 6, 4);            // and its edge
  gl.depthMask(true);
}
var spin = null;
c3.addEventListener("pointerdown", function (e) { c3.setPointerCapture(e.pointerId); spin = {x: e.clientX, y: e.clientY, yaw: cam.yaw, pitch: cam.pitch}; });
c3.addEventListener("pointermove", function (e) {
  if (!spin) return;
  cam.yaw = spin.yaw - (e.clientX - spin.x) * 0.01;
  cam.pitch = Math.max(-1.5, Math.min(1.5, spin.pitch + (e.clientY - spin.y) * 0.01));
  draw3();
});
c3.addEventListener("pointerup", function () { spin = null; });
c3.addEventListener("wheel", function (e) { e.preventDefault(); cam.dist *= Math.exp(e.deltaY * 0.0015); cam.dist = Math.max(SIZE * 0.05, Math.min(SIZE * 8, cam.dist)); draw3(); }, {passive: false});
// ------------------------------------------------------------------ the controls
Array.prototype.forEach.call(root.querySelectorAll("input[name=cv-axis]"), function (r) {
  r.addEventListener("change", function () {
    if (!r.checked) return;
    st.axis = r.value; var R = range(); xf = null; ruler = null;
    setCut((R[0] + R[1]) / 2, false);
  });
});
pos.addEventListener("input", function () { var R = range(); setCut(R[0] + (R[1] - R[0]) * Number(pos.value) / 2000, true); });
mm.addEventListener("change", function () { var v = Number(mm.value); if (isFinite(v)) setCut(fromShown(v), false); });
$("cv-flip").addEventListener("change", function (e) { st.flip = e.target.checked; sliced = null; xf = null; meas = null; ruler = null; info.textContent = ""; draw2(); draw3(); });
$("cv-glass").addEventListener("change", function (e) { st.glass = e.target.checked; draw3(); });
$("cv-cut3").addEventListener("change", function (e) { st.cut3 = e.target.checked; draw3(); });
if (D.fit && gl && bodies.some(function (b) { return b.G; })) {          // V1.2: the parts coloured by their gap
  var lg = $("cv-legend");
  $("cv-gap").parentNode.hidden = false;
  $("cv-gap").addEventListener("change", function (e) { st.gap = e.target.checked; lg.hidden = !st.gap; draw3(); });
  var sw = function (color, text, hatch) {
    var s = document.createElement("span"); s.style.background = color; if (hatch) s.className = "hatch";
    lg.appendChild(s); lg.appendChild(document.createTextNode(text));
  };
  lg.appendChild(document.createTextNode("Gap to the holding jig, anywhere on the part:"));
  D.fit.labels.forEach(function (t, k) { sw(D.fit.colors[k], t); });
  sw(D.fit.inside, "into the jig"); sw(D.fit.room, "room on purpose", true);
  lg.hidden = false;
}
Array.prototype.forEach.call(root.querySelectorAll("input[data-cv]"), function (cb) {
  cb.addEventListener("change", function () {
    var k = cb.getAttribute("data-cv"); show[k] = cb.checked; if (k === "placement") show.nest = cb.checked;
    sliced = null; meas = null; draw2(); draw3();
  });
});
$("cv-reset").addEventListener("click", function () { cam = {yaw: -Math.PI / 2, pitch: 0.45, dist: SIZE * 1.9}; xf = null; ruler = null; meas = null; draw2(); draw3(); });
if (!bodies.some(function (b) { return b.role === "placement" || b.role === "nest"; })) root.querySelector("input[data-cv=placement]").parentNode.hidden = true;
window.addEventListener("resize", function () { draw2(); draw3(); });
var s0 = D.start || {};
if (s0.axis && s0.axis !== "y") { st.axis = s0.axis; root.querySelector("input[name=cv-axis][value=" + s0.axis + "]").checked = true; }
setCut(s0.at === null || s0.at === undefined ? (range()[0] + range()[1]) / 2 : s0.at, false);
})();
"""
