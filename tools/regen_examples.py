#!/usr/bin/env python3
"""Regenerate the published examples in docs/examples (slow: about 35 minutes with the video; boards whose files
and the toolkit did not change are kept, and the others are made two at a time, --jobs).

    python3 tools/regen_examples.py                 all three, with the 3D-animated video
    python3 tools/regen_examples.py --no-video      minutes instead of half an hour
    python3 tools/regen_examples.py --only sample_sensor
    python3 tools/regen_examples.py --only station  the example test station with four board types
    python3 tools/regen_examples.py --only environment   a test environment for 128 boards (about two hours)
    python3 tools/regen_examples.py --only environment --environment-from DIR   publish an earlier build

Boards: the bundled sample (examples/sample_sensor) and KiCad's own demos pic_programmer, video and
tiny_tapeout, found next to kicad-cli (macOS app bundle, /usr/share/kicad/demos, Windows install) or in --demos.
tiny_tapeout is the showcase: a batch of four boards on one fixture, programmed at the same time over SWD while
the checks that need no firmware run, the production timing and the test shot with the tested copper lighting
up. It runs on a copy of the demo with the settings in SHOWCASE. station: the example test station
(examples/make_station.py) with the sample and three demos, each with its batch, and the station video.
environment: the catalog run; docs/examples/environment/.gitignore lists the few boards the repository keeps.
Needs KiCad 9+ (renders) and ffmpeg (video).
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


# settings written next to a copy of the demo before it is generated (pcbtestkit.json)
SHOWCASE = {
    # the sample shows what 1.3.0 adds: a batch of four, the magazine placer (with the printed paste stencil that
    # comes with it, the placer video and the clearing strip) and the fit-foil shots in the explainer
    "sample_sensor": {
        "batch": {"count": 4},
        "slide": {"enabled": True, "tray": "magazine"},
        "video": {"clay": "on"},
    },
    "tiny_tapeout": {
        "batch": {"count": 4},
        "testplan": {"max_channels": 12},
        "program": {"command": ["openocd", "-f", "interface/cmsis-dap.cfg", "-c", "adapter serial PROBE-{site}",
                                "-f", "target/rp2040.cfg", "-c", "program firmware.elf verify reset exit"],
                    "estimate_s": 25},
        "video": {"quality": "standard"},
        # its PDF datasheets in an example of your own style (examples/datasheet-style: logo, letterhead, Times)
        "datasheets": {"style": "datasheet-style/datasheet-style.json"},
    },
}
# folders copied next to a showcase board (relative to the repository)
SHOWCASE_FILES = {"tiny_tapeout": ["examples/datasheet-style"]}


def demos_dir(explicit=None):
    if explicit:
        return explicit
    from pcbtestkit.kicad_cli import find_kicad_cli
    cands = []
    cli = find_kicad_cli()
    if cli:
        app = os.path.dirname(os.path.dirname(cli))
        cands += [os.path.join(app, "SharedSupport", "demos"), os.path.join(os.path.dirname(app), "demos"),
                  os.path.join(os.path.dirname(os.path.dirname(app)), "demos"),
                  os.path.join(os.path.dirname(cli), "..", "share", "kicad", "demos")]
    cands += glob.glob("/Volumes/KiCad*/demos") + ["/usr/share/kicad/demos", "/usr/local/share/kicad/demos"]
    for c in cands:
        if os.path.isdir(os.path.join(c, "pic_programmer")):
            return os.path.normpath(c)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--demos", help="KiCad demos folder")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--only", action="append")
    ap.add_argument("--environment-from", help="environment: publish an existing build of the catalog (its folder) "
                                                "instead of building it again")
    ap.add_argument("--jobs", type=int, default=2, help="boards made at the same time (default 2; each one renders "
                                                       "with several workers too)")
    ap.add_argument("--force", action="store_true", help="make every board again, even when nothing it depends on "
                                                         "changed")
    a = ap.parse_args()
    demos = demos_dir(a.demos)
    boards = {"sample_sensor": os.path.join(ROOT, "examples", "sample_sensor", "sample_sensor.kicad_pcb")}
    if demos:
        boards["pic_programmer"] = os.path.join(demos, "pic_programmer", "pic_programmer.kicad_pcb")
        boards["video"] = os.path.join(demos, "video", "video.kicad_pcb")
        boards["tiny_tapeout"] = os.path.join(demos, "tiny_tapeout")
    else:
        print("KiCad demos not found (use --demos); only the sample board is regenerated")
    if not os.path.exists(boards["sample_sensor"]):
        subprocess.run([sys.executable, os.path.join(ROOT, "examples", "make_sample.py")], check=True)
    if demos and (not a.only or "station" in a.only):
        station(demos, a.no_video)
    if demos and (not a.only or "environment" in a.only):
        environment(demos, a.no_video, a.environment_from)
    todo = [(name, board) for name, board in boards.items() if not a.only or name in a.only]
    with ThreadPoolExecutor(max_workers=max(1, a.jobs)) as pool:       # B6: independent boards at the same time
        for line in pool.map(lambda nb: one_board(nb[0], nb[1], a), todo):
            print(line, flush=True)
    return 0


def stamp_of(board: str, name: str, a) -> str:
    """B6: what an example depends on: the board's files, its showcase settings, the toolkit's code and data, and
    the options. Unchanged: the example is kept as it is."""
    h = hashlib.sha256()
    src = board if os.path.isdir(board) else os.path.dirname(board)
    for root in (src, os.path.join(ROOT, "pcbtestkit")):
        for dp, dn, fn in sorted(os.walk(root)):
            dn[:] = sorted(d for d in dn if d not in ("__pycache__", "production_test", ".pcbtestkit"))
            for f in sorted(fn):
                if f.endswith((".kicad_pcb", ".kicad_sch", ".kicad_pro", ".py", ".json")):
                    with open(os.path.join(dp, f), "rb") as fh:
                        h.update(f.encode() + fh.read())
    for folder in SHOWCASE_FILES.get(name, []):
        for f in sorted(os.listdir(os.path.join(ROOT, folder))):
            with open(os.path.join(ROOT, folder, f), "rb") as fh:
                h.update(f.encode() + fh.read())
    h.update(json.dumps([SHOWCASE.get(name), bool(a.no_video)], sort_keys=True).encode())
    return h.hexdigest()


def one_board(name: str, board: str, a) -> str:
    out = os.path.join(ROOT, "docs", "examples", name)
    stamp = stamp_of(board, name, a)
    sfile = os.path.join(out, ".regen-stamp")
    try:
        with open(sfile, encoding="utf-8") as fh:
            if fh.read().strip() == stamp and not a.force:
                return "== %s unchanged (kept)" % name
    except OSError:
        pass
    if True:
        # keep the renders and their hashes (A8): a picture whose scene did not change is not rendered again
        keep = os.path.join(tempfile.mkdtemp(prefix="pcbtk_keep_"), "visuals")
        if os.path.isdir(os.path.join(out, "visuals")):
            shutil.copytree(os.path.join(out, "visuals"), keep)
        shutil.rmtree(out, ignore_errors=True)
        if os.path.isdir(keep):
            shutil.copytree(keep, os.path.join(out, "visuals"))
            shutil.rmtree(os.path.dirname(keep), ignore_errors=True)
        if name in SHOWCASE:                    # a copy of the demo with the showcase settings
            tmp = tempfile.mkdtemp(prefix="pcbtk_%s_" % name)
            src = board if os.path.isdir(board) else os.path.dirname(board)
            shutil.copytree(src, os.path.join(tmp, name))
            with open(os.path.join(tmp, name, "pcbtestkit.json"), "w", encoding="utf-8") as fh:
                json.dump(SHOWCASE[name], fh, indent=1)
            for folder in SHOWCASE_FILES.get(name, []):
                shutil.copytree(os.path.join(ROOT, folder), os.path.join(tmp, name, os.path.basename(folder)))
            board = os.path.join(tmp, name)
        cmd = [sys.executable, "-m", "pcbtestkit", "run", board, "-q", "--no-kicad", "--out", out,
               "--no-bed-files"]            # B5: the examples list their beds; the 3MFs would double their size
        if name != "sample_sensor":             # the fit-check STLs of a big board are large: one example has them
            cmd.append("--no-jig-fit-files")
        if not a.no_video:
            cmd.append("--video")
        print("==", name, "...", flush=True)
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        for junk in ("runner/results", "runner/__pycache__", ".pcbtestkit"):
            shutil.rmtree(os.path.join(out, junk), ignore_errors=True)
        for prl in glob.glob(os.path.join(out, "*.kicad_prl")):
            os.remove(prl)
        refresh_manifest(out)
        if r.returncode == 0:
            with open(sfile, "w", encoding="utf-8") as fh:
                fh.write(stamp)
        return "== %s %s" % (name, "OK" if r.returncode == 0 else "FAILED (exit %d): %s" % (
            r.returncode, (r.stderr or r.stdout)[-400:]))


def refresh_manifest(out: str) -> None:
    """MANIFEST.json again after the run's leftovers are cleared away (A9): it lists only the files published."""
    from pcbtestkit.datasheets import refresh_manifest as refresh
    refresh(out)


# the boards on the example station: four board types, each with the batch the station takes
STATION_BOARDS = ("stickhub", "royalblue54L_feather", "pic_programmer")


def station(demos: str, no_video: bool) -> None:
    """docs/examples/station: one test station, four board types, a fixture (and batch) per type."""
    st = os.path.join(ROOT, "examples", "station", "test_station.kicad_pcb")
    if not os.path.exists(st):
        subprocess.run([sys.executable, os.path.join(ROOT, "examples", "make_station.py")], check=True)
    out = os.path.join(ROOT, "docs", "examples", "station")
    shutil.rmtree(out, ignore_errors=True)
    projects = [os.path.join(ROOT, "examples", "sample_sensor")] + [os.path.join(demos, b) for b in STATION_BOARDS]
    cmd = [sys.executable, "-m", "pcbtestkit", "station", "run", st] + projects + ["--out", out, "-q"]
    if not no_video:
        cmd += ["--video", "all"]                 # every board type's explainer and the station video
    print("== station ...", flush=True)
    r = subprocess.run(cmd, cwd=ROOT)
    for junk in glob.glob(os.path.join(out, "*", "runner", "results")) + glob.glob(os.path.join(out, "*", ".pcbtestkit")) + \
            [os.path.join(out, "station_video"), os.path.join(out, "station_video_parts")]:
        shutil.rmtree(junk, ignore_errors=True)
    for prl in glob.glob(os.path.join(out, "*", "*.kicad_prl")) + glob.glob(os.path.join(out, "*", ".*.kicad_prl")) + \
            glob.glob(os.path.join(out, "*", ".pcbtestkit-station.json")):
        os.remove(prl)                          # KiCad's local settings, the run's resume stamps
    for board_dir in glob.glob(os.path.join(out, "*", "")):
        refresh_manifest(board_dir)             # every board's MANIFEST.json: only what is published
    print("== station", "OK" if r.returncode in (0, 1) else "FAILED (exit %d)" % r.returncode)


# the environment example: 110 generated boards + KiCad's demos. Every board's outputs together are about 3 GB, so
# the repository keeps the environment and station level and the board folders its .gitignore allows ("!" lines)
ENV_OUT = os.path.join(ROOT, "docs", "examples", "environment")
ENV_IGNORE = os.path.join(ENV_OUT, ".gitignore")


def env_keep(path: str = ENV_IGNORE) -> list:
    """The board folders the repository keeps of the catalog run: the ``!/stations/*/<folder>/`` lines of
    docs/examples/environment/.gitignore, so git and this script follow one list."""
    keep = []
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                m = re.match(r"!/stations/[^/]+/([^/\s]+)/?$", line.strip())
                if m and m.group(1) != "datasheets":      # the station board's datasheets, not a board
                    keep.append(m.group(1))
    except OSError:
        pass
    return keep


def environment(demos: str, no_video: bool, built: str = None) -> None:
    out = ENV_OUT
    if not built:
        sys.path.insert(0, os.path.join(ROOT, "examples"))
        import make_collection
        col = os.path.join(tempfile.mkdtemp(prefix="pcbtk_catalog_"), "generated")
        make_collection.main(col, count=110, seed=7)
        built = tempfile.mkdtemp(prefix="pcbtk_env_")
        vid = ["--video", "none"] if no_video else []
        print("== environment: 110 generated boards (about an hour), then KiCad's demos added ...", flush=True)
        subprocess.run([sys.executable, "-m", "pcbtestkit", "environment", "build", col, "--out", built,
                        "--name", "PCB TestKit catalog", "-q"] + vid, cwd=ROOT)
        subprocess.run([sys.executable, "-m", "pcbtestkit", "environment", "add", built, demos, "-q"] + vid, cwd=ROOT)
    keep = env_keep()
    if not no_video:
        film_boards(built, keep)
    publish_environment(built, out, keep)
    print("== environment OK:", out, "(the build with every board: %s)" % built)


def film_boards(built: str, keep) -> None:
    """The explainer video of every kept board (a build films only its stations): each board's outputs are made
    again the way the build made them (its station, batch, router and render settings), now with the video."""
    from pcbtestkit import station as S
    with open(os.path.join(built, "environment.json"), encoding="utf-8") as fh:
        env = json.load(fh)
    with open(os.path.join(built, "environment-spec.json"), encoding="utf-8") as fh:
        spec = json.load(fh)
    with open(os.path.join(built, "sources.json"), encoding="utf-8") as fh:
        sources = json.load(fh)["boards"]
    by = {b["folder"]: b for b in env["boards"]}
    cfg = dict({"visuals": spec["visuals"]} if spec.get("visuals") else {},
               **({"video": {"quality": spec["video_quality"]}} if spec.get("video_quality") else {})) or None
    for folder in keep:
        b = by.get(folder) or {}
        if not b.get("station") or folder not in sources:
            print("  %s: not on a station of this build, not filmed" % folder)
            continue
        sdir = os.path.join(built, "stations", b["station"])
        if glob.glob(os.path.join(sdir, folder, "*-explainer.mp4")):
            continue
        with open(os.path.join(sdir, "facility.json"), encoding="utf-8") as fh:
            fac = json.load(fh)
        with open(os.path.join(sdir, "station.json"), encoding="utf-8") as fh:
            sj = json.load(fh)
        row = next(r for r in sj["boards"] if r.get("folder") == folder)
        board = dict(row, project=os.path.normpath(os.path.join(built, sources[folder])))
        if b.get("entry"):
            board["entry"] = b["entry"]
        print("== environment: the explainer of %s ..." % folder, flush=True)
        res = S.board_outputs({"fac": fac, "board": board, "out_dir": sdir, "route": True, "visuals": True,
                               "board_videos": True, "router": spec.get("router") or None, "board_cfg": cfg,
                               "video_workers": os.cpu_count() or 2})
        if res.get("error") or not (res.get("outputs") or {}).get("video"):
            print("  %s: no video (%s)" % (folder, res.get("error") or (res.get("video") or {}).get("reason")))
            continue
        row["outputs"] = res["outputs"]
        with open(os.path.join(sdir, "station.json"), "w", encoding="utf-8") as fh:
            json.dump(sj, fh, indent=2)


def publish_environment(src: str, out: str, keep) -> None:
    """Copy an environment build for the repository: every environment and station level file, and the board
    folders in ``keep``; the pages link only to the boards that are there. The folder's .gitignore stays."""
    from pcbtestkit import environment as E
    from pcbtestkit.station import station_html
    rules = None
    if os.path.exists(os.path.join(out, ".gitignore")):
        with open(os.path.join(out, ".gitignore"), encoding="utf-8") as fh:
            rules = fh.read()
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    if rules is not None:
        with open(os.path.join(out, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write(rules)
    with open(os.path.join(src, "environment.json"), encoding="utf-8") as fh:
        env = json.load(fh)
    for f in os.listdir(src):
        p = os.path.join(src, f)
        if os.path.isfile(p) and not f.startswith("environment-job") and f != "sources.json":   # sources: local paths
            shutil.copy2(p, os.path.join(out, f))
    want = set(keep)
    kept = set()
    for st in env["stations"]:
        sdir = os.path.join(src, "stations", st["name"])
        odir = os.path.join(out, "stations", st["name"])
        os.makedirs(odir)
        for f in os.listdir(sdir):
            p = os.path.join(sdir, f)
            if os.path.isfile(p) and not f.endswith(".kicad_prl"):
                shutil.copy2(p, os.path.join(odir, f))
        if os.path.isdir(os.path.join(sdir, "datasheets")):    # A9: the station board's datasheet (page, JSON, PDF)
            shutil.copytree(os.path.join(sdir, "datasheets"), os.path.join(odir, "datasheets"))
        for b in st["boards"]:
            if b in want and os.path.isdir(os.path.join(sdir, b)):
                shutil.copytree(os.path.join(sdir, b), os.path.join(odir, b),
                                ignore=shutil.ignore_patterns("*.kicad_prl", "results", "__pycache__", ".pcbtestkit*",
                                                              "scenes", "video-job.*"))
                refresh_manifest(os.path.join(odir, b))        # only what is published
                kept.add(b)
        with open(os.path.join(odir, "station.json"), encoding="utf-8") as fh:
            sj = json.load(fh)
        for row in sj["boards"]:
            if row.get("folder") not in kept:
                row.pop("outputs", None)
        with open(os.path.join(odir, "station.json"), "w", encoding="utf-8") as fh:
            json.dump(sj, fh, indent=2)
        with open(os.path.join(odir, "station.html"), "w", encoding="utf-8") as fh:
            fh.write(station_html(sj, odir))
    for b in env["boards"]:
        if b["folder"] not in kept:
            b.pop("guide", None)
            b.pop("outputs_dir", None)
    with open(os.path.join(out, "environment.json"), "w", encoding="utf-8") as fh:
        json.dump(env, fh, indent=1)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as fh:
        fh.write(E.environment_html(env, out))
    E.link_stations(env, out)
    names = {b["folder"]: b.get("title") or b["name"] for b in env["boards"]}
    listed = "".join("* [%s](stations/%s/%s/%s-guide.html)\n" % (names.get(f, f), st["name"], f, f)
                     for st in env["stations"] for f in st["boards"] if f in kept
                     if os.path.exists(os.path.join(out, "stations", st["name"], f, f + "-guide.html")))
    with open(os.path.join(out, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("# A test environment for %d boards\n\n"
                 "Made with `pcbtestkit environment build` for 110 boards generated by `examples/make_collection.py` "
                 "(seed 7), then KiCad's demo projects added with `pcbtestkit environment add` (the station video "
                 "shows the demos after the boards it showed first). Start with [index.html](index.html), "
                 "[requirements.md](requirements.md), [constraints.md](constraints.md) (what limits every board) and "
                 "[upgrades.md](upgrades.md) (what an upgrade would gain and cost).\n\n"
                 "Everything at the environment and station level is here: the overview video, the stations' KiCad "
                 "boards, pages and videos, the ranking and every board's profile. Every board's own outputs (guide, "
                 "report, fixture, nest and clamp parts, jigs, runner) come to about 3 GB, so the repository keeps "
                 "%d boards, each with its explainer video:\n\n%s\n"
                 "[.gitignore](.gitignore) lists them; `python3 tools/regen_examples.py --only environment` makes "
                 "the catalog again and keeps the boards it lists.\n" % (len(env["boards"]), len(kept), listed))

if __name__ == "__main__":
    sys.exit(main())
