#!/usr/bin/env python3
"""Open the plugin's windows with KiCad's Python, visit every page, picture each and check what they save (U2).

    <KiCad's python> tools/ui_smoke.py BOARD.kicad_pcb [--shots DIR] [--baseline settings.json] [--second BOARD2]
                                       [--size WxH] [--generate]

The one-board window: every page of its tree of menus is shown and pictured (DIR/board-NN-<page>.png), the summary
refreshed, the settings collected; with --baseline they are compared with a pcbtestkit.json the earlier dialog saved
for the same untouched board (every key there must come out the same). The catalog window: the board (and --second)
added, a board's node opened (every page of its own under it), every page pictured (DIR/catalog-NN-<page>.png), and
nothing saved when nothing changed. Every page, its Advanced settings open too, must fit the window's width (no
sideways scrolling; --size 984x728 tries a 1024 x 768 screen). Exits 1 on any failure. Needs wx (KiCad's Python) and a desktop session.
"""
import argparse
import json
import os
import sys
import traceback
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_plugin():
    """The plugin's modules under a package of their own, without the package's __init__ (that registers the action
    plugins with a running KiCad)."""
    pkg = types.ModuleType("pcbtk_ui")
    pkg.__path__ = [ROOT]
    sys.modules["pcbtk_ui"] = pkg
    import importlib
    return (importlib.import_module("pcbtk_ui.plugin.dialog"), importlib.import_module("pcbtk_ui.plugin.environment_dialog"))


def slug(text):
    return "".join(c if c.isalnum() else "-" for c in text.lower()).strip("-")[:40]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("board")
    ap.add_argument("--shots", default="")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--second", default="")
    ap.add_argument("--size", default="",
                    help="WxH: open both windows this size (e.g. 984x728, a 1024 x 768 screen) instead of their own")
    ap.add_argument("--generate", action="store_true",
                    help="also press Generate (no pictures, no video) and check the guide is written")
    a = ap.parse_args(argv)
    import wx
    dialog, envd = load_plugin()
    app = wx.App(False)
    fails = []
    shots = []
    if a.shots:
        os.makedirs(a.shots, exist_ok=True)

    def grab(win, name):
        if not a.shots:
            return
        win.Update()
        wx.SafeYield()
        w, h = win.GetSize()
        dc = wx.WindowDC(win)
        bmp = wx.Bitmap(w, h)
        mdc = wx.MemoryDC(bmp)
        mdc.Blit(0, 0, w, h, dc, 0, 0)
        mdc.SelectObject(wx.NullBitmap)
        path = os.path.join(a.shots, name + ".png")
        bmp.SaveFile(path, wx.BITMAP_TYPE_PNG)
        shots.append(path)

    def widest(pg):
        """What reaches furthest right on a page (not the lines and panels that only stretch to its width)."""
        left = pg.GetScreenPosition().x - pg.CalcUnscrolledPosition(wx.Point(0, 0)).x
        found = []

        def visit(w):
            for ch in w.GetChildren():
                if not ch.IsShown() or isinstance(ch, wx.TopLevelWindow):
                    continue
                if type(ch) not in (wx.StaticLine, wx.Panel, wx.Window, wx.ScrollBar, wx.StaticBox) and \
                        not isinstance(ch, wx.CollapsiblePane):
                    r = ch.GetScreenRect()
                    lab = ch.GetLabel() if hasattr(ch, "GetLabel") else ""
                    found.append((r.x - left + r.width, "%s %r at %d, %d wide" % (
                        type(ch).__name__, lab[:30].replace("\n", " "), r.x - left, r.width)))
                visit(ch)
        visit(pg)
        return "; ".join(t for _r, t in sorted(found, reverse=True)[:3])

    def walk(win, book, prefix):
        names = []
        i = 0
        while i < book.GetPageCount():          # opening a catalog board adds its pages as it goes
            book.SetSelection(i)
            win.Update()
            wx.SafeYield()
            names.append(book.GetPageText(i))
            grab(win, "%s-%02d-%s" % (prefix, i, slug(book.GetPageText(i))))
            pg = book.GetPage(i)
            panes = [w for w in pg.GetChildren() if isinstance(w, wx.CollapsiblePane)]
            for cp in panes:                                   # nothing wider than the window, folded or open
                cp.Expand()
            pg.Layout()
            pg.FitInside()
            for _ in range(3):                                 # as after a click: the page wraps its texts again
                wx.SafeYield()
            vw, cw = pg.GetVirtualSize().width, pg.GetClientSize().width
            if vw > cw + 2:
                fails.append("%s: page '%s' is %d px wide in a %d px window (cut off on the right); widest: %s"
                             % (prefix, book.GetPageText(i), vw, cw, widest(pg)))
            for cp in panes:
                cp.Collapse()
            pg.Layout()
            pg.FitInside()
            if a.shots and panes and prefix == "board":        # and once with its advanced settings open
                for cp in panes:
                    cp.Expand()
                    cp.GetParent().Layout()
                pg.FitInside()
                grab(win, "%s-%02d-%s-advanced" % (prefix, i, slug(book.GetPageText(i))))
                for cp in panes:
                    cp.Collapse()
                pg.FitInside()
            i += 1
        return names

    def run():
        try:
            # ---- the one-board window
            dlg = dialog.MainDialog(None, a.board)
            dlg.Show()
            if a.size:
                dlg.SetSize(wx.Size(*[int(v) for v in a.size.lower().split("x")]))
                dlg.Layout()
                wx.SafeYield()
            wx.SafeYield()
            names = walk(dlg, dlg.book, "board")
            print("board window: %d pages: %s" % (len(names), ", ".join(names)))
            want = {"Overview", "Board checks", "Weak points", "Test plan", "Power and rails", "Programming",
                    "Stacked boards", "Fixture", "Test environment", "Solder jigs", "Jig pair and hinge",
                    "Materials and heat", "Drop-in placer", "Assembly (SMD)", "Printer", "Pictures and video",
                    "Datasheets", "Costs and timing", "AI assistant"}
            if want - set(names):
                fails.append("board window: pages missing: %s" % sorted(want - set(names)))
            dlg.goto("jig_pair")
            if dlg.book.GetCurrentPage() is not dlg.bs.pages["jig_pair"]:
                fails.append("board window: goto('jig_pair') did not show that page")
            dlg.bs.refresh_summary()
            empty = [k for k, t in dlg.bs.summary_rows if not t.GetLabel().strip()]
            if empty:
                fails.append("board window: empty summary lines: %s" % empty)
            u = dlg.collect()
            if dlg.bs.problems:
                fails.append("board window: problems collecting: %s" % dlg.bs.problems)
            if dlg.bs.changed():
                fails.append("board window: an untouched window says it changed")
            if a.baseline:
                with open(a.baseline, encoding="utf-8") as fh:
                    base = json.load(fh)
                diff = []
                for k, v in base.items():
                    if k == "fixture":       # the nest choice was saved from the paste-nest control before 1.3.3
                        v = dict(v, nest=u.get("fixture", {}).get("nest"))
                    if json.dumps(v, sort_keys=True, default=str) != json.dumps(u.get(k), sort_keys=True, default=str):
                        diff.append(k)
                if diff:
                    fails.append("board window: settings differ from the baseline in %s" % diff)
                    for k in diff:
                        print("  %s\n    before: %s\n    now:    %s" % (k, json.dumps(base[k], sort_keys=True)[:400],
                                                                      json.dumps(u.get(k), sort_keys=True)[:400]))
            # the advanced settings: every page has its folded section; a value is checked, saved when it changed,
            # and not written back when it is the default again
            bs = dlg.bs
            panes = [w for pg in bs.pages.values() for w in pg.GetChildren() if isinstance(w, wx.CollapsiblePane)]
            if len(panes) < 14:
                fails.append("board window: only %d pages have Advanced settings" % len(panes))
            ctl, kind = bs.raw_ctl["jig.resolution_mm"]
            ctl.SetValue("0.2")
            if (dlg.collect().get("jig") or {}).get("resolution_mm") != 0.2:
                fails.append("board window: Advanced 'Grid size' was not saved")
            if not bs.changed():
                fails.append("board window: a changed advanced setting is not seen as a change")
            ctl.SetValue("7")
            bs.problems = []
            dlg.collect()
            if not any("Grid size" in x for x in bs.problems):
                fails.append("board window: 7 mm grid accepted (allowed 0.1 to 1)")
            bs.problems = []
            ctl.SetValue("0.25")
            if "resolution_mm" in (dlg.collect().get("jig") or {}):
                fails.append("board window: the default written back into pcbtestkit.json")
            unnamed = [k for k in bs.raw_ctl if k not in __import__("pcbtk_ui.pcbtestkit.setting_texts",
                                                                      fromlist=["TEXTS"]).TEXTS]
            if unnamed:
                fails.append("board window: advanced settings without a plain name: %s" % unnamed[:6])
            print("advanced settings in the window: %d, on %d pages" % (len(bs.raw_ctl), len(panes)))
            if a.generate:
                # Generate as a person would: the settings saved, the pipeline run, the "done" window answered
                for k in ("visuals", "video"):
                    bs.outs[k].SetValue(False)
                out = os.path.join(os.path.dirname(os.path.abspath(a.board)), "ui_smoke_out")
                dlg.out_dir.SetPath(out)
                answered = []
                wx.MessageDialog.ShowModal = lambda self_: answered.append(self_.GetMessage()) or wx.ID_CANCEL
                wx.MessageBox = lambda *x, **k: answered.append(x[0] if x else "") or wx.OK
                dlg.on_generate(None)
                guide = [f for f in os.listdir(out) if f.endswith("-guide.html")] if os.path.isdir(out) else []
                if not guide:
                    fails.append("board window: Generate wrote no guide (%s)" % (answered[-1][:300] if answered else "-"))
                else:
                    print("Generate: %s" % (answered[-1].splitlines()[0] if answered else "done"))
                if not os.path.exists(bs.design.config_path):
                    fails.append("board window: Generate did not save pcbtestkit.json")
            dlg.Destroy()
            # ---- the catalog window
            cat = envd.CatalogDialog(None, a.board)
            cat.Show()
            if a.size:
                cat.SetSize(wx.Size(*[int(v) for v in a.size.lower().split("x")]))
                cat.Layout()
                wx.SafeYield()
            wx.SafeYield()
            if a.second:
                cat._set_boards(cat.boards + [os.path.abspath(a.second)])
            path = cat.boards[0]
            cat.book.SetSelection(cat.book.FindPage(cat.board_pages[path]))
            wx.SafeYield()
            cat._open_board(path)
            bs = cat.board_settings.get(path)
            if not bs:
                fails.append("catalog: the board's settings did not open")
            else:
                if "environment" in bs.pages:
                    fails.append("catalog: a board has its own test-environment page (the catalog's is for all)")
                if len(bs.pages) < 15:
                    fails.append("catalog: the board has only %d pages" % len(bs.pages))
            names = walk(cat, cat.book, "catalog")
            print("catalog window: %d pages: %s" % (len(names), ", ".join(names)))
            for want_ in ("Catalog", "Boards", "Outputs", "Long runs", "Test environment", "Station design", "Upgrades"):
                if want_ not in names:
                    fails.append("catalog: page %r missing" % want_)
            before = os.path.getmtime(bs.design.config_path) if bs and os.path.exists(bs.design.config_path) else None
            if not cat.save_boards():
                fails.append("catalog: saving the boards failed")
            after = os.path.getmtime(bs.design.config_path) if bs and os.path.exists(bs.design.config_path) else None
            if before != after:
                fails.append("catalog: an untouched board's pcbtestkit.json was written")
            req = cat.request("plan")
            if req["boards"] != cat.boards:
                fails.append("catalog: the plan request lists other boards")
            if a.second:
                cat._set_boards(cat.boards[:1])
                if len(cat.board_pages) != 1:
                    fails.append("catalog: removing a board left its node")
            cat.Destroy()
        except Exception:  # noqa: BLE001 - reported, then exit 1
            fails.append(traceback.format_exc())
        finally:
            print("%d picture(s)%s" % (len(shots), (" in " + a.shots) if a.shots else ""))
            for f in fails:
                print("FAIL", f)
            print("%d problem(s)" % len(fails))
            keep.Destroy()
            wx.CallAfter(app.ExitMainLoop)
    # a real main loop, as in KiCad (Generate's modal progress window needs one); a hidden window keeps it running
    keep = wx.Frame(None)
    wx.CallLater(200, run)
    app.MainLoop()
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
