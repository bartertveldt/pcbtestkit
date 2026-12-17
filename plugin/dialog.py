"""wxPython dialog used inside KiCad's PCB editor (KiCad 6-10, SWIG plugin API)."""
from __future__ import annotations

import json
import os
import pathlib
import sys
import traceback
import webbrowser

import wx
import wx.grid

from ..pcbtestkit import __version__
from ..pcbtestkit import classify as C
from ..pcbtestkit.config import FAB_PROFILES, POGO_PROFILES, load_user_config, save_user_config
from ..pcbtestkit.project import Design

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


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
    def __init__(self, parent, board_path: str):
        super().__init__(parent, title="PCB TestKit %s" % __version__, size=_fit_size(parent, 860, 760),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.board_path = board_path
        self.problems = []
        self.design = Design.load(board_path)
        self.user = dict(self.design.user_config)
        cfg = self.design.cfg
        root = wx.BoxSizer(wx.VERTICAL)
        b = self.design.board
        bb = b.outline_bbox()
        info = wx.StaticText(self, label="%s - %.1f x %.1f mm, %d layers, %d parts.  Uses the SAVED board file; save first."
                             % (b.name, bb.w, bb.h, len(b.copper_layers), len(self.design.components())))
        root.Add(info, 0, wx.ALL, 8)
        nb = wx.Notebook(self)
        nb.AddPage(self._general(nb, cfg), "Outputs")
        nb.AddPage(self._testing(nb, cfg), "Test && fixture")
        nb.AddPage(self._rails(nb), "Rails")
        nb.AddPage(self._stacks(nb), "Stacked boards")
        nb.AddPage(self._jig(nb, cfg), "Solder jig")
        nb.AddPage(self._weak(nb), "Weak points")
        nb.AddPage(self._ai(nb), "AI assistant (optional)")
        root.Add(nb, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        for i in range(nb.GetPageCount()):             # U1: a page taller than the window scrolls
            nb.GetPage(i).FitInside()
        btns = wx.BoxSizer(wx.HORIZONTAL)
        save = wx.Button(self, label="Save settings")
        many = wx.Button(self, label="Many boards...")
        many.SetToolTip("A test environment for a whole collection of boards: the station(s) they all fit, every "
                        "fixture, guide and video")
        run = wx.Button(self, label="Generate")
        close = wx.Button(self, wx.ID_CANCEL, "Close")
        run.SetDefault()
        save.SetToolTip("Save these settings in pcbtestkit.json next to the board (nothing is generated)")
        run.SetToolTip("Check the board and write the guide, report, fixture, jigs and runner (Enter)")
        self.SetMinSize(wx.Size(680, 520))
        save.Bind(wx.EVT_BUTTON, lambda e: self.save_settings(True))
        many.Bind(wx.EVT_BUTTON, self.on_many)
        run.Bind(wx.EVT_BUTTON, self.on_generate)
        btns.Add(save, 0, wx.RIGHT, 6)
        btns.Add(many, 0, wx.RIGHT, 6)
        btns.AddStretchSpacer()
        btns.Add(run, 0, wx.RIGHT, 6)
        btns.Add(close, 0)
        root.Add(btns, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizer(root)

    # ------------------------------------------------------------------ #
    @staticmethod
    def _page(nb):
        """A notebook page that scrolls when its settings are taller (or wider) than the window (U1)."""
        p = wx.ScrolledWindow(nb, style=wx.VSCROLL | wx.HSCROLL)
        p.SetScrollRate(12, 12)
        return p

    def _general(self, nb, cfg):
        p = self._page(nb)
        s = wx.BoxSizer(wx.VERTICAL)
        g = wx.FlexGridSizer(0, 2, 6, 8)
        g.AddGrowableCol(1)
        g.Add(wx.StaticText(p, label="Output folder"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.out_dir = wx.DirPickerCtrl(p, path=os.path.join(self.design.project_dir, "production_test"))
        g.Add(self.out_dir, 1, wx.EXPAND)
        g.Add(wx.StaticText(p, label="Fab capability profile"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.fab = wx.Choice(p, choices=sorted(FAB_PROFILES))
        self.fab.SetStringSelection(cfg.get("fab_profile", "standard"))
        g.Add(self.fab)
        from ..pcbtestkit.classsys import system_id_from_config
        systems = self.design.class_systems()
        self.order_systems = [sid for sid, sy in sorted(systems.items()) if sy.kind != "standard"]
        self.std_systems = [sid for sid, sy in sorted(systems.items()) if sy.kind == "standard"]
        g.Add(wx.StaticText(p, label="Class system (fab / table)"), 0, wx.ALIGN_CENTER_VERTICAL)
        self.csys = wx.Choice(p, choices=["%s - %s" % (sid, systems[sid].name) for sid in self.order_systems])
        cur_sys = system_id_from_config(cfg)
        if cur_sys in self.order_systems:
            self.csys.SetSelection(self.order_systems.index(cur_sys))
        g.Add(self.csys, 1, wx.EXPAND)
        g.Add(wx.StaticText(p, label="Class to order"), 0, wx.ALIGN_CENTER_VERTICAL)
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.tech = wx.Choice(p, choices=[])
        row.Add(self.tech, 0, wx.RIGHT, 8)
        self.tech_info = wx.StaticText(p, label="")
        row.Add(self.tech_info, 1, wx.ALIGN_CENTER_VERTICAL)
        g.Add(row, 1, wx.EXPAND)
        g.Add(wx.StaticText(p, label="Also check"), 0, wx.ALIGN_TOP)
        cur_checks = [str(c).split(":")[0] if isinstance(c, str) else c.get("system") for c in (cfg.get("tech") or {}).get("checks") or []]
        self.std_checks = wx.CheckListBox(p, choices=["%s (%s)" % (systems[sid].name, systems[sid].format_class(systems[sid].defaults() or {}))
                                                      for sid in self.std_systems])
        for i, sid in enumerate(self.std_systems):
            self.std_checks.Check(i, sid in cur_checks)
        g.Add(self.std_checks, 1, wx.EXPAND)
        self.csys.Bind(wx.EVT_CHOICE, lambda e: self._fill_classes(None))
        self._fill_classes((cfg.get("tech") or {}).get("class"))
        s.Add(g, 0, wx.EXPAND | wx.ALL, 10)
        box = wx.StaticBoxSizer(wx.VERTICAL, p, "Generate")
        self.outs = {}
        labels = [("spec", "Specification JSON (what a good unit is)"), ("testplan", "Test scheme JSON"),
                  ("fixture", "Pogo-pin fixture board (.kicad_pcb)"), ("jig", "Solder jig (STL + OpenSCAD)"),
                  ("report", "HTML report"), ("runner", "Raspberry Pi / MCU test runner bundle"),
                  ("guide", "Visual usage guide (HTML)"), ("visuals", "3D renders in the guide (about a minute)"),
                  ("video", "Explainer video MP4 with 3D animation (needs ffmpeg; renders in the background)")]
        for k, lab in labels:
            cb = wx.CheckBox(p, label=lab)
            cb.SetValue(bool(cfg["outputs"].get(k, True)))
            box.Add(cb, 0, wx.ALL, 3)
            self.outs[k] = cb
        # the datasheets as PDF, in the user's own style (page, fonts, colours, logo, letterhead, header, footer)
        dcfg = cfg.get("datasheets") or {}
        drow = wx.BoxSizer(wx.HORIZONTAL)
        self.ds_pdf = wx.CheckBox(p, label="Datasheets as PDF, in the style")
        self.ds_pdf.SetValue(bool(dcfg.get("pdf", True)))
        self.ds_pdf.SetToolTip("Every datasheet as a PDF and all of them in one book, in your style: a JSON file with "
                               "the page, fonts, colours, logo, letterhead, header and footer ('python3 -m pcbtestkit "
                               "datasheet-style init' writes a starter). Empty: datasheet-style.json next to the "
                               "board, else the default look.")
        drow.Add(self.ds_pdf, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        sp = str(dcfg.get("style") or "")
        self.ds_style = wx.FilePickerCtrl(p, path=sp if not sp or os.path.isabs(sp) else
                                          os.path.join(self.design.project_dir, sp),
                                          message="Datasheet style (JSON)", wildcard="Datasheet style (*.json)|*.json")
        drow.Add(self.ds_style, 1, wx.EXPAND)
        box.Add(drow, 0, wx.EXPAND | wx.ALL, 3)
        # how much ray tracing the video's 3D animation gets (seconds per frame on an 8-core laptop)
        self.vq_opts = [("basic", "Video: basic (flat, fastest)"), ("standard", "Video: standard ray tracing (shadows)"),
                        ("best", "Video: best (adds anti-aliasing, 2x slower)"), ("high", "Video: KiCad high (6x slower)")]
        self.video_quality = wx.Choice(p, choices=[lab for _, lab in self.vq_opts])
        vq = str((cfg.get("video") or {}).get("quality") or "standard")
        keys = [k for k, _ in self.vq_opts]
        self.video_quality.SetSelection(keys.index(vq) if vq in keys else 1)
        box.Add(self.video_quality, 0, wx.LEFT | wx.BOTTOM, 24)
        # the clay that shows how snug every part sits: its own colour and how see-through it is
        vc = cfg.get("video") or {}
        crow = wx.BoxSizer(wx.HORIZONTAL)
        crow.Add(wx.StaticText(p, label="Video clay colour:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.clay_color = wx.ColourPickerCtrl(p, colour=wx.Colour(str(vc.get("clay_color") or "#B8B3DB")))
        crow.Add(self.clay_color, 0, wx.RIGHT, 12)
        crow.Add(wx.StaticText(p, label="see-through:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        try:
            ct = int(round(100 * float(vc.get("clay_transparency", 0.45))))
        except (TypeError, ValueError):
            ct = 45
        self.clay_see = wx.Slider(p, value=max(0, min(90, ct)), minValue=0, maxValue=90, size=(160, -1),
                                  style=wx.SL_HORIZONTAL | wx.SL_LABELS)
        self.clay_see.SetToolTip("How see-through the clay is, in %: 0 solid, 90 nearly clear. The colours of the room "
                                 "left (dark blue snug, orange to red loose) stay; only the clay's own colour changes.")
        crow.Add(self.clay_see, 0)
        box.Add(crow, 0, wx.LEFT | wx.BOTTOM, 24)
        # the guide's 3D images: best is the default, high (KiCad's own soft shadows) is about 6x slower
        self.iq_opts = [("basic", "3D images: basic (flat, fastest)"), ("standard", "3D images: standard (shadows)"),
                        ("best", "3D images: best (shadows, anti-aliasing)"), ("high", "3D images: KiCad high (6x slower)")]
        self.image_quality = wx.Choice(p, choices=[lab for _, lab in self.iq_opts])
        iq = str((cfg.get("visuals") or {}).get("quality") or "best")
        ikeys = [k for k, _ in self.iq_opts]
        self.image_quality.SetSelection(ikeys.index(iq) if iq in ikeys else 2)
        box.Add(self.image_quality, 0, wx.LEFT | wx.BOTTOM, 24)
        self.kicad_checks = wx.CheckBox(p, label="Include KiCad DRC / ERC (kicad-cli)")
        self.kicad_checks.SetValue(bool(cfg["analysis"].get("run_kicad_drc", True)))
        box.Add(self.kicad_checks, 0, wx.ALL, 3)
        s.Add(box, 0, wx.EXPAND | wx.ALL, 10)
        p.SetSizer(s)
        return p

    def _testing(self, nb, cfg):
        p = self._page(nb)
        s = wx.BoxSizer(wx.VERTICAL)
        tp, fx = cfg["testplan"], cfg["fixture"]
        g = wx.FlexGridSizer(0, 2, 6, 8)
        self.fix_modes = [("generate", "Generate a pogo-pin fixture board (.kicad_pcb)"),
                          ("own", "I design my own fixture (probe-point list CSV)"),
                          ("none", "No fixture - manual test with a multimeter")]
        self.fix_mode = wx.Choice(p, choices=[lab for _, lab in self.fix_modes])
        modes = [m for m, _ in self.fix_modes]
        self.fix_mode.SetSelection(modes.index(fx.get("mode", "generate")) if fx.get("mode", "generate") in modes else 0)
        self.probe_side = wx.Choice(p, choices=["auto", "bottom", "top", "both"])
        self.probe_side.SetStringSelection(tp["probe_side"])
        self.pogo = wx.Choice(p, choices=sorted(POGO_PROFILES))
        self.pogo.SetStringSelection(tp["pogo"])
        self.mount = wx.Choice(p, choices=["receptacle", "direct"])
        self.mount.SetStringSelection(tp.get("pogo_mount", "receptacle"))
        self.signals = wx.Choice(p, choices=["none", "auto", "all"])
        self.signals.SetStringSelection(tp.get("signals", "auto"))
        self.max_ch = wx.SpinCtrl(p, min=1, max=512, initial=int(tp["max_channels"]))
        self.adc = wx.TextCtrl(p, value=str(tp["adc_max_v"]))
        self.outline = wx.Choice(p, choices=["rect", "outline"])
        self.outline.SetStringSelection(fx.get("outline", "rect"))
        bc, panel = cfg.get("batch") or {}, fx.get("panel") or {}
        n0 = int(bc.get("count") or 1)
        if n0 <= 1:                                   # older projects: fixture.panel cols x rows
            n0 = int(panel.get("cols", 1)) * int(panel.get("rows", 1))
        self.batch_n = wx.SpinCtrl(p, min=1, max=48, initial=n0)
        self.batch_cols = wx.SpinCtrl(p, min=0, max=12, initial=int(bc.get("cols") or 0))
        pc = cfg.get("program") or {}
        self.prog_opts = [("same", "Copy of the board's header (its cable fits)"), ("swd10", "ARM Cortex 10-pin SWD, 1.27 mm"),
                          ("jtag20", "ARM 20-pin JTAG, 2.54 mm"), ("avr_isp6", "AVR ISP 6-pin"),
                          ("pic_icsp6", "PIC ICSP 6-pin (PICkit)"), ("pins", "1 x N pin header, labelled")]
        self.prog_conn = wx.Choice(p, choices=[lab for _, lab in self.prog_opts])
        kinds = [k for k, _ in self.prog_opts]
        self.prog_conn.SetSelection(kinds.index(pc.get("connector", "same")) if pc.get("connector", "same") in kinds else 0)
        import shlex
        self.prog_cmd = wx.TextCtrl(p, value=" ".join(shlex.quote(a) for a in pc.get("command") or []), size=(380, -1))
        self.prog_cmd.SetHint("optional, e.g. openocd -f board.cfg -c \"program fw.elf verify reset exit\"")
        try:
            from ..pcbtestkit.program import detect
            found = detect(self.design)
        except Exception:  # detection must never stop the dialog
            found = []
        self.prog_found = ", ".join("%s (%s)" % (h["ref"], h["protocol"]) for h in found) or "none found"
        # the tester the fixture plugs into (pcbtestkit facilities list / your own facility files)
        try:
            from ..pcbtestkit.facility import load_facilities
            facs = load_facilities(cfg, self.design.project_dir)[0]
        except Exception:  # a broken facility file must never stop the dialog
            facs = {}
        cur = cfg.get("facility") if isinstance(cfg.get("facility"), str) else "raspberry-pi"
        self.fac_ids = sorted(facs) or ["raspberry-pi"]
        if cur not in self.fac_ids:
            self.fac_ids.append(cur)
        self.facility = wx.Choice(p, choices=[(facs[k].get("name") or k) if k in facs else k for k in self.fac_ids])
        self.facility.SetSelection(self.fac_ids.index(cur))
        self.facility.SetToolTip("Your tester: its connector, plate, buses and runner driver. Add your own with "
                                 "'pcbtestkit facilities template' in ~/.pcbtestkit/facilities.")
        self.route_fx = wx.CheckBox(p, label="tracks and vias, KiCad's default rules")
        self.route_fx.SetValue(bool(fx.get("route", True)))
        nc = fx.get("nest") or {}
        self.nest_opts = [("front", "slides in from the front"), ("back", "slides in from the back"),
                          ("left", "slides in from the left"), ("right", "slides in from the right"), ("off", "none (guide pins)")]
        self.nest = wx.Choice(p, choices=[t for _k, t in self.nest_opts])
        cur_n = "off" if not nc.get("enabled", True) else str(nc.get("entry", "front"))
        self.nest.SetSelection(next((i for i, (k, _t) in enumerate(self.nest_opts) if k == cur_n), 0))
        self.nest.SetToolTip("Every board gets a printed nest (rails, sprung standoffs: it slides in above the pogo pins) "
                             "and a toggle clamp that presses it down. The STL files are in the output folder.")
        sup = self.design.supply()
        self.sup_net = wx.Choice(p, choices=[""] + self.design.nets_of_kind("power"))
        self.sup_net.SetStringSelection(sup.get("net") or "")
        self.sup_v = wx.TextCtrl(p, value="" if sup.get("voltage") is None else str(sup.get("voltage")))
        sc = cfg.get("supply") or {}
        fmt = lambda v: "" if v is None else str(v)
        self.sup_i = wx.TextCtrl(p, value=fmt(sc.get("current_limit_a")))
        self.idle_max = wx.TextCtrl(p, value=fmt(sc.get("max_idle_current_a")))
        self.idle_min = wx.TextCtrl(p, value=fmt(sc.get("min_idle_current_a")))
        for lab, ctl in [("Test fixture", self.fix_mode), ("Probe side", self.probe_side), ("Pogo pin family", self.pogo), ("Pogo mounting", self.mount),
                         ("Signal nets to probe", self.signals), ("Max ADC channels", self.max_ch),
                         ("ADC input range (V)", self.adc), ("Supply net", self.sup_net), ("Supply voltage (V)", self.sup_v),
                         ("Supply current limit (A)", self.sup_i), ("Max idle current (A, empty = no check)", self.idle_max),
                         ("Min idle current (A, empty = no check)", self.idle_min),
                         ("Fixture outline", self.outline),
                         ("Test facility (the tester it plugs into)", self.facility),
                         ("Boards per batch (fixture sites, jig positions)", self.batch_n),
                         ("Batch columns (0 = automatic)", self.batch_cols),
                         ("Route the fixture board", self.route_fx),
                         ("Nest and clamp per board", self.nest),
                         ("Programming connector per board", self.prog_conn),
                         ("Programming command (test runner)", self.prog_cmd)]:
            g.Add(wx.StaticText(p, label=lab), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(ctl)
        s.Add(g, 0, wx.ALL, 10)
        s.Add(self._environment_box(p), 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        s.Add(wx.StaticText(p, label="Rail voltages and tolerances: Rails tab. Signal limits are learned from a known-good "
                                     "board by the test runner (learn mode).\nCustom functional steps can be added in "
                                     "pcbtestkit.json (testplan.custom_steps). No AI is needed for any of it.\n"
                                     "Probe side 'both' makes two fixture plates (the board between them), e.g. when a stacked "
                                     "board covers test points on one side.\n"
                                     "Programming headers on this board: %s. The fixture gets a programming connector per "
                                     "board, wired to pogo pins on the header,\nso any programmer that fits it programs the "
                                     "board on the fixture. The command (optional) is run by the test runner for each board."
                                     % self.prog_found), 0, wx.ALL, 10)
        p.SetSizer(s)
        return p

    RAIL_COLS = [("test", "Test", 44), ("net", "Rail", 130), ("nominal_v", "Nominal V", 80), ("tolerance_pct", "Tol. %", 60),
                 ("min_v", "Min V", 70), ("max_v", "Max V", 70), ("source", "From", 250)]

    def _rails(self, nb):
        from ..pcbtestkit.manual import rail_rows
        p = self._page(nb)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(p, label="Expected voltage of every power rail. Edit nominal + tolerance, or min/max for a range "
                                     "(e.g. a battery). Untick Test to leave a rail out.\nOnly rows you change are saved; "
                                     "the others keep following the net names."), 0, wx.ALL, 8)
        self.rail_before = rail_rows(self.design)
        g = self.rail_grid = wx.grid.Grid(p)
        g.CreateGrid(len(self.rail_before), len(self.RAIL_COLS))
        g.HideRowLabels()
        for c, (_, lab, w) in enumerate(self.RAIL_COLS):
            g.SetColLabelValue(c, lab)
            g.SetColSize(c, w)
        fmt = lambda v: "" if v is None else ("%g" % v)
        for r, row in enumerate(self.rail_before):
            g.SetCellEditor(r, 0, wx.grid.GridCellBoolEditor())
            g.SetCellRenderer(r, 0, wx.grid.GridCellBoolRenderer())
            g.SetCellValue(r, 0, "1" if row["test"] else "")
            g.SetCellValue(r, 1, row["net"])
            g.SetReadOnly(r, 1)
            for c, k in ((2, "nominal_v"), (3, "tolerance_pct"), (4, "min_v"), (5, "max_v")):
                g.SetCellValue(r, c, fmt(row[k]))
            src = row["source"] or ""
            if row["hint"]:
                src = "unknown - suggestion %g V (%s)" % (row["hint"]["v"], row["hint"]["why"])
            g.SetCellValue(r, 6, src)
            g.SetReadOnly(r, 6)
        s.Add(g, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        b = wx.Button(p, label="Fill in the suggestions for unknown rails")

        def fill(_e):
            for r, row in enumerate(self.rail_before):
                if row["hint"] and not g.GetCellValue(r, 2).strip():
                    g.SetCellValue(r, 2, "%g" % row["hint"]["v"])
        b.Bind(wx.EVT_BUTTON, fill)
        s.Add(b, 0, wx.ALL, 8)
        p.SetSizer(s)
        return p

    STACK_COLS = [("use", "Use", 40), ("name", "Name", 90), ("refs", "On parts", 80), ("side", "Side", 60),
                  ("outline", "Outline x0, y0, x1, y1 (mm)", 180), ("height_mm", "Height mm", 70),
                  ("fitted_at_test", "Fitted at test", 85), ("note", "Note", 260)]

    def _stacks(self, nb):
        from ..pcbtestkit.manual import stack_rows
        p = self._page(nb)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(p, label="Boards stacked on this one (daughter board, shield, display on headers or board-to-board "
                                     "connectors). Tick a row to use it.\nOutline = the stacked board's shadow on this board in "
                                     "KiCad coordinates (mm); height = top of the stack above this board. Empty = estimated "
                                     "from the parts.\nFitted at test: probes stay clear of it and the fixture gets a window; "
                                     "unticked: the board is tested first and the stacked board fitted after a pass."), 0, wx.ALL, 8)
        rows = stack_rows(self.design)
        g = self.stack_grid = wx.grid.Grid(p)
        g.CreateGrid(0, len(self.STACK_COLS))
        g.HideRowLabels()
        for c, (_, lab, w) in enumerate(self.STACK_COLS):
            g.SetColLabelValue(c, lab)
            g.SetColSize(c, w)
        for row in rows + [{}]:
            self._stack_add(row)
        s.Add(g, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        b = wx.Button(p, label="Add a row")
        b.Bind(wx.EVT_BUTTON, lambda e: self._stack_add({}))
        s.Add(b, 0, wx.ALL, 8)
        p.SetSizer(s)
        return p

    def _stack_add(self, row):
        g = self.stack_grid
        g.AppendRows(1)
        r = g.GetNumberRows() - 1
        for c, (k, _, _) in enumerate(self.STACK_COLS):
            if k in ("use", "fitted_at_test"):
                g.SetCellEditor(r, c, wx.grid.GridCellBoolEditor())
                g.SetCellRenderer(r, c, wx.grid.GridCellBoolRenderer())
                g.SetCellValue(r, c, "1" if row.get(k, k == "fitted_at_test") else "")
            elif k == "side":
                g.SetCellEditor(r, c, wx.grid.GridCellChoiceEditor(["top", "bottom"]))
                g.SetCellValue(r, c, row.get(k) or "top")
            else:
                g.SetCellValue(r, c, str(row.get(k) or ""))
        g.SetReadOnly(r, len(self.STACK_COLS) - 1)

    def _stack_after(self):
        g = self.stack_grid
        g.SaveEditControlValue()
        out = []
        for r in range(g.GetNumberRows()):
            row = {k: g.GetCellValue(r, c) for c, (k, _, _) in enumerate(self.STACK_COLS)}
            row["use"], row["fitted_at_test"] = row["use"] == "1", row["fitted_at_test"] == "1"
            out.append(row)
        return out

    def _rail_after(self):
        g = self.rail_grid
        g.SaveEditControlValue()
        out = []
        for r, row in enumerate(self.rail_before):
            out.append({"net": row["net"], "test": g.GetCellValue(r, 0) == "1", "nominal_v": g.GetCellValue(r, 2),
                        "tolerance_pct": g.GetCellValue(r, 3), "min_v": g.GetCellValue(r, 4), "max_v": g.GetCellValue(r, 5)})
        return out

    def _weak(self, nb):
        p = self._page(nb)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(p, label="Critical and major weak points. Fix them in KiCad, or tick the ones you accept for this "
                                     "product (they are kept in the report, marked as waived)."), 0, wx.ALL, 8)
        self.weak_rows = None
        self.weak_list = wx.CheckListBox(p, choices=[])
        s.Add(self.weak_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        load = wx.Button(p, label="Check the board")
        row.Add(load, 0, wx.RIGHT, 8)
        row.Add(wx.StaticText(p, label="Reason for newly accepted items:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.weak_reason = wx.TextCtrl(p, value="")
        row.Add(self.weak_reason, 1)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 8)

        def on_load(_e):
            from ..pcbtestkit.analysis import run_analysis
            from ..pcbtestkit.manual import waiver_rows
            wx.BeginBusyCursor()
            try:
                rows = waiver_rows(run_analysis(Design.load(self.board_path), include_kicad=False))
            finally:
                wx.EndBusyCursor()
            self.weak_rows = rows
            self.weak_list.Set(["[%s] %s  %s%s" % (r["severity"], r["id"], r["title"],
                                                   ("  (%s)" % ", ".join(r["refs"][:6])) if r["refs"] else "") for r in rows])
            for i, r in enumerate(rows):
                self.weak_list.Check(i, r["waived"])
            if not rows:
                self.weak_list.Set(["No critical or major weak points."])
        load.Bind(wx.EVT_BUTTON, on_load)
        p.SetSizer(s)
        return p

    def _jig(self, nb, cfg):
        p = self._page(nb)
        s = wx.BoxSizer(wx.VERTICAL)
        s.Add(wx.StaticText(p, label="Tick the parts that are hand-soldered. Their pockets follow the part's 3D shape, so each "
                                     "touches its pocket as the board lands; every other part gets a clearance pocket.\nParts "
                                     "on both sides: each side gets its own jig set (the second one has pockets for the parts "
                                     "already soldered). Parts marked LEFT OUT are ignored by the jigs completely."), 0, wx.ALL, 8)
        self.jig_parts = [fp for fp in sorted(self.design.components(), key=lambda f: (f.side != "top", C.natural_key(f.ref)))
                          if not C.is_mounting_hole(fp)]
        self.jig_heights = dict((cfg["jig"].get("heights") or {}))
        self.jig_ignore = [str(x) for x in (cfg["jig"].get("ignore") or [])]
        from ..pcbtestkit import needs as N
        self.jig_room = {str(k): v for k, v in (cfg["jig"].get("room") or {}).items()
                         if N.room_of(v) is not None}
        self.jig_needs = json.loads(json.dumps((self.design.user_config.get("jig") or {}).get("needs") or {}))
        try:
            from ..pcbtestkit.heat import hot_parts
            self.jig_hot = hot_parts(self.design, [f for f in self.design.components() if f.is_tht])
        except Exception:                       # the list still works without the heat detection
            self.jig_hot = {}
        parts = cfg["jig"].get("parts")
        self.jig_checked = {fp.ref: ((fp.ref in parts) if isinstance(parts, list) else
                                     (fp.is_tht and not fp.dnp and not C.is_testpoint(fp))) for fp in self.jig_parts}
        self.jig_view = list(self.jig_parts)
        self.jig_list = wx.CheckListBox(p, choices=[self._jig_label(fp) for fp in self.jig_view])
        self.jig_list.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        for i, fp in enumerate(self.jig_view):
            self.jig_list.Check(i, self.jig_checked[fp.ref])
        s.Add(self.jig_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        frow = wx.BoxSizer(wx.HORIZONTAL)
        self.jig_hot_only = wx.CheckBox(p, label="Show the hot parts only")
        self.jig_hot_only.Bind(wx.EVT_CHECKBOX, lambda e: self._jig_refill())
        frow.Add(self.jig_hot_only, 0, wx.RIGHT, 12)
        self.jig_sug_only = wx.CheckBox(p, label="Suggested needs only")
        self.jig_sug_only.Bind(wx.EVT_CHECKBOX, lambda e: self._jig_refill())
        frow.Add(self.jig_sug_only, 0, wx.RIGHT, 12)
        frow.Add(wx.StaticText(p, label="HOT (auto) = found by the toolkit; untick it with \"Hot part...\" if it "
                                        "isn't."), 0, wx.ALIGN_CENTER_VERTICAL)
        s.Add(frow, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        b1, b2 = wx.Button(p, label="Select all THT"), wx.Button(p, label="Clear")
        b3 = wx.Button(p, label="Set height of selected part...")
        b3.Bind(wx.EVT_BUTTON, self.on_height)
        b4 = wx.Button(p, label="Leave out of the jigs / take back")
        b4.SetToolTip("No pocket, no 3D model and no stand-in for this part (an enclosure or a part fitted later)")
        b4.Bind(wx.EVT_BUTTON, self.on_ignore)
        b5 = wx.Button(p, label="More room...")
        b5.SetToolTip("More room around this part's pocket in the holding jig: horizontal X and Y (in the part's own "
                      "frame) and vertical, each on its own")
        b5.Bind(wx.EVT_BUTTON, self.on_room)
        b6 = wx.Button(p, label="Hot part...")
        b6.SetToolTip("Mark this part hot (or not), with a preset and every heat parameter under Advanced")
        b6.Bind(wx.EVT_BUTTON, self.on_heat)
        b7 = wx.Button(p, label="Part needs...")
        b7.SetToolTip("What this part asks of the jig (a flexible liner, a cushion, ESD, a keep-out, ...): the "
                      "toolkit's suggestions, accepted or switched off, a preset per need and every parameter")
        b7.Bind(wx.EVT_BUTTON, self.on_needs)
        b8 = wx.Button(p, label="Accept all suggestions")
        b8.Bind(wx.EVT_BUTTON, self.on_accept_all)
        b1.Bind(wx.EVT_BUTTON, lambda e: [self.jig_list.Check(i, fp.is_tht) for i, fp in enumerate(self.jig_view)])
        b2.Bind(wx.EVT_BUTTON, lambda e: [self.jig_list.Check(i, False) for i in range(len(self.jig_view))])
        row.Add(b1, 0, wx.RIGHT, 6)
        row.Add(b2, 0, wx.RIGHT, 18)
        row.Add(b3, 0, wx.RIGHT, 6)
        row.Add(b4, 0, wx.RIGHT, 6)
        row.Add(b5, 0, wx.RIGHT, 6)
        row.Add(b6, 0, wx.RIGHT, 6)
        row.Add(b7, 0, wx.RIGHT, 6)
        row.Add(b8, 0)
        s.Add(row, 0, wx.ALL, 8)
        s.Add(self._materials_box(p, cfg), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        s.Add(self._placer_box(p, cfg), 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        mrow = wx.BoxSizer(wx.HORIZONTAL)
        mrow.Add(wx.StaticText(p, label="3D model files to leave out (e.g. *enclosure*, case.step):"), 0,
                 wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.jig_ignore_models = wx.TextCtrl(p, value=", ".join(str(x) for x in (cfg["jig"].get("ignore_models") or [])))
        mrow.Add(self.jig_ignore_models, 1)
        s.Add(mrow, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        hrow = wx.BoxSizer(wx.HORIZONTAL)
        hrow.Add(wx.StaticText(p, label="Heat-resistant insert for parts marked HOT, unless set per part (mm, 0 = none):"), 0,
                 wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.jig_heat = wx.TextCtrl(p, value="%g" % float(cfg["jig"].get("heat_insert_mm", 1.0)), size=(60, -1))
        hrow.Add(self.jig_heat, 0)
        s.Add(hrow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        g2 = wx.FlexGridSizer(0, 2, 6, 8)
        self.jig_side_opts = [("auto", "auto (top, then bottom)"), (["top"], "top side only"), (["bottom"], "bottom side only"),
                              (["top", "bottom"], "top, then bottom"), (["bottom", "top"], "bottom, then top")]
        self.jig_sides = wx.Choice(p, choices=[lab for _, lab in self.jig_side_opts])
        cur = cfg["jig"].get("sides", "auto")
        vals = [v for v, _ in self.jig_side_opts]
        self.jig_sides.SetSelection(vals.index(cur) if cur in vals else 0)
        self.nest_opts = [("auto", "auto (second SMD side)"), ("both", "both SMD sides"), ("none", "none")]
        self.nest = wx.Choice(p, choices=[lab for _, lab in self.nest_opts])
        nv = [v for v, _ in self.nest_opts]
        self.nest.SetSelection(nv.index(cfg["jig"].get("paste_nest", "auto")) if cfg["jig"].get("paste_nest", "auto") in nv else 0)
        # H1: the solder jigs as one hinged, latched pair (the default), or two separate jigs
        self.hinge_opts = [("print_in_place", "hinged pair, one piece (default)"),
                           ("pin", "hinged pair, two pieces on a pin"), ("slotted", "hinged pair, slotted pin hinge"),
                           ("living", "hinged pair, flexible hinge (multi-material)"), ("none", "two separate jigs")]
        self.hinge = wx.Choice(p, choices=[lab for _, lab in self.hinge_opts])
        hv = [v for v, _ in self.hinge_opts]
        cur_h = str(cfg["jig"].get("hinge", "print_in_place"))
        cur_h = "slotted" if cur_h == "lift_off" else cur_h
        self.hinge.SetSelection(hv.index(cur_h) if cur_h in hv else 0)
        self.hinge.SetToolTip("The placement and holding jig as one folding piece: fold the holding jig over, latch, "
                              "turn the stack over, unlatch and swing the placement jig open. One piece: both jigs and "
                              "the hinge print together, unfolded, and the hinge cannot come apart. A part in the swing "
                              "or long leads give the hinge a closed slot or another edge, and the guide says why.")
        self.latch_opts = [("auto", "auto (snap under 60 mm, else briefcase)"), ("briefcase", "briefcase latch"),
                           ("snap", "snap hook"), ("magnet", "magnets"), ("screw", "thumb screw"), ("none", "none")]
        self.latch = wx.Choice(p, choices=[lab for _, lab in self.latch_opts])
        lv = [v for v, _ in self.latch_opts]
        cur_l = str(cfg["jig"].get("latch", "auto"))
        self.latch.SetSelection(lv.index(cur_l) if cur_l in lv else 0)
        for lab, ctl in (("Hand-solder sides (jig sets)", self.jig_sides), ("Paste-print nest", self.nest),
                         ("Jig pair", self.hinge), ("Latch", self.latch)):
            g2.Add(wx.StaticText(p, label=lab), 0, wx.ALIGN_CENTER_VERTICAL)
            g2.Add(ctl)
        s.Add(g2, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        # the SMD phase (E9): who solders the SMD parts, how they are placed, the reflow
        ac = dict(cfg.get("assembly") or {})
        rf = dict(ac.get("reflow") or {})
        abox = wx.StaticBoxSizer(wx.HORIZONTAL, p, "Assembly")
        ab = abox.GetStaticBox()
        self.asm_opts = {
            "smd": [("auto", "SMD parts: soldered here"), ("fab", "SMD parts: by the fab"), ("none", "SMD parts: left out")],
            "placement": [("hand", "placed by hand"), ("machine", "placed by machine")],
            "process": [("auto", "reflow: auto"), ("hot_plate", "hot plate"), ("oven", "reflow oven"),
                        ("hot_air", "hot air"), ("vapour_phase", "vapour phase")],
            "paste": [("sac305", "SAC305"), ("sn63pb37", "Sn63Pb37"), ("snbi", "SnBi (low temp.)")]}
        cur = {"smd": ac.get("smd", "auto"), "placement": ac.get("placement", "hand"),
               "process": rf.get("process", "auto"), "paste": rf.get("paste", "sac305")}
        self.asm_ctl = {}
        for key, opts in self.asm_opts.items():
            c = wx.Choice(ab, choices=[lab for _v, lab in opts])
            vals = [v for v, _l in opts]
            c.SetSelection(vals.index(cur[key]) if cur[key] in vals else 0)
            self.asm_ctl[key] = c
            abox.Add(c, 0, wx.ALL, 4)
        self.asm_stencil = wx.CheckBox(ab, label="Printed paste stencil",
                                       style=wx.CHK_3STATE | wx.CHK_ALLOW_3RD_STATE_FOR_USER)
        self.asm_stencil.SetToolTip("A printed stencil per SMD side from the board's paste layer, on pins on the "
                                    "paste-print nest (and the paste layer as Gerber and SVG to order a steel one). "
                                    "Half-ticked (auto): made with an SMD drop-in placer.")
        ps = ac.get("printed_stencil", "auto")
        self.asm_stencil.Set3StateValue(wx.CHK_UNDETERMINED if isinstance(ps, str) and ps.lower() == "auto" else
                                        (wx.CHK_CHECKED if ps is True or str(ps).lower() == "true" else
                                         wx.CHK_UNCHECKED))
        abox.Add(self.asm_stencil, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 4)
        s.Add(abox, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        s.Add(wx.StaticText(p, label="Heights come from the 3D models; set the datasheet body height where a model is generic. "
                                     "The STL files are generated by the plugin itself (no AI, same file every time)."),
              0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
        p.SetSizer(s)
        return p

    def _jig_label(self, fp):
        if fp.ref in self.jig_heights:
            h, src = float(self.jig_heights[fp.ref]), "set by you"
        else:
            h, src = self.design.height_of(fp)
        mark = "LEFT OUT  " if fp.ref in getattr(self, "jig_ignore", []) else ""
        extra = ""
        if fp.ref in getattr(self, "jig_room", {}):
            from ..pcbtestkit import needs as N
            r = N.room_of(self.jig_room[fp.ref]) or {"x_mm": 0, "y_mm": 0, "z_mm": 0}
            extra = "  +room x%.1f y%.1f z%.1f mm" % (r["x_mm"], r["y_mm"], r["z_mm"])
        hs = self._heat_state(fp)
        if hs["hot"]:
            extra += "  HOT%s %s" % (" (auto)" if hs["how"] == "auto" else "", hs["preset"])
            if hs["why"]:
                extra += ": %s" % hs["why"][0][:36]
        elif hs["how"] == "off":
            extra += "  not hot (set)"
        ch = self._needs_chips(fp)
        if ch:
            extra += "  needs: " + ch
        return "%s%-6s %-6s %-18s %-34s %s  h=%.1f mm (%s)%s" % (mark, fp.ref, fp.side, fp.value[:18], fp.name[:34],
                                                             fp.mount.upper(), h, src[:28], extra)

    def _heat_state(self, fp):
        try:
            from ..pcbtestkit import needs as N
            return N.heat_state(self.design, fp, getattr(self, "jig_needs", None), getattr(self, "jig_hot", {}).get(fp.ref))
        except Exception:  # noqa: BLE001 - the list still works without it
            return {"hot": False, "how": "", "preset": "", "params": {}, "why": []}

    def _jig_sync(self):
        """Keep the ticks of the parts shown before the list changes."""
        for i, fp in enumerate(self.jig_view):
            self.jig_checked[fp.ref] = self.jig_list.IsChecked(i)

    def _jig_refill(self):
        self._jig_sync()
        hot_only = self.jig_hot_only.GetValue()
        sug_only = self.jig_sug_only.GetValue()
        self.jig_view = [fp for fp in self.jig_parts if (not hot_only or self._heat_state(fp)["hot"]) and
                         (not sug_only or "?" in self._needs_chips(fp))]
        self.jig_list.Set([self._jig_label(fp) for fp in self.jig_view])
        for i, fp in enumerate(self.jig_view):
            self.jig_list.Check(i, self.jig_checked.get(fp.ref, False))

    def _jig_selected(self):
        i = self.jig_list.GetSelection()
        if i == wx.NOT_FOUND:
            wx.MessageBox("Select a part in the list first.", "PCB TestKit")
            return None, None
        return i, self.jig_view[i]

    def _jig_relabel(self, i, fp):
        checked = self.jig_list.IsChecked(i)
        self.jig_list.SetString(i, self._jig_label(fp))
        self.jig_list.Check(i, checked)

    def _needs_rows(self, fp):
        try:
            from ..pcbtestkit import needs as N
            if fp.ref not in {x.ref for x in N.held_parts(self.design)}:
                return {}
            return N.dialog_rows(self.design, fp, self.jig_needs, self.jig_hot.get(fp.ref))
        except Exception:  # noqa: BLE001 - the list still works without it
            return {}

    def _needs_chips(self, fp):
        from ..pcbtestkit import needs as N
        rows = {n: r for n, r in self._needs_rows(fp).items() if n != "heat"}     # heat shows as HOT
        return N.chips(rows) if rows else ""

    def _materials_box(self, p, cfg):
        """E5 F5.10: the printer, the materials on hand, and whether jigs may combine several materials."""
        from ..pcbtestkit import printer as PR
        box = wx.StaticBoxSizer(wx.HORIZONTAL, p, "Materials and part needs")
        sb = box.GetStaticBox()
        lib, _w = PR.load(getattr(self.design, "project_dir", "") or "")
        self.pr_ids = sorted(lib)
        want = cfg.get("printer") or ""
        cur_id = want if isinstance(want, str) else (want or {}).get("id", "")
        self.printer_ch = wx.Choice(sb, choices=["(default)"] + ["%s: %s" % (k, lib[k].get("name", k)) for k in self.pr_ids])
        self.printer_ch.SetSelection(1 + self.pr_ids.index(cur_id) if cur_id in self.pr_ids else 0)
        prof = PR.resolve(cfg, getattr(self.design, "project_dir", "") or "", self.design.user_config)
        self.inventory = wx.TextCtrl(sb, value=", ".join(prof.get("inventory") or []), size=(220, -1))
        self.inventory.SetToolTip("Materials on hand (ids from 'pcbtestkit materials list'), comma separated")
        self.printer_lib = lib
        self.printer_ch.Bind(wx.EVT_CHOICE, self._on_printer)
        mmc = cfg["jig"].get("multi_material") or {}
        self.mm_allow = wx.CheckBox(sb, label="Jigs may combine materials")
        self.mm_allow.SetValue(bool(mmc.get("allow")))
        self.mm_strats = ["auto", "multi_tool", "inserts", "cast", "cut", "single"]
        self.mm_strat = wx.Choice(sb, choices=self.mm_strats)
        st = str(mmc.get("strategy", "auto"))
        self.mm_strat.SetSelection(self.mm_strats.index(st) if st in self.mm_strats else 0)
        for lab, ctl in (("Printer", self.printer_ch), ("on hand", self.inventory), (None, self.mm_allow),
                         ("how", self.mm_strat)):
            if lab:
                box.Add(wx.StaticText(sb, label=lab), 0, wx.ALIGN_CENTER_VERTICAL | wx.LEFT | wx.RIGHT, 4)
            box.Add(ctl, 0, wx.ALL, 4)
        return box

    def _placer_box(self, p, cfg):
        """E10 F10.7: the drop-in placer: on or off, the gate, a tray for the batch or per board, the layout, and
        which parts slide (with the reason for the others)."""
        box = wx.StaticBoxSizer(wx.HORIZONTAL, p, "Drop-in placer")
        sb = box.GetStaticBox()
        sl = dict(cfg.get("slide") or {})
        self.slide_on = wx.CheckBox(sb, label="Make one (load a tray, pull a gate, parts slide onto the board)")
        self.slide_on.SetValue(bool(sl.get("enabled")))
        self.slide_opts = {"kinds": ["both", "smd", "tht"], "gate": ["pull", "lever", "sequential", "none"],
                           "tray": ["batch", "per_board", "magazine"], "layout": ["auto", "vertical", "radial"]}
        shown = {"kinds": {"both": "for SMD and THT", "smd": "for SMD only (with the paste stencil)",
                           "tht": "for THT only"}}
        self.slide_ctl = {}
        box.Add(self.slide_on, 0, wx.ALL | wx.ALIGN_CENTER_VERTICAL, 4)
        for key, opts in self.slide_opts.items():
            c = wx.Choice(sb, choices=[shown.get(key, {}).get(o) or "%s: %s" % (key, o) for o in opts])
            cur = str(sl.get(key, opts[0]))
            c.SetSelection(opts.index(cur) if cur in opts else 0)
            self.slide_ctl[key] = c
            box.Add(c, 0, wx.ALL, 4)
        b = wx.Button(sb, label="Which parts slide...")
        b.Bind(wx.EVT_BUTTON, self.on_slide_parts)
        box.Add(b, 0, wx.ALL, 4)
        return box

    def on_slide_parts(self, _evt):
        from ..pcbtestkit import slides as SL
        from ..pcbtestkit.jig import view_meshes
        from ..pcbtestkit.sides import view
        st = SL.settings(dict(self.design.cfg, slide=dict(self.design.cfg.get("slide") or {}, enabled=True)))
        lines = []
        with wx.BusyCursor():
            for side in ("top", "bottom"):
                v = view(self.design, side)
                fps = [fp for fp in v.components() if fp.side == "top"]
                ms = view_meshes(v, fps)
                t = float(v.board.thickness)
                for fp in sorted(fps, key=lambda f: C.natural_key(f.ref)):
                    ok, why, pkg = SL.eligible(fp, st, ms.get(fp.ref), t)
                    lines.append("%-6s %-6s %-14s %s" % (fp.ref, side, (pkg or {}).get("id", "-"),
                                                         "slides" if ok else why))
        wx.MessageBox("\n".join(lines) or "No parts.", "Drop-in placer: which parts slide", wx.OK)

    def _on_printer(self, _evt=None):
        """A printer chosen: its own materials on hand fill the field (edit them after)."""
        k = self.printer_ch.GetSelection()
        if k > 0:
            inv = self.printer_lib.get(self.pr_ids[k - 1], {}).get("inventory") or []
            self.inventory.SetValue(", ".join(str(x) for x in inv))

    def on_accept_all(self, _evt):
        from ..pcbtestkit import needs as N
        self.jig_needs, n = N.accept_all(self.design, self.jig_needs, self.jig_hot)
        self._jig_refill()
        wx.MessageBox("%d suggestion(s) accepted." % n if n else "No suggestions to accept.", "PCB TestKit")

    def _params_dialog(self, parent, need, preset, params):
        """Every parameter of a need, defaults greyed; returns the parameters set (None: cancelled)."""
        from ..pcbtestkit import needs as N
        ad = wx.Dialog(parent, title="%s parameters" % N.CATALOGUE[need]["title"], size=(640, 560),
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sw = wx.ScrolledWindow(ad)
        sw.SetScrollRate(0, 10)
        gs = wx.FlexGridSizer(0, 3, 4, 8)
        boxes = {}
        base = N.resolved(need, {"preset": preset, "params": {}})
        for key, spec in N.CATALOGUE[need]["params"].items():
            gs.Add(wx.StaticText(sw, label=key), 0, wx.ALIGN_CENTER_VERTICAL)
            tc = wx.TextCtrl(sw, value="" if key not in params else json.dumps(params[key]).strip('"'), size=(110, -1))
            tc.SetHint(json.dumps(base.get(key)).strip('"'))
            boxes[key] = tc
            gs.Add(tc)
            st = wx.StaticText(sw, label=spec["desc"])
            st.Wrap(360)
            gs.Add(st, 0, wx.ALIGN_CENTER_VERTICAL)
        sw.SetSizer(gs)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(wx.StaticText(ad, label="Leave a field empty for its default (shown greyed)."), 0, wx.ALL, 8)
        outer.Add(sw, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        outer.Add(ad.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
        ad.SetSizer(outer)
        out = None
        if ad.ShowModal() == wx.ID_OK:
            new, errs = {}, []
            for key, tc in boxes.items():
                v, err = N.parse_param(need, key, tc.GetValue())
                if err:
                    errs.append(err)
                elif v is not None:
                    new[key] = v
            if errs:
                wx.MessageBox("Not taken:\n" + "\n".join(errs), "PCB TestKit", wx.ICON_WARNING)
            else:
                out = new
        ad.Destroy()
        return out

    def on_needs(self, _evt):
        """One row per need: used / off / as suggested, a preset, and Advanced for every parameter."""
        from ..pcbtestkit import needs as N
        i, fp = self._jig_selected()
        if fp is None:
            return
        rows = self._needs_rows(fp)
        dlg = wx.Dialog(self, title="Part needs: %s" % fp.ref, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sz = wx.BoxSizer(wx.VERTICAL)
        sz.Add(wx.StaticText(dlg, label="What %s asks of the jig. 'as suggested' keeps the toolkit's suggestion (shown "
                                        "with its reason) unused until you choose 'use'." % fp.ref), 0, wx.ALL, 10)
        g = wx.FlexGridSizer(0, 5, 4, 8)
        ctl = {}
        states = ["as suggested", "use", "off"]
        for n in N.ORDER:
            spec = N.CATALOGUE[n]
            r = rows.get(n) or {}
            st_ = r.get("state")
            stated = n in (self.jig_needs.get(fp.ref) or {})
            g.Add(wx.StaticText(dlg, label=spec["title"]), 0, wx.ALIGN_CENTER_VERTICAL)
            c = wx.Choice(dlg, choices=states)
            c.SetSelection(0 if not stated else (2 if st_ == "off" else 1))
            g.Add(c)
            presets = list(spec["presets"])
            pc = wx.Choice(dlg, choices=presets)
            pr_ = r.get("preset") or spec["default_preset"]
            pc.SetSelection(presets.index(pr_) if pr_ in presets else 0)
            g.Add(pc)
            params = {k: (r.get("params") or {}).get(k) for k in (r.get("set") or [])}
            b = wx.Button(dlg, label="Advanced...")
            g.Add(b)
            why = r.get("reason") or ""
            lab = ("suggested: " + why) if st_ == "suggested" else (("in use" + (": " + why if why else ""))
                                                                    if st_ == "accepted" else ("switched off" if st_ == "off"
                                                                                               else ""))
            t = wx.StaticText(dlg, label=lab[:90])
            g.Add(t, 0, wx.ALIGN_CENTER_VERTICAL)
            ctl[n] = [c, pc, params]

            def adv(_e, n=n):
                c_, pc_, prm = ctl[n]
                new = self._params_dialog(dlg, n, N.CATALOGUE[n]["presets"] and list(N.CATALOGUE[n]["presets"])[
                    max(0, pc_.GetSelection())], prm)
                if new is not None:
                    ctl[n][2] = new
                    c_.SetSelection(1)
            b.Bind(wx.EVT_BUTTON, adv)
        sz.Add(g, 0, wx.LEFT | wx.RIGHT, 10)
        sz.Add(dlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        dlg.SetSizerAndFit(sz)
        if dlg.ShowModal() == wx.ID_OK:
            ups = []
            for n, (c, pc, params) in ctl.items():
                stv = states[max(0, c.GetSelection())]
                preset = list(N.CATALOGUE[n]["presets"])[max(0, pc.GetSelection())]
                if stv == "as suggested":
                    ups.append({"ref": fp.ref, "need": n, "value": None})
                elif stv == "off":
                    ups.append({"ref": fp.ref, "need": n, "value": "off"})
                else:
                    ups.append({"ref": fp.ref, "need": n,
                                "value": dict(params, preset=preset) if params else preset})
            self.jig_needs, errs = N.apply_updates(self.jig_needs, ups)
            if errs:
                wx.MessageBox("Not taken:\n" + "\n".join(errs), "PCB TestKit", wx.ICON_WARNING)
            self._jig_relabel(i, fp)
        dlg.Destroy()

    def on_room(self, _evt):
        from ..pcbtestkit import needs as N
        i, fp = self._jig_selected()
        if fp is None:
            return
        cur = N.room_of(self.jig_room.get(fp.ref, 0.0)) or {"x_mm": 0.0, "y_mm": 0.0, "z_mm": 0.0}
        dlg = wx.Dialog(self, title="More room for %s" % fp.ref)
        sz = wx.BoxSizer(wx.VERTICAL)
        sz.Add(wx.StaticText(dlg, label="Extra room in %s's pocket in the holding jig (mm, 0 = none). X and Y are the "
                                        "part's own directions\n(they turn with the footprint); vertical makes the pocket "
                                        "deeper, so the part no longer sits flush." % fp.ref), 0, wx.ALL, 10)
        g = wx.FlexGridSizer(0, 2, 6, 8)
        ctl = {}
        for key, lab in (("x_mm", "Horizontal, along the part's X"), ("y_mm", "Horizontal, along the part's Y"),
                         ("z_mm", "Vertical (deeper)")):
            g.Add(wx.StaticText(dlg, label=lab), 0, wx.ALIGN_CENTER_VERTICAL)
            ctl[key] = wx.TextCtrl(dlg, value="%g" % cur[key], size=(70, -1))
            g.Add(ctl[key])
        sz.Add(g, 0, wx.LEFT | wx.RIGHT, 10)
        sz.Add(dlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        dlg.SetSizerAndFit(sz)
        if dlg.ShowModal() == wx.ID_OK:
            try:
                v = {k: float(c.GetValue().replace(",", ".") or 0) for k, c in ctl.items()}
                if any(not 0 <= x <= 10 for x in v.values()):
                    raise ValueError
                if max(v.values()) <= 0:
                    self.jig_room.pop(fp.ref, None)
                elif v["z_mm"] == 0 and v["x_mm"] == v["y_mm"]:
                    self.jig_room[fp.ref] = round(v["x_mm"], 2)             # a number: horizontal all round
                else:
                    self.jig_room[fp.ref] = {k: round(x, 2) for k, x in v.items() if x > 0}
                self._jig_relabel(i, fp)
            except ValueError:
                wx.MessageBox("Enter rooms between 0 and 10 mm.", "PCB TestKit")
        dlg.Destroy()

    def on_heat(self, _evt):
        from ..pcbtestkit import needs as N
        i, fp = self._jig_selected()
        if fp is None:
            return
        hs = self._heat_state(fp)
        presets = list(N.CATALOGUE["heat"]["presets"])
        dlg = wx.Dialog(self, title="Hot part: %s" % fp.ref)
        sz = wx.BoxSizer(wx.VERTICAL)
        why = ("Found hot by the toolkit: %s." % "; ".join(hs["why"][:2])) if hs["why"] else \
            "Not found hot by the toolkit."
        sz.Add(wx.StaticText(dlg, label=why), 0, wx.ALL, 10)
        hot = wx.CheckBox(dlg, label="%s gets hot while it is soldered (HOT)" % fp.ref)
        hot.SetValue(hs["hot"])
        sz.Add(hot, 0, wx.LEFT | wx.RIGHT, 10)
        prow = wx.BoxSizer(wx.HORIZONTAL)
        prow.Add(wx.StaticText(dlg, label="How hot:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        pre = wx.Choice(dlg, choices=["warm (100 C)", "hot (150 C)", "very hot (230 C)"])
        pre.SetSelection(presets.index(hs["preset"]) if hs["preset"] in presets else 1)
        prow.Add(pre, 0, wx.RIGHT, 12)
        adv = wx.Button(dlg, label="Advanced...")
        prow.Add(adv, 0)
        sz.Add(prow, 0, wx.ALL, 10)
        params = dict(hs["params"])

        def on_adv(_e):
            ad = wx.Dialog(dlg, title="Heat parameters: %s" % fp.ref, size=(640, 620),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
            sw = wx.ScrolledWindow(ad)
            sw.SetScrollRate(0, 10)
            gs = wx.FlexGridSizer(0, 3, 4, 8)
            boxes = {}
            base = N.resolved("heat", {"preset": presets[max(0, pre.GetSelection())], "params": {}})
            for key, spec in N.CATALOGUE["heat"]["params"].items():
                gs.Add(wx.StaticText(sw, label=key), 0, wx.ALIGN_CENTER_VERTICAL)
                tc = wx.TextCtrl(sw, value="" if key not in params else json.dumps(params[key]).strip('"'), size=(110, -1))
                tc.SetHint(json.dumps(base[key]).strip('"'))           # the default, greyed
                boxes[key] = tc
                gs.Add(tc)
                st = wx.StaticText(sw, label=spec["desc"])
                st.Wrap(360)
                gs.Add(st, 0, wx.ALIGN_CENTER_VERTICAL)
            sw.SetSizer(gs)
            outer = wx.BoxSizer(wx.VERTICAL)
            outer.Add(wx.StaticText(ad, label="Leave a field empty for its default (shown greyed)."), 0, wx.ALL, 8)
            outer.Add(sw, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            outer.Add(ad.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 8)
            ad.SetSizer(outer)
            if ad.ShowModal() == wx.ID_OK:
                new, errs = {}, []
                for key, tc in boxes.items():
                    v, err = N.parse_param("heat", key, tc.GetValue())
                    if err:
                        errs.append(err)
                    elif v is not None:
                        new[key] = v
                if errs:
                    wx.MessageBox("Not taken:\n" + "\n".join(errs), "PCB TestKit", wx.ICON_WARNING)
                else:
                    params.clear()
                    params.update(new)
                    hot.SetValue(True)
            ad.Destroy()
        adv.Bind(wx.EVT_BUTTON, on_adv)
        sz.Add(dlg.CreateButtonSizer(wx.OK | wx.CANCEL), 0, wx.ALL | wx.ALIGN_RIGHT, 10)
        dlg.SetSizerAndFit(sz)
        if dlg.ShowModal() == wx.ID_OK:
            val = N.dialog_heat_value(hot.GetValue(), presets[max(0, pre.GetSelection())], params,
                                      detected=bool(self.jig_hot.get(fp.ref)))
            if val == "hot" and self.jig_hot.get(fp.ref) and not hs["how"] == "off":
                val = None                                   # ticked as detected: nothing to store
            self.jig_needs = N.set_heat(self.jig_needs, fp.ref, val)
            self._jig_relabel(i, fp)
        dlg.Destroy()

    def on_ignore(self, _evt):
        i, fp = self._jig_selected()
        if fp is None:
            return
        if fp.ref in self.jig_ignore:
            self.jig_ignore.remove(fp.ref)
        else:
            self.jig_ignore.append(fp.ref)
        checked = self.jig_list.IsChecked(i) and fp.ref not in self.jig_ignore
        self.jig_list.SetString(i, self._jig_label(fp))
        self.jig_list.Check(i, checked)

    def on_height(self, _evt):
        i, fp = self._jig_selected()
        if fp is None:
            return
        cur = self.jig_heights.get(fp.ref, self.design.height_of(fp)[0])
        dlg = wx.TextEntryDialog(self, "Body height of %s above the PCB (mm, from the datasheet):" % fp.ref, "Part height",
                                 "%g" % float(cur))
        if dlg.ShowModal() == wx.ID_OK:
            try:
                h = float(dlg.GetValue().replace(",", "."))
                if not 0.1 <= h <= 80:
                    raise ValueError
                self.jig_heights[fp.ref] = round(h, 2)
                checked = self.jig_list.IsChecked(i)
                self.jig_list.SetString(i, self._jig_label(fp))
                self.jig_list.Check(i, checked)
            except ValueError:
                wx.MessageBox("Enter a height between 0.1 and 80 mm.", "PCB TestKit")
        dlg.Destroy()

    def _ai(self, nb):
        p = self._page(nb)
        s = wx.BoxSizer(wx.VERTICAL)
        py = sys.executable if os.path.basename(sys.executable).lower().startswith("python") else "python3"
        proj = self.design.project_dir
        cmd = '%s -m pcbtestkit mcp --project "%s" --profile core' % (py, proj)
        self.mcp_cmd = "claude mcp add pcbtestkit --env PYTHONPATH=\"%s\" -- %s" % (ROOT, cmd)
        self.agent_cmd = 'PYTHONPATH="%s" %s -m pcbtestkit guide' % (ROOT, py)
        self.mcp_json = json.dumps({"mcpServers": {"pcbtestkit": {"command": py, "args": ["-m", "pcbtestkit", "mcp", "--project", proj,
                                                                                            "--profile", "core"],
                                                                 "env": {"PYTHONPATH": ROOT}}}}, indent=2)
        s.Add(wx.StaticText(p, label="Optional. Every setting can be made in the other tabs without AI.\n"
                                     "If you like, let your own AI model make the judgement calls (rail limits, tolerances, functional "
                                     "steps).\nIt works through validated tools; the plugin generates all files from its "
                                     "decisions. Connect any MCP client (core profile: about half the tokens of the full "
                                     "tool set).\nAgents with a shell (Claude Code, Codex, Cursor) are cheaper still: let them "
                                     "run the third command and follow it."), 0, wx.ALL, 8)
        t = wx.TextCtrl(p, value=self.mcp_cmd + "\n\n" + self.mcp_json + "\n\n" + self.agent_cmd,
                        style=wx.TE_MULTILINE | wx.TE_READONLY)
        t.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        s.Add(t, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        for lab, txt in (("Copy Claude Code command", self.mcp_cmd), ("Copy MCP JSON config", self.mcp_json),
                         ("Copy agent command", self.agent_cmd)):
            b = wx.Button(p, label=lab)
            b.Bind(wx.EVT_BUTTON, lambda e, x=txt: self._copy(x))
            row.Add(b, 0, wx.RIGHT, 6)
        dec = wx.Button(p, label="Show open decisions")
        dec.Bind(wx.EVT_BUTTON, self.on_decisions)
        row.Add(dec, 0)
        s.Add(row, 0, wx.ALL, 8)
        p.SetSizer(s)
        return p

    def _fill_classes(self, current):
        """Classes of the selected system + what this board needs in it."""
        sid = self.order_systems[self.csys.GetSelection()] if self.csys.GetSelection() >= 0 else None
        if not sid:
            return
        sy = self.design.class_systems()[sid]
        classes = ["(not set - use fab profile)"] + sy.all_classes(400)
        self.tech.SetItems(classes)
        try:
            cur = sy.format_class(sy.parse_class(current)) if current else None
        except ValueError:
            cur = None
        self.tech.SetStringSelection(cur if cur in classes else classes[0])
        try:
            req = self.design.evaluate_class(sid, None)["required"]
            if req.get("class"):
                txt = "this board needs at least %s%s%s" % (req["class"], (" (" + ", ".join(req["services"][:3]) + ")") if req.get("services") else "",
                                                            "" if req["fits"] else " - but breaks process limits, see report")
            else:
                txt = "this board is finer than %s supports" % sy.short
        except Exception as e:  # noqa: BLE001 - keep the dialog usable
            txt = "cannot evaluate: %s" % e
        self.tech_info.SetLabel(txt)

    # ------------------------------------------------------------------ #
    def _copy(self, text):
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(text))
            wx.TheClipboard.Close()

    def collect(self):
        u = load_user_config(self.design.config_path) if os.path.exists(self.design.config_path) else {}
        u["fab_profile"] = self.fab.GetStringSelection()
        tc = self.tech.GetStringSelection()
        tech = u.setdefault("tech", {})
        if self.csys.GetSelection() >= 0:
            tech["system"] = self.order_systems[self.csys.GetSelection()]
            tech.pop("table", None)
        tech["class"] = None if (not tc or tc.startswith("(")) else tc
        keep = [c for c in tech.get("checks") or [] if (c.split(":")[0] if isinstance(c, str) else c.get("system")) not in self.std_systems]
        old = {(c.split(":")[0] if isinstance(c, str) else c.get("system")): c for c in tech.get("checks") or []}
        tech["checks"] = keep + [old.get(sid, sid) for i, sid in enumerate(self.std_systems) if self.std_checks.IsChecked(i)]
        u["outputs"] = dict(u.get("outputs") or {}, **{k: cb.GetValue() for k, cb in self.outs.items()})
        sty = self.ds_style.GetPath().strip()
        if sty:
            try:
                rel = os.path.relpath(sty, self.design.project_dir)
            except ValueError:                              # another drive (Windows)
                rel = sty
            sty = sty if rel.startswith("..") or os.path.isabs(rel) else rel.replace(os.sep, "/")
        u.setdefault("datasheets", {}).update({"pdf": self.ds_pdf.GetValue(), "style": sty})
        a = u.setdefault("analysis", {})
        a["run_kicad_drc"] = a["run_kicad_erc"] = self.kicad_checks.GetValue()
        tp = u.setdefault("testplan", {})
        tp.update({"probe_side": self.probe_side.GetStringSelection(), "pogo": self.pogo.GetStringSelection(),
                   "pogo_mount": self.mount.GetStringSelection(), "signals": self.signals.GetStringSelection(),
                   "max_channels": self.max_ch.GetValue()})
        try:
            tp["adc_max_v"] = float(self.adc.GetValue())
        except ValueError:
            pass
        fx = u.setdefault("fixture", {})
        fx["mode"] = self.fix_modes[max(0, self.fix_mode.GetSelection())][0]
        fx["outline"] = self.outline.GetStringSelection()
        fx["panel"] = {"cols": 1, "rows": 1, "spacing_mm": float((fx.get("panel") or {}).get("spacing_mm", 10.0))}
        u.setdefault("batch", {}).update({"count": self.batch_n.GetValue(), "cols": self.batch_cols.GetValue()})
        u["environment"] = self.environment_setting()
        if self.env_remember.GetValue() and u["environment"]["path"] not in ("", "none"):
            from ..pcbtestkit import settings
            settings.remember_environment(u["environment"])
        u.setdefault("video", {})["quality"] = self.vq_opts[max(0, self.video_quality.GetSelection())][0]
        cc = self.clay_color.GetColour()
        u["video"]["clay_color"] = "#%02X%02X%02X" % (cc.Red(), cc.Green(), cc.Blue())
        u["video"]["clay_transparency"] = round(self.clay_see.GetValue() / 100.0, 2)
        u.setdefault("visuals", {})["quality"] = self.iq_opts[max(0, self.image_quality.GetSelection())][0]
        if not isinstance(u.get("facility"), dict):          # an inline definition stays as it is
            u["facility"] = self.fac_ids[max(0, self.facility.GetSelection())]
        fx["route"] = self.route_fx.GetValue()
        nk = self.nest_opts[max(0, self.nest.GetSelection())][0]
        fx["nest"] = dict(fx.get("nest") or {}, enabled=nk != "off", **({} if nk == "off" else {"entry": nk}))
        import shlex
        pr = u.setdefault("program", {})
        pr["connector"] = self.prog_opts[max(0, self.prog_conn.GetSelection())][0]
        try:
            pr["command"] = shlex.split(self.prog_cmd.GetValue())
        except ValueError:
            pass
        sup = u.setdefault("supply", {})
        if self.sup_net.GetStringSelection():
            sup["net"] = self.sup_net.GetStringSelection()
            try:
                sup["voltage"] = float(self.sup_v.GetValue())
            except ValueError:
                pass
        for key, ctl in (("current_limit_a", self.sup_i), ("max_idle_current_a", self.idle_max), ("min_idle_current_a", self.idle_min)):
            t = ctl.GetValue().strip().replace(",", ".")
            try:
                sup[key] = float(t) if t else (0.5 if key == "current_limit_a" else None)
            except ValueError:
                self.problems.append("%s: %r is not a number" % (key, t))
        from ..pcbtestkit.manual import apply_rail_edits, apply_stack_edits, apply_waivers
        self.problems += apply_rail_edits(u, self.rail_before, self._rail_after())
        if self.weak_rows:
            apply_waivers(u, self.weak_rows, [self.weak_list.IsChecked(i) for i in range(len(self.weak_rows))],
                          self.weak_reason.GetValue())
        self.problems += apply_stack_edits(u, self._stack_after(), set(self.design.board.by_ref))
        jg = u.setdefault("jig", {})
        self._jig_sync()
        jg["parts"] = [fp.ref for fp in self.jig_parts if self.jig_checked.get(fp.ref) and fp.ref not in self.jig_ignore]
        jg["ignore"] = list(self.jig_ignore)
        jg["ignore_models"] = [x.strip() for x in self.jig_ignore_models.GetValue().replace(";", ",").split(",") if x.strip()]
        jg["room"] = dict(self.jig_room)
        if self.jig_needs:
            jg["needs"] = self.jig_needs
        else:
            jg.pop("needs", None)
        # E5: the printer, its materials on hand and multi-material jigs
        k = self.printer_ch.GetSelection()
        inv = [x.strip().lower() for x in self.inventory.GetValue().replace(";", ",").split(",") if x.strip()]
        if k > 0:
            from ..pcbtestkit import printer as PR
            pid = self.pr_ids[k - 1]
            base = PR.load(getattr(self.design, "project_dir", "") or "")[0].get(pid) or {}
            u["printer"] = pid if inv == [str(x).lower() for x in base.get("inventory") or []] else \
                {"id": pid, "inventory": inv}
        elif inv and isinstance(u.get("printer"), dict):
            u["printer"]["inventory"] = inv
        jg["multi_material"] = dict(jg.get("multi_material") or {}, allow=self.mm_allow.GetValue(),
                                    strategy=self.mm_strats[max(0, self.mm_strat.GetSelection())])
        u["slide"] = dict(u.get("slide") or {}, enabled=self.slide_on.GetValue(),
                          **{k: self.slide_opts[k][max(0, c.GetSelection())] for k, c in self.slide_ctl.items()})
        try:
            jg["heat_insert_mm"] = max(0.0, min(5.0, float(self.jig_heat.GetValue().replace(",", "."))))
        except ValueError:
            self.problems.append("jig: heat insert %r is not a number" % self.jig_heat.GetValue())
        a = u.setdefault("assembly", {})
        sel = {k: self.asm_opts[k][max(0, c.GetSelection())][0] for k, c in self.asm_ctl.items()}
        st3 = self.asm_stencil.Get3StateValue()
        a.update({"smd": sel["smd"], "placement": sel["placement"],
                  "printed_stencil": "auto" if st3 == wx.CHK_UNDETERMINED else st3 == wx.CHK_CHECKED})
        a["reflow"] = dict(a.get("reflow") or {}, process=sel["process"], paste=sel["paste"])
        jg["sides"] = self.jig_side_opts[max(0, self.jig_sides.GetSelection())][0]
        jg["paste_nest"] = self.nest_opts[max(0, self.nest.GetSelection())][0]
        jg["hinge"] = self.hinge_opts[max(0, self.hinge.GetSelection())][0]
        jg["latch"] = self.latch_opts[max(0, self.latch.GetSelection())][0]
        if self.jig_heights:
            jg["heights"] = dict(self.jig_heights)
        return u

    def save_settings(self, notify=False):
        self.problems = []
        u = self.collect()
        if self.problems:
            wx.MessageBox("Not saved:\n\n" + "\n".join(self.problems), "PCB TestKit", wx.ICON_WARNING)
            return False
        save_user_config(self.design.config_path, u)
        self.design.reload_config(u)
        if notify:
            wx.MessageBox("Saved to %s" % self.design.config_path, "PCB TestKit")
        return True

    # ------------------------------------------------------------------ #
    def _environment_box(self, p):
        """An existing test environment (made by an environment build, maybe long ago) to make this board's fixture
        and jigs for: its station, a fixed batch or as many boards as the station allows, remembered if wanted."""
        from ..pcbtestkit import settings
        box = wx.StaticBoxSizer(wx.VERTICAL, p, "Test environment (stations made earlier for many boards)")
        sb = box.GetStaticBox()
        ec = dict(self.user.get("environment") or {})
        rem = settings.remembered_environment()
        self.env_path = wx.TextCtrl(sb, value="" if str(ec.get("path") or "").lower() == "none" else str(ec.get("path") or ""),
                                    size=(380, -1))
        self.env_path.SetHint("empty: the remembered environment" if rem else "a folder made by an environment build")
        b_dir = wx.Button(sb, label="Folder...")
        b_st = wx.Button(sb, label="Station board...")
        r1 = wx.BoxSizer(wx.HORIZONTAL)
        r1.Add(self.env_path, 1, wx.RIGHT, 6)
        r1.Add(b_dir, 0, wx.RIGHT, 6)
        r1.Add(b_st, 0)
        box.Add(r1, 0, wx.EXPAND | wx.ALL, 6)
        # every registered environment (E1), with what it connects (E8); "Best match" picks at every run
        self.env_reg = []
        try:
            from ..pcbtestkit import registry as RG
            self.env_reg = [e for e in RG.load() if os.path.exists(e["path"])]
        except Exception:  # noqa: BLE001 - the box still works without the registry
            self.env_reg = []
        self.env_pick = wx.Choice(sb, choices=["Best match (chosen at every run)"] + [self._env_label(e) for e in self.env_reg])
        self.env_pick.SetSelection(0 if str(ec.get("path") or "").lower().startswith("auto") else wx.NOT_FOUND)
        b_rank = wx.Button(sb, label="Rank for this board")
        b_rank.SetToolTip("Match this board against every registered environment and station (a few seconds)")
        rr = wx.BoxSizer(wx.HORIZONTAL)
        rr.Add(wx.StaticText(sb, label="Registered"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        rr.Add(self.env_pick, 1, wx.RIGHT, 6)
        rr.Add(b_rank, 0)
        box.Add(rr, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)

        def on_pick(_e):
            k = self.env_pick.GetSelection()
            if k == 0:
                self.env_path.SetValue("auto")
                self.env_off.SetValue(False)
            elif k > 0:
                set_path(self.env_reg[k - 1]["path"])

        def on_rank(_e):
            try:
                from ..pcbtestkit import registry as RG
                wx.BeginBusyCursor()
                try:
                    m = RG.match(self.design.board.path, "batch", 3)
                finally:
                    wx.EndBusyCursor()
            except Exception as exc:  # noqa: BLE001
                wx.MessageBox("Matching failed: %s" % exc, "PCB TestKit", wx.ICON_WARNING)
                return
            best = {}
            for r in m["rows"]:
                k = r["env_path"]
                if k not in best or r["batch"] > best[k]["batch"]:
                    best[k] = r
            self.env_reg.sort(key=lambda e: -(best.get(e["path"]) or {"batch": -1})["batch"])
            self.env_pick.Set(["Best match: %s" % ("%s / %s, %d per load" % (m["chosen"]["env"], m["chosen"]["station"],
                                                                              m["chosen"]["batch"]) if m["chosen"] else
                                                   "none fits")] +
                              ["%s / %s: %s" % (e.get("name"), best[e["path"]]["station"],
                                                ("%d per load (%s)" % (best[e["path"]]["batch"], best[e["path"]]["limit"]))
                                                if best[e["path"]]["batch"] else "does not fit")
                               if e["path"] in best else self._env_label(e) for e in self.env_reg])
            self.env_pick.SetSelection(0)
        self.env_pick.Bind(wx.EVT_CHOICE, on_pick)
        b_rank.Bind(wx.EVT_BUTTON, on_rank)
        self.env_off = wx.CheckBox(sb, label="No test environment for this board")
        self.env_off.SetValue(str(ec.get("path") or "").lower() == "none")
        self.env_station = wx.ComboBox(sb, value=str(ec.get("station") or "auto"), choices=["auto"], size=(200, -1))
        self.env_auto = wx.CheckBox(sb, label="Batch: as many boards as the station allows (else 'Boards per batch')")
        self.env_auto.SetValue(str(ec.get("batch", "auto")).lower() == "auto")
        self.env_remember = wx.CheckBox(sb, label="Remember this environment for every future build (all projects)")
        r2 = wx.BoxSizer(wx.HORIZONTAL)
        r2.Add(wx.StaticText(sb, label="Station"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        r2.Add(self.env_station, 0, wx.RIGHT, 12)
        r2.Add(self.env_off, 0, wx.ALIGN_CENTER_VERTICAL)
        box.Add(r2, 0, wx.LEFT | wx.BOTTOM, 6)
        box.Add(self.env_auto, 0, wx.LEFT | wx.BOTTOM, 6)
        box.Add(self.env_remember, 0, wx.LEFT | wx.BOTTOM, 6)
        env = self.design.environment or {}
        line = ("Remembered for every build: %s" % rem["path"]) if rem else "No environment is remembered."
        if env.get("ok"):
            line += "\nThis board: %s, %s, %d per batch (%s)" % (env["environment"], env["station"], env["batch"],
                                                               "as many as it allows: " + str(env.get("limit")) if env.get("auto")
                                                               else "fixed")
        elif env:
            line += "\nThis board: %s" % env.get("reason")
        self.env_info = wx.StaticText(sb, label=line)
        box.Add(self.env_info, 0, wx.LEFT | wx.BOTTOM, 6)

        def stations(path):
            try:
                with open(os.path.join(path, "environment.json"), encoding="utf-8") as fh:
                    return [st["name"] for st in json.load(fh).get("stations") or []]
            except (OSError, ValueError, KeyError):
                return []

        def set_path(path):
            self.env_path.SetValue(path)
            self.env_off.SetValue(False)
            cur = self.env_station.GetValue()
            self.env_station.Set(["auto"] + stations(path))
            self.env_station.SetValue(cur if cur else "auto")

        def on_dir(_e):
            with wx.DirDialog(self, "The test environment folder (with environment.json)") as dlg:
                if dlg.ShowModal() == wx.ID_OK:
                    if not os.path.exists(os.path.join(dlg.GetPath(), "environment.json")):
                        wx.MessageBox("No environment.json in that folder: pick a folder an environment build made.",
                                      "PCB TestKit", wx.ICON_WARNING)
                        return
                    set_path(dlg.GetPath())

        def on_st(_e):
            with wx.FileDialog(self, "A station board", wildcard="Station (*.kicad_pcb;*.json)|*.kicad_pcb;*.json",
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
                if dlg.ShowModal() == wx.ID_OK:
                    set_path(dlg.GetPath())
        b_dir.Bind(wx.EVT_BUTTON, on_dir)
        b_st.Bind(wx.EVT_BUTTON, on_st)
        p_ = self.env_path.GetValue() or (rem or {}).get("path") or ""
        if p_ and os.path.isdir(p_):
            self.env_station.Set(["auto"] + stations(p_))
            self.env_station.SetValue(str(ec.get("station") or "auto"))
        return box

    @staticmethod
    def _env_label(e) -> str:
        """"Lab A: 16 analog in, 8 digital I/O, 2 CAN" for a registry entry (its interface summary, E8)."""
        try:
            with open(os.path.join(e["path"], "environment.json"), encoding="utf-8") as fh:
                summ = ((json.load(fh).get("interfaces") or {}).get("summary") or "")
        except (OSError, ValueError, TypeError):
            summ = ""
        return "%s%s" % (e.get("name") or os.path.basename(e["path"]), (": " + summ) if summ else "")

    def environment_setting(self) -> dict:
        """The dialog's test environment choice as pcbtestkit.json "environment"."""
        path = "none" if self.env_off.GetValue() else self.env_path.GetValue().strip()
        return {"path": path, "station": self.env_station.GetValue().strip() or "auto",
                "batch": "auto" if self.env_auto.GetValue() else int(self.batch_n.GetValue())}

    def on_many(self, _evt):
        from .environment_dialog import EnvironmentDialog
        dlg = EnvironmentDialog(self, self.board_path)
        dlg.ShowModal()
        dlg.Destroy()

    def on_decisions(self, _evt):
        from ..pcbtestkit.agent import Workspace
        self.save_settings()
        ws = Workspace(self.board_path, persist=False)
        r = ws.call("get_open_decisions")
        lines = ["%s [%s] %s (%d items)" % (d["id"], d["priority"], d["question"], len(d["items"])) for d in r.get("decisions", [])]
        wx.MessageBox("\n\n".join(lines) or "No open decisions.", "Open decisions")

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
