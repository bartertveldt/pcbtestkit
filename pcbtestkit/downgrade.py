"""Downgrading a test environment to a budget (E6 F6.3): the inverse of :mod:`pcbtestkit.upgrades`.

``options(env)``   every single change that saves money (fewer analog inputs, supplies or bus instances on a
                   station, a smaller plate, removing a station so its boards move where they fit, a lower
                   max_batch, a capped batch for one board type, leaving a board out), each with its saving and what
                   you lose in plain words, ranked by saving minus lost worth.
``plan(env)``      changes taken one after another for a goal: ``budget`` (the most worth within it, greedy plus a
                   local search), ``keep="all"`` (the cheapest environment that still takes every board), ``keep=[...]``
                   (these boards must stay, the rest may go), ``drop_unprofitable`` (leave out every board that costs
                   more than it is worth). The plan is a table of steps (cumulative cost, boards kept, worth), the
                   boards left out with what to do for each instead, and every fixture that must be rebuilt (removing
                   pins breaks the pin-stable promise of upgrades).
``apply(env_dir)`` builds the downgraded environment into a new folder ``<name>-rev<N>`` and registers it; the old
                   one stays untouched until you forget it.

Everything is estimated from the board profiles in environment.json, as for upgrades: nothing is built to plan.
"""
from __future__ import annotations

import copy
import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from . import environment as E
from . import upgrades as U


class State:
    """Stations, spec, the boards left out and the batch caps: one point on the way down."""

    def __init__(self, models, spec, drops: Optional[Set[str]] = None, caps: Optional[Dict[str, int]] = None):
        self.models = models
        self.spec = spec
        self.drops = set(drops or ())
        self.caps = dict(caps or {})

    def copy(self) -> "State":
        return State(self.models, self.spec, self.drops, self.caps)


def _batch_on(ctx: U.Context, b: Dict[str, Any], m: Dict[str, Any], s: State) -> int:
    """A board's batch on station ``m`` after a downgrade. On its own station it keeps the batch it was built
    with unless a resource it depends on now allows fewer (estimates can be pessimistic, so only the resources
    that shrank are believed); on another station, the estimate (0 where its real fixture did not fit)."""
    st, n0 = ctx.base[b["folder"]]
    orig = next((x for x in ctx.models if x["name"] == m["name"]), None)
    if st == m["name"]:
        same_spec = int(s.spec.get("max_batch", 12)) == int(ctx.spec.get("max_batch", 12))
        if orig is not None and not m.get("changed") and same_spec:
            return n0
        by_new, _e = ctx.caps(b, m, s.spec)
        if not by_new:
            return 0
        by_old = ctx.caps(b, orig, ctx.spec)[0] if orig is not None else {}
        lim = [n0] + [v for k, v in by_new.items() if v < by_old.get(k, 1 << 30)]
        return max(0, min(lim))
    if m["name"] in U._failed_on(b):
        return 0
    by, _e = ctx.caps(b, m, s.spec)
    return max(0, min(by.values())) if by else 0


def where(ctx: U.Context, s: State) -> Dict[str, Tuple[Optional[str], int]]:
    """Every board's (station, batch) after the downgrade: it stays on its station while it fits there, else it
    moves to the first that takes it; a downgrade never makes a board fit that did not."""
    names = [m["name"] for m in s.models]
    out: Dict[str, Tuple[Optional[str], int]] = {}
    for b in ctx.boards:
        f = b["folder"]
        st, _n0 = ctx.base[f]
        if f in s.drops or ctx.profs[f]["status"] != "ok" or st is None:
            out[f] = (None, 0)
            continue
        got: Tuple[Optional[str], int] = (None, 0)
        if st in names:
            n = _batch_on(ctx, b, s.models[names.index(st)], s)
            if n >= 1:
                got = (st, n)
        if got[0] is None:
            for m in s.models:
                if m["name"] == st:
                    continue
                n = _batch_on(ctx, b, m, s)
                if n >= 1:
                    got = (m["name"], n)
                    break
        if got[0] and f in s.caps:
            got = (got[0], min(got[1], int(s.caps[f])))
        out[f] = got
    return out


def metrics(ctx: U.Context, s: State, w=None) -> Dict[str, Any]:
    w = w if w is not None else where(ctx, s)
    m = ctx.metrics(s.models, s.spec, w)
    m["dropped"] = len(s.drops)
    return m


# --------------------------------------------------------------------------------------------------------------- #
# single changes
# --------------------------------------------------------------------------------------------------------------- #
def candidates(ctx: U.Context, s: State, w) -> List[Dict[str, Any]]:
    """Every single change that could save money from state ``s``."""
    out: List[Dict[str, Any]] = []
    spec = s.spec
    group = max(1, int(spec.get("ain_group", 4)))
    on: Dict[str, List[str]] = {}
    for f, (st, n) in w.items():
        if st and n >= 1:
            on.setdefault(st, []).append(f)
    for m in s.models:
        res = m["res"]
        here = [ctx.profs[f] for f in on.get(m["name"], [])]
        ain = int(res.get("ain", 0))
        need_ain = max([p["channels"] for p in here] + [0])
        steps = {ain - group}
        steps.add(int(math.ceil(need_ain / float(group))) * group)
        for t in sorted(x for x in steps if 0 <= x < ain):
            out.append({"kind": "ain", "station": m["name"], "to": t})
        vout = int(res.get("vout", 0))
        need_v = 1 if any(p["supply"].get("needed") for p in here) else 0
        for t in sorted({vout - 1, need_v}):
            if 0 <= t < vout:
                out.append({"kind": "vout", "station": m["name"], "to": t})
        for bus, n in sorted((res.get("buses") or {}).items()):
            n = int(n)
            used = any(bus in p["buses"] for p in here)
            for t in sorted({n - 1, 1 if used else 0}):
                if 0 <= t < n:
                    out.append({"kind": "bus", "station": m["name"], "bus": bus, "to": t})
        pw, ph = float(m["plate"][0]), float(m["plate"][1])
        orig = next((x for x in ctx.models if x["name"] == m["name"]), m)
        floor_w = max(150.0, float(orig["plate"][0]) / 2.0)      # a plate keeps its sockets and press: never tiny
        floor_h = max(150.0, float(orig["plate"][1]) / 2.0)
        for to in ([pw - 50.0, ph], [pw, ph - 50.0]):
            if to[0] >= floor_w - 1e-6 and to[1] >= floor_h - 1e-6:
                out.append({"kind": "plate", "station": m["name"], "to": to})
        if len(s.models) > 1:
            out.append({"kind": "remove_station", "station": m["name"]})
    mb = int(spec.get("max_batch", 12))
    for t in sorted({mb - 4, int(math.ceil(mb / 2.0))}):
        if 1 <= t < mb and any(n > t for _st, n in w.values()):
            out.append({"kind": "max_batch", "to": t})
    for f, (st, n) in sorted(w.items()):
        if not st or n < 1:
            continue
        for t in sorted({int(math.ceil(n / 2.0)), 1}):
            if 1 <= t < n:
                out.append({"kind": "cap_batch", "board": f, "to": t})
        out.append({"kind": "drop_board", "board": f})
    return out


def apply_change(ctx: U.Context, s: State, ch: Dict[str, Any]) -> State:
    k = ch["kind"]
    t = s.copy()
    if k in ("ain", "vout", "bus", "plate", "max_batch"):
        t.models, t.spec = U.apply_change(s.models, s.spec, ch, ctx)
        for m in t.models:
            if m["name"] == ch.get("station"):
                m["shrunk"] = True
    elif k == "remove_station":
        t.models = [m for m in s.models if m["name"] != ch["station"]]
    elif k == "cap_batch":
        t.caps[ch["board"]] = int(ch["to"])
    elif k == "drop_board":
        t.drops.add(ch["board"])
    else:
        raise ValueError("unknown change %r" % k)
    return t


def describe(ctx: U.Context, s: State, ch: Dict[str, Any], w0=None, w1=None) -> str:
    k = ch["kind"]
    name = lambda f: ctx.profs[f]["name"] if f in ctx.profs else f      # noqa: E731
    if k == "remove_station":
        moved = sorted({w1[f][0] for f in w1 if w0 and w0[f][0] == ch["station"] and w1[f][0]}) if w1 else []
        return "remove %s%s" % (ch["station"], (" (its boards move to %s)" % ", ".join(moved)) if moved else "")
    if k == "cap_batch":
        return "batch of %s capped at %d" % (name(ch["board"]), ch["to"])
    if k == "drop_board":
        return "leave %s out of the environment" % name(ch["board"])
    if k == "max_batch":
        return "at most %d boards per fixture (now %d)" % (ch["to"], int(s.spec.get("max_batch", 12)))
    m = next((x for x in s.models if x["name"] == ch.get("station")), None)
    res = m["res"] if m else {}
    if k == "ain":
        return "%s: %d analog inputs (now %d)" % (ch["station"], ch["to"], int(res.get("ain", 0)))
    if k == "vout":
        return "%s: %d switched supplies (now %d)" % (ch["station"], ch["to"], int(res.get("vout", 0)))
    if k == "bus":
        return "%s: %d %s (now %d)" % (ch["station"], ch["to"], U.BUS_WORD.get(ch["bus"], ch["bus"]),
                                       int((res.get("buses") or {}).get(ch["bus"], 0)))
    if k == "plate":
        return "%s: plate %g x %g mm (now %g x %g mm)" % (ch["station"], ch["to"][0], ch["to"][1],
                                                         m["plate"][0] if m else 0, m["plate"][1] if m else 0)
    return json.dumps(ch)


def losses(ctx: U.Context, w0, w1) -> Dict[str, Any]:
    """What a change loses, in plain words: boards that no longer fit, smaller batches, boards that move."""
    gone = sorted(ctx.profs[f]["name"] for f in w0 if w0[f][0] and w0[f][1] >= 1 and not (w1[f][0] and w1[f][1] >= 1))
    smaller = sorted(({"board": ctx.profs[f]["name"], "from": w0[f][1], "to": w1[f][1]} for f in w0
                      if w0[f][0] and w1[f][0] and w1[f][1] < w0[f][1]), key=lambda x: x["board"])
    moved = sorted(ctx.profs[f]["name"] for f in w0 if w0[f][0] and w1[f][0] and w1[f][0] != w0[f][0])
    words = []
    if gone:
        words.append("boards that no longer fit: %d (%s)" % (len(gone), ", ".join(gone[:6]) + (" ..." if len(gone) > 6
                                                                                            else "")))
    for x in smaller[:4]:
        words.append("batch of %s: %d to %d" % (x["board"], x["from"], x["to"]))
    if len(smaller) > 4:
        words.append("%d more smaller batches" % (len(smaller) - 4))
    if moved:
        words.append("moved to another station: %s" % ", ".join(moved[:6]))
    return {"no_longer_fit": gone, "smaller_batches": smaller, "moved": moved, "words": words}


def rebuilds(ctx: U.Context, s0: State, s1: State, w0, w1) -> List[Dict[str, Any]]:
    """The fixtures that must be made again: a board whose station or batch changed, or whose station lost pins."""
    shrunk = {m["name"] for m in s1.models if m.get("shrunk")}
    c = U.costs(s1.spec)
    out = []
    for f, (st, n) in w1.items():
        if not st or n < 1:
            continue
        why = ""
        if w0[f] != (st, n):
            why = "station or batch changed"
        elif st in shrunk:
            why = "its station loses pins (the fixture no longer plugs in)"
        if why:
            out.append({"board": ctx.profs[f]["name"], "station": st, "batch": n, "why": why,
                        "cost": round(float(c["fixture"]) + n * float(c["fixture_site"]), 0)})
    return out


def _evaluate(ctx: U.Context, s0: State, w0, m0, ch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        s1 = apply_change(ctx, s0, ch)
    except (StopIteration, KeyError, ValueError):
        return None
    w1 = where(ctx, s1)
    m1 = metrics(ctx, s1, w1)
    saving = round(m0["cost"] - m1["cost"], 0)
    lost = round(m0["worth"] - m1["worth"], 0)
    if saving <= 0:
        return None
    ls = losses(ctx, w0, w1)
    return {"change": ch, "text": describe(ctx, s0, ch, w0, w1), "saving": saving, "lost_worth": lost,
            "net": round(saving - lost, 0), "loses": ls["words"], "no_longer_fit": ls["no_longer_fit"],
            "_state": s1, "_where": w1, "_metrics": m1}


def _clean(o: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in o.items() if not k.startswith("_")}


def options(env: Dict[str, Any], spec: Optional[Dict[str, Any]] = None, top: int = 25) -> Dict[str, Any]:
    """Every single change that saves money, ranked by saving minus lost worth (ids D1, D2, ...)."""
    ctx = U.Context(env, spec)
    s0 = State(ctx.models, ctx.spec)
    w0 = where(ctx, s0)
    m0 = metrics(ctx, s0, w0)
    opts = [o for o in (_evaluate(ctx, s0, w0, m0, ch) for ch in candidates(ctx, s0, w0)) if o]
    opts.sort(key=lambda o: (-o["net"], -o["saving"], o["text"]))
    for i, o in enumerate(opts, 1):
        o["id"] = "D%d" % i
    c = U.costs(ctx.spec)
    return {"currency": c["currency"], "now": {k: v for k, v in m0.items() if k != "cost_parts"},
            "options": [_clean(o) for o in opts[:top]], "more_options": max(0, len(opts) - top)}


# --------------------------------------------------------------------------------------------------------------- #
# goals
# --------------------------------------------------------------------------------------------------------------- #
def _names(ctx: U.Context, boards: Sequence[str]) -> Tuple[Set[str], List[str]]:
    by = {}
    for f, p in ctx.profs.items():
        by[f.lower()] = f
        by[p["name"].lower()] = f
    out, unknown = set(), []
    for b in boards:
        f = by.get(str(b).strip().lower())
        if f is None:
            unknown.append(b)
        else:
            out.add(f)
    return out, unknown


def plan(env: Dict[str, Any], budget: Optional[float] = None, keep: Any = None, drop_unprofitable: bool = False,
         spec: Optional[Dict[str, Any]] = None, max_steps: int = 40) -> Dict[str, Any]:
    """Changes one after another for a goal (see the module). Returns {"goal", "currency", "before", "after",
    "steps": [{text, saving, lost_worth, cost, boards_kept, worth}], "left_out": [...], "rebuild": [...],
    "changes" (for apply), "unknown", "met"}."""
    ctx = U.Context(env, spec)
    s0 = State(ctx.models, ctx.spec)
    w0 = where(ctx, s0)
    m0 = metrics(ctx, s0, w0)
    fit0 = {f for f, (st, n) in w0.items() if st and n >= 1}
    must: Set[str] = set()
    unknown: List[str] = []
    goal = "options"
    if keep in ("all", ["all"]):
        must, goal = set(fit0), "keep all"
    elif keep:
        must, unknown = _names(ctx, keep if isinstance(keep, (list, tuple)) else str(keep).split(","))
        goal = "keep %s" % ", ".join(sorted(ctx.profs[f]["name"] for f in must))
    if budget is not None:
        goal = ("budget %g" % float(budget)) + ("" if goal == "options" else "; " + goal)
    if drop_unprofitable:
        goal = "drop unprofitable" if goal == "options" else goal + "; drop unprofitable"

    def allowed(o) -> bool:
        w1 = o["_where"]
        return all(w1[f][0] and w1[f][1] >= 1 for f in must)
    s, w, m = s0, w0, m0
    chosen: List[Dict[str, Any]] = []
    steps: List[Dict[str, Any]] = []
    for _ in range(max_steps):
        opts = [o for o in (_evaluate(ctx, s, w, m, ch) for ch in candidates(ctx, s, w)) if o and allowed(o)]
        pick = None
        if budget is not None and m["cost"] > float(budget) + 1e-6:
            # over the budget: the least worth lost per euro saved
            pick = min(opts, key=lambda o: (max(0.0, o["lost_worth"]) / max(1.0, o["saving"]), -o["saving"])) \
                if opts else None
        elif drop_unprofitable:
            drops = [o for o in opts if o["change"]["kind"] == "drop_board" and o["net"] > 0]
            pick = max(drops, key=lambda o: (o["net"], o["saving"])) if drops else None
        elif must:
            # keep all / keep these: the cheapest environment that still takes them
            pick = max(opts, key=lambda o: (o["saving"], o["net"])) if opts else None
        if pick is None:
            break
        s, w, m = pick["_state"], pick["_where"], pick["_metrics"]
        chosen.append(pick["change"])
        steps.append({"text": pick["text"], "saving": pick["saving"], "lost_worth": pick["lost_worth"],
                      "loses": pick["loses"], "cost": m["cost"], "boards_kept": m["boards_fit"], "worth": m["worth"]})
    # local search within a budget: take back any step whose loss is not needed to stay within it
    if budget is not None and chosen:
        improved = True
        while improved:
            improved = False
            for i in range(len(chosen)):
                trial = chosen[:i] + chosen[i + 1:]
                st, ok = s0, True
                for ch in trial:
                    try:
                        st = apply_change(ctx, st, ch)
                    except (StopIteration, KeyError, ValueError):
                        ok = False
                        break
                if not ok:
                    continue
                wt = where(ctx, st)
                mt = metrics(ctx, st, wt)
                if mt["cost"] <= float(budget) + 1e-6 and mt["worth"] > m["worth"] and \
                        all(wt[f][0] and wt[f][1] >= 1 for f in must):
                    chosen, s, w, m = trial, st, wt, mt
                    steps = _replay(ctx, s0, chosen)
                    improved = True
                    break
    c = U.costs(ctx.spec)
    left = []
    for f in sorted(fit0, key=lambda f: ctx.profs[f]["name"]):
        if w[f][0] and w[f][1] >= 1:
            continue
        p = ctx.profs[f]
        own = float(c["fixture"]) + float(c["fixture_site"]) + (float(c["programmer"]) if p.get("programming") else 0.0)
        left.append({"board": p["name"], "worth": round(float(c["value_per_board"]) * p["priority"] *
                                                         E.value(w0[f][1], ctx.spec), 0),
                     "instead": ["test it by hand (the guide's test steps with a bench supply and a meter)",
                                 "a separate fixture of its own, about %s %.0f (one site, on a bench supply)" % (
                                     c["currency"], own),
                                 "a dedicated tester, about %s %.0f (value_per_board)" % (
                                     c["currency"], float(c["value_per_board"]) * p["priority"])]})
    rb = rebuilds(ctx, s0, s, w0, w)
    met = None
    if budget is not None:
        met = m["cost"] <= float(budget) + 1e-6
    return {"goal": goal, "currency": c["currency"], "before": {k: v for k, v in m0.items() if k != "cost_parts"},
            "after": {k: v for k, v in m.items() if k != "cost_parts"}, "steps": steps, "changes": chosen,
            "left_out": left, "rebuild": rb, "rebuild_cost": round(sum(x["cost"] for x in rb), 0),
            "unknown": unknown, "budget": budget, "within_budget": met,
            "notes": ["Estimates from the board profiles; a build checks every board with its real fixture.",
                      "Removing pins breaks the pin-stable promise of upgrades: every fixture under 'rebuild' is made "
                      "again for the new stations."]}


def _replay(ctx: U.Context, s0: State, chosen: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    s, w = s0, where(ctx, s0)
    m = metrics(ctx, s, w)
    out = []
    for ch in chosen:
        o = _evaluate(ctx, s, w, m, ch)
        if o is None:
            continue
        s, w, m = o["_state"], o["_where"], o["_metrics"]
        out.append({"text": o["text"], "saving": o["saving"], "lost_worth": o["lost_worth"], "loses": o["loses"],
                    "cost": m["cost"], "boards_kept": m["boards_fit"], "worth": m["worth"]})
    return out


# --------------------------------------------------------------------------------------------------------------- #
# making it: a new environment folder, registered
# --------------------------------------------------------------------------------------------------------------- #
def next_folder(env_dir: str) -> str:
    """``<name>-rev<N>`` next to the environment, the first N not taken."""
    env_dir = os.path.abspath(env_dir).rstrip(os.sep)
    base = env_dir
    import re
    mt = re.match(r"^(.*)-rev(\d+)$", base)
    n = 2
    if mt:
        base, n = mt.group(1), int(mt.group(2)) + 1
    while os.path.exists("%s-rev%d" % (base, n)):
        n += 1
    return "%s-rev%d" % (base, n)


def final_state(env: Dict[str, Any], changes: Sequence[Dict[str, Any]], spec: Optional[Dict[str, Any]] = None
                ) -> Tuple[U.Context, State]:
    ctx = U.Context(env, spec)
    s = State(ctx.models, ctx.spec)
    for ch in changes:
        s = apply_change(ctx, s, ch)
    return ctx, s


def apply(env_dir: str, changes: Sequence[Dict[str, Any]], out_dir: Optional[str] = None, register: bool = True,
          **build: Any) -> Dict[str, Any]:
    """Build the downgraded environment into a new folder (``next_folder``) from the same board sources: the
    stations that change get a new board revision (pins may go, so their fixtures are made again), removed
    stations and boards left out are not built, capped batches are kept as caps (spec ``batch_caps``)."""
    import shutil
    import tempfile
    from . import station_board as SB
    env_dir = os.path.abspath(env_dir)
    env = E._env_json(env_dir)
    srcs, warns = E.environment_sources(env_dir)
    if not srcs:
        raise ValueError(warns[0] if warns else "no sources")
    ctx, s = final_state(env, changes)
    spec = copy.deepcopy(s.spec)
    spec.pop("_changed", None)
    names = {f: ctx.profs[f]["name"] for f in ctx.profs}
    spec["exclude"] = sorted(set(spec.get("exclude") or []) | {names[f] for f in s.drops})
    if s.caps:
        spec["batch_caps"] = dict(spec.get("batch_caps") or {}, **{names[f]: int(n) for f, n in s.caps.items()})
    out_dir = os.path.abspath(out_dir or next_folder(env_dir))
    if os.path.exists(out_dir) and [f for f in os.listdir(out_dir) if not f.startswith("environment-job")]:
        raise ValueError("%s exists and is not empty" % out_dir)
    tmp = tempfile.mkdtemp(prefix="pcbtk_downgrade_")
    revs: Dict[str, str] = {}
    stations_out = []
    try:
        for m in s.models:
            old = next((st for st in env["stations"] if st["name"] == m["name"]), None)
            sdir = os.path.join(tmp, "stations", m["name"])
            os.makedirs(sdir, exist_ok=True)
            if old and not m.get("changed"):
                src = os.path.join(env_dir, old["board"])
                shutil.copy2(src, os.path.join(sdir, os.path.basename(src)))
                rel = os.path.join("stations", m["name"], os.path.basename(src))
                stations_out.append({"name": m["name"], "board": rel, "board_sha": E.board_sha(os.path.join(tmp, rel))})
                continue
            title = (old or {}).get("title") or "%s %s" % (spec.get("name", "Test environment"),
                                                            m["name"].replace("station-", "station "))
            st = E.station_spec(m, spec, title)
            rv = str((old or {}).get("rev") or "A")
            st["rev"] = revs[m["name"]] = chr(ord(rv[-1]) + 1) if rv[-1].isalpha() and rv[-1] not in "Zz" else rv + "1"
            pcb = SB.write_station(st, sdir)
            rel = os.path.relpath(pcb, tmp)
            stations_out.append({"name": m["name"], "board": rel, "board_sha": E.board_sha(pcb)})
        with open(os.path.join(tmp, "environment.json"), "w", encoding="utf-8") as fh:
            json.dump({"schema": E.SCHEMA, "stations": stations_out}, fh)
        os.makedirs(out_dir, exist_ok=True)
        out = E.build_environment(srcs, out_dir, spec, environment=tmp, new_stations=False, station_revs=revs,
                                  keep_fixtures=False, **build)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    out["warnings"] = warns + out.get("warnings", [])
    out["downgraded_from"] = os.path.basename(env_dir)
    out["out_dir"] = out_dir
    if register:
        try:
            from . import registry as R
            R.register(out_dir, name=os.path.basename(out_dir))
            out["registered"] = True
        except Exception as e:  # noqa: BLE001 - the environment is built either way
            out["warnings"].append("not registered: %r" % e)
    return out


# --------------------------------------------------------------------------------------------------------------- #
# words
# --------------------------------------------------------------------------------------------------------------- #
def _money(v: Optional[float], cur: str) -> str:
    return "-" if v is None else "%s %s" % (cur, "{:,.0f}".format(float(v)))


def options_md(opt: Dict[str, Any]) -> str:
    cur = opt["currency"]
    now = opt["now"]
    lines = ["# Downgrade options", "",
             "Now: %d of %d boards fit, worth %s, costs %s." % (now["boards_fit"], now["boards"],
                                                               _money(now["worth"], cur), _money(now["cost"], cur)), "",
             "| Id | Change | Saves | Worth lost | Net | You lose |", "|---|---|---|---|---|---|"]
    for o in opt["options"]:
        lines.append("| %s | %s | %s | %s | %s | %s |" % (o["id"], o["text"], _money(o["saving"], cur),
                                                          _money(o["lost_worth"], cur), _money(o["net"], cur),
                                                          "; ".join(o["loses"]) or "nothing"))
    if opt.get("more_options"):
        lines.append("\n%d more options (--json lists them all)." % opt["more_options"])
    return "\n".join(lines) + "\n"


def plan_md(p: Dict[str, Any]) -> str:
    cur = p["currency"]
    b, a = p["before"], p["after"]
    lines = ["# Downgrade plan: %s" % p["goal"], "",
             "Before: %d boards, worth %s, costs %s. After: %d boards, worth %s, costs %s%s." % (
                 b["boards_fit"], _money(b["worth"], cur), _money(b["cost"], cur), a["boards_fit"],
                 _money(a["worth"], cur), _money(a["cost"], cur),
                 "" if p.get("within_budget") is None else (" (within the budget)" if p["within_budget"] else
                                                            " (the budget cannot be met with these changes)")), ""]
    if p["steps"]:
        lines += ["| Step | Change | Saves | Worth lost | Cost after | Boards kept | Worth after |",
                  "|---|---|---|---|---|---|---|"]
        for i, x in enumerate(p["steps"], 1):
            lines.append("| %d | %s | %s | %s | %s | %d | %s |" % (i, x["text"], _money(x["saving"], cur),
                                                                  _money(x["lost_worth"], cur), _money(x["cost"], cur),
                                                                  x["boards_kept"], _money(x["worth"], cur)))
    else:
        lines.append("Nothing to change for this goal.")
    if p["left_out"]:
        lines += ["", "## Boards left out", ""]
        for x in p["left_out"]:
            lines.append("- **%s** (worth %s): %s." % (x["board"], _money(x["worth"], cur), "; or ".join(x["instead"])))
    if p["rebuild"]:
        lines += ["", "## Fixtures to make again (%s)" % _money(p["rebuild_cost"], cur), ""]
        for x in p["rebuild"]:
            lines.append("- %s on %s, batch %d: %s" % (x["board"], x["station"], x["batch"], x["why"]))
    if p.get("unknown"):
        lines += ["", "Not in this environment: %s." % ", ".join(p["unknown"])]
    return "\n".join(lines) + "\n"


def cli(args) -> int:
    """pcbtestkit environment downgrade DIR [--budget N] [--keep all|A,B] [--drop-unprofitable] [--apply] [--json]"""
    import sys
    t = list(getattr(args, "targets", None) or getattr(args, "boards", None) or [])
    env_dir = t[0] if t else getattr(args, "dir", None)
    if not env_dir:
        print("error: pcbtestkit environment downgrade DIR [--budget N] [--keep all|BOARDS] [--drop-unprofitable]",
              file=sys.stderr)
        return 2
    env = E._env_json(os.path.abspath(env_dir))
    budget = getattr(args, "budget", None)
    keep = getattr(args, "keep", None)
    drop = bool(getattr(args, "drop_unprofitable", False))
    if budget is None and not keep and not drop:
        opt = options(env)
        print(json.dumps(opt, indent=1) if getattr(args, "json", False) else options_md(opt))
        return 0
    p = plan(env, budget=float(budget) if budget is not None else None,
             keep="all" if keep == "all" else ([x for x in str(keep).split(",") if x.strip()] if keep else None),
             drop_unprofitable=drop)
    if not getattr(args, "apply", False):
        print(json.dumps(p, indent=1, default=str) if getattr(args, "json", False) else
              plan_md(p) + "\nadd --apply to build it into %s (the environment you have stays as it is)" %
              os.path.basename(next_folder(env_dir)))
        return 0
    if not p["changes"]:
        print("nothing to change")
        return 0

    def prog(msg, frac):
        if not getattr(args, "json", False):
            print("[%3d%%] %s" % (int(frac * 100), msg), file=sys.stderr, flush=True)
    out = apply(env_dir, p["changes"], progress=prog, jobs=int(getattr(args, "jobs", 0) or 0))
    print(json.dumps({"out_dir": out["out_dir"], "summary": out.get("summary"), "warnings": out.get("warnings")},
                     indent=1, default=str))
    return 0
