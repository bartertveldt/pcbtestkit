"""How long the renders will take (R3.1, 1.4.0).

Every run measures how fast this computer renders: pictures per second for each engine and quality, with everything
that runs at the same time counted (several KiCad processes, one Blender), kept per megapixel in
``~/.pcbtestkit/render_times.json`` and updated after every run (a running average, so it follows a new computer, a
new KiCad or a new GPU). Each board also keeps how many pictures its scenes took last time (stills, the explainer
video, the placer video, the station video). An estimate is pictures x seconds per picture at the size asked; before
the first run it is a first guess from the numbers below (an 8-core laptop) and says so.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Any, Dict, Optional, Tuple

# seconds per megapixel of picture, with a run's usual parallelism (8 cores), until this computer has measured its own.
# KiCad: measured at 1280 x 720 (see visuals.RAYTRACE_PRESETS); built-in: one Python thread, 2x supersampled at best;
# Blender: Eevee on an integrated GPU, Cycles on the CPU with denoising.
FIRST_GUESS: Dict[str, Dict[str, float]] = {
    "kicad": {"basic": 0.46, "standard": 0.84, "best": 1.74, "high": 5.1, "ultra": 5.1},
    "builtin": {"basic": 2.2, "standard": 2.2, "best": 7.5, "high": 7.5, "ultra": 7.5},
    "blender": {"basic": 0.35, "standard": 0.8, "best": 1.4, "high": 9.0, "ultra": 36.0},
    "gpu": {"basic": 0.09, "standard": 0.12, "best": 0.16, "high": 1.1, "ultra": 4.0},   # R4, Apple M3
}
# pictures in a scene before a board has rendered it once: the sample board's (stills at 1600 x 1000, videos at 24 fps)
FIRST_FRAMES: Dict[str, int] = {"stills": 16, "explainer": 1950, "placer": 560, "station": 320}
SCENES = ("stills", "explainer", "placer", "station")
_LOCK = threading.Lock()


def path() -> str:
    from .settings import home
    return os.path.join(home(), "render_times.json")


def _load() -> Dict[str, Any]:
    try:
        with open(path(), encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(path()), exist_ok=True)
    tmp = path() + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path())


def record(engine: str, quality: str, w: int, h: int, pictures: int, seconds: float) -> None:
    """A run rendered ``pictures`` of w x h with ``engine`` at ``quality`` in ``seconds`` (wall time, all workers)."""
    if pictures <= 0 or seconds <= 0 or w <= 0 or h <= 0:
        return
    spmp = seconds / pictures / (w * h / 1e6)
    with _LOCK:
        d = _load()
        rates = d.setdefault("rates", {})
        k = "%s|%s" % (engine, quality)
        old = rates.get(k) or {}
        n = int(old.get("pictures") or 0)
        # a running average weighted by pictures, the older half forgotten every 2000 pictures
        wt = min(0.85, pictures / float(pictures + min(n, 2000))) if n else 1.0
        val = spmp if not n else (1 - wt) * float(old.get("s_per_mp") or spmp) + wt * spmp
        rates[k] = {"s_per_mp": round(val, 4), "pictures": n + pictures}
        try:
            _save(d)
        except OSError:
            pass


def per_picture(engine: str, quality: str, w: int, h: int) -> Tuple[float, bool]:
    """(seconds per picture of w x h, measured here?)."""
    r = (_load().get("rates") or {}).get("%s|%s" % (engine, quality)) or {}
    if r.get("s_per_mp"):
        return float(r["s_per_mp"]) * w * h / 1e6, True
    table = FIRST_GUESS.get(engine) or FIRST_GUESS["kicad"]
    return float(table.get(quality, table["standard"])) * w * h / 1e6, False


def _board_key(board: str) -> str:
    return hashlib.sha1(os.path.abspath(board).replace("\\", "/").lower().encode("utf-8")).hexdigest()[:16]


def remember_frames(board: str, scene: str, pictures: int, fps: Optional[float] = None) -> None:
    """How many pictures ``scene`` of this board took (at ``fps`` for a video)."""
    if scene not in SCENES or pictures <= 0:
        return
    with _LOCK:
        d = _load()
        b = d.setdefault("boards", {}).setdefault(_board_key(board), {})
        b[scene] = {"pictures": int(pictures), "fps": float(fps) if fps else None}
        boards = d["boards"]
        if len(boards) > 500:                      # the oldest boards forgotten
            for k in list(boards)[:len(boards) - 500]:
                boards.pop(k, None)
        try:
            _save(d)
        except OSError:
            pass


def frames(board: Optional[str], scene: str, fps: Optional[float] = None) -> Tuple[int, bool]:
    """(pictures ``scene`` will take, known from this board's last run?), scaled to ``fps`` for a video."""
    got = ((_load().get("boards") or {}).get(_board_key(board)) or {}).get(scene) if board else None
    if got and got.get("pictures"):
        n, f0 = int(got["pictures"]), got.get("fps")
        known = True
    else:
        n, f0, known = FIRST_FRAMES.get(scene, 0), (24.0 if scene != "stills" else None), False
    if fps and f0 and scene != "stills":
        n = int(round(n * float(fps) / float(f0)))
    return n, known


def estimate(engine: str, scenes: Dict[str, Dict[str, Any]], board: Optional[str] = None) -> Dict[str, Any]:
    """The time the chosen scenes will take: ``scenes`` = {scene: {"quality", "w", "h", "fps"?}}. Returns {"seconds",
    "scenes": {scene: {"pictures", "seconds", "measured", "known"}}, "measured": every rate measured here}."""
    out: Dict[str, Any] = {"seconds": 0.0, "scenes": {}, "measured": True}
    for sc, s in scenes.items():
        n, known = frames(board, sc, s.get("fps"))
        per, measured = per_picture(engine, str(s.get("quality") or "standard"), int(s.get("w") or 1280),
                                    int(s.get("h") or 720))
        out["scenes"][sc] = {"pictures": n, "seconds": round(n * per, 1), "measured": measured, "known": known}
        out["seconds"] += n * per
        out["measured"] = out["measured"] and measured
    out["seconds"] = round(out["seconds"], 1)
    return out


def words(seconds: float) -> str:
    """'about 40 s', 'about 12 min', 'about 2 h 10 min'."""
    s = max(0.0, float(seconds))
    if s < 90:
        return "about %d s" % max(1, int(round(s / 5.0) * 5 or round(s)))
    m = s / 60.0
    if m < 90:
        return "about %d min" % int(round(m))
    h, mm = divmod(int(round(m / 5.0) * 5), 60)
    return "about %d h%s" % (h, (" %d min" % mm) if mm else "")
