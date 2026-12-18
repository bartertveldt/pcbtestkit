#!/usr/bin/env python3
"""Open the plugin's windows with KiCad's Python, visit every page, picture each and check what they save (U2).

    <KiCad's python> tools/ui_smoke.py BOARD.kicad_pcb [--shots DIR] [--baseline settings.json] [--second BOARD2]
                                       [--size WxH] [--generate | --generate-all] [--plugin-dir DIR]
                                       [--wait-video SECONDS] [--home DIR]

The one-board window: every page of its tree of menus is shown and pictured (DIR/board-NN-<page>.png), the summary
refreshed, the settings collected; with --baseline they are compared with a pcbtestkit.json the earlier dialog saved
for the same untouched board (every key there must come out the same). The catalog window: the board (and --second)
added, a board's node opened (every page of its own under it), every page pictured (DIR/catalog-NN-<page>.png), and
nothing saved when nothing changed. The Printers window (in a settings folder of the run's own): a printer added from
a preset with an add-on and a changed parameter, a clash of add-ons refused, saved, offered on the Printer page
(DIR/printers-NN-*.png). Every page, its Advanced settings open too, must fit the window's width (no
sideways scrolling; --size 984x728 tries a 1024 x 768 screen). Exits 1 on any failure. Needs wx (KiCad's Python) and a desktop session.

--plugin-dir tests an installed package instead of this checkout: the folder KiCad's Plugin and Content Manager made
(tools/pcm_install.py), imported as KiCad imports it (its folder's name as the package, its __init__ registering the
toolbar buttons). --generate-all presses Generate with the pictures and the video as a person leaves them on (the video
a background job in KiCad's Python); --wait-video waits for that job and checks the MP4.
"""
import argparse
import json
import os
import sys
import traceback
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = "pcbtk_ui"


def load_plugin(plugin_dir=""):
    """The plugin's modules under a package of their own, without the package's __init__ (that registers the action
    plugins with a running KiCad). With ``plugin_dir`` (an installed package): imported as KiCad imports it, its
    folder's name the package, its __init__ run; a failure it logs instead of raising (it never breaks KiCad's loading)
    is raised here."""
    global PKG
    import importlib
    if plugin_dir:
        import logging
        plugin_dir = os.path.abspath(plugin_dir)
        PKG = os.path.basename(plugin_dir)
        if ROOT in [os.path.abspath(p or ".") for p in sys.path]:
            sys.path = [p for p in sys.path if os.path.abspath(p or ".") != ROOT]
        sys.path.insert(0, os.path.dirname(plugin_dir))
        errors = []
        h = logging.Handler(logging.ERROR)
        h.emit = lambda rec: errors.append(rec.getMessage())
        logging.getLogger("pcbtestkit").addHandler(h)
        registered = []
        try:
            import pcbnew                   # outside a running KiCad its register() aborts: the buttons are recorded
            pcbnew.ActionPlugin.register = lambda self: registered.append(self)
        except ImportError:
            pcbnew = None
        mod = importlib.import_module(PKG)
        logging.getLogger("pcbtestkit").removeHandler(h)
        if errors:
            raise RuntimeError("the installed plugin did not load:\n" + "\n".join(errors))
        if os.path.dirname(os.path.abspath(mod.__file__)) != plugin_dir:
            raise RuntimeError("imported %s, not the installed %s" % (mod.__file__, plugin_dir))
        if pcbnew is not None:
            if len(registered) != 2:
                raise RuntimeError("the plugin registered %d toolbar button(s), not 2" % len(registered))
            for ap in registered:
                icon = getattr(ap, "icon_file_name", "")
                if not ap.name or not callable(getattr(ap, "Run", None)) or not os.path.isfile(icon) or \
                        not os.path.abspath(icon).startswith(plugin_dir):
                    raise RuntimeError("toolbar button %r: no Run, or its icon %r is not in the plugin" % (ap.name, icon))
                print("toolbar button: %s (icon %s)" % (ap.name, os.path.relpath(icon, plugin_dir)))
            print("KiCad's pcbnew %s" % pcbnew.GetBuildVersion())
        else:
            print("no pcbnew in this Python: the plugin's __init__ registered nothing")
    else:
        pkg = types.ModuleType(PKG)
        pkg.__path__ = [ROOT]
        sys.modules[PKG] = pkg
    return (importlib.import_module(PKG + ".plugin.dialog"), importlib.import_module(PKG + ".plugin.environment_dialog"))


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
    ap.add_argument("--generate-all", action="store_true",
                    help="press Generate with the pictures and the video on (the video a background job)")
    ap.add_argument("--plugin-dir", default="", help="test this installed package (see tools/pcm_install.py)")
    ap.add_argument("--wait-video", type=float, default=0.0,
                    help="after the windows: wait up to this many seconds for the video job, check the MP4")
    ap.add_argument("--home", default="", help="PCB TestKit's settings folder for the run (default: a new temporary one)")
    a = ap.parse_args(argv)
    a.generate = a.generate or a.generate_all
    import wx
    dialog, envd = load_plugin(a.plugin_dir)
    app = wx.App(False)
    fails = []
    state = {}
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
                    found.append((r.x - left + r.width, "%s %r at %d, %d wide, %d line(s), wrapped to %s" % (
                        type(ch).__name__, lab[:30].replace("\n", " "), r.x - left, r.width, lab.count("\n") + 1,
                        getattr(ch, "_pcbtk_wrapped", "-"))))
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

    def printers_window(dlg, bs):
        """1.4.0: the Printers window (your catalog, in a settings folder of this run's own): the default setup,
        a printer added from a preset with an add-on and a changed parameter, a clash refused, saved; the board's
        Printer page offers them."""
        import importlib
        PR = importlib.import_module(PKG + ".pcbtestkit.printer")
        PrintersDialog = importlib.import_module(PKG + ".plugin.printers_dialog").PrintersDialog
        pd = PrintersDialog(dlg, os.path.dirname(os.path.abspath(a.board)))
        pd.Show()
        if a.size:
            pd.SetSize(wx.Size(*[int(v) for v in a.size.lower().split("x")]))
            pd.Layout()
        wx.SafeYield()
        grab(pd, "printers-00-empty")
        pd.on_add(None)
        wx.SafeYield()
        grab(pd, "printers-01-default-setup")
        e = pd._entry()
        if not e or e.get("preset") != PR.DEFAULT_SETUP["preset"]:
            fails.append("printers: Add does not start from the default setup")
        pd.brand.SetStringSelection("Bambu Lab")
        pd.on_brand(None)
        pd.model.SetSelection(pd.model_ids.index("bambu-x1c"))
        pd.on_model(None)
        ev = wx.CommandEvent(wx.wxEVT_CHECKLISTBOX)
        ev.SetInt(pd.addon_ids.index("bambu-ams"))
        pd.addons.Check(ev.GetInt(), True)
        pd.on_addon(ev)
        pd.name.ChangeValue("Lab X1C")
        pd.pid.ChangeValue("lab-x1c")
        pd.adv.Expand()
        pd.right.Layout()
        pd.right.FitInside()
        pd._apply()
        pd.fields["chamber.max_c"].ChangeValue("45")
        pd._apply()
        pd._refresh()
        wx.SafeYield()
        for _ in range(3):                                 # as after a click: the page wraps its texts again
            wx.SafeYield()
        grab(pd, "printers-02-x1c-ams-advanced")
        if pd.right.GetVirtualSize().width > pd.right.GetClientSize().width + 2:
            fails.append("printers: the window scrolls sideways (%d in %d); widest: %s" % (
                pd.right.GetVirtualSize().width, pd.right.GetClientSize().width, widest(pd.right)))
        pd.on_add(None)                                     # a second one: INDX with the HT hotend can't be
        e2 = pd._entry()
        e2["addons"] = ["prusa-indx-4", "prusa-ht-hotend"]
        pd._fill_addons(e2["preset"], e2["addons"])
        pd._refresh()
        if "can't go with" not in pd.problem.GetLabel():
            fails.append("printers: INDX with the HT hotend was not refused (%r)" % pd.problem.GetLabel()[:200])
        wx.SafeYield()
        grab(pd, "printers-03-clash")
        e2["addons"] = list(PR.DEFAULT_SETUP["addons"])
        pd._fill_addons(e2["preset"], e2["addons"])
        pd._refresh()
        said = []
        wx.MessageBox = lambda *x, **k: said.append(x[0] if x else "") or wx.OK
        pd.EndModal = lambda code: said.append("closed %s" % code)
        pd.on_save(None)
        cat_ = PR.catalog()
        ids = [x["id"] for x in cat_["printers"]]
        if ids != ["lab-x1c", "my-printer"]:
            fails.append("printers: saved %s (%s)" % (ids, said[-1:]))
        else:
            x1c = PR.your_printers()["lab-x1c"]
            if x1c["tools"] != 4 or x1c["chamber"]["max_c"] != 45 or x1c["name"] != "Lab X1C":
                fails.append("printers: the X1C was saved as %s, %s tools, chamber %s" % (
                    x1c["name"], x1c["tools"], x1c["chamber"]["max_c"]))
        pd.Destroy()
        print("printers window: %s saved" % ", ".join(ids))
        bs._printer_options()
        vals = [v for v, _l in bs.printer_opts]
        if vals[:3] != ["auto", "lab-x1c", "my-printer"]:
            fails.append("board window: the Printer page offers %s" % vals)
        bs.printer_ch.SetSelection(vals.index("lab-x1c"))
        bs._on_printer()
        if (dlg.collect().get("printer")) != "lab-x1c":
            fails.append("board window: the printer picked was not saved (%r)" % dlg.collect().get("printer"))
        dlg.goto("printer")
        wx.SafeYield()
        grab(dlg, "board-printer-yours")
        bs.printer_ch.SetSelection(0)
        bs._on_printer()
        if "printer" in dlg.collect() and "printer" not in bs.user:
            fails.append("board window: auto written into pcbtestkit.json")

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
            unnamed = [k for k in bs.raw_ctl if k not in __import__(PKG + ".pcbtestkit.setting_texts",
                                                                      fromlist=["TEXTS"]).TEXTS]
            if unnamed:
                fails.append("board window: advanced settings without a plain name: %s" % unnamed[:6])
            print("advanced settings in the window: %d, on %d pages" % (len(bs.raw_ctl), len(panes)))
            printers_window(dlg, bs)
            if a.generate:
                # Generate as a person would: the settings saved, the pipeline run, the "done" window answered
                for k in ("visuals", "video"):
                    bs.outs[k].SetValue(a.generate_all)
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
                    if a.generate_all:
                        print("\n".join(answered[-1:]))
                        state["out"] = out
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
    # your printers (1.4.0) go to a settings folder of this run's own: the real catalog is never touched
    import tempfile
    if a.home and os.path.isdir(a.home) and os.listdir(a.home):
        print("--home must be a new or empty folder: %s" % a.home)
        return 2
    os.environ["PCBTESTKIT_HOME"] = a.home or tempfile.mkdtemp(prefix="pcbtk_ui_home_")
    os.makedirs(os.environ["PCBTESTKIT_HOME"], exist_ok=True)
    # a real main loop, as in KiCad (Generate's modal progress window needs one); a hidden window keeps it running
    keep = wx.Frame(None)
    wx.CallLater(200, run)
    app.MainLoop()
    late = []
    if a.wait_video and state.get("out"):
        late += wait_video(state["out"], a.wait_video, PKG)
    if a.plugin_dir:                    # the installed package ran, nothing of this checkout (but this script)
        tools = os.path.join(ROOT, "tools") + os.sep
        mine = [n for n, m in list(sys.modules.items()) if (getattr(m, "__file__", None) or "").startswith(ROOT + os.sep)
                and not m.__file__.startswith(tools)]
        if mine:
            late.append("modules of the checkout were imported, not the installed package's: %s" % sorted(mine)[:8])
    for f in late:
        print("FAIL", f)
    fails.extend(late)
    return 1 if fails else 0


def wait_video(out, seconds, pkg):
    """Wait for Generate's background video job (another process, KiCad's Python) and check what it made."""
    import importlib
    import time
    vj = importlib.import_module(pkg + ".pcbtestkit.video_job")
    t0 = time.time()
    while vj.running(out) and time.time() - t0 < seconds:
        time.sleep(5)
    st = vj.status(out) or {}
    print("video job after %.0f s: %s" % (time.time() - t0, vj.describe(st) if st else "no status"))
    mp4 = [f for f in os.listdir(out) if f.endswith("-explainer.mp4")]
    if vj.running(out):
        return ["the video job is still running after %.0f s" % seconds]
    if not mp4 or os.path.getsize(os.path.join(out, mp4[0])) < 100000:
        log = os.path.join(out, "visuals", vj.LOG)
        tail = open(log, encoding="utf-8", errors="replace").read()[-1500:] if os.path.exists(log) else "no log"
        return ["the video job made no explainer video: %s\n%s" % (vj.describe(st) if st else "-", tail)]
    print("video: %s, %d bytes" % (mp4[0], os.path.getsize(os.path.join(out, mp4[0]))))
    return []


if __name__ == "__main__":
    sys.exit(main())
