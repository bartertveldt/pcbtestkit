"""The briefcase latch (1.4.1): a draw latch, like the toggle latch on a flight case, printed in place on the hinged
jig pair. It locks the closed pair with a set clamping force and cannot come apart.

The parts:

* The base, on the jig whose wall is taller at the latch edge: a knuckle carrying the lever's pivot P.
* The lever: two flanges either side of the knuckle, joined by their pivot pin, which is printed with them through
  the knuckle's hole. A plate along the bottom with a finger lip ties them together. The lever lies along the wall
  when closed.
* The bail: a frame hanging on a second pin B through the flanges (printed with the bail, between its two feet).
  Its two arms rise past the pivot and across the seam to a crossbar.
* The catch, on the other jig: a hook whose 90-degree V seat takes the crossbar.

Closing the lever swings B past the line from the seat through P (over centre). The pull of the bail then holds
the lever against the wall: the latch is locked until the lever is pulled out again.

The bail is the spring. The crossbar is a beam between the arms, loaded at its middle by the hook, and it bends by
``stretch_mm`` when the lever is closed. Its span and section are chosen so that this bend gives the clamping
force (``jig.latch_force_n``), and so that the strain stays within the material's limit even at the dead centre
plus the print tolerance. The arms are thin tension links, so the crossbar ends turn almost freely; the small
restraint they add is counted. The crossbar is printed as a bridge, so its bending stresses run along the printed
lines, not across layers.

Printed in place: everything stands on the bed or on a 45-degree slope.

* The lever stands on its lip.
* The bail stands on its two feet. They reach down past pin B to the bed, a narrow foot on 45-degree sides, so
  the bail can still tilt about 30 degrees out to be lifted off.
* The hook hangs from its jig's face on 45-degree flanks.
* Both pins are bridges between their own part's two sides.
* Every hole has a 45-degree roof, and every gap is ``jig.hinge_gap_mm``.

Loaded, each pin rides up into its hole's roof by gap x sqrt(2); the bail's length counts that.

The motion check turns the lever from closed (resting on the wall) to open, with the bail on the hook while it is
taut. It checks every part against both jigs' walls, the knuckle and the hook, and reports the finger force to
close and to open, and the slack that lets the bail off the hook.

Coordinates: u out from the latch edge's face, a along the edge (0 at the latch's middle), and Z up from the base
jig's print bed. The base jig's face at the seam is at Z = ``h_base``; the catch jig spans
Z = h_base + gap .. h_base + gap + h_catch. Meshes are (a, u, Z) tuples, to be placed by the caller.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

SQ2 = math.sqrt(2.0)
Pt = Tuple[float, float]
Mesh = Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]

PIN_D = 3.0          # both pins (printed)
WALL = 1.2           # round a hole
KNUCKLE_W = 8.0      # the base knuckle along the edge
FLANGE_T = 3.0       # a lever flange along the edge
FOOT_T = 2.4         # a bail foot along the edge
ARM_T = 1.0          # a bail arm along the edge, at least two lines: thin, so the crossbar's ends turn freely
ARM_U = 3.0          # a bail arm out from the wall
HOOK_W = 8.0         # the catch along the edge
HOOK_UNDER = 2.0     # the catch's thickness under its V
SEAT_SINK = 0.2      # how far the seated crossbar stays inside the catch jig's far face
LIP = 4.0            # the lever's finger lip, out past the lever
FOOT = 0.6           # the first layers, where gaps on the bed are 0.4 mm wider (elephant's foot)
ALPHA_DEG = 20.0     # how far past the dead centre the closed lever lies
STRETCH = 0.8        # the crossbar's bend when closed (mm)
TOL = 0.25           # print tolerance on the bail's length (mm)
OPEN_DEG = 110.0     # how far the lever opens
B_MAX = 8.0          # the widest crossbar (mm, out from the wall)
HOLD = 0.6           # strain held closed, as a share of the material's (tensile strength / modulus): creep
PEAK = 0.85          # ... passing the dead centre, for a moment
SPAN_MAX = 44.0      # the longest crossbar bridge (mm)


# --------------------------------------------------------------------------------------------------------------- #
# 2D helpers (u, Z)
# --------------------------------------------------------------------------------------------------------------- #
def _circle(c: Pt, r: float, n: int = 32) -> List[Pt]:
    return [(c[0] + r * math.cos(2 * math.pi * k / n), c[1] + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def _rect(u0: float, z0: float, u1: float, z1: float) -> List[Pt]:
    u0, u1 = min(u0, u1), max(u0, u1)
    z0, z1 = min(z0, z1), max(z0, z1)
    return [(u0, z0), (u1, z0), (u1, z1), (u0, z1)]


def _hull(pts: Sequence[Pt]) -> List[Pt]:
    """Convex hull, counter-clockwise (monotone chain)."""
    p = sorted(set((round(x, 9), round(y, 9)) for x, y in pts))
    if len(p) < 3:
        return list(p)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lo: List[Pt] = []
    for q in p:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], q) <= 0:
            lo.pop()
        lo.append(q)
    hi: List[Pt] = []
    for q in reversed(p):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], q) <= 0:
            hi.pop()
        hi.append(q)
    return lo[:-1] + hi[:-1]


def _clip_z(poly: Sequence[Pt], z0: float, z1: float) -> List[Pt]:
    """A convex polygon cut to z0 <= Z <= z1."""
    def cut(pts, keep, level):
        out: List[Pt] = []
        for k in range(len(pts)):
            p, q = pts[k], pts[(k + 1) % len(pts)]
            ip, iq = keep(p), keep(q)
            if ip:
                out.append(p)
            if ip != iq:
                t = (level - p[1]) / (q[1] - p[1])
                out.append((p[0] + t * (q[0] - p[0]), level))
        return out
    pts = cut(list(poly), lambda p: p[1] >= z0, z0)
    return cut(pts, lambda p: p[1] <= z1, z1) if pts else []


def _rot(p: Pt, o: Pt, th: float) -> Pt:
    c, s = math.cos(th), math.sin(th)
    x, y = p[0] - o[0], p[1] - o[1]
    return (o[0] + c * x - s * y, o[1] + s * x + c * y)


def _unit(v: Pt) -> Pt:
    L = math.hypot(v[0], v[1])
    return (v[0] / L, v[1] / L) if L > 1e-12 else (0.0, 1.0)


def _axes(poly: Sequence[Pt]) -> List[Pt]:
    out = []
    for k in range(len(poly)):
        p, q = poly[k], poly[(k + 1) % len(poly)]
        ex, ey = q[0] - p[0], q[1] - p[1]
        L = math.hypot(ex, ey)
        if L > 1e-12:
            out.append((-ey / L, ex / L))
    return out


def _separation(A: Sequence[Pt], B: Sequence[Pt]) -> float:
    """How far apart two convex polygons are along the best separating axis (negative: they overlap that deep)."""
    best = -1e9
    for n in _axes(A) + _axes(B):
        pa = [x * n[0] + y * n[1] for x, y in A]
        pb = [x * n[0] + y * n[1] for x, y in B]
        best = max(best, min(pb) - max(pa), min(pa) - max(pb))
    return best


# --------------------------------------------------------------------------------------------------------------- #
# The spring: the crossbar between the arms, loaded at its middle by the hook
# --------------------------------------------------------------------------------------------------------------- #
def spring(span: float, b: float, h: float, E: float, k_end: float, hook_w: float = HOOK_W) -> Dict[str, float]:
    """The crossbar as a beam of span ``span`` (between the arms' middles), section b x h (h along the pull), loaded
    by a unit force spread over ``hook_w`` at its middle and held at its ends by rotational springs ``k_end``
    (N mm / rad, the arms). Returns the rate k (N/mm), and per newton of load the moment at the middle and at the
    ends (N mm). Over the half span L the simply supported moment is x/2 less the spread load's q (x - (L - c))^2 / 2
    past L - c; the ends' moment m_e makes the ends turn as far as the arms let them."""
    EI = E * b * h ** 3 / 12.0
    L = span / 2.0
    c = min(hook_w, span - 2.0) / 2.0
    q = 1.0 / (2.0 * c)
    th_ss = (L * L / 4.0 - q * c ** 3 / 6.0) / EI                  # integral of M_ss over the half span
    mx_ss = L ** 3 / 6.0 - q * (c ** 4 / 8.0 + (L - c) * c ** 3 / 6.0)   # integral of M_ss x over the half span
    m_e = th_ss / (1.0 / k_end + L / EI) if k_end > 0 else 0.0
    defl = (mx_ss - m_e * L * L / 2.0) / EI
    return {"k": 1.0 / defl, "m_mid": L / 2.0 - q * c * c / 2.0 - m_e, "m_end": m_e}


def _strain(m: float, b: float, h: float, E: float) -> float:
    return abs(m) * (h / 2.0) / (E * b * h ** 3 / 12.0)


def section(span: float, b: float, h: float, cases: Sequence[Tuple[float, float]], E: float, il: float,
            arm_len: float, arm_t: float) -> Dict[str, Any]:
    """A crossbar span x b x h: its rate, and its strains (crossbar, arms) and their worst share of the limit over
    the cases (bend, strain allowed)."""
    I_arm = ARM_U * arm_t ** 3 / 12.0
    k_end = 4.0 * E * I_arm / arm_len
    s = spring(span, b, h, E, k_end)
    ratio, strains = 0.0, []
    for bend, eps in cases:
        f_w = s["k"] * bend
        e_bar = max(_strain(s["m_mid"] * f_w, b, h, E), _strain(s["m_end"] * f_w, b, h, E))
        e_arm = s["m_end"] * f_w * (arm_t / 2.0) / (E * I_arm)
        strains.append((e_bar, e_arm))
        ratio = max(ratio, e_bar / eps, e_arm / (eps * il))
    return {"span": span, "b": b, "h": h, "k": s["k"], "ratio": ratio, "strains": strains, "k_end": k_end,
            "m_mid": s["m_mid"], "m_end": s["m_end"]}


def size_spring(force: float, stretch: float, cases: Sequence[Tuple[float, float]], E: float, il: float,
                arm_len: float, arm_t: float, span_min: float, line: float, layer: float
                ) -> Optional[Dict[str, float]]:
    """The shortest crossbar that holds ``force`` at ``stretch`` and whose strain stays within the limit of each
    case (bend, strain allowed): along the printed lines in the crossbar, ``il`` times that across the layers in the
    arms, which stand upright. Among the sections of that span, the one with the most margin."""
    k_end = 4.0 * E * ARM_U * arm_t ** 3 / 12.0 / arm_len
    span = math.ceil(span_min)
    while span <= SPAN_MAX:
        best = None
        n_lay = max(4, int(math.ceil(1.6 / layer)))
        while n_lay * layer <= 6.0:
            h = n_lay * layer
            n_lay += 1
            lo, hi = 2.0 * line, B_MAX
            if spring(span, hi, h, E, k_end)["k"] * stretch < force:
                continue
            if spring(span, lo, h, E, k_end)["k"] * stretch > force:
                continue
            for _ in range(40):
                mid = (lo + hi) / 2.0
                if spring(span, mid, h, E, k_end)["k"] * stretch < force:
                    lo = mid
                else:
                    hi = mid
            sec = section(float(span), round(math.ceil(hi / 0.05) * 0.05, 2), round(h, 3), cases, E, il, arm_len,
                          arm_t)
            if sec["ratio"] <= 1.0 and (best is None or sec["ratio"] < best["ratio"]):
                best = sec
        if best:
            return best
        span += 1
    return None


# --------------------------------------------------------------------------------------------------------------- #
# The design
# --------------------------------------------------------------------------------------------------------------- #
def design(h_base: float, h_catch: float, gap_e: float, mat: Dict[str, Any], force: float = 15.0, g: float = 0.3,
           line: float = 0.45, layer: float = 0.2, tol: float = TOL) -> Dict[str, Any]:
    """The draw latch for a base wall ``h_base`` and a catch wall ``h_catch`` tall (mm) at the latch, ``gap_e``
    between the two jigs there when closed, printed in ``mat`` (a material record). Returns {"ok", "why", ...} with
    the geometry, the spring, the forces and the checks."""
    E = float(mat.get("modulus_mpa") or 2100.0)
    ts = float(mat.get("tensile_mpa") or 0.024 * E)
    il = float(mat.get("interlayer_ratio") or 0.6)
    eps = HOLD * ts / E                  # bending strain allowed held closed, along the printed lines
    eps_pk = PEAK * ts / E               # ... passing the dead centre
    rp = PIN_D / 2.0
    hole = rp + g
    rk = hole * SQ2 + 1.6                # the base knuckle round its hole (45-degree roof, 1.6 mm wall)
    ring = hole + WALL                   # the lever round pin B, sideways
    rho_p = rp + 1.4                     # the lever round its pin P
    play = g * SQ2                       # a loaded pin rides this far up into its hole's 45-degree roof
    uB = g + ring
    zB = hole + 2.6
    a_fl0 = KNUCKLE_W / 2.0 + g
    a_fl1 = a_fl0 + FLANGE_T
    a_ft0 = a_fl1 + g
    a_ft1 = a_ft0 + FOOT_T
    arm_t = max(ARM_T, 2.0 * line)
    out: Dict[str, Any] = {"ok": False, "why": "", "h_base_mm": round(h_base, 2), "h_catch_mm": round(h_catch, 2),
                           "seam_gap_mm": round(gap_e, 2), "material": mat.get("name", mat.get("id", "?")),
                           "force_n": force, "gap_mm": g}
    zs = h_base + gap_e                  # the catch jig's face at the seam
    zt = zs + h_catch                    # ... and its far face (its print bed): the seat is there
    b, h = 3.0, 2.4
    sp: Optional[Dict[str, Any]] = None
    geo: Dict[str, Any] = {}
    for it in range(7):
        uC = b / 2.0 + 0.6
        z_apex = zt - SEAT_SINK - h - b / 2.0
        zC = z_apex + b / 2.0 + h / 2.0
        if z_apex - HOOK_UNDER < zs + 0.5:
            out["why"] = ("the catch's wall is %.1f mm tall at the latch; the catch and the crossbar need %.1f mm"
                          % (h_catch, zt - (z_apex - HOOK_UNDER) + 0.5))
            return out
        B, C = (uB, zB), (uC, zC)
        Lbc = math.hypot(C[0] - B[0], C[1] - B[1])
        al = math.radians(ALPHA_DEG)
        r = 6.0
        P = (0.0, 0.0)
        need = rk * SQ2 + 2 * rp + 2 * play + 0.4      # the knuckle's 45-degree underside clears pin B
        while r < 30.0:
            D = -r * math.cos(al) + math.sqrt(max(0.0, Lbc * Lbc - (r * math.sin(al)) ** 2))
            beta = math.asin(r * math.sin(al) / Lbc)
            d = _rot(_unit((B[0] - C[0], B[1] - C[1])), (0.0, 0.0), beta)
            P = (C[0] + D * d[0], C[1] + D * d[1])
            if (P[1] - B[1]) - (P[0] - B[0]) >= need:
                break
            r += 0.25
        if P[1] + rk > h_base - 0.5:
            out["why"] = ("the base wall is %.1f mm tall at the latch; the lever and its knuckle need %.1f mm"
                          % (h_base, P[1] + rk + 0.5))
            return out
        oc = D + r - Lbc                                  # how much further the dead centre stretches the bail
        span_min = max(2.0 * (a_ft0 + FOOT_T / 2.0), HOOK_W + 2.0 + arm_t)
        arm_len = math.hypot(zC - zB, math.hypot(uC - uB, 8.0))
        cases = [(STRETCH + tol, eps), (STRETCH + oc + tol, eps_pk)]
        if it == 6:                                       # not settled: keep this geometry's own crossbar
            assert sp is not None
            sp = section(sp["span"], b, h, cases, E, il, arm_len, arm_t)
            if sp["ratio"] > 1.0:
                out["why"] = "the crossbar's size and the latch's geometry do not settle"
                return out
            geo = {"B": B, "C": C, "P": P, "r": r, "oc": oc, "z_apex": z_apex}
            break
        sp = size_spring(force, STRETCH, cases, E, il, arm_len, arm_t, span_min, line, layer)
        if sp is None:
            out["why"] = ("no crossbar up to %.0f mm long gives %.0f N with %s's strain limit (%.2f %%)"
                          % (SPAN_MAX, force, out["material"], 100 * eps))
            return out
        geo = {"B": B, "C": C, "P": P, "r": r, "oc": oc, "z_apex": z_apex}
        if abs(sp["b"] - b) < 0.05 and abs(sp["h"] - h) < 0.05:
            break
        b, h = sp["b"], sp["h"]
    assert sp is not None
    B, C, P, r = geo["B"], geo["C"], geo["P"], geo["r"]
    span = sp["span"]
    out.update(ok=True, B=B, C=C, P=P, r_mm=round(r, 2), alpha_deg=ALPHA_DEG, rk=rk, ring=ring, rho_p=rho_p,
               hole=hole, pin_r=rp, play=play, b=sp["b"], h=sp["h"], span=span, a_fl0=a_fl0, a_fl1=a_fl1,
               a_ft0=a_ft0, a_ft1=a_ft1, h_base=h_base, z_seam=zs, z_apex=geo["z_apex"], z_top=zt, k=sp["k"],
               spring=sp, eps_allow=eps, eps_peak=eps_pk, interlayer=il, arm_t=arm_t, land=max(1.2, 3.0 * line))
    out["width_mm"] = round(span + arm_t, 1)
    _kinematics(out)
    out["checks"] = check(out)
    out["ok"] = not out["checks"]["problems"]
    if not out["ok"]:
        out["why"] = "; ".join(out["checks"]["problems"])
    return out


MAT_FIELDS = ("name", "modulus_mpa", "tensile_mpa", "interlayer_ratio")
_CACHE: Dict[Tuple[Any, ...], Dict[str, Any]] = {}


def design_cached(h_base: float, h_catch: float, gap_e: float, mat: Dict[str, Any], force: float = 15.0,
                  g: float = 0.3, line: float = 0.45, layer: float = 0.2) -> Dict[str, Any]:
    """:func:`design`, remembered: the plan designs each latch, the files build its meshes from the same numbers."""
    key = (round(h_base, 4), round(h_catch, 4), round(gap_e, 4), tuple(mat.get(k) for k in MAT_FIELDS),
           round(force, 4), round(g, 4), round(line, 4), round(layer, 4))
    d = _CACHE.get(key)
    if d is None:
        if len(_CACHE) > 64:
            _CACHE.clear()
        d = _CACHE[key] = design(h_base, h_catch, gap_e, mat, force, g, line, layer)
    return d


def _lever_pose(d: Dict[str, Any], th: float) -> Tuple[Pt, Pt]:
    """(P, B's hole) with the lever turned th (radians, + opens) and loaded: the lever rides up by the pin's play
    toward the seat."""
    P, B, C = d["P"], d["B"], d["C"]
    up = _unit((C[0] - P[0], C[1] - P[1]))
    Pe = (P[0] + d["play"] * up[0], P[1] + d["play"] * up[1])
    Bh = _rot((B[0] + d["play"] * up[0], B[1] + d["play"] * up[1]), Pe, th)
    return Pe, Bh


def _lever_point(d: Dict[str, Any], p: Pt, th: float) -> Pt:
    """A point of the lever (as printed) with the lever loaded and turned th."""
    Pe, _ = _lever_pose(d, 0.0)
    q = _rot(p, d["P"], th)
    return (q[0] + Pe[0] - d["P"][0], q[1] + Pe[1] - d["P"][1])


def _bail_pin(d: Dict[str, Any], Bh: Pt) -> Pt:
    C = d["C"]
    up = _unit((C[0] - Bh[0], C[1] - Bh[1]))
    return (Bh[0] + d["play"] * up[0], Bh[1] + d["play"] * up[1])


def _closed_angle(d: Dict[str, Any]) -> float:
    """The angle (<= 0) at which the closed lever rests on the wall (printed g away from it)."""
    lo, hi = -0.3, 0.0
    for _ in range(50):
        mid = (lo + hi) / 2.0
        u_min = min(_lever_point(d, p, mid)[0] for piece in lever_pieces(d) for p in piece)
        if u_min < 0.0:
            lo = mid
        else:
            hi = mid
    return hi


def _kinematics(d: Dict[str, Any]) -> None:
    """The bail's length, and along the lever's swing the stretch, the force and the finger force on the lip."""
    C = d["C"]
    th_c = _closed_angle(d)
    Pe, Bh = _lever_pose(d, th_c)
    Bb = _bail_pin(d, Bh)
    Lb = math.hypot(C[0] - Bb[0], C[1] - Bb[1]) - STRETCH       # the bail as printed: pin centre to crossbar centre
    d["bail_len"] = Lb
    d["closed_deg"] = math.degrees(th_c)
    lip = (d["B"][0] + d["ring"] + LIP, 0.0)
    rows = []
    th = th_c
    while th <= math.radians(OPEN_DEG) + 1e-9:
        Pe, Bh = _lever_pose(d, th)
        Bb = _bail_pin(d, Bh)
        dist = math.hypot(C[0] - Bb[0], C[1] - Bb[1])
        st = dist - Lb
        f = d["k"] * max(0.0, st)
        dirv = _unit((C[0] - Bb[0], C[1] - Bb[1]))
        tau = (Bb[0] - Pe[0]) * dirv[1] * f - (Bb[1] - Pe[1]) * dirv[0] * f     # + turns the lever open
        lip_r = math.hypot(lip[0] - d["P"][0], lip[1] - d["P"][1])
        rows.append({"deg": math.degrees(th), "stretch": st, "force": f, "torque": tau, "lip_r": lip_r})
        th += math.radians(0.5)
    d["swing"] = rows
    dc = max(rows, key=lambda x: x["stretch"])
    d["dead_centre_deg"] = dc["deg"]
    d["stretch_closed"] = rows[0]["stretch"]
    d["stretch_dead"] = dc["stretch"]
    d["force_closed"] = rows[0]["force"]
    d["force_band"] = (d["k"] * max(0.0, rows[0]["stretch"] - TOL), d["k"] * (rows[0]["stretch"] + TOL))
    d["open_lip_n"] = max(max(0.0, -x["torque"]) / x["lip_r"] for x in rows if x["deg"] <= dc["deg"])
    d["close_lip_n"] = max([max(0.0, x["torque"]) / x["lip_r"] for x in rows if x["deg"] >= dc["deg"]] or [0.0])
    d["slack_open"] = -rows[-1]["stretch"]


# --------------------------------------------------------------------------------------------------------------- #
# The parts' cross-sections (u, Z), as printed
# --------------------------------------------------------------------------------------------------------------- #
def knuckle_pieces(d: Dict[str, Any]) -> List[List[Pt]]:
    """The base knuckle round P: its disc, a web into the wall and a 45-degree underside down to the wall."""
    (uP, zP), rk = d["P"], d["rk"]
    low = zP - rk * SQ2
    return [_circle((uP, zP), rk, 48), [(-1.0, low - uP - 1.0), (uP, low), (uP, zP + rk), (-1.0, zP + rk)],
            [(uP, zP), (uP + rk / SQ2, zP - rk / SQ2), (uP, low)]]


def lever_pieces(d: Dict[str, Any], center: bool = False) -> List[List[Pt]]:
    """A lever flange (or, ``center``, the plate between the flanges with the finger lip), as printed."""
    (uB, zB), (uP, zP), g = d["B"], d["P"], d["gap_mm"]
    out_b = uB + d["ring"]
    if center:
        top = zB - d["hole"] - g
        return [_rect(g + 0.4, 0.0, out_b + LIP, top)]
    return [_rect(g + 0.4, 0.0, out_b, FOOT), _rect(g, FOOT, out_b, zB),
            _hull(_circle((uB, zB), d["ring"], 24) + _circle((uP, zP), d["rho_p"], 24))]


def foot_pieces(d: Dict[str, Any]) -> List[List[Pt]]:
    """A bail foot: round pin B, and down to the bed on a narrow foot with 45-degree sides."""
    (uB, zB) = d["B"]
    rf = d["pin_r"] + WALL
    return [_hull(_circle((uB, zB), rf, 24) + [(uB - 0.75, 0.0), (uB + 0.75, 0.0)])]


def crossbar_print(d: Dict[str, Any]) -> Pt:
    """The crossbar's middle as printed (unstretched): the bail's length from pin B toward the seat."""
    (uB, zB), C = d["B"], d["C"]
    v = _unit((C[0] - uB, C[1] - zB))
    return (uB + d["bail_len"] * v[0], zB + d["bail_len"] * v[1])


def hook_pieces(d: Dict[str, Any]) -> List[List[Pt]]:
    """The catch, at the catch jig's far face: a block on its wall with a 90-degree V for the crossbar. The V's
    inner flank grows out of the wall at 45 degrees; its outer flank is the inside of a lip that reaches the far face,
    so the lip stands on the catch jig's print bed (the catch jig prints far face down) on a land three lines wide."""
    uC = d["C"][0]
    za, zt = d["z_apex"], d["z_top"]
    zb = za - HOOK_UNDER
    u_in = uC + (zt - za)
    u_tip = u_in + d["land"]
    return [[(-1.0, zb), (uC, zb), (uC, za), (0.0, za + uC), (-1.0, za + uC)],
            [(uC, zb), (u_tip, zb), (u_tip, zt), (u_in, zt), (uC, za)]]


def _bail_polys(d: Dict[str, Any], Bb: Pt, ang: float) -> Dict[str, List[List[Pt]]]:
    """The bail's cross-sections with its pin at Bb, turned ``ang`` from as printed."""
    B = d["B"]
    cp = crossbar_print(d)
    b, h = d["b"], d["h"]

    def mv(poly):
        return [(q[0] + Bb[0] - B[0], q[1] + Bb[1] - B[1]) for q in (_rot(p, B, ang) for p in poly)]
    arm = _hull([(B[0] - ARM_U / 2, B[1]), (B[0] + ARM_U / 2, B[1]), (cp[0] - ARM_U / 2, cp[1]),
                 (cp[0] + ARM_U / 2, cp[1])])
    return {"foot": [mv(p) for p in foot_pieces(d)], "arm": [mv(arm)],
            "crossbar": [mv(_rect(cp[0] - b / 2, cp[1] - h / 2, cp[0] + b / 2, cp[1] + h / 2))],
            "pin": [mv(_circle(B, d["pin_r"], 24))]}


# --------------------------------------------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------------------------------------------- #
def printed_gaps(d: Dict[str, Any]) -> List[Tuple[str, str, float]]:
    """The gaps between the base's separate parts as printed (lever closed, bail upright and unstretched), where
    their stretches along the edge overlap: [(part, part, gap mm)]."""
    wall = [_rect(-50.0, 0.0, 0.0, d["h_base_mm"])]
    knuckle = knuckle_pieces(d)
    flange = lever_pieces(d)
    plate = lever_pieces(d, center=True)
    bp = _bail_polys(d, d["B"], 0.0)
    pairs = [("lever", flange, "wall", wall), ("lever plate", plate, "wall", wall),
             ("lever plate", plate, "knuckle", knuckle), ("bail pin", bp["pin"], "knuckle", knuckle),
             ("bail pin", bp["pin"], "lever plate", plate), ("bail foot", bp["foot"], "wall", wall),
             ("bail arm", bp["arm"], "wall", wall)]
    pairs += [("crossbar", bp["crossbar"], n, x) for n, x in (("wall", wall), ("knuckle", knuckle),
                                                                ("lever", flange), ("lever plate", plate))]
    out = []
    for n1, A, n2, B in pairs:
        out.append((n1, n2, min(_separation(p, q) for p in A for q in B)))
    return out


def _inside(p: Pt, poly: Sequence[Pt]) -> bool:
    poly = _hull(poly)
    for k in range(len(poly)):
        a, b = poly[k], poly[(k + 1) % len(poly)]
        if (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) < -1e-9:
            return False
    return True


def overhangs(d: Dict[str, Any]) -> List[Tuple[str, float, float]]:
    """The faces that would print over nothing: [(part, u, Z of the face's middle)]. Every downward face of a part's
    cross-section must stand on the bed (or the first layers' step), slope at 45 degrees or steeper, or lie inside
    another piece of the same part; the pins and the crossbar are bridges. The catch is looked at as its jig prints,
    far face down."""
    zt = d["z_top"]
    parts = {"knuckle": knuckle_pieces(d), "lever": lever_pieces(d) + lever_pieces(d, center=True),
             "bail foot": foot_pieces(d),
             "catch": [[(u, zt - z) for u, z in _hull(p)] for p in hook_pieces(d)]}
    bad = []
    for name, pieces in parts.items():
        for i, poly in enumerate(pieces):
            poly = _hull(poly)
            for k in range(len(poly)):
                a, b = poly[k], poly[(k + 1) % len(poly)]
                L = math.hypot(b[0] - a[0], b[1] - a[1])
                if L < 1e-6:
                    continue
                n = ((b[1] - a[1]) / L, -(b[0] - a[0]) / L)          # outward (counter-clockwise polygon)
                if n[1] > -0.01 or -n[1] <= math.cos(math.radians(45.0)) + 1e-6:
                    continue
                m = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
                if m[1] <= FOOT + 0.01:
                    continue
                q = (m[0] + 0.002 * n[0], m[1] + 0.002 * n[1])
                if any(_inside(q, other) for j, other in enumerate(pieces) if j != i):
                    continue
                if name in ("knuckle", "catch") and m[0] < 0.0:
                    continue                                          # inside the jig's wall
                bad.append((name, round(m[0], 2), round(m[1], 2)))
    return bad


def check(d: Dict[str, Any]) -> Dict[str, Any]:
    """Printability, strength and the swing: {"problems": [...], "min_clearance_mm", ...}."""
    probs: List[str] = []
    tight = ["%s and %s %.2f mm" % (a, b, g) for a, b, g in printed_gaps(d) if g < d["gap_mm"] - 0.01]
    if tight:
        probs.append("printed closer than the %.2f mm gap: %s" % (d["gap_mm"], ", ".join(tight)))
    over = overhangs(d)
    if over:
        probs.append("overhangs that print over nothing: " + ", ".join("%s at u %.1f Z %.1f" % o for o in over[:4]))
    sp = d["spring"]
    if d["force_closed"] < 0.6 * d["force_n"]:
        probs.append("the closed latch clamps %.1f N, under the %.0f N asked" % (d["force_closed"], d["force_n"]))
    if d["slack_open"] < d["b"] / 2.0 + 0.5:
        probs.append("open, the bail has %.1f mm of slack, too little to lift it off the hook" % d["slack_open"])
    if d["stretch_closed"] <= 0:
        probs.append("closed, the bail is slack")
    if d["dead_centre_deg"] <= d["closed_deg"] + 0.4:
        probs.append("the closed lever is not past the dead centre")
    # the bail as printed: arms within 45 degrees of upright (with their spread along the edge)
    cp = crossbar_print(d)
    dz = cp[1] - d["B"][1]
    spread = math.hypot(cp[0] - d["B"][0], d["span"] / 2.0 - (d["a_ft0"] + FOOT_T / 2.0))
    if spread > dz:
        probs.append("the bail's arms lean more than 45 degrees as printed")
    # the swing: lever and bail against the walls, the knuckle and the hook, while the bail is taut
    walls = {"base wall": _rect(-50.0, 0.0, 0.0, d["h_base_mm"]),
             "catch wall": _rect(-50.0, d["z_seam"], 0.0, d["z_top"])}
    knuckle = knuckle_pieces(d)
    hook = hook_pieces(d)
    worst = 1e9
    hits: List[str] = []
    th_c = math.radians(d["closed_deg"])
    for row in d["swing"][::2]:
        th = math.radians(row["deg"])
        Pe, Bh = _lever_pose(d, th)

        def lv(poly):
            return [_lever_point(d, p, th) for p in poly]
        flange = [lv(p) for p in lever_pieces(d)]
        plate = [lv(p) for p in lever_pieces(d, center=True)]
        checks = [("lever", flange, list(walls.items())),
                  ("lever plate", plate, list(walls.items()) + [("knuckle", k) for k in knuckle])]
        if row["stretch"] >= -0.5:
            Bb = _bail_pin(d, Bh)
            a0 = math.atan2(crossbar_print(d)[1] - d["B"][1], crossbar_print(d)[0] - d["B"][0])
            a1 = math.atan2(d["C"][1] - Bb[1], d["C"][0] - Bb[0])
            bp = _bail_polys(d, Bb, a1 - a0)
            checks += [("bail arm", bp["arm"], list(walls.items())),
                       ("bail foot", bp["foot"], list(walls.items())),
                       ("bail pin", bp["pin"], [("knuckle", k) for k in knuckle]),
                       ("crossbar", bp["crossbar"], [("catch wall", walls["catch wall"])] +
                        [("knuckle", k) for k in knuckle])]
        for name, movers, fixed in checks:
            for m in movers:
                for fname, f in fixed:
                    s = _separation(m, f)
                    if name == "lever" and fname == "base wall" and abs(th - th_c) < 1e-9:
                        continue                        # the stop
                    worst = min(worst, s)
                    if s < 0.05:
                        hits.append("%s on the %s at %.0f deg" % (name, fname, row["deg"]))
    if hits:
        probs.append("the swing hits: " + ", ".join(sorted(set(hits))[:4]))
    # the bail tilts out to come off the hook: its foot clears the wall
    tilt = 0.0
    while tilt < 40.0:
        bp = _bail_polys(d, d["B"], -math.radians(tilt + 1.0))
        if any(_separation(p, walls["base wall"]) < 0.05 for p in bp["foot"] + bp["arm"]):
            break
        tilt += 1.0
    need_tilt = math.degrees(math.atan2(d["b"] + 1.0, d["bail_len"]))
    if tilt < need_tilt + 3.0:
        probs.append("the bail tilts out only %.0f degrees before its foot meets the wall" % tilt)
    return {"problems": probs, "min_clearance_mm": round(worst, 2), "bail_tilt_deg": tilt,
            "strain_ratio": round(sp["ratio"], 2)}


# --------------------------------------------------------------------------------------------------------------- #
# Meshes, local (a, u, Z)
# --------------------------------------------------------------------------------------------------------------- #
def _orient(verts, faces) -> Mesh:
    vol = 0.0
    for a, b, c in faces:
        A, B, C = verts[a], verts[b], verts[c]
        vol += A[0] * (B[1] * C[2] - B[2] * C[1]) - A[1] * (B[0] * C[2] - B[2] * C[0]) + A[2] * (B[0] * C[1] - B[1] * C[0])
    return (verts, [(a, c, b) for a, b, c in faces] if vol < 0 else list(faces))


def extrude(poly: Sequence[Pt], a0: float, a1: float) -> Mesh:
    """A convex (u, Z) polygon from a0 to a1 along the edge."""
    poly = _hull(poly)
    n = len(poly)
    verts = [(a0, u, z) for u, z in poly] + [(a1, u, z) for u, z in poly]
    faces: List[Tuple[int, int, int]] = []
    for k in range(1, n - 1):
        faces.append((0, k + 1, k))
        faces.append((n, n + k, n + k + 1))
    for k in range(n):
        k1 = (k + 1) % n
        faces += [(k, k1, n + k1), (k, n + k1, n + k)]
    return _orient(verts, faces)


def _bar(p0: Tuple[float, float, float], p1: Tuple[float, float, float], ha: float, hu: float) -> Mesh:
    """A bar from p0 to p1 ((a, u, Z), p1 higher) with level cross-sections 2ha x 2hu."""
    verts = []
    for a, u, z in (p0, p1):
        verts += [(a - ha, u - hu, z), (a + ha, u - hu, z), (a + ha, u + hu, z), (a - ha, u + hu, z)]
    f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7),
         (2, 7, 6), (3, 0, 4), (3, 4, 7)]
    return _orient(verts, f)


def _mirror(m: Mesh) -> Mesh:
    v, f = m
    return _orient([(-a, u, z) for a, u, z in v], f)


def meshes(d: Dict[str, Any]) -> Dict[str, List[Mesh]]:
    """{"knuckle", "lever", "bail": on the base jig; "catch": on the catch jig}: the latch's meshes as printed (the
    lever closed, the bail upright and unstretched), in local (a, u, Z)."""
    from .hinge import _stadium, cylinder, star_prism
    (uP, zP), (uB, zB) = d["P"], d["B"]
    kw = KNUCKLE_W / 2.0
    # the base knuckle with its hole for pin P (0.2 mm more room under the printed pin, a 45-degree roof)
    knuckle, _w = star_prism(-kw, kw, (uP, zP), knuckle_pieces(d), _stadium(uP, zP - 0.2, zP, d["hole"], roof=True),
                             "x")
    # the lever: two flanges with pin B's hole, pin P printed between them, the plate and its lip at the bottom
    lever: List[Mesh] = []
    fl = lever_pieces(d)
    for sgn in (1, -1):
        lo, hi = sorted((sgn * d["a_fl0"], sgn * d["a_fl1"]))
        m, _w = star_prism(lo, hi, (uB, zB), [fl[1], fl[2], _circle((uB, zB), d["ring"], 48)],
                           _stadium(uB, zB - 0.2, zB, d["hole"], roof=True), "x")
        lever += [m, extrude(fl[0], lo, hi)]
    lever.append(cylinder(-d["a_fl1"] + 0.6, d["a_fl1"] - 0.6, uP, zP, d["pin_r"], "x", n=32))
    lever.append(extrude(lever_pieces(d, center=True)[0], -d["a_fl1"], d["a_fl1"]))
    # the bail: feet on pin B (printed with it), arms spreading to the crossbar, which is printed as a bridge
    bail: List[Mesh] = []
    cp = crossbar_print(d)
    half = d["span"] / 2.0
    ft = foot_pieces(d)[0]
    for sgn in (1, -1):
        ms = [extrude(_clip_z(ft, FOOT, 1e9), d["a_ft0"], d["a_ft1"]),
              extrude(_clip_z(ft, 0.0, FOOT + 0.05), d["a_ft0"] + 0.4, d["a_ft1"]),
              _bar((d["a_ft0"] + FOOT_T / 2.0, uB, zB), (half, cp[0], cp[1] + d["h"] / 2.0), d["arm_t"] / 2.0,
                   ARM_U / 2.0)]
        bail += ms if sgn > 0 else [_mirror(x) for x in ms]
    bail.append(cylinder(-d["a_ft1"] + 0.6, d["a_ft1"] - 0.6, uB, zB, d["pin_r"], "x", n=32))
    bail.append(extrude(_rect(cp[0] - d["b"] / 2, cp[1] - d["h"] / 2, cp[0] + d["b"] / 2, cp[1] + d["h"] / 2),
                        -half - d["arm_t"] / 2.0, half + d["arm_t"] / 2.0))
    catch = [extrude(p, -HOOK_W / 2.0, HOOK_W / 2.0) for p in hook_pieces(d)]
    return {"knuckle": [knuckle], "lever": lever, "bail": bail, "catch": catch}


def extent(d: Dict[str, Any]) -> Dict[str, float]:
    """How far the latch stands out from each jig's wall (mm), as printed, and how far its lever and bail rise above
    the lever jig's top (``above_mm``: the bail reaches over the other jig when closed, so the print is that much
    taller than the jig)."""
    cp = crossbar_print(d)
    ms = meshes(d)
    z_hi = max(v[2] for key in ("knuckle", "lever", "bail") for m in ms[key] for v in m[0])
    base_u = max(d["B"][0] + d["ring"] + LIP, d["P"][0] + d["rk"], cp[0] + d["b"] / 2.0,
                 d["B"][0] + d["pin_r"] + WALL)
    hook = hook_pieces(d)
    return {"base_mm": round(base_u, 2), "catch_mm": round(max(p[0] for poly in hook for p in poly), 2),
            "width_mm": d["width_mm"], "above_mm": round(max(0.0, z_hi - d["h_base"]), 2)}


def summary(d: Dict[str, Any]) -> Dict[str, Any]:
    """What the plan, the report and the guide show."""
    if not d.get("ok"):
        return {"ok": False, "why": d.get("why", "")}
    sp = d["spring"]
    return {"ok": True, "clamp_n": round(d["force_closed"], 1),
            "clamp_band_n": [round(d["force_band"][0], 1), round(d["force_band"][1], 1)],
            "stretch_mm": round(d["stretch_closed"], 2), "dead_centre_stretch_mm": round(d["stretch_dead"], 2),
            "past_dead_centre_deg": round(d["dead_centre_deg"] - d["closed_deg"], 1),
            "open_lip_n": round(d["open_lip_n"], 1), "close_lip_n": round(d["close_lip_n"], 1),
            "slack_open_mm": round(d["slack_open"], 1), "crossbar_mm": [d["span"], d["b"], d["h"]],
            "rate_n_mm": round(d["k"], 1), "strain_pct": round(100 * sp["strains"][0][0], 2),
            "strain_allowed_pct": round(100 * d["eps_allow"], 2),
            "peak_strain_pct": round(100 * sp["strains"][1][0], 2), "peak_allowed_pct": round(100 * d["eps_peak"], 2),
            "arm_strain_pct": round(100 * sp["strains"][1][1], 2),
            "arm_allowed_pct": round(100 * d["eps_peak"] * d["interlayer"], 2), "lever_r_mm": d["r_mm"],
            "width_mm": d["width_mm"], "bail_mm": round(d["bail_len"], 1),
            "min_clearance_mm": d["checks"]["min_clearance_mm"], "bail_tilt_deg": d["checks"]["bail_tilt_deg"]}
