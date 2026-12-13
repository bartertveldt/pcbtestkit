"""The catalog of boards: a test environment over many boards, every board with its own settings (U2, 1.3.3).

A tree of menus. Catalog: the boards (a folder is searched for every project in it; each board opens with every
setting of its own, the same pages as the one-board window, saved in its pcbtestkit.json), the outputs, long runs.
Test environment: new stations, an existing environment or a station board of your own, the stations' design,
upgrades. Plan shows which stations and which board where in a minute or two; Build makes everything (stations, every
board's fixture, guide and jigs, the swap videos) in a background job with a progress window, so KiCad stays usable.
For long runs the job can keep the computer awake, also with the lid closed, and let it sleep when done.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import wx

from ..pcbtestkit import __version__
from ..pcbtestkit import environment as E


def _open(path: str) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", path])


class CatalogDialog(wx.Dialog):
    """The catalog of boards (U2, 1.3.3): a tree of menus. Catalog: the boards (each with every setting of its own,
    as in the one-board window), the outputs, long runs. Test environment: the stations, their design, upgrades."""

    def __init__(self, parent, start_board: str = ""):
        from .dialog import _fit_size
        super().__init__(parent, title="PCB TestKit %s - catalog of boards" % __version__,
                         size=_fit_size(parent, 1240, 860), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX)
        self.boards: list = []
        self.board_pages: dict = {}                       # board path -> its node's page
        self.board_settings: dict = {}                    # board path -> BoardSettings, once opened
        self._busy = False
        spec = E.default_spec()
        root = wx.BoxSizer(wx.VERTICAL)
        self.book = wx.Treebook(self)
        self.book.GetTreeCtrl().SetMinSize(wx.Size(240, -1))
        mk = self._page

        # ---- Catalog -------------------------------------------------------------------------------------
        p0, s0 = mk("Catalog of boards", "Every board gets a fixture for the same test station(s): the stations are "
                    "designed from what all boards need (analog inputs, supplies, CAN, UART, I2C, USB, Ethernet, "
                    "RS-485, plate size). Open a board below to change its own settings, as in the one-board window.")
        from .board_settings import wraps
        self.summary = wraps(wx.StaticText(p0, label=""))
        s0.Add(self.summary, 0, wx.ALL, 12)
        self.book.AddPage(p0, "Catalog")
        self.p_catalog = p0

        p1, s1 = mk("Boards", "The KiCad projects in this catalog. Each board is in the tree below: open it to change "
                    "its own settings (saved in its pcbtestkit.json).")
        self.list = wx.ListBox(p1, style=wx.LB_EXTENDED, size=(-1, 260))
        self.list.SetMinSize(wx.Size(300, 260))                  # long paths scroll inside the list
        s1.Add(self.list, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        row = wx.WrapSizer(wx.HORIZONTAL)
        b_dir = wx.Button(p1, label="Add a folder (all projects in it)...")
        b_files = wx.Button(p1, label="Add projects...")
        b_del = wx.Button(p1, label="Remove")
        b_clear = wx.Button(p1, label="Clear")
        b_open = wx.Button(p1, label="Open its settings")
        for b in (b_dir, b_files, b_del, b_clear, b_open):
            row.Add(b, 0, wx.RIGHT | wx.BOTTOM, 6)
        s1.Add(row, 0, wx.EXPAND | wx.ALL, 12)
        self.count = wx.StaticText(p1, label="")
        s1.Add(self.count, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        b_dir.Bind(wx.EVT_BUTTON, self.on_add_dir)
        b_files.Bind(wx.EVT_BUTTON, self.on_add_files)
        b_del.Bind(wx.EVT_BUTTON, self.on_remove)
        b_clear.Bind(wx.EVT_BUTTON, lambda e: self._set_boards([]))
        b_open.Bind(wx.EVT_BUTTON, self.on_open_board)
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, self.on_open_board)
        self.book.InsertSubPage(self.book.FindPage(p0), p1, "Boards")
        self.p_boards = p1

        p2, s2 = mk("Outputs", "Where the catalog is made and what every board gets.")
        self.out = wx.DirPickerCtrl(p2, message="Where the test environment is made", style=wx.DIRP_USE_TEXTCTRL)
        self.o_visuals = wx.CheckBox(p2, label="3D pictures in every board's guide")
        self.o_route = wx.CheckBox(p2, label="Route every fixture board")
        self.o_swap = wx.CheckBox(p2, label="A video per station: swapping its fixtures and boards")
        self.o_boardvid = wx.CheckBox(p2, label="An explainer video per board type (minutes each)")
        self.o_remember = wx.CheckBox(p2, label="Remember this test environment: every future board build makes its "
                                                "fixture and jigs for it")
        for c, v in ((self.o_visuals, True), (self.o_route, True), (self.o_swap, True), (self.o_boardvid, False),
                     (self.o_remember, True)):
            c.SetValue(v)
        self.q_opts = [("basic", "basic (flat, fastest)"), ("standard", "standard (shadows)"),
                       ("best", "best (shadows, anti-aliasing)"), ("high", "KiCad high (about 6x slower)")]
        self.img_q = wx.Choice(p2, choices=[t for _k, t in self.q_opts])
        self.img_q.SetSelection(2)
        self.vid_q = wx.Choice(p2, choices=["automatic (stations basic, boards standard)"] + [t for _k, t in self.q_opts])
        self.vid_q.SetSelection(0)
        self._rows(p2, s2, [("Folder", self.out), ("", self.o_visuals), ("", self.o_route), ("", self.o_swap),
                            ("", self.o_boardvid), ("", self.o_remember), ("3D pictures", self.img_q),
                            ("Videos", self.vid_q)], grow=True)
        self.book.InsertSubPage(self.book.FindPage(p0), p2, "Outputs")

        from ..pcbtestkit import power as PW
        from ..pcbtestkit import settings
        try:
            pw = PW.normalize(settings.power_setting())
        except ValueError:
            pw = PW.normalize(None)
        p3, s3 = mk("Long runs", "100+ boards with every video takes hours: keep the computer awake, then let it sleep.")
        self.p_awake = wx.CheckBox(p3, label="Keep the computer awake while it runs")
        lid_note = {"darwin": "macOS asks for the administrator password once; on battery down to 10 %",
                    "win32": "the lid action is set to do nothing until the run ends"}.get(sys.platform,
                                                                                         "where the desktop allows it")
        self.p_lid = wx.CheckBox(p3, label="Also with the lid closed")
        self.p_lid.SetToolTip(lid_note)
        self.p_awake.SetValue(pw["keep_awake"])
        self.p_lid.SetValue(pw["lid"])
        self.p_awake.Bind(wx.EVT_CHECKBOX, lambda e: self.p_lid.Enable(self.p_awake.GetValue()))
        self.p_lid.Enable(pw["keep_awake"])
        self.after_opts = [("none", "Leave the computer on"), ("sleep", "Put it to sleep"), ("hibernate", "Hibernate it"),
                           ("shutdown", "Shut it down")]
        self.p_after = wx.Choice(p3, choices=[t for _k, t in self.after_opts])
        self.p_after.SetSelection([k for k, _t in self.after_opts].index(pw["after"]))
        self.p_grace = pw["grace_s"]
        self._rows(p3, s3, [("", self.p_awake), ("", self.p_lid), ("When it has finished or failed", self.p_after)])
        self._note(p3, s3, "With the lid closed: %s. The computer sleeps or shuts down after a %s warning, and not when "
                           "you cancel the run." % (lid_note, "%d-minute" % (self.p_grace // 60)
                                                    if self.p_grace % 60 == 0 and self.p_grace else
                                                    "%d-second" % self.p_grace))
        self.book.InsertSubPage(self.book.FindPage(p0), p3, "Long runs")

        # ---- Test environment --------------------------------------------------------------------------------
        p4, s4 = mk("Test environment", "The test station(s) the boards' fixtures plug into: new ones designed for "
                    "these boards, an environment an earlier build made, or a station board of your own.")
        self.mode_new = wx.RadioButton(p4, label="Design new stations for these boards", style=wx.RB_GROUP)
        self.mode_new.SetValue(True)
        self.mode_env = wx.RadioButton(p4, label="Use an existing test environment (a folder an earlier build made)")
        self.env_dir = wx.DirPickerCtrl(p4, message="The existing test environment folder")
        self.mode_st = wx.RadioButton(p4, label="Use a station board of my own (.kicad_pcb or facility.json)")
        self.st_file = wx.FilePickerCtrl(p4, message="The station board",
                                         wildcard="Station (*.kicad_pcb;*.json)|*.kicad_pcb;*.json")
        self.extra = wx.CheckBox(p4, label="Design extra stations for the boards it cannot take")
        self.extra.SetValue(True)
        self.into = wx.CheckBox(p4, label="Add the boards into that environment (its stations, boards and videos stay)")
        self.into.SetValue(True)
        self._rows(p4, s4, [("", self.mode_new), ("", self.mode_env), ("Folder", self.env_dir), ("", self.mode_st),
                            ("Station board", self.st_file), ("", self.extra), ("", self.into)], grow=True)
        for c in (self.mode_new, self.mode_env, self.mode_st):
            c.Bind(wx.EVT_RADIOBUTTON, lambda e: self.refresh_summary())
        self.book.AddPage(p4, "Test environment")

        p5, s5 = mk("Station design", "How new stations are laid out and what they may hold.")
        self.name = wx.TextCtrl(p5, value=spec["name"], size=(260, -1))
        self.max_st = wx.SpinCtrl(p5, min=1, max=6, initial=int(spec["max_stations"]))
        self.plate_w = wx.SpinCtrl(p5, min=80, max=1200, initial=int(spec["plate_mm"][0]))
        self.plate_h = wx.SpinCtrl(p5, min=80, max=1200, initial=int(spec["plate_mm"][1]))
        self.max_batch = wx.SpinCtrl(p5, min=1, max=48, initial=int(spec["max_batch"]))
        self.layout_opts = [("auto", "auto: worth the most for what it costs"), ("general", "one main station + extras"),
                            ("specialized-2", "2 stations for groups of boards"), ("specialized-3", "3 stations for groups"),
                            ("split-can", "a CAN station + the rest"), ("split-ethernet", "an Ethernet station + the rest")]
        self.layout = wx.Choice(p5, choices=[t for _k, t in self.layout_opts])
        self.layout.SetSelection(0)
        self.spec_file = wx.FilePickerCtrl(p5, message="Environment spec (optional)", wildcard="Spec (*.json)|*.json")
        self.prio_file = wx.FilePickerCtrl(p5, message="Priorities CSV: board,weight (optional)", wildcard="CSV (*.csv)|*.csv")
        b_spec = wx.Button(p5, label="New spec file to edit...")
        b_spec.SetToolTip("Writes every setting (sockets, limits per resource, supplies, large plate, ...) to a JSON "
                          "file and opens it; pick it as the spec file afterwards.")
        b_spec.Bind(wx.EVT_BUTTON, self.on_new_spec)
        self._rows(p5, s5, [("Name", self.name), ("At most stations", self.max_st), ("Plate width (mm)", self.plate_w),
                            ("Plate height (mm)", self.plate_h), ("Boards per fixture, at most", self.max_batch),
                            ("Layout", self.layout), ("Spec file (optional)", self.spec_file),
                            ("Priorities (optional)", self.prio_file), ("", b_spec)], grow=True)
        self.book.InsertSubPage(self.book.FindPage(p4), p5, "Station design")

        p6, s6 = mk("Upgrades", "What limits each board of a built environment, the upgrades with what they gain and cost, "
                    "and making one: every fixture you have still plugs in. Or fit it to a budget.")
        b_up = wx.Button(p6, label="Upgrade an environment...")
        b_up.Bind(wx.EVT_BUTTON, self.on_upgrade)
        s6.Add(b_up, 0, wx.ALL, 12)
        self.book.InsertSubPage(self.book.FindPage(p4), p6, "Upgrades")

        root.Add(self.book, 1, wx.EXPAND | wx.ALL, 8)
        btns = wx.BoxSizer(wx.HORIZONTAL)
        b_save = wx.Button(self, label="Save board settings")
        b_save.SetToolTip("Save the settings of every board you changed (each in its own pcbtestkit.json)")
        b_plan = wx.Button(self, label="Plan only")
        b_plan.SetToolTip("Which stations, which board on which, the ranking and what does not fit: a minute or two")
        b_build = wx.Button(self, label="Build everything")
        b_close = wx.Button(self, wx.ID_CANCEL, "Close")
        b_build.SetDefault()
        btns.Add(b_save, 0)
        btns.AddStretchSpacer()
        btns.Add(b_plan, 0, wx.RIGHT, 6)
        btns.Add(b_build, 0, wx.RIGHT, 6)
        btns.Add(b_close, 0)
        root.Add(btns, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        b_save.Bind(wx.EVT_BUTTON, lambda e: self.save_boards(True))
        b_plan.Bind(wx.EVT_BUTTON, lambda e: self.on_run("plan"))
        b_build.Bind(wx.EVT_BUTTON, lambda e: self.on_run("build"))
        self.book.Bind(wx.EVT_TREEBOOK_PAGE_CHANGED, self.on_page)
        self.SetSizer(root)
        self.SetMinSize(wx.Size(860, 600))
        if start_board:
            d = os.path.dirname(os.path.dirname(os.path.abspath(start_board)))
            self.out.SetPath(os.path.join(d, "test_environment"))
            self._set_boards([os.path.abspath(start_board)])
        else:
            self._set_boards([])
        for i in range(self.book.GetPageCount()):
            self.book.ExpandNode(i)
        self.book.SetSelection(0)

    # ------------------------------------------------------------------ #
    def _page(self, title, what):
        from .board_settings import page
        p = page(self.book)
        s = wx.BoxSizer(wx.VERTICAL)
        head = wx.StaticText(p, label=title)
        head.SetFont(head.GetFont().Bold().Scaled(1.25))
        s.Add(head, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        from .board_settings import wraps
        sub = wraps(wx.StaticText(p, label=what))
        s.Add(sub, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        p.SetSizer(s)
        return p, s

    @staticmethod
    def _rows(p, sizer, rows, grow=False):
        from .board_settings import BoardSettings
        BoardSettings._rows(p, sizer, rows, grow)
        p.FitInside()

    @staticmethod
    def _note(p, sizer, text):
        from .board_settings import BoardSettings
        BoardSettings._note(p, sizer, text)

    def refresh_summary(self):
        mode = ("new stations designed for them" if self.mode_new.GetValue() else
                ("the environment in %s" % (self.env_dir.GetPath() or "(pick its folder)") if self.mode_env.GetValue()
                 else "the station board %s" % (os.path.basename(self.st_file.GetPath()) or "(pick it)")))
        opened = [os.path.basename(b) for b in self.boards if b in self.board_settings]
        from .board_settings import wraps
        wraps(self.summary, "%d board%s; test environment: %s.\nOutput folder: %s\nSettings opened here: %s" % (
            len(self.boards), "" if len(self.boards) == 1 else "s", mode, self.out.GetPath() or "(not set)",
            ", ".join(opened) or "none (every board keeps its own pcbtestkit.json)"))
        self.p_catalog.Layout()

    def on_page(self, evt):
        if self._busy:
            evt.Skip()
            return
        cur = self.book.GetCurrentPage()
        if cur is self.p_catalog:
            self.refresh_summary()
        for path, pg in self.board_pages.items():
            if cur is pg and path not in self.board_settings:
                wx.CallAfter(self._open_board, path)
            bs = self.board_settings.get(path)
            if bs and cur is bs.pages.get("overview"):
                bs.refresh_summary()
        evt.Skip()

    def _open_board(self, path: str) -> None:
        """A board's node opened for the first time: its settings, every page under it."""
        from .board_settings import BoardSettings, add_pages
        if path in self.board_settings or path not in self.board_pages:
            return
        node = self.board_pages[path]
        self._busy = True
        try:
            with wx.BusyCursor():
                for ch in list(node.GetChildren()):
                    ch.Destroy()
                bs = BoardSettings(self, path, "catalog")
                bs.goto = lambda key, b=bs: self._goto(b, key)
                add_pages(self.book, bs, under=node, first=node)
                self.board_settings[path] = bs
                self.book.ExpandNode(self.book.FindPage(node))
        except Exception as exc:  # noqa: BLE001 - one unreadable board never stops the catalog
            import traceback
            wx.MessageBox("Could not read %s:\n\n%s" % (path, traceback.format_exc()), "PCB TestKit", wx.ICON_ERROR)
            del exc
        finally:
            self._busy = False
        node.Layout()

    def _goto(self, bs, key):
        p = bs.pages.get(key)
        if p is not None:
            self.book.SetSelection(self.book.FindPage(p))

    def on_open_board(self, _e=None) -> None:
        sel = self.list.GetSelections()
        if not sel:
            wx.MessageBox("Select a board in the list first.", "PCB TestKit")
            return
        path = self.boards[sel[0]]
        self.book.SetSelection(self.book.FindPage(self.board_pages[path]))
        self._open_board(path)

    def save_boards(self, notify=False) -> bool:
        """Save every opened board whose settings changed (each in its own pcbtestkit.json)."""
        saved = []
        for path, bs in self.board_settings.items():
            if bs.changed():
                if not bs.save():
                    return False
                saved.append(os.path.basename(path))
        if notify:
            wx.MessageBox("Saved: %s" % (", ".join(saved) if saved else "nothing had changed"), "PCB TestKit")
        return True

    # ------------------------------------------------------------------ #
    def _set_boards(self, boards) -> None:
        seen, out = set(), []
        for b in boards:
            if os.path.realpath(b) not in seen:
                seen.add(os.path.realpath(b))
                out.append(b)
        gone = [b for b in self.boards if b not in out]
        for b in gone:                                     # unsaved changes of a removed board are kept on request
            bs = self.board_settings.get(b)
            if bs and bs.changed() and wx.MessageBox("Save the changed settings of %s first?" % os.path.basename(b),
                                                     "PCB TestKit", wx.YES_NO | wx.ICON_QUESTION) == wx.YES:
                bs.save()
        self._busy = True
        try:
            sel = self.book.GetCurrentPage()
            for b in gone:
                pg = self.board_pages.pop(b, None)
                self.board_settings.pop(b, None)
                if pg is not None:
                    if sel is pg or (sel is not None and sel.GetParent() is pg):
                        self.book.SetSelection(self.book.FindPage(self.p_boards))
                    self.book.DeletePage(self.book.FindPage(pg))
            common = os.path.commonpath(out) if len(out) > 1 else ""
            for b in out:
                if b in self.board_pages:
                    continue
                from .board_settings import page
                node = page(self.book)
                hint = wx.StaticText(node, label="Opening %s ..." % os.path.basename(b))
                sz = wx.BoxSizer(wx.VERTICAL)
                sz.Add(hint, 0, wx.ALL, 16)
                node.SetSizer(sz)
                label = os.path.splitext(os.path.basename(b))[0]
                if [os.path.basename(x) for x in out].count(os.path.basename(b)) > 1:     # same name: say where
                    label += "  (%s)" % os.path.basename(os.path.dirname(b))
                self.book.InsertSubPage(self.book.FindPage(self.p_boards), node, label)
                self.board_pages[b] = node
            self.boards = out
            self.list.Set([os.path.relpath(b, common) if common else b for b in out])
            self.count.SetLabel("%d board%s" % (len(out), "" if len(out) == 1 else "s"))
            self.book.ExpandNode(self.book.FindPage(self.p_boards))
        finally:
            self._busy = False
        self.refresh_summary()

    def on_add_dir(self, _e) -> None:
        with wx.DirDialog(self, "A folder with KiCad projects (searched with every sub-folder)") as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            with wx.BusyCursor():
                found, warns = E.discover([dlg.GetPath()])
        if not found:
            wx.MessageBox("No KiCad boards in %s." % dlg.GetPath(), "PCB TestKit")
            return
        self._set_boards(self.boards + found)
        if not self.out.GetPath():
            self.out.SetPath(os.path.join(dlg.GetPath(), "test_environment"))

    def on_add_files(self, _e) -> None:
        with wx.FileDialog(self, "KiCad projects", wildcard="KiCad (*.kicad_pro;*.kicad_pcb)|*.kicad_pro;*.kicad_pcb",
                           style=wx.FD_OPEN | wx.FD_MULTIPLE | wx.FD_FILE_MUST_EXIST) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            found, _w = E.discover(dlg.GetPaths())
        self._set_boards(self.boards + found)

    def on_remove(self, _e) -> None:
        sel = set(self.list.GetSelections())
        self._set_boards([b for i, b in enumerate(self.boards) if i not in sel])

    def on_new_spec(self, _e) -> None:
        with wx.FileDialog(self, "New environment spec", defaultFile="environment-spec.json", wildcard="Spec (*.json)|*.json",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(self.spec_overrides(full=True), fh, indent=2)
            fh.write("\n")
        self.spec_file.SetPath(path)
        _open(path)

    # ------------------------------------------------------------------ #
    def spec_overrides(self, full: bool = False) -> dict:
        """The dialog's settings as spec values (the whole spec with ``full``)."""
        over = {"name": self.name.GetValue().strip() or "Test environment", "max_stations": self.max_st.GetValue(),
                "plate_mm": [float(self.plate_w.GetValue()), float(self.plate_h.GetValue())],
                "max_batch": self.max_batch.GetValue(),
                "layout": self.layout_opts[max(0, self.layout.GetSelection())][0],
                "visuals": {"quality": self.q_opts[max(0, self.img_q.GetSelection())][0]},
                "video_quality": (self.q_opts[self.vid_q.GetSelection() - 1][0] if self.vid_q.GetSelection() > 0 else None)}
        pf = self.prio_file.GetPath()
        if pf and os.path.exists(pf):
            import csv
            pr = {}
            with open(pf, encoding="utf-8") as fh:
                for row in csv.reader(fh):
                    try:
                        pr[row[0].strip()] = float(row[1])
                    except (IndexError, ValueError):
                        continue
            over["priorities"] = pr
        if full:
            spec = E.default_spec()
            spec.update(over)
            return spec
        return over

    def request(self, action: str) -> dict:
        """The background job's request (see pcbtestkit.environment_job)."""
        env_dir = self.env_dir.GetPath() if self.mode_env.GetValue() else None
        if action == "build" and env_dir and self.into.GetValue():      # into the environment: environment add
            return {"action": "add", "env_dir": env_dir, "out": env_dir, "boards": list(self.boards),
                    "spec_over": {k: v for k, v in self.spec_overrides().items() if k in ("visuals", "video_quality")},
                    "new_stations": bool(self.extra.GetValue()), "jobs": 0, "visuals": self.o_visuals.GetValue(),
                    "route": self.o_route.GetValue(),
                    "video": "all" if self.o_boardvid.GetValue() else ("swap" if self.o_swap.GetValue() else "none"),
                    "video_boards": 8, "resume": True, "power": self.power(), "environment": env_dir, "stations": [],
                    "spec_file": None, "spec": self.spec_overrides()}
        station = self.st_file.GetPath() if self.mode_st.GetValue() else None
        return {"action": action, "boards": list(self.boards), "out": self.out.GetPath(),
                "spec_file": self.spec_file.GetPath() or None, "spec": self.spec_overrides(),
                "environment": env_dir or None, "stations": [station] if station else [],
                "new_stations": bool(self.mode_new.GetValue() or self.extra.GetValue()),
                "jobs": 0, "visuals": self.o_visuals.GetValue(), "route": self.o_route.GetValue(),
                "video": "all" if self.o_boardvid.GetValue() else ("swap" if self.o_swap.GetValue() else "none"),
                "video_boards": 8, "resume": True, "power": self.power()}

    def power(self) -> dict:
        """The long-run power choices (see pcbtestkit.power)."""
        return {"after": self.after_opts[max(0, self.p_after.GetSelection())][0], "keep_awake": self.p_awake.GetValue(),
                "lid": bool(self.p_awake.GetValue() and self.p_lid.GetValue()), "grace_s": self.p_grace}

    def problems(self, req: dict) -> list:
        out = []
        if not req["boards"] and not req["environment"]:
            out.append("Add the boards first (a folder or projects).")
        if not req["out"] and req.get("action") != "add":
            out.append("Pick the output folder.")
        if self.mode_env.GetValue() and not (req["environment"] and os.path.exists(os.path.join(req["environment"], "environment.json"))):
            out.append("The existing environment folder must contain environment.json (made by an earlier build).")
        if self.mode_st.GetValue() and not (req["stations"] and os.path.exists(req["stations"][0])):
            out.append("Pick the station board.")
        try:
            E.load_spec(req["spec_file"], req["spec"])
        except (OSError, ValueError) as exc:
            out.append("The settings are not valid: %s" % exc)
        return out

    def on_run(self, action: str) -> None:
        if not self.save_boards():                         # every board's own settings first
            return
        req = self.request(action)
        bad = self.problems(req)
        if bad:
            wx.MessageBox("\n".join(bad), "PCB TestKit", wx.ICON_WARNING)
            return
        from ..pcbtestkit.environment_job import launch
        from ..pcbtestkit import settings
        settings.remember_power(req["power"])
        res = launch(req)
        if not res.get("ok"):
            wx.MessageBox("Could not start: %s" % res.get("reason"), "PCB TestKit", wx.ICON_ERROR)
            return
        if action == "build" and self.o_remember.GetValue():     # every later board build uses it (once it is made)
            from ..pcbtestkit import settings
            settings.remember_environment({"path": req["environment"] if req.get("environment") and not req["boards"]
                                           else req["out"]})
        wx.MessageBox("%s %d board%s in the background%s.\n\nWhen it is done, open %s.%s" % (
            "Planning" if action == "plan" else "Building the test environment for", len(req["boards"]),
            "" if len(req["boards"]) == 1 else "s",
            " (a progress window shows how far it is)" if res.get("window") else " (progress: %s)" % res.get("log"),
            os.path.join(req["out"], "index.html"),
            "\n\nThe job %s." % res["power"] if res.get("power") else ""), "PCB TestKit")

    def on_upgrade(self, _e) -> None:
        start = self.env_dir.GetPath() if self.mode_env.GetValue() else self.out.GetPath()
        with wx.DirDialog(self, "The test environment to upgrade (a folder an environment build made)",
                          defaultPath=start or "") as dlg:
            if dlg.ShowModal() != wx.ID_OK:
                return
            path = dlg.GetPath()
        if not os.path.exists(os.path.join(path, "environment.json")):
            wx.MessageBox("%s has no environment.json (made by an environment build)." % path, "PCB TestKit", wx.ICON_WARNING)
            return
        UpgradeDialog(self, path, self.power()).ShowModal()


class UpgradeDialog(wx.Dialog):
    """A built environment's upgrade options: tick the ones you want (or a path, or changes of your own), see what
    they gain and cost, then make them in the background (the stations keep every pin: your fixtures still fit)."""

    def __init__(self, parent, env_dir: str, power: dict):
        super().__init__(parent, title="Upgrade %s" % os.path.basename(env_dir.rstrip(os.sep)), size=(900, 680),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        from ..pcbtestkit import upgrades as U
        with open(os.path.join(env_dir, "environment.json"), encoding="utf-8") as fh:
            self.env = json.load(fh)
        self.env_dir, self.power = env_dir, power
        with wx.BusyCursor():
            self.opt = U.options(self.env, top=30)
        cur = self.opt["currency"]
        now = self.opt["now"]
        root = wx.BoxSizer(wx.VERTICAL)
        head = wx.StaticText(self, label=("Now %d of %d boards fit, %d boards per full load. Tick the changes you want, or "
                                          "take a path; Show what it gains, then Make it. What limits each board: "
                                          "constraints.md in the environment's folder.") % (
                                              now["boards_fit"], now["boards"], now["slots"]))
        head.Wrap(860)
        root.Add(head, 0, wx.ALL, 10)
        self.lst = wx.CheckListBox(self, choices=["%s  %s   (%+d boards, %+d per load, cost %s %.0f, net %s %.0f)%s" % (
            o["id"], o["text"], o["gain"]["boards_fit"], o["gain"]["slots"], cur, o["gain"]["cost"], cur, o["gain"]["net"],
            ("  - " + "; ".join(o["flags"])) if o["flags"] else "") for o in self.opt["options"]])
        root.Add(self.lst, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        g = wx.FlexGridSizer(0, 2, 6, 10)
        g.AddGrowableCol(1)
        self.path = wx.Choice(self, choices=["no path", "best value", "most boards", "biggest batches"])
        self.path.SetSelection(0)
        self.own = wx.TextCtrl(self, value="")
        self.own.SetHint("station-1:can+1,ethernet+1,ain+8; supply_v=48")
        self.fit = wx.TextCtrl(self, value="")
        self.fit.SetHint("boards that must fit, comma separated")
        self.budget = wx.TextCtrl(self, value="")
        self.budget.SetHint("at most (%s), optional" % cur)
        for lab, ctl in (("Path", self.path), ("Changes of your own", self.own), ("Boards that must fit", self.fit),
                         ("Budget", self.budget)):
            g.Add(wx.StaticText(self, label=lab), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(ctl, 1, wx.EXPAND)
        root.Add(g, 0, wx.EXPAND | wx.ALL, 10)
        self.out = wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 150))
        root.Add(self.out, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        btns = wx.BoxSizer(wx.HORIZONTAL)
        b_show = wx.Button(self, label="Show what it gains")
        b_make = wx.Button(self, label="Make it (rebuild in the background)")
        b_close = wx.Button(self, wx.ID_CANCEL, "Close")
        # E6 F6.3: the other way, to a budget (a plan; making it builds a new folder and keeps this one)
        self.fit_budget = wx.TextCtrl(self, value="", size=(110, -1))
        self.fit_budget.SetHint("fit to %s ..." % cur)
        self.fit_budget.SetToolTip("Downgrade: the most worth within this budget (fewer inputs, supplies, buses or "
                                   "stations, capped batches, boards left out), each step with what it loses")
        b_down = wx.Button(self, label="Fit to budget")
        b_down.Bind(wx.EVT_BUTTON, lambda e: self.fit_to_budget())
        b_downmake = wx.Button(self, label="Build it as a new environment")
        b_downmake.Bind(wx.EVT_BUTTON, lambda e: self.make_down())
        for c in (self.fit_budget, b_down, b_downmake):
            btns.Add(c, 0, wx.RIGHT, 6)
        btns.AddStretchSpacer()
        for b in (b_show, b_make, b_close):
            btns.Add(b, 0, wx.LEFT, 6)
        root.Add(btns, 0, wx.EXPAND | wx.ALL, 10)
        b_show.Bind(wx.EVT_BUTTON, lambda e: self.show())
        b_make.Bind(wx.EVT_BUTTON, lambda e: self.make())
        self.SetSizer(root)
        self.goal = None
        self.down = None

    def fit_to_budget(self) -> bool:
        from ..pcbtestkit import downgrade as D
        try:
            budget = float(self.fit_budget.GetValue().replace(",", "."))
        except ValueError:
            self.out.SetValue("Fit to budget: enter the budget (%s)." % self.opt["currency"])
            return False
        with wx.BusyCursor():
            self.down = D.plan(self.env, budget=budget)
        self.out.SetValue(D.plan_md(self.down))
        return True

    def make_down(self) -> None:
        if not self.fit_to_budget() or not self.down or not self.down["changes"]:
            return
        from ..pcbtestkit.downgrade import next_folder
        out = next_folder(self.env_dir)
        if wx.MessageBox("Build the downgraded environment into %s in the background?\n\nThis environment stays as it "
                         "is. Stations that lose pins get a new revision, and the fixtures listed are made again." %
                         os.path.basename(out), "PCB TestKit", wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
            return
        from ..pcbtestkit.environment_job import launch
        res = launch({"action": "downgrade", "env_dir": self.env_dir, "out": out, "boards": [],
                      "changes": self.down["changes"], "power": self.power})
        if not res.get("ok"):
            wx.MessageBox("Could not start: %s" % res.get("reason"), "PCB TestKit", wx.ICON_ERROR)
            return
        wx.MessageBox("Building %s in the background%s." % (os.path.basename(out), " (a progress window shows how far "
                                                            "it is)" if res.get("window") else " (progress: %s)" %
                                                            res.get("log")), "PCB TestKit")
        self.EndModal(wx.ID_OK)

    def plan(self):
        from ..pcbtestkit import upgrades as U
        chs = [dict(self.opt["options"][i]["change"]) for i in self.lst.GetCheckedItems()]
        pk = {1: "value", 2: "fit", 3: "batch"}.get(self.path.GetSelection())
        if pk:
            chs += [dict(st["change"]) for st in (self.opt["paths"].get(pk) or {}).get("steps") or []]
        if self.own.GetValue().strip():
            chs += U.parse_changes(self.own.GetValue())
        for ch in chs:
            if ch.get("kind") == "station" and "resources" in ch:
                ch["res"] = ch.pop("resources")
        fit = [x.strip() for x in self.fit.GetValue().split(",") if x.strip()]
        budget = float(self.budget.GetValue()) if self.budget.GetValue().strip() else None
        return U.plan_goal(self.env, fit=fit, budget=budget, changes=chs)

    def show(self) -> bool:
        try:
            with wx.BusyCursor():
                g = self.plan()
        except ValueError as exc:
            self.out.SetValue("Not valid: %s" % exc)
            return False
        cur = g["currency"]
        gain = g["gain"]
        lines = ["Changes:"] + ["  %s" % c["text"] for c in g["changes"]] if g["changes"] else ["No change is needed."]
        lines.append("Gain: %+d boards that fit, %+d boards per load%s" % (
            gain["boards_fit"], gain["slots"], (" (" + ", ".join(gain["fit"][:8]) + ")") if gain["fit"] else ""))
        lines.append("Cost: %s %.0f (new parts, programmers, new fixtures for the boards whose batch grows); "
                     "worth %s %.0f; net %s %.0f" % (cur, gain["cost"], cur, gain["worth"], cur, gain["net"]))
        lines += ["Cannot: %s (batch %d): %s" % (c["board"], c["batch"], c["reason"]) for c in g["cannot"]]
        lines += ["Unknown board: %s" % u for u in g["unknown"]] + ["Note: %s" % f for f in g["flags"]]
        self.out.SetValue("\n".join(lines))
        self.goal = g
        return True

    def make(self) -> None:
        if not self.show() or not self.goal or not self.goal["changes"]:
            return
        if wx.MessageBox("Make these changes and build the environment again in the background?\n\nEvery station "
                         "keeps the pins it has, so the fixtures you have still plug in; boards whose batch grows get "
                         "a new fixture.", "PCB TestKit", wx.YES_NO | wx.ICON_QUESTION) != wx.YES:
            return
        from ..pcbtestkit.environment_job import launch
        res = launch({"action": "upgrade", "env_dir": self.env_dir, "out": self.env_dir, "boards": [],
                      "changes": [{k: v for k, v in c.items() if k != "text"} for c in self.goal["changes"]],
                      "power": self.power})
        if not res.get("ok"):
            wx.MessageBox("Could not start: %s" % res.get("reason"), "PCB TestKit", wx.ICON_ERROR)
            return
        wx.MessageBox("Upgrading in the background%s." % (" (a progress window shows how far it is)" if res.get("window")
                                                          else " (progress: %s)" % res.get("log")), "PCB TestKit")
        self.EndModal(wx.ID_OK)


EnvironmentDialog = CatalogDialog        # the name the action plugin and older code use
