"""Every test environment you built, remembered, and a new board matched against all of them (E1); the environment
doctor (A6).

The registry is ``environments`` in settings.json: ``[{path, name, id, added, last_used, fingerprint, default}]``.
``id`` is the environment's own (written into environment.json at build time; older environments get one derived
from their folder), ``fingerprint`` the hash of its station boards' ``board_sha`` values, so an edited station board
is noticed. The single remembered environment of 1.2.0 becomes the default entry on first read. A folder that is
gone stays listed as *missing* until you forget it.

Matching one board (:func:`match`): for every registered environment and every station, a fast estimate from the
station's interfaces (what the board needs against what the station has: inputs, supplies, buses, its batch
limit, the plate), then the exact check (the board planned on the station's real facility) for the best few.
Objectives: ``batch`` (boards per load; default), ``throughput`` (boards per hour), ``cost`` (per tested board),
``coverage`` (nets tested), ``reuse`` (fewest new parts).
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from typing import Any, Dict, List, Optional, Sequence, Tuple

OBJECTIVES = ("batch", "throughput", "cost", "coverage", "reuse")


# ----------------------------------------------------------------------------------------------------------- #
# The registry (settings.json)
# ----------------------------------------------------------------------------------------------------------- #
def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime())


def _env_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(os.path.join(path, "environment.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def env_id(path: str, env: Optional[Dict[str, Any]] = None) -> str:
    env = env if env is not None else _env_json(path)
    if env and env.get("id"):
        return str(env["id"])
    return "path-" + hashlib.sha1(os.path.abspath(path).encode()).hexdigest()[:12]


def fingerprint(env: Optional[Dict[str, Any]]) -> str:
    shas = sorted(str(s.get("board_sha") or "") for s in (env or {}).get("stations") or [])
    return hashlib.sha1("|".join(shas).encode()).hexdigest()[:16]


def _station_files_sha(path: str, env: Dict[str, Any]) -> Dict[str, Optional[str]]:
    out = {}
    for st in env.get("stations") or []:
        p = os.path.join(path, st.get("board") or "")
        if st.get("board") and os.path.exists(p):
            with open(p, "rb") as fh:
                out[st["name"]] = hashlib.sha1(fh.read()).hexdigest()
        else:
            out[st["name"]] = None
    return out


def load() -> List[Dict[str, Any]]:
    """The registry, migrating 1.2.0's single remembered environment into it (as the default entry)."""
    from . import settings
    d = settings.load()
    reg = [e for e in d.get("environments") or [] if isinstance(e, dict) and e.get("path")]
    rem = d.get("environment")
    if isinstance(rem, dict) and rem.get("path") and not any(
            os.path.abspath(e["path"]) == os.path.abspath(rem["path"]) for e in reg):
        p = rem["path"]
        env = _env_json(p) if os.path.isdir(p) else None
        reg.insert(0, {"path": os.path.abspath(p), "name": (env or {}).get("name") or os.path.basename(p.rstrip("/\\")),
                       "id": env_id(p, env), "added": _now(), "last_used": None, "fingerprint": fingerprint(env),
                       "default": True})
        d["environments"] = reg
        settings.save(d)
    return reg


def save(reg: List[Dict[str, Any]]) -> None:
    from . import settings
    d = settings.load()
    d["environments"] = reg
    settings.save(d)


def register(path: str, name: Optional[str] = None, default: bool = False) -> Dict[str, Any]:
    """Add a built environment (a folder with environment.json) or a single station board to the registry."""
    p = os.path.abspath(path)
    if os.path.isdir(p):
        env = _env_json(p)
        if env is None:
            raise ValueError("%s is not a built test environment (no environment.json)" % path)
    elif os.path.isfile(p) and p.endswith((".kicad_pcb", ".json")):
        env = None
    else:
        raise ValueError("%s is neither an environment folder nor a station board" % path)
    reg = load()
    ent = next((e for e in reg if os.path.abspath(e["path"]) == p), None)
    if ent is None:
        ent = {"path": p, "added": _now(), "last_used": None}
        reg.append(ent)
    ent.update({"name": name or ent.get("name") or (env or {}).get("name") or os.path.splitext(os.path.basename(p))[0],
                "id": env_id(p, env) if env is not None else "station-" + hashlib.sha1(p.encode()).hexdigest()[:12],
                "fingerprint": fingerprint(env)})
    if default:
        for e in reg:
            e["default"] = e is ent
    save(reg)
    return ent


def forget(key: str) -> bool:
    reg = load()
    ka = os.path.abspath(key)
    keep = [e for e in reg if os.path.abspath(e["path"]) != ka and e.get("name") != key and e.get("id") != key]
    if len(keep) == len(reg):
        return False
    save(keep)
    return True


def status(ent: Dict[str, Any]) -> Dict[str, Any]:
    """{"state": ok | missing | edited, "notes"} of one registry entry."""
    p = ent["path"]
    if not os.path.exists(p):
        return {"state": "missing", "notes": ["the folder is gone"]}
    if os.path.isfile(p):
        return {"state": "ok", "notes": []}
    env = _env_json(p)
    if env is None:
        return {"state": "missing", "notes": ["environment.json is gone"]}
    notes = []
    now = _station_files_sha(p, env)
    edited = [st["name"] for st in env.get("stations") or [] if now.get(st["name"]) and st.get("board_sha")
              and now[st["name"]] != st["board_sha"]]
    gone = [n for n, v in now.items() if v is None]
    if edited:
        notes.append("station board(s) edited since the build: %s (matching reads them as they are now)" % ", ".join(edited))
    if gone:
        notes.append("station board(s) missing: %s" % ", ".join(gone))
    inv = env.get("inventory") or {}
    for k, v in (inv.get("programmers") or {}).items():
        if not isinstance(v, int) or v < 0:
            notes.append("inventory programmers.%s must be a whole number" % k)
    return {"state": "edited" if edited else ("broken" if gone else "ok"), "notes": notes}


def listing() -> List[Dict[str, Any]]:
    out = []
    home = os.path.expanduser("~")
    for e in load():
        st = status(e)
        env = _env_json(e["path"]) if os.path.isdir(e["path"]) else None
        p = e["path"]
        shown = ("~" + p[len(home):]) if p.startswith(home) else p
        out.append({"name": e.get("name"), "path": shown, "id": e.get("id"), "default": bool(e.get("default")),
                    "stations": len((env or {}).get("stations") or []), "boards": len((env or {}).get("boards") or []),
                    "last_used": e.get("last_used"), "health": st["state"], "notes": st["notes"]})
    return out


def discover(folders: Sequence[str], depth: int = 4) -> List[str]:
    """environment.json files under ``folders`` (never registered by this: the caller asks first)."""
    found = []
    for f in folders:
        base = os.path.abspath(f)
        for dp, dn, fn in os.walk(base):
            if dp[len(base):].count(os.sep) >= depth:
                dn[:] = []
            dn[:] = [d for d in dn if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            if "environment.json" in fn and _env_json(dp) is not None:
                found.append(dp)
                dn[:] = []
    known = {os.path.abspath(e["path"]) for e in load()}
    return [p for p in sorted(found) if p not in known]


def touch(path: str) -> None:
    reg = load()
    for e in reg:
        if os.path.abspath(e["path"]) == os.path.abspath(path):
            e["last_used"] = _now()
    save(reg)


def set_inventory(path: str, items: Sequence[str]) -> Dict[str, Any]:
    """``swd=4 isp=2 fixture_plates=6 P75=400`` into environment.json's inventory."""
    envp = os.path.join(path, "environment.json")
    env = _env_json(path)
    if env is None:
        raise ValueError("%s is not a built test environment" % path)
    inv = env.setdefault("inventory", {})
    for it in items:
        k, _, v = it.partition("=")
        k, v = k.strip(), v.strip()
        if not k or not v.isdigit():
            raise ValueError("write name=number, e.g. swd=4")
        n = int(v)
        if k.lower() in ("swd", "jtag", "isp", "avr_isp", "updi", "pic_icsp", "uart_boot", "dfu", "pdi"):
            inv.setdefault("programmers", {})[{"isp": "avr_isp"}.get(k.lower(), k.lower())] = n
        elif k.upper().startswith("P") and k[1:].isdigit():
            inv.setdefault("pogo_pins", {})[k.upper()] = n
        elif k == "fixture_plates":
            inv["fixture_plates"] = n
        else:
            raise ValueError("unknown inventory item %r (programmers: swd, jtag, isp, updi, ...; fixture_plates; P50/P75/P100)" % k)
    tmp = envp + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(env, fh, indent=1)
        fh.write("\n")
    os.replace(tmp, envp)
    return inv


def doctor() -> List[Dict[str, Any]]:
    """A6: every registered environment checked, nothing changed: folder present, station boards edited since the
    build, inventory consistent, a fixture plate whose holes no longer match its station board."""
    out = []
    for e in load():
        st = status(e)
        notes = list(st["notes"])
        if st["state"] in ("ok", "edited") and os.path.isdir(e["path"]):
            notes += hole_checks(e["path"])
            if (e.get("fingerprint") or "") != fingerprint(_env_json(e["path"])):
                notes.append("rebuilt since it was registered: pcbtestkit environment register %s refreshes it" % e["path"])
        out.append({"name": e.get("name"), "path": e["path"], "state": st["state"] if not notes or st["state"] != "ok"
                    else "check", "notes": notes})
    return out


def hole_checks(path: str) -> List[str]:
    """Every built fixture of the environment against its station's locating pins and fixings (E8)."""
    from . import interfaces as IF
    env = _env_json(path) or {}
    out = []
    for st in env.get("stations") or []:
        sh = IF.station_sheet(env, st, path, shareable=True)
        mech = sh["mechanics"]
        if not mech.get("locating"):
            continue
        sdir = os.path.join(path, os.path.dirname(st.get("board") or ""))
        for b in st.get("boards") or []:
            name = b if isinstance(b, str) else (b.get("name") or b.get("folder"))
            fx = os.path.join(sdir, str(name), "%s-fixture.kicad_pcb" % name)
            if not os.path.exists(fx):
                continue
            holes, _size = IF.fixture_holes(fx)
            errs = IF.check_fixture_holes(holes, mech)
            out += ["%s / %s: %s" % (st["name"], name, x) for x in errs]
    return out


# ----------------------------------------------------------------------------------------------------------- #
# Matching
# ----------------------------------------------------------------------------------------------------------- #
def _board_plan(pcb: str) -> Tuple[Any, Dict[str, Any]]:
    from .pipeline import analyze
    from .project import Design
    d = Design.load(pcb, overrides={"environment": {"path": "none"}, "batch": {"count": 1}})
    _f, plan = analyze(d, include_kicad=False)
    return d, plan


def _times(plan: Dict[str, Any], n: int, cfg: Dict[str, Any]) -> float:
    from .timing import settings as tset, test_times
    try:
        r = test_times(plan, max(1, n), tset(cfg))
        return float(r.get("per_board_s") or r.get("batch_s", 0.0) / max(1, n))
    except Exception:  # noqa: BLE001
        return 0.0


def _fast(fac: Dict[str, Any], need: Dict[str, Any], size: Sequence[float], progs: List[str],
          inv: Dict[str, Any]) -> Dict[str, Any]:
    """Milliseconds: the board against the station's interfaces and plate (no fixture built)."""
    from . import facility as F
    cap = F.capacity(fac)
    fit = F.max_sites(cap, need)
    n, limit = int(fit["count"]), fit["limit"]
    by = dict(fit["by"])
    plate = (fac.get("fixture") or {}).get("plate_mm")
    if plate and size:
        site = (float(size[0]) + 20.0) * (float(size[1]) + 40.0)
        n_plate = int(float(plate[0]) * float(plate[1]) * 0.8 // max(1.0, site))
        by["plate"] = n_plate
        if n_plate < n:
            n, limit = n_plate, "plate"
    buy = {}
    for p in progs:
        have = ((inv.get("programmers") or {}).get(p))
        if have is not None and have < n:
            buy[p] = n - int(have)
    reason = None
    if n < 1:
        reason = "needs more %s than the station has" % (limit or "?")
    return {"batch": max(0, n), "limit": limit, "by": by, "reason": reason, "buy_programmers": buy}


def match(pcb: str, objective: str = "batch", exact: int = 3, timeout_s: float = 20.0,
          entries: Optional[List[Dict[str, Any]]] = None, plan: Optional[Dict[str, Any]] = None,
          design: Any = None) -> Dict[str, Any]:
    """Every registered environment and station for one board, best first: {"rows", "chosen", "skipped",
    "objective"}. Each row: env, station, batch (largest), limit, s_per_board, sweet spots, new hardware cost,
    score, exact (True when checked with the real fixture layout), reason (when it does not fit)."""
    from .environment import environment_stations
    from .station import plan_board
    if objective not in OBJECTIVES:
        raise ValueError("objective must be one of %s" % ", ".join(OBJECTIVES))
    from . import facility as F
    if design is None or plan is None:
        design, plan = _board_plan(pcb)
    need = F.board_needs(plan)
    bb = design.board.outline_bbox()
    size = [bb.w, bb.h]
    progs = sorted({h.get("protocol") for h in (plan.get("program") or {}).get("headers") or [] if h.get("protocol")})
    cfg = design.cfg
    margin = float((cfg.get("environment") or {}).get("sweet_spot_margin", 0.10))
    rows: List[Dict[str, Any]] = []
    skipped = []
    entries = entries if entries is not None else load()
    for order, ent in enumerate(entries):
        path = ent["path"]
        t0 = time.time()
        if not os.path.exists(path):
            skipped.append({"env": ent.get("name"), "reason": "missing: its folder is gone (pcbtestkit environment "
                                                              "forget NAME)"})
            continue
        try:
            stations, spec, _w = environment_stations(path)
        except (OSError, ValueError) as e:
            skipped.append({"env": ent.get("name"), "reason": str(e).replace(path, os.path.basename(path))})
            continue
        env = _env_json(path) if os.path.isdir(path) else {}
        inv = (env or {}).get("inventory") or {}
        for name, fac in stations:
            if time.time() - t0 > timeout_s:
                skipped.append({"env": ent.get("name"), "station": name, "reason": "unreachable: took longer than %d s"
                                % timeout_s})
                break
            f = _fast(fac, need, size, progs, inv)
            vmax = float((spec.get("supplies") or {}).get("max_v", 24.0))
            sv = (plan.get("supply") or {}).get("voltage")
            if f["batch"] >= 1 and need["supply"] and sv is not None and float(sv) > vmax + 1e-6:
                f.update(batch=0, limit="supply voltage", reason="needs a %g V supply; its supplies go to %g V" % (sv, vmax))
            rows.append({"env": ent.get("name"), "env_path": path, "env_id": ent.get("id"), "station": name,
                         "order": order, "fac": fac, "spec": spec, "inventory": inv, **f, "exact": False})
    # the exact check for the best few
    rows.sort(key=lambda r: (-r["batch"], r["order"], r["station"]))
    for r in [r for r in rows if r["batch"] >= 1][:max(0, exact)]:
        try:
            ex = plan_board(pcb, r["fac"], None, hint=r["batch"])
        except Exception as e:  # noqa: BLE001 - a station that cannot be planned is reported
            ex = {"status": "error", "batch": 0, "reason": "%s: %s" % (type(e).__name__, e)}
        r["exact"] = True
        if ex.get("status") == "ok" and ex.get("batch", 0) >= 1:
            r["batch"], r["limit"] = int(ex["batch"]), ex.get("limit") or r["limit"]
            r["reason"] = None
        else:
            r["batch"], r["reason"] = 0, ex.get("reason") or ex.get("status")
    # scores: time per board, sweet spots, new hardware, coverage
    prog_price = 45.0
    for r in rows:
        n = r["batch"]
        if n < 1:
            r.update(s_per_board=None, score=-1.0, new_cost=None)
            continue
        per = {k: _times(plan, k, cfg) for k in sorted({1, n, max(1, n // 2)})}
        fastest = min(per, key=lambda k: (per[k], -k))
        r["s_per_board"] = round(per[n], 1)
        r["sweet_spot"] = {"largest": n, "fastest": fastest, "fastest_s": round(per[fastest], 1)}
        buy = r.get("buy_programmers") or {}
        r["new_cost"] = round(sum(buy.values()) * prog_price, 0)
        chans = need["channels"]
        r["coverage"] = round(100.0 * min(1.0, float(r["by"].get("inputs", n) * chans) / max(1, chans * n)), 1) if chans else 100.0
        bph = 3600.0 / max(1e-6, per[n])
        r["boards_per_h"] = round(bph, 1)
        vol = int((cfg.get("production") or {}).get("volume") or 100)
        r["cost_per_board"] = round(r["new_cost"] / vol + per[n] / 3600.0 * 30.0, 2)
        r["score"] = {"batch": n * 1000.0 - r["s_per_board"] - r["new_cost"] / 10.0,
                      "throughput": bph * 100.0 + n,
                      "cost": -r["cost_per_board"] * 100.0 + n,
                      "coverage": r["coverage"] * 100.0 + n,
                      "reuse": -r["new_cost"] * 10.0 + n}[objective]
        if objective == "batch" and fastest != n and per[n] > per[fastest] * (1.0 + margin):
            r["pick_batch"] = fastest
        else:
            r["pick_batch"] = n
    rows.sort(key=lambda r: (-r["score"], r["order"], str(r["env"]), r["station"]))
    ok = [r for r in rows if r["batch"] >= 1]
    chosen = ok[0] if ok else None
    out_rows = []
    for r in rows:
        why = r["reason"] or ""
        if chosen is not None and r is not chosen and r["batch"] >= 1:
            why = "smaller batch" if r["batch"] < chosen["batch"] else (
                "slower" if (r.get("s_per_board") or 0) > (chosen.get("s_per_board") or 0) else "lower score")
        out_rows.append(dict({k: r.get(k) for k in ("env", "env_path", "env_id", "station", "batch", "limit",
                                                    "s_per_board", "boards_per_h", "new_cost", "cost_per_board",
                                                    "coverage", "score", "exact", "sweet_spot", "pick_batch")}, why=why))
    return {"objective": objective, "rows": out_rows, "skipped": skipped,
            "chosen": None if chosen is None else {"env": chosen["env"], "env_id": chosen["env_id"],
                                                   "path": chosen["env_path"], "station": chosen["station"],
                                                   "batch": chosen.get("pick_batch") or chosen["batch"],
                                                   "largest_batch": chosen["batch"], "score": round(chosen["score"], 1),
                                                   "runner_up": (lambda o: None if len(o) < 2 else
                                                                 "%s / %s" % (o[1]["env"], o[1]["station"]))(ok)}}


def compact(m: Dict[str, Any]) -> Dict[str, Any]:
    """Rows [env, station, batch, limit, s_per_board, new_cost, score] for agents."""
    return {"objective": m["objective"], "columns": ["env", "station", "batch", "limit", "s_per_board", "new_cost", "score"],
            "rows": [[r["env"], r["station"], r["batch"], r["limit"] if r["batch"] else (r["why"] or r["limit"]),
                      r["s_per_board"], r["new_cost"], None if r["score"] is None else round(r["score"], 1)]
                     for r in m["rows"]], "chosen": m["chosen"], "skipped": m["skipped"]}


def resolve_auto(design: Any, objective: str = "batch") -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """``environment.path: "auto"``: the best registered environment for this board, as an environment setting
    {"path", "station", "batch"}, and the match. (None, match) when nothing fits."""
    m = match(design.board.path, objective, exact=int((design.cfg.get("environment") or {}).get("exact", 3)))
    ch = m["chosen"]
    if ch is None:
        return None, m
    touch(ch["path"])
    return {"path": ch["path"], "station": ch["station"], "batch": ch["batch"], "auto": True}, m


# ----------------------------------------------------------------------------------------------------------- #
# CLI (pcbtestkit environment register | list | discover | inventory | doctor | match)
# ----------------------------------------------------------------------------------------------------------- #
def cli(args) -> int:
    import sys
    act = args.action
    t = list(args.boards or [])
    try:
        if act == "register":
            if not t:
                print("error: pcbtestkit environment register FOLDER [--name NAME]", file=sys.stderr)
                return 2
            e = register(t[0], getattr(args, "name", None))
            print("registered %s (%s)" % (e["name"], e["path"]))
            return 0
        if act == "list":
            rows = listing()
            if args.json:
                print(json.dumps(rows, indent=1))
                return 0
            if not rows:
                print("No test environments registered: pcbtestkit environment register FOLDER (builds register "
                      "themselves).")
                return 0
            for r in rows:
                print("%s%-28s %-8s %d station(s), %d board(s), last used %s  %s" % (
                    "* " if r["default"] else "  ", r["name"], r["health"], r["stations"], r["boards"],
                    r["last_used"] or "never", r["path"]))
                for n in r["notes"]:
                    print("      " + n)
            return 0
        if act == "discover":
            found = discover(t or ["."])
            for p in found:
                print(p)
            if found and getattr(args, "apply", False):
                for p in found:
                    register(p)
                print("registered %d environment(s)" % len(found))
            elif found:
                print("\n%d found; register them with --apply, or one by one: pcbtestkit environment register FOLDER"
                      % len(found))
            else:
                print("no unregistered environments found")
            return 0
        if act == "inventory":
            if not t:
                print("error: pcbtestkit environment inventory FOLDER --set swd=4", file=sys.stderr)
                return 2
            inv = set_inventory(t[0], args.inv_set) if args.inv_set else (_env_json(t[0]) or {}).get("inventory", {})
            print(json.dumps(inv, indent=1))
            return 0
        if act == "doctor":
            rows = doctor()
            if args.json:
                print(json.dumps(rows, indent=1))
                return 0
            bad = 0
            for r in rows:
                print("%-8s %s  %s" % (r["state"], r["name"], r["path"]))
                for n in r["notes"]:
                    print("    " + n)
                bad += r["state"] not in ("ok",)
            if not rows:
                print("No test environments registered.")
            return 1 if bad else 0
        if act == "match":
            if not t:
                print("error: pcbtestkit environment match BOARD [--objective batch]", file=sys.stderr)
                return 2
            return print_match(t[0], args.objective, args.exact, args.json)
        if act == "downgrade":
            from .downgrade import cli as dcli
            return dcli(args)
    except ValueError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    print("error: unknown action %s" % act, file=sys.stderr)
    return 2


def print_match(target: str, objective: str = "batch", exact: int = 3, as_json: bool = False) -> int:
    from .project import locate
    pcb, _s, _p = locate(target)
    m = match(pcb, objective, exact)
    if as_json:
        print(json.dumps(compact(m), indent=1))
        return 0
    if not m["rows"] and not m["skipped"]:
        print("No test environments registered: pcbtestkit environment register FOLDER")
        return 1
    print("%-24s %-14s %6s  %-22s %8s %8s  %s" % ("environment", "station", "batch", "limit", "s/board", "new cost", ""))
    for r in m["rows"]:
        print("%-24s %-14s %6d  %-22s %8s %8s  %s" % (str(r["env"])[:24], r["station"][:14], r["batch"],
                                                      str(r["limit"] or "")[:22],
                                                      "-" if r["s_per_board"] is None else "%.1f" % r["s_per_board"],
                                                      "-" if r["new_cost"] is None else "%.0f" % r["new_cost"],
                                                      ("exact" if r["exact"] else "estimate") +
                                                      ((": " + r["why"]) if r["why"] else "")))
    for s in m["skipped"]:
        print("skipped %s%s: %s" % (s["env"], (" / " + s["station"]) if s.get("station") else "", s["reason"]))
    ch = m["chosen"]
    print("\nbest (%s): %s" % (objective, "%s / %s, %d per load" % (ch["env"], ch["station"], ch["batch"]) if ch else
                                "none fits"))
    return 0 if ch else 1


def remember_choice(pcb: str, chosen: Dict[str, Any]) -> str:
    """Keep the last automatic choice per board; when it changes, say what changed (a new environment registered,
    a station edited)."""
    from . import settings
    path = settings.cache_file("environment-choice", os.path.abspath(pcb))
    old = None
    try:
        with open(path, encoding="utf-8") as fh:
            old = json.load(fh)
    except (OSError, ValueError):
        pass
    now = {k: chosen.get(k) for k in ("env", "env_id", "station", "batch")}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(now, fh)
    except OSError:
        pass
    if old and (old.get("env_id"), old.get("station")) != (now["env_id"], now["station"]):
        return "the best match changed from %s / %s to %s / %s since the last run; the fixture is made for the new one" % (
            old.get("env"), old.get("station"), now["env"], now["station"])
    if old and old.get("batch") != now["batch"]:
        return "the batch changed from %s to %s since the last run" % (old.get("batch"), now["batch"])
    return ""


def new_id() -> str:
    return str(uuid.uuid4())
