#!/usr/bin/env python3
"""Compute the interlock design charts: the finite-element model of one repeating cell of the woodpile weave
(pcbtestkit/interlock_fe.py) solved for every shape on the grid below, both loads, bonded and debonded, written as
peak stresses per unit average load (and the cell's stiffness over A's modulus, to tell a weave that holds by its
shape from one that comes apart) to pcbtestkit/interlock_charts.py (data, read by pcbtestkit/interlock_opt.py).

    python3 tools/interlock_charts.py             (re)compute every chart (about an hour on 8 cores)
    python3 tools/interlock_charts.py --keep floor   compute all but the floor charts, keeping those
    python3 tools/interlock_charts.py --check     recompute a few entries and compare (exit 1 on a difference)

The wall charts have a fifth axis, the taper: dovetailed beams across the wall (pcbtestkit/interlock_fe.py,
cell_tapered), A's share phi - taper on its own side and phi + taper on the other. The bars along a wall are in
ITIL's interlocked order (each material's bar behind one of the other's). "wall_diag" is a wall crossed by diagonal
beams (cell_diagonal); its debonded shear up the wall is taken from the straight wall's (the slide is resisted the
same way, the straight cell about 10 % lower, and the diagonal one takes minutes a shape).

Linear elasticity has no size, so the charts hold for every beam width and material pair: the shape (each
material's share of the beams, the group height over the period, the depth) and the stiffness ratio are the only
inputs. The strengths are applied when a jig is built.
"""
import argparse
import json
import os
import random
import sys
import time
from multiprocessing import Pool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbtestkit import interlock_fe as FE  # noqa: E402

OUT = os.path.join(ROOT, "pcbtestkit", "interlock_charts.py")
AXES = {"phi": [1 / 3.0, 0.4, 0.5, 0.6, 2 / 3.0],
        "eta": [0.04, 0.07, 0.12, 0.2, 0.35, 0.6],
        "depth": [1, 2, 3],
        "ratio": [1.0, 2.5, 6.0, 15.0, 40.0, 100.0, 300.0, 1000.0],
        "taper": [0.1, 0.2]}                            # 0 is the woodpile's own chart
CASES = [(kind, load, bonded) for kind in ("floor", "wall", "wall_diag") for load in FE.LOADS[kind]
         for bonded in (True, False) if (kind, load, bonded) != ("wall_diag", "shear_z", False)]
TAPER_CASES = [c for c in CASES if c[0] == "wall"]
MESH = {"ne": 2, "el_group": 2, "diag": FE.DIAG_MESH, "bars": "interlocked"}
FIELDS = ["A." + c for c in FE.COMPONENTS] + ["B." + c for c in FE.COMPONENTS] + ["bond.tension", "bond.shear",
                                                                                     "stiffness"]


def _one(args):
    kind, load, bonded, phi, eta, depth, ratio = args[:7]
    taper = args[7] if len(args) > 7 else 0.0
    r = FE.analyse(kind, phi, eta, depth, ratio, load, bonded, taper=taper, ne=MESH["ne"], el_group=MESH["el_group"])
    row = [r["peaks"][0][c] for c in FE.COMPONENTS] + [r["peaks"][1][c] for c in FE.COMPONENTS] + \
        [r["interface"]["tension"], r["interface"]["shear"], r["stiffness"] / 1000.0]
    return [float("%.4g" % v) for v in row]


def _jobs(kind, load, bonded, taper=0.0):
    return [(kind, load, bonded, p, e, d, r) + ((taper,) if taper else ()) for p in AXES["phi"]
            for e in AXES["eta"] for d in AXES["depth"] for r in AXES["ratio"]]


def _key(kind, load, bonded):
    return "%s.%s.%s" % (kind, load, "bonded" if bonded else "debonded")


def compute(procs: int, base=None, partial: str = ""):
    """The woodpile charts (but the cases in ``base``, kept) and the dovetail charts of the wall cases. ``partial``:
    a file that keeps each finished case, so a run that stops can go on where it was."""
    out = dict(base or {})
    taper: dict = {}
    if partial and os.path.exists(partial):
        with open(partial, encoding="utf-8") as fh:
            done = json.load(fh)
        out.update({k: v for k, v in done["charts"].items() if k not in out})
        taper.update(done["taper"])

    def save():
        if partial:
            with open(partial + ".tmp", "w", encoding="utf-8") as fh:
                json.dump({"charts": out, "taper": taper}, fh)
            os.replace(partial + ".tmp", partial)
    t0 = time.time()
    with Pool(procs) as pool:
        for kind, load, bonded in CASES:
            key = _key(kind, load, bonded)
            if key in out:
                continue
            jobs = _jobs(kind, load, bonded)
            order = sorted(jobs, key=lambda j: -j[5])       # the deep (slow) ones first: the pool ends evenly
            res = dict(zip(order, pool.map(_one, order, chunksize=1)))
            out[key] = [res[j] for j in jobs]
            save()
            print("%-24s %4d shapes  %5.0f s" % (key, len(out[key]), time.time() - t0), flush=True)
        for kind, load, bonded in TAPER_CASES:
            key = _key(kind, load, bonded)
            if len(taper.get(key, [])) == len(AXES["taper"]):
                continue
            taper[key] = []
            for tau in AXES["taper"]:
                jobs = _jobs(kind, load, bonded, tau)
                order = sorted(jobs, key=lambda j: -j[5])
                res = dict(zip(order, pool.map(_one, order, chunksize=1)))
                taper[key].append([res[j] for j in jobs])
                print("%-24s taper %.2f %4d shapes  %5.0f s" % (key, tau, len(taper[key][-1]), time.time() - t0),
                      flush=True)
            save()
    return out, taper


def write(charts, taper):
    doc = {"model": {"solver": "hex8 with incompatible modes; a quarter cell (mirror planes) in pull, a whole "
                               "period along a shear (periodic ends)",
                     "contact": "debonded: push-only, frictionless", "stress": "averaged over each bead",
                     "nu_rigid": FE.NU_RIGID, "nu_soft": FE.NU_SOFT, "mesh": MESH},
           "axes": AXES, "fields": FIELDS, "charts": charts, "taper": taper}
    body = json.dumps(doc, separators=(",", ":"))
    lines = [body[i:i + 110] for i in range(0, len(body), 110)]
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write('"""The interlock design charts: peak stresses per unit average load of every woodpile shape and '
                 'every\ndovetail across a wall, from the finite-element model in interlock_fe.py. Generated by '
                 'tools/interlock_charts.py;\ndo not edit."""\n'
                 "import json\n\nCHARTS = json.loads(\n")
        for ln in lines:
            fh.write("    %r\n" % ln)
        fh.write(")\n")


def check(n: int) -> int:
    from pcbtestkit.interlock_charts import CHARTS
    if CHARTS["axes"] != json.loads(json.dumps(AXES)) or CHARTS["fields"] != FIELDS or \
            CHARTS["model"]["mesh"] != MESH:
        print("the charts were made with other axes, fields or mesh: run tools/interlock_charts.py")
        return 1
    rnd = random.Random(7)
    bad = 0
    for q in range(n):
        tapered = q % 2 == 1
        kind, load, bonded = rnd.choice(TAPER_CASES if tapered else CASES)
        ti = rnd.randrange(len(AXES["taper"])) if tapered else -1
        jobs = _jobs(kind, load, bonded, AXES["taper"][ti] if tapered else 0.0)
        idx = rnd.randrange(len(jobs))
        n_r, n_d = len(AXES["ratio"]), len(AXES["depth"])
        idx -= ((idx // n_r) % n_d) * n_r            # depth 1: the quick ones
        got = _one(jobs[idx])
        key = _key(kind, load, bonded)
        want = CHARTS["taper"][key][ti][idx] if tapered else CHARTS["charts"][key][idx]
        if any(abs(a - b) > 2e-3 * max(1.0, abs(b)) for a, b in zip(got, want)):
            print("differs: %s %s\n  now   %s\n  table %s" % (key, jobs[idx][3:], got, want))
            bad += 1
    print("%d of %d entries match" % (n - bad, n))
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--keep", default="", help="kinds whose charts are kept (comma separated, e.g. floor)")
    ap.add_argument("-n", type=int, default=6, help="entries to recompute with --check")
    ap.add_argument("-j", type=int, default=os.cpu_count() or 2)
    ap.add_argument("--partial", default="", help="keep finished cases in this file and go on from it")
    a = ap.parse_args()
    if a.check:
        sys.exit(check(a.n))
    base = None
    if a.keep:
        from pcbtestkit.interlock_charts import CHARTS
        same = {k: v for k, v in CHARTS["axes"].items() if k != "taper"} == \
            {k: v for k, v in json.loads(json.dumps(AXES)).items() if k != "taper"}
        if not same or CHARTS["fields"] != FIELDS:
            print("the charts were made with other axes or fields: run without --keep")
            sys.exit(1)
        kinds = set(a.keep.split(","))
        base = {k: v for k, v in CHARTS["charts"].items() if k.split(".")[0] in kinds}
    write(*compute(a.j, base, a.partial))
    print("wrote", os.path.relpath(OUT, ROOT))


if __name__ == "__main__":
    main()
