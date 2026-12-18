"""The one-board window inside KiCad's PCB editor (KiCad 6-10, SWIG plugin API): a tree of menus with every
setting (plugin/board_settings.py), Generate, and the way to the catalog of boards."""
from __future__ import annotations

import os
import pathlib
import sys
import traceback
import webbrowser

import wx

from ..pcbtestkit import __version__
from ..pcbtestkit.project import Design



def _fit_size(parent, w: int, h: int) -> wx.Size:
    """The dialog's size, no bigger than the screen it opens on (small laptop screens)."""
    try:
        idx = wx.Display.GetFromWindow(parent) if parent else 0
        area = wx.Display(idx if idx >= 0 else 0).GetClientArea()
        return wx.Size(min(w, area.width - 40), min(h, area.height - 40))
    except Exception:  # noqa: BLE001 - a size is never worth an error
        return wx.Size(w, h)


def _open_page(path: str) -> None:
    """Open a generated page in the browser (a proper file:// URL: Windows drive letters, spaces)."""
    webbrowser.open(pathlib.Path(path).resolve().as_uri())


def _open_folder(path: str) -> None:
    import subprocess
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", path])


class MainDialog(wx.Dialog):
    """One board: every setting in a tree of menus on the left (U2, 1.3.3), the page on the right, Generate below."""

    def __init__(self, parent, board_path: str):
        super().__init__(parent, title="PCB TestKit %s" % __version__, size=_fit_size(parent, 1180, 820),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX)
        from .board_settings import BoardSettings, add_pages
        self.board_path = board_path
        self.bs = BoardSettings(self, board_path, "board")
        self.design = self.bs.design
        root = wx.BoxSizer(wx.VERTICAL)
        self.book = wx.Treebook(self)
        add_pages(self.book, self.bs)
        for i in range(self.book.GetPageCount()):
            self.book.ExpandNode(i)
        self.bs.goto = self.goto
        self.book.Bind(wx.EVT_TREEBOOK_PAGE_CHANGED, self.on_page)
        tree = self.book.GetTreeCtrl()
        tree.SetMinSize(wx.Size(220, -1))
        root.Add(self.book, 1, wx.EXPAND | wx.ALL, 8)
        btns = wx.BoxSizer(wx.HORIZONTAL)
        save = wx.Button(self, label="Save settings")
        save.SetToolTip("Save these settings in pcbtestkit.json next to the board (nothing is made)")
        cat = wx.Button(self, label="Catalog of boards...")
        cat.SetToolTip("A test environment for many boards: every board's settings, the stations they all fit, every "
                       "fixture, guide and video")
        run = wx.Button(self, label="Generate")
        run.SetToolTip("Check the board and write the guide, report, fixture, jigs and runner (Enter)")
        close = wx.Button(self, wx.ID_CANCEL, "Close")
        run.SetDefault()
        self.SetMinSize(wx.Size(820, 560))
        save.Bind(wx.EVT_BUTTON, lambda e: self.bs.save(True))
        cat.Bind(wx.EVT_BUTTON, self.on_catalog)
        run.Bind(wx.EVT_BUTTON, self.on_generate)
        btns.Add(save, 0, wx.RIGHT, 6)
        btns.Add(cat, 0, wx.RIGHT, 6)
        btns.AddStretchSpacer()
        btns.Add(run, 0, wx.RIGHT, 6)
        btns.Add(close, 0)
        root.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        self.SetSizer(root)
        self.book.SetSelection(0)

    # the pages' controls are the settings' (the generate code below reads a few of them)
    @property
    def out_dir(self):
        return self.bs.out_dir

    @property
    def kicad_checks(self):
        return self.bs.kicad_checks

    def collect(self):
        return self.bs.collect()

    def save_settings(self, notify=False):
        return self.bs.save(notify)

    def goto(self, key: str) -> None:
        p = self.bs.pages.get(key)
        if p is not None:
            self.book.SetSelection(self.book.FindPage(p))

    def on_page(self, evt):
        if self.book.GetCurrentPage() is self.bs.pages.get("overview"):
            self.bs.refresh_summary()
        evt.Skip()

    def on_catalog(self, _evt):
        from .environment_dialog import CatalogDialog
        if self.bs.changed() and not self.bs.save():
            return
        dlg = CatalogDialog(self, self.board_path)
        dlg.ShowModal()
        dlg.Destroy()

    def on_generate(self, _evt):
        from ..pcbtestkit.pipeline import run_pipeline
        if not self.save_settings():
            return
        prog = wx.ProgressDialog("PCB TestKit", "Starting...", 100, self, wx.PD_APP_MODAL | wx.PD_AUTO_HIDE)
        try:
            d = Design.load(self.board_path)
            # the video renders in a background job afterwards (its own progress window), so KiCad stays usable
            want_video = bool((d.cfg.get("outputs") or {}).get("video"))
            res = run_pipeline(d, out_dir=self.out_dir.GetPath(),
                               progress=lambda m, f: prog.Update(min(99, int(f * 100)), m),
                               include_kicad=self.kicad_checks.GetValue(), outputs={"video": False})
        except Exception:
            prog.Destroy()
            wx.MessageBox(traceback.format_exc(), "PCB TestKit - error", wx.ICON_ERROR)
            return
        prog.Destroy()
        s = res["summary"]
        if res["paths"].get("fixture"):
            rt = res.get("fixture_routing") or {}
            left = rt.get("unrouted_connections")
            if rt and not left:
                nxt = "Fixture board: %s is routed. Open it in KiCad, run DRC and order it." % os.path.basename(res["paths"]["fixture"])
            elif rt:
                nxt = ("Fixture board: the router left %d of %d connection(s) unrouted in %s. Route them in KiCad, run DRC "
                       "and order it." % (left, rt.get("connections", 0), os.path.basename(res["paths"]["fixture"])))
            else:
                nxt = "Fixture board: open %s in KiCad, route it and order it." % os.path.basename(res["paths"]["fixture"])
        elif res["paths"].get("probe_points"):
            nxt = "Your fixture: the probe points are in %s." % os.path.basename(res["paths"]["probe_points"])
        else:
            nxt = "No fixture: the guide lists the test points and limits for a manual test."
        vid = res.get("video")
        if want_video:
            from ..pcbtestkit.video_job import launch
            job = launch(self.board_path, res["out_dir"])
            if job.get("ok"):
                nxt += ("\n\nThe explainer video is being rendered in the background%s; KiCad stays usable. It appears "
                        "as %s-explainer.mp4 when it is done." % (" (see its progress window)" if job.get("window") else
                                                                 " (progress: visuals/video-job.log)", d.board.name))
            else:
                nxt += "\n\nThe video was not started: %s" % job.get("reason")
        elif vid and vid.get("ok"):
            nxt += "\n\nVideo: %s" % os.path.basename(vid["path"])
        elif vid:
            nxt += ("\n\nThe video could NOT be made: %s\nThe whole error is in %s. The frames rendered so far are kept "
                    "in visuals/scenes: generate again with the same settings and they are reused, so only the MP4 is "
                    "made again." % (vid.get("reason"), os.path.basename(vid.get("error_file") or "")))
        failed = [w for w in res.get("warnings") or [] if "picture(s) failed or were left out" in w]
        if failed:                               # B7: never silently: say how many and where the reasons are
            nxt += "\n\n" + failed[0].replace("see visuals/render.log", "see visuals/render.log for why")
        msg = ("%s - score %d/100\n%s\n\nTest coverage: %s%% of nets\n\nFiles written to:\n%s\n\n%s\n\nThe production "
               "guide is the place to start: it links the findings report, the files and the video.") % (
            s["verdict"].upper(), s["score"], ", ".join("%d %s" % (v, k) for k, v in s["counts"].items() if v),
            res["coverage"]["percent"], res["out_dir"], nxt)
        page = res["paths"].get("guide") or res["paths"].get("report")
        dlg = wx.MessageDialog(self, msg, "PCB TestKit - done", wx.YES_NO | wx.CANCEL | wx.ICON_INFORMATION)
        dlg.SetYesNoCancelLabels("Open the guide", "Open the folder", "Close")
        ans = dlg.ShowModal()
        dlg.Destroy()
        if ans == wx.ID_YES and page:
            _open_page(page)
        elif ans == wx.ID_NO:
            _open_folder(res["out_dir"])
