#!/usr/bin/env python3
"""Check a run's pictures (CI, 1.3.2 R1/W1): every picture that shows a jig or a placer exists and shows it.

    python3 tools/check_pictures.py OUT_DIR [--builtin] [--gpu] [--video NAME ...]

Reads OUT_DIR/visuals: jig_iso, jig_exploded, jig_assembled, every jig2_* step picture and every placer_* picture
must show their jig-orange; ``--builtin``: render.log must say PCB TestKit's own renderer drew them (a run where KiCad
was made to leave the toolkit's meshes out); ``--video``: these MP4 files must exist in OUT_DIR and not be empty.
Prints one line per picture and exits 1 when one is missing or shows no jig.
"""
import argparse
import glob
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbtestkit.renderdoc import jig_visible  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("out")
    ap.add_argument("--builtin", action="store_true")
    ap.add_argument("--gpu", action="store_true", help="drawn by the built-in renderer on the GPU (R4)")
    ap.add_argument("--video", nargs="*", default=[])
    a = ap.parse_args(argv)
    vis = os.path.join(a.out, "visuals")
    log = ""
    try:
        with open(os.path.join(vis, "render.log"), encoding="utf-8") as fh:
            log = fh.read()
    except OSError:
        print("no render.log in %s" % vis)
        return 1
    want = ["jig_iso", "jig_exploded", "jig_assembled"]
    want += sorted(os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(vis, "jig2_*.png")))
    want += sorted(os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(vis, "placer_*.png")))
    if not any(w.startswith("placer_") for w in want) and "placer" in log:
        want.append("placer_smd_top")
    bad = 0
    drawn, on_gpu = "", ""
    for ln in log.splitlines():
        # "drawn by PCB TestKit's own renderer on the GPU: ..." / "... on the processor: ..." (1.4.0), or the older
        # "drawn by PCB TestKit's own renderer: ..."
        if ln.startswith("drawn by PCB TestKit's own renderer") and ":" in ln:
            drawn += " " + ln
            if ln.startswith("drawn by PCB TestKit's own renderer on the GPU:"):
                on_gpu += " " + ln
    for name in dict.fromkeys(want):
        png = os.path.join(vis, name + ".png")
        if not os.path.exists(png):
            print("MISSING  %s" % name)
            bad += 1
            continue
        ok, share = jig_visible(png)
        mine = (" " + name + ".png") in drawn.replace(",", " ").replace(":", ": ")
        gpu = (" " + name + ".png") in on_gpu.replace(",", " ").replace(":", ": ")
        print("%-8s %-24s jig share %.4f  %s" % ("ok" if ok else "NO JIG", name, share,
                                                   "built-in renderer, GPU" if gpu else
                                                   "built-in renderer" if mine else "KiCad"))
        if not ok:
            bad += 1
        if a.builtin and not mine:
            print("         %s was not drawn by the built-in renderer" % name)
            bad += 1
        if a.gpu and not gpu:
            print("         %s was not drawn on the GPU" % name)
            bad += 1
    for v in a.video:
        p = os.path.join(a.out, v)
        size = os.path.getsize(p) if os.path.exists(p) else 0
        print("%-8s %s (%d bytes)" % ("ok" if size > 50000 else "MISSING", v, size))
        bad += size <= 50000
    print("render.log:", log.splitlines()[2] if len(log.splitlines()) > 2 else "")
    print("%d problem(s)" % bad)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
