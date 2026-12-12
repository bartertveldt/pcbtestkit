"""Every setting of one board (its pcbtestkit.json) as the pages of a tree of menus (U2, 1.3.3).

The one-board window (``dialog.MainDialog``) and every board in the catalog window (``environment_dialog``) show the
same pages, built here: Overview (what is made, a summary of every choice with a way to it), Board checks, Test plan,
Fixture, Test environment, Solder jigs, Assembly, Printer, Pictures and video, Datasheets and the AI assistant, each
with its own sub-pages. ``collect`` turns the pages back into pcbtestkit.json; ``save`` writes it.
"""
from __future__ import annotations

import json
import os
import shlex
import sys

import wx
import wx.grid

from ..pcbtestkit import classify as C
from ..pcbtestkit.config import FAB_PROFILES, POGO_PROFILES, load_user_config, save_user_config
from ..pcbtestkit.project import Design

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# (key, title, parent key, what the page is for): the order is the tree's, a child right after its parent
PAGES = [
    ("overview", "Overview", None, "What is made for this board, and every choice at a glance."),
    ("checks", "Board checks", None, "The fab class to order and which design checks run."),
    ("weak", "Weak points", "checks", "Production and life-cycle weak points: fix them, or accept them here."),
    ("test", "Test plan", None, "What the test measures and how the fixture probes it."),
    ("power", "Power and rails", "test", "The supply the tester gives the board and every rail's expected voltage."),
    ("program", "Programming", "test", "Programming each board on the fixture."),
    ("stacks", "Stacked boards", "test", "Boards stacked on this one (shields, daughter boards, displays)."),
    ("fixture", "Fixture", None, "The pogo-pin fixture: the board, its pins, its nest and clamp, the batch."),
    ("environment", "Test environment", None, "Stations made for many boards that this board's fixture plugs into."),
    ("jig", "Solder jigs", None, "The parts soldered by hand, held by the jigs."),
    ("jig_pair", "Jig pair and hinge", "jig", "How the two jigs fold together and close."),
    ("jig_mat", "Materials and heat", "jig", "Several materials in one jig, hot parts, models left out."),
    ("placer", "Drop-in placer", "jig", "Load a tray, pull a gate, the parts slide onto the board."),
    ("assembly", "Assembly (SMD)", None, "Who solders the SMD parts, how they are placed and reflowed."),
    ("printer", "Printer", None, "The 3D printer the jigs, nests and placers are made for."),
    ("pictures", "Pictures and video", None, "Who draws the 3D pictures and the video, and how well."),
    ("datasheets", "Datasheets", None, "A datasheet for every output, as pages and as PDF in your style."),
    ("ai", "AI assistant", None, "Optional: let your own AI model make the judgement calls."),
    ("advanced", "Every other setting", None, "Every setting of pcbtestkit.json that no page above has, with its default."),
]

# settings the pages above set (the last page leaves them out, so a setting never has two places)
ON_PAGES = ("fab_profile", "tech", "outputs", "datasheets.pdf", "datasheets.style", "analysis.run_kicad_drc",
            "analysis.run_kicad_erc", "testplan.probe_side", "testplan.pogo", "testplan.pogo_mount", "testplan.signals",
            "testplan.max_channels", "testplan.adc_max_v", "fixture.mode", "fixture.outline", "fixture.panel",
            "fixture.route", "fixture.nest", "batch.count", "batch.cols", "environment", "video.quality",
            "visuals.quality", "visuals.renderer", "facility", "program.connector", "program.command", "supply", "nets",
            "stack", "jig.parts", "jig.ignore", "jig.ignore_models", "jig.room", "jig.needs", "jig.heights", "printer",
            "jig.multi_material", "slide", "jig.heat_insert_mm", "assembly", "jig.sides", "jig.paste_nest", "jig.hinge",
            "jig.latch", "jig.badge_sides", "waivers", "rails")


def _flat(d, pre=""):
    out = {}
    for k, v in (d or {}).items():
        if str(k).startswith("_"):
            continue
        key = pre + str(k)
        if isinstance(v, dict) and v:
            out.update(_flat(v, key + "."))
        else:
            out[key] = v
    return out


def _on_pages(key: str) -> bool:
    return any(key == p or key.startswith(p + ".") for p in ON_PAGES)


def page(book):
    """A page that scrolls when its settings are taller (or wider) than the window."""
    p = wx.ScrolledWindow(book, style=wx.VSCROLL | wx.HSCROLL)
    p.SetScrollRate(12, 12)
    return p


class BoardSettings:
    """One board's settings, built into pages. ``context``: "board" (the one-board window: output folder and test
    environment pages) or "catalog" (a board of the catalog window: the catalog has the output folder and the test
    environment for all its boards)."""

    def __init__(self, win, board_path: str, context: str = "board"):
        self.win = win                                  # the window dialogs open over
        self.board_path = board_path
        self.context = context
        self.problems: list = []
        self.design = Design.load(board_path)
        self.user = dict(self.design.user_config)
        self.cfg = self.design.cfg
        self.pages: dict = {}
        self.goto = lambda key: None                    # set by the window: show a page
        self.summary_rows: list = []
        self._initial = None

    # ------------------------------------------------------------------ the pages
    def page_list(self):
        return [p for p in PAGES if not (self.context == "catalog" and p[0] == "environment")]

    def build(self, key, p):
        """Build one page into ``p`` (a page from :func:`page`)."""
        title = next(t for k, t, _p, _d in PAGES if k == key)
        what = next(d for k, _t, _p, d in PAGES if k == key)
        s = wx.BoxSizer(wx.VERTICAL)
        head = wx.StaticText(p, label=title)
        f = head.GetFont()
        head.SetFont(f.Bold().Scaled(1.25))
        s.Add(head, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        sub = wx.StaticText(p, label=what)
        s.Add(sub, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        getattr(self, "_p_" + key)(p, s)
        p.SetSizer(s)
        p.FitInside()
        self.pages[key] = p
        return p

    def finished(self):
        """Call once every page is built: what is saved when nothing changes (see ``changed``)."""
        try:
            self._initial = json.dumps(self.collect(), sort_keys=True, default=str)
        except Exception:  # noqa: BLE001 - changed() then always says yes
            self._initial = None
        self.problems = []

    def changed(self) -> bool:
        if self._initial is None:
            return True
        try:
            now = json.dumps(self.collect(), sort_keys=True, default=str)
        finally:
            self.problems = []
        return now != self._initial

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _rows(p, sizer, rows, grow=False):
        g = wx.FlexGridSizer(0, 2, 8, 12)
        if grow:
            g.AddGrowableCol(1)
        for lab, ctl in rows:
            g.Add(wx.StaticText(p, label=lab), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(ctl, 1 if grow else 0, wx.EXPAND if grow else 0)
        sizer.Add(g, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        return g

    @staticmethod
    def _note(p, sizer, text, width=760):
        t = wx.StaticText(p, label=text)
        t.Wrap(width)
        t.SetForegroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_GRAYTEXT))
        sizer.Add(t, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        return t

    @staticmethod
    def _choice(p, opts, cur, default=0):
        c = wx.Choice(p, choices=[lab for _v, lab in opts])
        vals = [v for v, _l in opts]
        c.SetSelection(vals.index(cur) if cur in vals else default)
        return c

    @staticmethod
    def _val(opts, ctl):
        return opts[max(0, ctl.GetSelection())][0]

    # ------------------------------------------------------------------ Overview
    def _p_overview(self, p, s):
        cfg = self.cfg
        b = self.design.board
        bb = b.outline_bbox()
        self._note(p, s, "%s: %.1f x %.1f mm, %d copper layers, %d parts. PCB TestKit reads the saved board file: "
                         "save it in KiCad first." % (b.name, bb.w, bb.h, len(b.copper_layers),
                                                      len(self.design.components())))
        if self.context == "board":
            self.out_dir = wx.DirPickerCtrl(p, path=os.path.join(self.design.project_dir, "production_test"))
            self.out_dir.SetMinSize(wx.Size(240, -1))
            self._rows(p, s, [("Output folder", self.out_dir)], grow=True)
        box = wx.StaticBoxSizer(wx.VERTICAL, p, "What is made")
        sb = box.GetStaticBox()
        self.outs = {}
        labels = [("guide", "Visual production guide (HTML): the place to start"),
                  ("report", "Findings report (HTML)"), ("spec", "Specification JSON (what a good unit is)"),
                  ("testplan", "Test scheme JSON"), ("fixture", "Pogo-pin fixture board (.kicad_pcb)"),
                  ("jig", "Solder jigs (STL + OpenSCAD)"), ("runner", "Raspberry Pi / MCU test runner bundle"),
                  ("visuals", "3D pictures in the guide (about a minute)"),
                  ("video", "Explainer video MP4 (renders in the background; needs ffmpeg)")]
        g = wx.GridSizer(0, 2, 4, 16)
        for k, lab in labels:
            cb = wx.CheckBox(sb, label=lab)
            cb.SetValue(bool(cfg["outputs"].get(k, True)))
            g.Add(cb, 0)
            self.outs[k] = cb
        box.Add(g, 0, wx.ALL, 8)
        s.Add(box, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        box2 = wx.StaticBoxSizer(wx.VERTICAL, p, "Your choices")
        sb2 = box2.GetStaticBox()
        g2 = wx.FlexGridSizer(0, 3, 6, 10)
        g2.AddGrowableCol(1)
        self.summary_rows = []
        for key, title in (("checks", "Board checks"), ("test", "Test plan"), ("fixture", "Fixture"),
                           ("environment", "Test environment"), ("jig", "Solder jigs"), ("jig_pair", "Jig pair"),
                           ("placer", "Drop-in placer"), ("assembly", "Assembly"), ("printer", "Printer"),
                           ("pictures", "Pictures and video"), ("datasheets", "Datasheets")):
            if self.context == "catalog" and key == "environment":
                continue
            lab = wx.StaticText(sb2, label=title)
            lab.SetFont(lab.GetFont().Bold())
            txt = wx.StaticText(sb2, label="", style=wx.ST_ELLIPSIZE_END)
            txt.SetMinSize(wx.Size(160, -1))                 # the window's width, not the text's, sets the page's
            btn = wx.Button(sb2, label="Change...", style=wx.BU_EXACTFIT)
            btn.Bind(wx.EVT_BUTTON, lambda e, k=key: self.goto(k))
            g2.Add(lab, 0, wx.ALIGN_CENTER_VERTICAL)
            g2.Add(txt, 1, wx.ALIGN_CENTER_VERTICAL | wx.EXPAND)
            g2.Add(btn, 0, wx.ALIGN_CENTER_VERTICAL)
            self.summary_rows.append((key, txt))
        box2.Add(g2, 1, wx.EXPAND | wx.ALL, 8)
        s.Add(box2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

    def refresh_summary(self):
        """The Overview's one line per area, from what the pages say now."""
        for key, txt in self.summary_rows:
            try:
                line = self._summary(key)
            except Exception:  # noqa: BLE001 - a page not built yet, or a value being typed
                line = ""
            txt.SetLabel(line[:160])
            txt.SetToolTip(line)
        p = self.pages.get("overview")
        if p:
            p.Layout()
            p.FitInside()

    def _summary(self, key) -> str:
        sel = lambda c: c.GetStringSelection() if c.GetSelection() >= 0 else "-"
        if key == "checks":
            tc = self.tech.GetStringSelection()
            return "%s fab profile; class %s; %s" % (sel(self.fab), "not set" if not tc or tc.startswith("(") else tc,
                                                    self.tech_info.GetLabel() or "")
        if key == "test":
            return "probes on the %s side; %s signal nets; supply %s%s" % (
                sel(self.probe_side), sel(self.signals), self.sup_net.GetStringSelection() or "not set",
                (" at %s V" % self.sup_v.GetValue()) if self.sup_v.GetValue() else "")
        if key == "fixture":
            n = self.batch_n.GetValue()
            return "%s; %s pins; %d board%s per batch; plugs into %s" % (
                self._val(self.fix_modes, self.fix_mode).replace("generate", "a pogo-pin board").replace(
                    "own", "your own fixture").replace("none", "no fixture"), sel(self.pogo), n, "" if n == 1 else "s",
                sel(self.facility))
        if key == "environment":
            if self.env_off.GetValue():
                return "none for this board"
            pth = self.env_path.GetValue().strip()
            return ("best match among the registered ones" if pth.lower().startswith("auto") else
                    (pth or "the remembered one, if any"))
        if key == "jig":
            self._jig_sync()
            on = [fp.ref for fp in self.jig_parts if self.jig_checked.get(fp.ref) and fp.ref not in self.jig_ignore]
            return "%d part%s soldered by hand%s" % (len(on), "" if len(on) == 1 else "s",
                                                    (": " + ", ".join(on[:8]) + (" ..." if len(on) > 8 else "")) if on else "")
        if key == "jig_pair":
            return "%s; latch: %s; %s" % (sel(self.hinge), sel(self.latch),
                                          "PCB TestKit along the sides" if self.badge_sides.GetValue() else "no lettering")
        if key == "placer":
            return ("on: %s, gate %s" % (sel(self.slide_ctl["kinds"]), self.slide_opts["gate"][max(0, self.slide_ctl["gate"].GetSelection())])
                    if self.slide_on.GetValue() else "off")
        if key == "assembly":
            return ", ".join(sel(c) for c in self.asm_ctl.values())
        if key == "printer":
            return "%s; on hand: %s" % (sel(self.printer_ch), self.inventory.GetValue() or "-")
        if key == "pictures":
            short = {"auto": "automatic renderer", "kicad": "KiCad renders", "builtin": "PCB TestKit's renderer"}
            return "%s; pictures %s; video %s%s" % (
                short[self._val(self.renderer_opts, self.renderer)], self._val(self.iq_opts, self.image_quality),
                self._val(self.vq_opts, self.video_quality), "" if self.outs["video"].GetValue() else " (not made)")
        if key == "datasheets":
            return ("as pages and PDF%s" % ((" in " + os.path.basename(self.ds_style.GetPath())) if self.ds_style.GetPath()
                                            else " (the default look or datasheet-style.json)")
                    if self.ds_pdf.GetValue() else "as pages only")
        return ""

    # ------------------------------------------------------------------ Board checks
    def _p_checks(self, p, s):
        cfg = self.cfg
        self.fab = wx.Choice(p, choices=sorted(FAB_PROFILES))
        self.fab.SetStringSelection(cfg.get("fab_profile", "standard"))
        from ..pcbtestkit.classsys import system_id_from_config
        systems = self.design.class_systems()
        self.order_systems = [sid for sid, sy in sorted(systems.items()) if sy.kind != "standard"]
        self.std_systems = [sid for sid, sy in sorted(systems.items()) if sy.kind == "standard"]
        self.csys = wx.Choice(p, choices=["%s - %s" % (sid, systems[sid].name) for sid in self.order_systems])
        cur_sys = system_id_from_config(cfg)
        if cur_sys in self.order_systems:
            self.csys.SetSelection(self.order_systems.index(cur_sys))
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.tech = wx.Choice(p, choices=[])
        row.Add(self.tech, 0, wx.RIGHT, 8)
        self.tech_info = wx.StaticText(p, label="")
        row.Add(self.tech_info, 1, wx.ALIGN_CENTER_VERTICAL)
        cur_checks = [str(c).split(":")[0] if isinstance(c, str) else c.get("system")
                      for c in (cfg.get("tech") or {}).get("checks") or []]
        self.std_checks = wx.CheckListBox(p, choices=["%s (%s)" % (systems[sid].name,
                                                                   systems[sid].format_class(systems[sid].defaults() or {}))
                                                      for sid in self.std_systems], size=(-1, 110))
        for i, sid in enumerate(self.std_systems):
            self.std_checks.Check(i, sid in cur_checks)
        self.csys.Bind(wx.EVT_CHOICE, lambda e: self._fill_classes(None))
        self._fill_classes((cfg.get("tech") or {}).get("class"))
        self.kicad_checks = wx.CheckBox(p, label="Also run KiCad's own DRC and ERC (kicad-cli)")
        self.kicad_checks.SetValue(bool(cfg["analysis"].get("run_kicad_drc", True)))
        self._rows(p, s, [("Fab capability profile", self.fab), ("Class system (fab or table)", self.csys),
                          ("Class to order", row), ("Also check against", self.std_checks),
                          ("KiCad checks", self.kicad_checks)], grow=True)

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
                txt = "this board needs at least %s%s%s" % (
                    req["class"], (" (" + ", ".join(req["services"][:3]) + ")") if req.get("services") else "",
                    "" if req["fits"] else " - but breaks process limits, see report")
            else:
                txt = "this board is finer than %s supports" % sy.short
        except Exception as e:  # noqa: BLE001 - keep the dialog usable
            txt = "cannot evaluate: %s" % e
        self.tech_info.SetLabel(txt)

    def _p_weak(self, p, s):
        self._note(p, s, "Critical and major weak points. Fix them in KiCad, or tick the ones you accept for this "
                         "product: they stay in the report, marked as accepted.")
        self.weak_rows = None
        self.weak_list = wx.CheckListBox(p, choices=[], size=(-1, 260))
        s.Add(self.weak_list, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        load = wx.Button(p, label="Check the board")
        row.Add(load, 0, wx.RIGHT, 8)
        row.Add(wx.StaticText(p, label="Reason for newly accepted items:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.weak_reason = wx.TextCtrl(p, value="")
        row.Add(self.weak_reason, 1)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 12)

        def on_load(_e):
            from ..pcbtestkit.analysis import run_analysis
            from ..pcbtestkit.manual import waiver_rows
            with wx.BusyCursor():
                rows = waiver_rows(run_analysis(Design.load(self.board_path), include_kicad=False))
            self.weak_rows = rows
            self.weak_list.Set(["[%s] %s  %s%s" % (r["severity"], r["id"], r["title"],
                                                   ("  (%s)" % ", ".join(r["refs"][:6])) if r["refs"] else "") for r in rows])
            for i, r in enumerate(rows):
                self.weak_list.Check(i, r["waived"])
            if not rows:
                self.weak_list.Set(["No critical or major weak points."])
        load.Bind(wx.EVT_BUTTON, on_load)

    # ------------------------------------------------------------------ Test plan
    def _p_test(self, p, s):
        tp = self.cfg["testplan"]
        self.probe_side = wx.Choice(p, choices=["auto", "bottom", "top", "both"])
        self.probe_side.SetStringSelection(tp["probe_side"])
        self.signals = wx.Choice(p, choices=["none", "auto", "all"])
        self.signals.SetStringSelection(tp.get("signals", "auto"))
        self.max_ch = wx.SpinCtrl(p, min=1, max=512, initial=int(tp["max_channels"]))
        self.adc = wx.TextCtrl(p, value=str(tp["adc_max_v"]))
        self._rows(p, s, [("Probe side", self.probe_side), ("Signal nets to probe", self.signals),
                          ("Max ADC channels", self.max_ch), ("ADC input range (V)", self.adc)])
        self._note(p, s, "Probe side 'both' makes two fixture plates (the board between them), e.g. when a stacked "
                         "board covers test points on one side. Signal limits are learned from a known-good board by "
                         "the test runner (learn mode); functional steps of your own go in pcbtestkit.json "
                         "(testplan.custom_steps). No AI is needed for any of it.")

    def _p_power(self, p, s):
        sup = self.design.supply()
        self.sup_net = wx.Choice(p, choices=[""] + self.design.nets_of_kind("power"))
        self.sup_net.SetStringSelection(sup.get("net") or "")
        self.sup_v = wx.TextCtrl(p, value="" if sup.get("voltage") is None else str(sup.get("voltage")))
        sc = self.cfg.get("supply") or {}
        fmt = lambda v: "" if v is None else str(v)
        self.sup_i = wx.TextCtrl(p, value=fmt(sc.get("current_limit_a")))
        self.idle_max = wx.TextCtrl(p, value=fmt(sc.get("max_idle_current_a")))
        self.idle_min = wx.TextCtrl(p, value=fmt(sc.get("min_idle_current_a")))
        self._rows(p, s, [("Supply net", self.sup_net), ("Supply voltage (V)", self.sup_v),
                          ("Current limit (A)", self.sup_i), ("Max idle current (A, empty = no check)", self.idle_max),
                          ("Min idle current (A, empty = no check)", self.idle_min)])
        lab = wx.StaticText(p, label="Rails")
        lab.SetFont(lab.GetFont().Bold())
        s.Add(lab, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self._note(p, s, "Expected voltage of every power rail. Edit nominal + tolerance, or min/max for a range (e.g. "
                         "a battery); untick Test to leave a rail out. Only rows you change are saved, the others keep "
                         "following the net names.")
        from ..pcbtestkit.manual import rail_rows
        self.rail_before = rail_rows(self.design)
        g = self.rail_grid = wx.grid.Grid(p)
        g.CreateGrid(len(self.rail_before), len(self.RAIL_COLS))
        g.HideRowLabels()
        for c, (_, lab_, w) in enumerate(self.RAIL_COLS):
            g.SetColLabelValue(c, lab_)
            g.SetColSize(c, w)
        fmt2 = lambda v: "" if v is None else ("%g" % v)
        for r, row in enumerate(self.rail_before):
            g.SetCellEditor(r, 0, wx.grid.GridCellBoolEditor())
            g.SetCellRenderer(r, 0, wx.grid.GridCellBoolRenderer())
            g.SetCellValue(r, 0, "1" if row["test"] else "")
            g.SetCellValue(r, 1, row["net"])
            g.SetReadOnly(r, 1)
            for c, k in ((2, "nominal_v"), (3, "tolerance_pct"), (4, "min_v"), (5, "max_v")):
                g.SetCellValue(r, c, fmt2(row[k]))
            src = row["source"] or ""
            if row["hint"]:
                src = "unknown - suggestion %g V (%s)" % (row["hint"]["v"], row["hint"]["why"])
            g.SetCellValue(r, 6, src)
            g.SetReadOnly(r, 6)
        s.Add(g, 0, wx.LEFT | wx.RIGHT, 12)
        b = wx.Button(p, label="Fill in the suggestions for unknown rails")

        def fill(_e):
            for r, row in enumerate(self.rail_before):
                if row["hint"] and not g.GetCellValue(r, 2).strip():
                    g.SetCellValue(r, 2, "%g" % row["hint"]["v"])
        b.Bind(wx.EVT_BUTTON, fill)
        s.Add(b, 0, wx.ALL, 12)

    RAIL_COLS = [("test", "Test", 44), ("net", "Rail", 130), ("nominal_v", "Nominal V", 80),
                 ("tolerance_pct", "Tol. %", 60), ("min_v", "Min V", 70), ("max_v", "Max V", 70), ("source", "From", 250)]

    def _p_program(self, p, s):
        pc = self.cfg.get("program") or {}
        self.prog_opts = [("same", "Copy of the board's header (its cable fits)"),
                          ("swd10", "ARM Cortex 10-pin SWD, 1.27 mm"), ("jtag20", "ARM 20-pin JTAG, 2.54 mm"),
                          ("avr_isp6", "AVR ISP 6-pin"), ("pic_icsp6", "PIC ICSP 6-pin (PICkit)"),
                          ("pins", "1 x N pin header, labelled")]
        self.prog_conn = self._choice(p, self.prog_opts, pc.get("connector", "same"))
        self.prog_cmd = wx.TextCtrl(p, value=" ".join(shlex.quote(a) for a in pc.get("command") or []), size=(460, -1))
        self.prog_cmd.SetHint("optional, e.g. openocd -f board.cfg -c \"program fw.elf verify reset exit\"")
        try:
            from ..pcbtestkit.program import detect
            found = detect(self.design)
        except Exception:  # detection must never stop the dialog
            found = []
        self.prog_found = ", ".join("%s (%s)" % (h["ref"], h["protocol"]) for h in found) or "none found"
        self._rows(p, s, [("Programming connector per board", self.prog_conn),
                          ("Programming command (test runner)", self.prog_cmd)])
        self._note(p, s, "Programming headers on this board: %s. The fixture gets a programming connector per board, "
                         "wired to pogo pins on the header, so any programmer that fits it programs the board on the "
                         "fixture. The command (optional) is run by the test runner for each board." % self.prog_found)

    STACK_COLS = [("use", "Use", 40), ("name", "Name", 90), ("refs", "On parts", 80), ("side", "Side", 60),
                  ("outline", "Outline x0, y0, x1, y1 (mm)", 180), ("height_mm", "Height mm", 70),
                  ("fitted_at_test", "Fitted at test", 85), ("note", "Note", 260)]

    def _p_stacks(self, p, s):
        from ..pcbtestkit.manual import stack_rows
        self._note(p, s, "Tick a row to use it. Outline = the stacked board's shadow on this board in KiCad "
                         "coordinates (mm); height = top of the stack above this board; empty = estimated from the "
                         "parts. Fitted at test: probes stay clear of it and the fixture gets a window; unticked: the "
                         "board is tested first and the stacked board fitted after a pass.")
        rows = stack_rows(self.design)
        g = self.stack_grid = wx.grid.Grid(p)
        g.CreateGrid(0, len(self.STACK_COLS))
        g.HideRowLabels()
        for c, (_, lab, w) in enumerate(self.STACK_COLS):
            g.SetColLabelValue(c, lab)
            g.SetColSize(c, w)
        for row in rows + [{}]:
            self._stack_add(row)
        s.Add(g, 0, wx.LEFT | wx.RIGHT, 12)
        b = wx.Button(p, label="Add a row")
        b.Bind(wx.EVT_BUTTON, lambda e: self._stack_add({}))
        s.Add(b, 0, wx.ALL, 12)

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
                        "tolerance_pct": g.GetCellValue(r, 3), "min_v": g.GetCellValue(r, 4),
                        "max_v": g.GetCellValue(r, 5)})
        return out

    # ------------------------------------------------------------------ Fixture
    def _p_fixture(self, p, s):
        cfg = self.cfg
        tp, fx = cfg["testplan"], cfg["fixture"]
        self.fix_modes = [("generate", "Generate a pogo-pin fixture board (.kicad_pcb)"),
                          ("own", "I design my own fixture (probe-point list CSV)"),
                          ("none", "No fixture - manual test with a multimeter")]
        self.fix_mode = self._choice(p, self.fix_modes, fx.get("mode", "generate"))
        self.pogo = wx.Choice(p, choices=sorted(POGO_PROFILES))
        self.pogo.SetStringSelection(tp["pogo"])
        self.mount = wx.Choice(p, choices=["receptacle", "direct"])
        self.mount.SetStringSelection(tp.get("pogo_mount", "receptacle"))
        self.outline = wx.Choice(p, choices=["rect", "outline"])
        self.outline.SetStringSelection(fx.get("outline", "rect"))
        self.route_fx = wx.CheckBox(p, label="tracks and vias, KiCad's default rules")
        self.route_fx.SetValue(bool(fx.get("route", True)))
        nc = fx.get("nest") or {}
        self.fx_nest_opts = [("front", "slides in from the front"), ("back", "slides in from the back"),
                             ("left", "slides in from the left"), ("right", "slides in from the right"),
                             ("off", "none (guide pins)")]
        cur_n = "off" if not nc.get("enabled", True) else str(nc.get("entry", "front"))
        self.fx_nest = self._choice(p, self.fx_nest_opts, cur_n)
        self.fx_nest.SetToolTip("Every board gets a printed nest (rails, sprung standoffs: it slides in above the pogo "
                                "pins) and a toggle clamp that presses it down.")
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
        bc, panel = cfg.get("batch") or {}, fx.get("panel") or {}
        n0 = int(bc.get("count") or 1)
        if n0 <= 1:                                   # older projects: fixture.panel cols x rows
            n0 = int(panel.get("cols", 1)) * int(panel.get("rows", 1))
        self.batch_n = wx.SpinCtrl(p, min=1, max=48, initial=n0)
        self.batch_cols = wx.SpinCtrl(p, min=0, max=12, initial=int(bc.get("cols") or 0))
        self._rows(p, s, [("Test fixture", self.fix_mode), ("Pogo pin family", self.pogo),
                          ("Pogo mounting", self.mount), ("Fixture outline", self.outline),
                          ("Route the fixture board", self.route_fx), ("Nest and clamp per board", self.fx_nest),
                          ("Test facility (the tester it plugs into)", self.facility),
                          ("Boards per batch (fixture sites, jig positions)", self.batch_n),
                          ("Batch columns (0 = automatic)", self.batch_cols)])
        self._note(p, s, "A batch tests (and the jigs hold) several boards at once; in a test environment the "
                         "station can choose the batch (Test environment).")

    # ------------------------------------------------------------------ Test environment
    def _p_environment(self, p, s):
        """An existing test environment (made by a catalog build, maybe long ago) to make this board's fixture and
        jigs for: its station, a fixed batch or as many boards as the station allows, remembered if wanted."""
        from ..pcbtestkit import settings
        ec = dict(self.user.get("environment") or {})
        rem = settings.remembered_environment()
        self.env_path = wx.TextCtrl(p, value="" if str(ec.get("path") or "").lower() == "none" else str(ec.get("path") or ""),
                                    size=(420, -1))
        self.env_path.SetHint("empty: the remembered environment" if rem else "a folder made by a catalog build")
        b_dir = wx.Button(p, label="Folder...")
        b_st = wx.Button(p, label="Station board...")
        r1 = wx.BoxSizer(wx.HORIZONTAL)
        r1.Add(self.env_path, 1, wx.RIGHT, 6)
        r1.Add(b_dir, 0, wx.RIGHT, 6)
        r1.Add(b_st, 0)
        self.env_reg = []
        try:
            from ..pcbtestkit import registry as RG
            self.env_reg = [e for e in RG.load() if os.path.exists(e["path"])]
        except Exception:  # noqa: BLE001 - the page still works without the registry
            self.env_reg = []
        self.env_pick = wx.Choice(p, choices=["Best match (chosen at every run)"] + [self._env_label(e) for e in self.env_reg])
        self.env_pick.SetSelection(0 if str(ec.get("path") or "").lower().startswith("auto") else wx.NOT_FOUND)
        b_rank = wx.Button(p, label="Rank for this board")
        b_rank.SetToolTip("Match this board against every registered environment and station (a few seconds)")
        rr = wx.BoxSizer(wx.HORIZONTAL)
        rr.Add(self.env_pick, 1, wx.RIGHT, 6)
        rr.Add(b_rank, 0)
        self.env_off = wx.CheckBox(p, label="No test environment for this board")
        self.env_off.SetValue(str(ec.get("path") or "").lower() == "none")
        self.env_station = wx.ComboBox(p, value=str(ec.get("station") or "auto"), choices=["auto"], size=(220, -1))
        self.env_auto = wx.CheckBox(p, label="As many boards as the station allows (else the fixture's batch)")
        self.env_auto.SetValue(str(ec.get("batch", "auto")).lower() == "auto")
        self.env_remember = wx.CheckBox(p, label="Remember this environment for every future build (all projects)")
        self._rows(p, s, [("Registered environments", rr), ("Or this folder / station", r1), ("Station", self.env_station),
                          ("Batch", self.env_auto), ("", self.env_off), ("", self.env_remember)], grow=True)
        env = self.design.environment or {}
        line = ("Remembered for every build: %s" % rem["path"]) if rem else "No environment is remembered."
        if env.get("ok"):
            line += "\nThis board: %s, %s, %d per batch (%s)" % (
                env["environment"], env["station"], env["batch"],
                "as many as it allows: " + str(env.get("limit")) if env.get("auto") else "fixed")
        elif env:
            line += "\nThis board: %s" % env.get("reason")
        self.env_info = self._note(p, s, line)
        b_cat = wx.Button(p, label="Build a test environment for this and other boards (catalog of boards)...")
        b_cat.Bind(wx.EVT_BUTTON, lambda e: getattr(self.win, "on_catalog", lambda _e: None)(e))
        s.Add(b_cat, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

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
                with wx.BusyCursor():
                    m = RG.match(self.design.board.path, "batch", 3)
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

        def on_dir(_e):
            with wx.DirDialog(self.win, "The test environment folder (with environment.json)") as dlg:
                if dlg.ShowModal() == wx.ID_OK:
                    if not os.path.exists(os.path.join(dlg.GetPath(), "environment.json")):
                        wx.MessageBox("No environment.json in that folder: pick a folder a catalog build made.",
                                      "PCB TestKit", wx.ICON_WARNING)
                        return
                    set_path(dlg.GetPath())

        def on_st(_e):
            with wx.FileDialog(self.win, "A station board", wildcard="Station (*.kicad_pcb;*.json)|*.kicad_pcb;*.json",
                               style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dlg:
                if dlg.ShowModal() == wx.ID_OK:
                    set_path(dlg.GetPath())
        self.env_pick.Bind(wx.EVT_CHOICE, on_pick)
        b_rank.Bind(wx.EVT_BUTTON, on_rank)
        b_dir.Bind(wx.EVT_BUTTON, on_dir)
        b_st.Bind(wx.EVT_BUTTON, on_st)
        p_ = self.env_path.GetValue() or (rem or {}).get("path") or ""
        if p_ and os.path.isdir(p_):
            self.env_station.Set(["auto"] + stations(p_))
            self.env_station.SetValue(str(ec.get("station") or "auto"))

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
        """The test environment choice as pcbtestkit.json "environment"."""
        path = "none" if self.env_off.GetValue() else self.env_path.GetValue().strip()
        return {"path": path, "station": self.env_station.GetValue().strip() or "auto",
                "batch": "auto" if self.env_auto.GetValue() else int(self.batch_n.GetValue())}

    # ------------------------------------------------------------------ Solder jigs
    def _p_jig(self, p, s):
        cfg = self.cfg
        self._note(p, s, "Tick the parts that are soldered by hand. Their pockets follow the part's 3D shape, so each "
                         "touches its pocket as the board lands; every other part gets a clearance pocket. Parts on "
                         "both sides: each side gets its own jig set. Parts marked LEFT OUT are ignored by the jigs.")
        self.jig_parts = [fp for fp in sorted(self.design.components(), key=lambda f: (f.side != "top", C.natural_key(f.ref)))
                          if not C.is_mounting_hole(fp)]
        self.jig_heights = dict((cfg["jig"].get("heights") or {}))
        self.jig_ignore = [str(x) for x in (cfg["jig"].get("ignore") or [])]
        from ..pcbtestkit import needs as N
        self.jig_room = {str(k): v for k, v in (cfg["jig"].get("room") or {}).items() if N.room_of(v) is not None}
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
        self.jig_list = wx.CheckListBox(p, choices=[self._jig_label(fp) for fp in self.jig_view], size=(-1, 300))
        self.jig_list.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        for i, fp in enumerate(self.jig_view):
            self.jig_list.Check(i, self.jig_checked[fp.ref])
        s.Add(self.jig_list, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        frow = wx.BoxSizer(wx.HORIZONTAL)
        self.jig_hot_only = wx.CheckBox(p, label="Show the hot parts only")
        self.jig_hot_only.Bind(wx.EVT_CHECKBOX, lambda e: self._jig_refill())
        frow.Add(self.jig_hot_only, 0, wx.RIGHT, 12)
        self.jig_sug_only = wx.CheckBox(p, label="Suggested needs only")
        self.jig_sug_only.Bind(wx.EVT_CHECKBOX, lambda e: self._jig_refill())
        frow.Add(self.jig_sug_only, 0, wx.RIGHT, 12)
        s.Add(frow, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        row1, row2 = wx.BoxSizer(wx.HORIZONTAL), wx.BoxSizer(wx.HORIZONTAL)
        b1, b2 = wx.Button(p, label="Select all THT"), wx.Button(p, label="Clear")
        b1.Bind(wx.EVT_BUTTON, lambda e: [self.jig_list.Check(i, fp.is_tht) for i, fp in enumerate(self.jig_view)])
        b2.Bind(wx.EVT_BUTTON, lambda e: [self.jig_list.Check(i, False) for i in range(len(self.jig_view))])
        for b in (b1, b2):
            row1.Add(b, 0, wx.RIGHT, 6)
        acts = [("Height...", "The body height above the PCB from the datasheet, where a 3D model is generic",
                 self.on_height),
                ("Leave out / take back", "No pocket, no 3D model and no stand-in for this part (an enclosure or a part "
                                          "fitted later)", self.on_ignore),
                ("More room...", "More room around this part's pocket in the holding jig: X and Y in the part's own "
                                 "frame and vertical, each on its own", self.on_room),
                ("Hot part...", "Mark this part hot (or not), with a preset and every heat parameter", self.on_heat),
                ("Part needs...", "What this part asks of the jig (a flexible liner, a cushion, ESD, a keep-out, ...)",
                 self.on_needs),
                ("Accept all suggestions", "Every suggested part need in use", self.on_accept_all)]
        row2.Add(wx.StaticText(p, label="Selected part:"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        for lab, tip, fn in acts:
            b = wx.Button(p, label=lab)
            b.SetToolTip(tip)
            b.Bind(wx.EVT_BUTTON, fn)
            row2.Add(b, 0, wx.RIGHT, 6)
        s.Add(row1, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        s.Add(row2, 0, wx.LEFT | wx.RIGHT | wx.TOP | wx.BOTTOM, 12)
        self._note(p, s, "HOT (auto) = found by the toolkit; untick it with \"Hot part...\" if it isn't. Heights come "
                         "from the 3D models; set the datasheet body height where a model is generic. The STL files are "
                         "made by the plugin itself (no AI, the same file every time).")

    def _p_jig_pair(self, p, s):
        jc = self.cfg["jig"]
        self.jig_side_opts = [("auto", "auto (top, then bottom)"), (["top"], "top side only"),
                              (["bottom"], "bottom side only"), (["top", "bottom"], "top, then bottom"),
                              (["bottom", "top"], "bottom, then top")]
        self.jig_sides = self._choice(p, self.jig_side_opts, jc.get("sides", "auto"))
        self.hinge_opts = [("print_in_place", "hinged pair, one piece (default)"),
                           ("pin", "hinged pair, two pieces on a pin"), ("slotted", "hinged pair, slotted pin hinge"),
                           ("living", "hinged pair, flexible hinge (multi-material)"), ("none", "two separate jigs")]
        cur_h = str(jc.get("hinge", "print_in_place"))
        self.hinge = self._choice(p, self.hinge_opts, "slotted" if cur_h == "lift_off" else cur_h)
        self.latch_opts = [("auto", "auto (snap under 60 mm, else briefcase)"), ("briefcase", "briefcase latch"),
                           ("snap", "snap hook"), ("magnet", "magnets"), ("screw", "thumb screw"), ("none", "none")]
        self.latch = self._choice(p, self.latch_opts, str(jc.get("latch", "auto")))
        self.badge_sides = wx.CheckBox(p, label="\"PCB TestKit\" along the closed pair's sides, split between the jigs")
        self.badge_sides.SetValue(bool(jc.get("badge_sides", True)))
        self.nest_opts = [("auto", "auto (second SMD side)"), ("both", "both SMD sides"), ("none", "none")]
        self.nest = self._choice(p, self.nest_opts, jc.get("paste_nest", "auto"))
        self._rows(p, s, [("Hand-solder sides (jig sets)", self.jig_sides), ("Jig pair", self.hinge),
                          ("Latch", self.latch), ("Lettering", self.badge_sides), ("Paste-print nest", self.nest)])
        self._note(p, s, "One piece: both jigs and a door hinge print together, unfolded; the knuckles come off the "
                         "printer already on their pin and cannot come apart. Fold the holding jig over, latch, turn the "
                         "stack over, unlatch and swing the placement jig open. Tall parts or long leads give the hinge "
                         "a slide (straight down, straight off), and the guide says why.")

    def _p_jig_mat(self, p, s):
        jc = self.cfg["jig"]
        mmc = jc.get("multi_material") or {}
        self.mm_allow = wx.CheckBox(p, label="Jigs may combine materials (needs a printer that prints several)")
        self.mm_allow.SetValue(bool(mmc.get("allow")))
        self.mm_strats = ["auto", "multi_tool", "inserts", "cast", "cut", "single"]
        self.mm_strat = wx.Choice(p, choices=self.mm_strats)
        st = str(mmc.get("strategy", "auto"))
        self.mm_strat.SetSelection(self.mm_strats.index(st) if st in self.mm_strats else 0)
        self.jig_heat = wx.TextCtrl(p, value="%g" % float(jc.get("heat_insert_mm", 1.0)), size=(70, -1))
        self.jig_ignore_models = wx.TextCtrl(p, value=", ".join(str(x) for x in (jc.get("ignore_models") or [])),
                                             size=(420, -1))
        self.jig_ignore_models.SetHint("e.g. *enclosure*, case.step")
        self._rows(p, s, [("Several materials", self.mm_allow), ("How", self.mm_strat),
                          ("Heat-resistant insert for HOT parts (mm, 0 = none)", self.jig_heat),
                          ("3D model files to leave out", self.jig_ignore_models)])
        self._note(p, s, "A printed jig softens at 60 to 80 C. Parts that get hot all over while soldered get room for "
                         "a heat-resistant insert (silicone, PTFE, FR-4), or heat-resistant material printed into the "
                         "jig where the printer can. Set a part's own heat under Solder jigs > Hot part.")

    def _p_placer(self, p, s):
        sl = dict(self.cfg.get("slide") or {})
        self.slide_on = wx.CheckBox(p, label="Make a drop-in placer (load a tray, pull a gate, parts slide onto the board)")
        self.slide_on.SetValue(bool(sl.get("enabled")))
        self.slide_opts = {"kinds": ["both", "smd", "tht"], "gate": ["pull", "lever", "sequential", "none"],
                           "tray": ["batch", "per_board", "magazine"], "layout": ["auto", "vertical", "radial"]}
        shown = {"kinds": {"both": "for SMD and THT", "smd": "for SMD only (with the paste stencil)",
                           "tht": "for THT only"}}
        self.slide_ctl = {}
        rows = [("", self.slide_on)]
        for key, opts in self.slide_opts.items():
            c = wx.Choice(p, choices=[shown.get(key, {}).get(o) or o for o in opts])
            cur = str(sl.get(key, opts[0]))
            c.SetSelection(opts.index(cur) if cur in opts else 0)
            self.slide_ctl[key] = c
            rows.append(({"kinds": "Parts", "gate": "Gate", "tray": "Tray", "layout": "Layout"}[key], c))
        self._rows(p, s, rows)
        b = wx.Button(p, label="Which parts slide...")
        b.Bind(wx.EVT_BUTTON, self.on_slide_parts)
        s.Add(b, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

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

    # ------------------------------------------------------------------ Assembly, printer
    def _p_assembly(self, p, s):
        ac = dict(self.cfg.get("assembly") or {})
        rf = dict(ac.get("reflow") or {})
        self.asm_opts = {
            "smd": [("auto", "soldered here"), ("fab", "by the fab"), ("none", "left out")],
            "placement": [("hand", "placed by hand"), ("machine", "placed by machine")],
            "process": [("auto", "auto"), ("hot_plate", "hot plate"), ("oven", "reflow oven"),
                        ("hot_air", "hot air"), ("vapour_phase", "vapour phase")],
            "paste": [("sac305", "SAC305"), ("sn63pb37", "Sn63Pb37"), ("snbi", "SnBi (low temp.)")]}
        cur = {"smd": ac.get("smd", "auto"), "placement": ac.get("placement", "hand"),
               "process": rf.get("process", "auto"), "paste": rf.get("paste", "sac305")}
        self.asm_ctl = {k: self._choice(p, opts, cur[k]) for k, opts in self.asm_opts.items()}
        self.asm_stencil = wx.CheckBox(p, label="Printed paste stencil (half-ticked: with an SMD drop-in placer)",
                                       style=wx.CHK_3STATE | wx.CHK_ALLOW_3RD_STATE_FOR_USER)
        ps = ac.get("printed_stencil", "auto")
        self.asm_stencil.Set3StateValue(wx.CHK_UNDETERMINED if isinstance(ps, str) and ps.lower() == "auto" else
                                        (wx.CHK_CHECKED if ps is True or str(ps).lower() == "true" else
                                         wx.CHK_UNCHECKED))
        self._rows(p, s, [("SMD parts", self.asm_ctl["smd"]), ("Placement", self.asm_ctl["placement"]),
                          ("Reflow", self.asm_ctl["process"]), ("Solder paste", self.asm_ctl["paste"]),
                          ("Stencil", self.asm_stencil)])
        self._note(p, s, "A printed stencil per SMD side comes from the board's paste layer, on pins on the paste-print "
                         "nest; the paste layer is also written as Gerber and SVG to order a steel one.")

    def _p_printer(self, p, s):
        from ..pcbtestkit import printer as PR
        cfg = self.cfg
        lib, _w = PR.load(getattr(self.design, "project_dir", "") or "")
        self.pr_ids = sorted(lib)
        want = cfg.get("printer") or ""
        cur_id = want if isinstance(want, str) else (want or {}).get("id", "")
        self.printer_ch = wx.Choice(p, choices=["(default)"] + ["%s: %s" % (k, lib[k].get("name", k)) for k in self.pr_ids])
        self.printer_ch.SetSelection(1 + self.pr_ids.index(cur_id) if cur_id in self.pr_ids else 0)
        prof = PR.resolve(cfg, getattr(self.design, "project_dir", "") or "", self.design.user_config)
        self.inventory = wx.TextCtrl(p, value=", ".join(prof.get("inventory") or []), size=(320, -1))
        self.inventory.SetToolTip("Materials on hand (ids from 'pcbtestkit materials list'), comma separated")
        self.printer_lib = lib
        self.printer_ch.Bind(wx.EVT_CHOICE, self._on_printer)
        bed = (cfg.get("batch") or {}).get("bed_mm") or [220, 220]
        self._rows(p, s, [("Printer", self.printer_ch), ("Materials on hand", self.inventory)])
        self._note(p, s, "Printer bed for the jigs: %g x %g mm (batch.bed_mm). A catalog of your printers with every "
                         "parameter, presets by brand and model and the best printer per job come in 1.4.0." % tuple(bed))

    def _on_printer(self, _evt=None):
        """A printer chosen: its own materials on hand fill the field (edit them after)."""
        k = self.printer_ch.GetSelection()
        if k > 0:
            inv = self.printer_lib.get(self.pr_ids[k - 1], {}).get("inventory") or []
            self.inventory.SetValue(", ".join(str(x) for x in inv))

    # ------------------------------------------------------------------ Pictures and video, datasheets
    def _p_pictures(self, p, s):
        cfg = self.cfg
        vc = cfg.get("visuals") or {}
        self.renderer_opts = [("auto", "Automatic: KiCad; PCB TestKit's own renderer where KiCad leaves a model out"),
                              ("kicad", "KiCad (kicad-cli, ray traced)"),
                              ("builtin", "PCB TestKit's own renderer (no KiCad 3D viewer needed)")]
        self.renderer = self._choice(p, self.renderer_opts, str(vc.get("renderer") or "auto"))
        self.iq_opts = [("basic", "basic (flat, fastest)"), ("standard", "standard (shadows)"),
                        ("best", "best (shadows, anti-aliasing)"), ("high", "KiCad high (about 6x slower)")]
        self.image_quality = self._choice(p, self.iq_opts, str(vc.get("quality") or "best"), 2)
        self.vq_opts = [("basic", "basic (flat, fastest)"), ("standard", "standard ray tracing (shadows)"),
                        ("best", "best (adds anti-aliasing, 2x slower)"), ("high", "KiCad high (6x slower)")]
        self.video_quality = self._choice(p, self.vq_opts, str((cfg.get("video") or {}).get("quality") or "standard"), 1)
        self._rows(p, s, [("Renderer", self.renderer), ("3D pictures", self.image_quality),
                          ("Explainer video", self.video_quality)])
        try:
            from ..pcbtestkit.visuals import find_kicad_cli
            cli = find_kicad_cli()
        except Exception:  # noqa: BLE001
            cli = None
        self._note(p, s, ("KiCad's renderer: %s found." % cli) if cli else
                   "KiCad's renderer (kicad-cli) was not found: PCB TestKit's own renderer draws every picture.")
        self._note(p, s, "Typical time on an 8-core laptop: a guide's pictures take about a minute at best quality "
                         "(1.3 to 1.8 times as long with PCB TestKit's own renderer); the explainer video renders in the "
                         "background, minutes at standard quality. Whether pictures and the video are made at all: "
                         "Overview.")

    def _p_datasheets(self, p, s):
        dcfg = self.cfg.get("datasheets") or {}
        self.ds_pdf = wx.CheckBox(p, label="Also as PDF: every datasheet and all of them in one book")
        self.ds_pdf.SetValue(bool(dcfg.get("pdf", True)))
        sp = str(dcfg.get("style") or "")
        self.ds_style = wx.FilePickerCtrl(p, path=sp if not sp or os.path.isabs(sp) else
                                          os.path.join(self.design.project_dir, sp),
                                          message="Datasheet style (JSON)", wildcard="Datasheet style (*.json)|*.json")
        self._rows(p, s, [("PDF", self.ds_pdf), ("Your style (JSON)", self.ds_style)], grow=True)
        self._note(p, s, "The style file sets the page, fonts, colours, logo, letterhead, header and footer "
                         "('python3 -m pcbtestkit datasheet-style init' writes a starter). Empty: datasheet-style.json "
                         "next to the board, else the default look.")

    def _p_ai(self, p, s):
        py = sys.executable if os.path.basename(sys.executable).lower().startswith("python") else "python3"
        proj = self.design.project_dir
        cmd = '%s -m pcbtestkit mcp --project "%s" --profile core' % (py, proj)
        self.mcp_cmd = "claude mcp add pcbtestkit --env PYTHONPATH=\"%s\" -- %s" % (ROOT, cmd)
        self.agent_cmd = 'PYTHONPATH="%s" %s -m pcbtestkit guide' % (ROOT, py)
        self.mcp_json = json.dumps({"mcpServers": {"pcbtestkit": {"command": py, "args": ["-m", "pcbtestkit", "mcp",
                                                                                            "--project", proj,
                                                                                            "--profile", "core"],
                                                                 "env": {"PYTHONPATH": ROOT}}}}, indent=2)
        self._note(p, s, "Every setting can be made in these pages without AI. If you like, let your own AI model make "
                         "the judgement calls (rail limits, tolerances, functional steps): it works through validated "
                         "tools and the plugin makes every file from its decisions. Connect any MCP client (the core "
                         "profile uses about half the tokens); agents with a shell (Claude Code, Codex, Cursor) are "
                         "cheaper still with the third command.")
        t = wx.TextCtrl(p, value=self.mcp_cmd + "\n\n" + self.mcp_json + "\n\n" + self.agent_cmd,
                        style=wx.TE_MULTILINE | wx.TE_READONLY, size=(-1, 220))
        t.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        s.Add(t, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        for lab, txt in (("Copy Claude Code command", self.mcp_cmd), ("Copy MCP JSON config", self.mcp_json),
                         ("Copy agent command", self.agent_cmd)):
            b = wx.Button(p, label=lab)
            b.Bind(wx.EVT_BUTTON, lambda e, x=txt: self._copy(x))
            row.Add(b, 0, wx.RIGHT, 6)
        dec = wx.Button(p, label="Show open decisions")
        dec.Bind(wx.EVT_BUTTON, self.on_decisions)
        row.Add(dec, 0)
        s.Add(row, 0, wx.ALL, 12)

    def _p_advanced(self, p, s):
        from ..pcbtestkit.config import DEFAULTS
        self.adv_changes: dict = {}
        self.adv_reset: set = set()
        cur, dflt = _flat(self.cfg), _flat(DEFAULTS)
        self.adv_keys = sorted(k for k in set(cur) | set(dflt) if not _on_pages(k))
        self.adv_cur, self.adv_dflt = cur, dflt
        self._note(p, s, "%d settings. Select one, change its value (a number, true / false, text, or JSON for a list) "
                         "and press Set; Default takes the default back. Changed ones are marked *. docs/reference/"
                         "config.md says what each does." % len(self.adv_keys))
        frow = wx.BoxSizer(wx.HORIZONTAL)
        frow.Add(wx.StaticText(p, label="Filter"), 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 6)
        self.adv_filter = wx.SearchCtrl(p, size=(320, -1))
        self.adv_filter.ShowCancelButton(True)
        frow.Add(self.adv_filter, 0)
        s.Add(frow, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.adv_list = wx.ListCtrl(p, style=wx.LC_REPORT | wx.LC_SINGLE_SEL, size=(-1, 360))
        for i, (lab, w) in enumerate((("Setting", 300), ("Value", 260), ("Default", 200))):
            self.adv_list.InsertColumn(i, lab, width=w)
        s.Add(self.adv_list, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        erow = wx.BoxSizer(wx.HORIZONTAL)
        self.adv_key = wx.StaticText(p, label="(select a setting)")
        self.adv_val = wx.TextCtrl(p, size=(300, -1), style=wx.TE_PROCESS_ENTER)
        b_set, b_def = wx.Button(p, label="Set"), wx.Button(p, label="Default")
        erow.Add(self.adv_key, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 8)
        erow.Add(self.adv_val, 1, wx.RIGHT, 6)
        erow.Add(b_set, 0, wx.RIGHT, 6)
        erow.Add(b_def, 0)
        s.Add(erow, 0, wx.EXPAND | wx.ALL, 12)
        self._adv_fill()
        self.adv_filter.Bind(wx.EVT_TEXT, lambda e: self._adv_fill())
        self.adv_list.Bind(wx.EVT_LIST_ITEM_SELECTED, self._adv_pick)
        b_set.Bind(wx.EVT_BUTTON, self._adv_set)
        self.adv_val.Bind(wx.EVT_TEXT_ENTER, self._adv_set)
        b_def.Bind(wx.EVT_BUTTON, self._adv_default)

    @staticmethod
    def _show(v) -> str:
        return v if isinstance(v, str) else json.dumps(v)

    def _adv_value(self, k):
        if k in self.adv_changes:
            return self.adv_changes[k]
        if k in self.adv_reset:
            return self.adv_dflt.get(k)
        return self.adv_cur.get(k, self.adv_dflt.get(k))

    def _adv_fill(self):
        q = self.adv_filter.GetValue().strip().lower()
        self.adv_view = [k for k in self.adv_keys if q in k.lower()]
        self.adv_list.DeleteAllItems()
        for i, k in enumerate(self.adv_view):
            mark = "* " if (k in self.adv_changes or k in self.adv_reset) else ""
            self.adv_list.InsertItem(i, mark + k)
            self.adv_list.SetItem(i, 1, self._show(self._adv_value(k)))
            self.adv_list.SetItem(i, 2, self._show(self.adv_dflt.get(k)) if k in self.adv_dflt else "-")

    def _adv_pick(self, evt):
        k = self.adv_view[evt.GetIndex()]
        self.adv_key.SetLabel(k)
        self.adv_val.SetValue(self._show(self._adv_value(k)))
        self.pages["advanced"].Layout()

    def _adv_set(self, _evt=None):
        k = self.adv_key.GetLabel()
        if k not in self.adv_keys:
            return
        text = self.adv_val.GetValue().strip()
        try:
            v = json.loads(text)
        except ValueError:
            v = text
        self.adv_reset.discard(k)
        self.adv_changes[k] = v
        self._adv_fill()

    def _adv_default(self, _evt=None):
        k = self.adv_key.GetLabel()
        if k not in self.adv_keys:
            return
        self.adv_changes.pop(k, None)
        self.adv_reset.add(k)
        self.adv_val.SetValue(self._show(self.adv_dflt.get(k)))
        self._adv_fill()

    def _adv_apply(self, u: dict) -> None:
        """The last page's changes into the user's settings (a default taken back: the user's value removed)."""
        def walk(path, make):
            d = u
            for part in path[:-1]:
                if not isinstance(d.get(part), dict):
                    if not make:
                        return None
                    d[part] = {}
                d = d[part]
            return d
        for k in sorted(self.adv_reset):
            d = walk(k.split("."), False)
            if d is not None:
                d.pop(k.split(".")[-1], None)
        for k, v in sorted(self.adv_changes.items()):
            walk(k.split("."), True)[k.split(".")[-1]] = v

    @staticmethod
    def _copy(text):
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(text))
            wx.TheClipboard.Close()

    def on_decisions(self, _evt):
        from ..pcbtestkit.agent import Workspace
        self.save()
        ws = Workspace(self.board_path, persist=False)
        r = ws.call("get_open_decisions")
        lines = ["%s [%s] %s (%d items)" % (d["id"], d["priority"], d["question"], len(d["items"]))
                 for d in r.get("decisions", [])]
        wx.MessageBox("\n\n".join(lines) or "No open decisions.", "Open decisions")

    # ------------------------------------------------------------------ the part list's actions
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
        dlg = wx.Dialog(self.win, title="Part needs: %s" % fp.ref, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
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
            g.Add(wx.StaticText(dlg, label=lab[:90]), 0, wx.ALIGN_CENTER_VERTICAL)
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
                    ups.append({"ref": fp.ref, "need": n, "value": dict(params, preset=preset) if params else preset})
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
        dlg = wx.Dialog(self.win, title="More room for %s" % fp.ref)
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
        dlg = wx.Dialog(self.win, title="Hot part: %s" % fp.ref)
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
            new = self._params_dialog(dlg, "heat", presets[max(0, pre.GetSelection())], params)
            if new is not None:
                params.clear()
                params.update(new)
                hot.SetValue(True)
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
        dlg = wx.TextEntryDialog(self.win, "Body height of %s above the PCB (mm, from the datasheet):" % fp.ref,
                                 "Part height", "%g" % float(cur))
        if dlg.ShowModal() == wx.ID_OK:
            try:
                h = float(dlg.GetValue().replace(",", "."))
                if not 0.1 <= h <= 80:
                    raise ValueError
                self.jig_heights[fp.ref] = round(h, 2)
                self._jig_relabel(i, fp)
            except ValueError:
                wx.MessageBox("Enter a height between 0.1 and 80 mm.", "PCB TestKit")
        dlg.Destroy()

    # ------------------------------------------------------------------ back to pcbtestkit.json
    def collect(self):
        u = load_user_config(self.design.config_path) if os.path.exists(self.design.config_path) else {}
        u["fab_profile"] = self.fab.GetStringSelection()
        tc = self.tech.GetStringSelection()
        tech = u.setdefault("tech", {})
        if self.csys.GetSelection() >= 0:
            tech["system"] = self.order_systems[self.csys.GetSelection()]
            tech.pop("table", None)
        tech["class"] = None if (not tc or tc.startswith("(")) else tc
        keep = [c for c in tech.get("checks") or [] if (c.split(":")[0] if isinstance(c, str) else c.get("system"))
                not in self.std_systems]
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
        fx["mode"] = self._val(self.fix_modes, self.fix_mode)
        fx["outline"] = self.outline.GetStringSelection()
        fx["panel"] = {"cols": 1, "rows": 1, "spacing_mm": float((fx.get("panel") or {}).get("spacing_mm", 10.0))}
        u.setdefault("batch", {}).update({"count": self.batch_n.GetValue(), "cols": self.batch_cols.GetValue()})
        if "environment" in self.pages:
            u["environment"] = self.environment_setting()
            if self.env_remember.GetValue() and u["environment"]["path"] not in ("", "none"):
                from ..pcbtestkit import settings
                settings.remember_environment(u["environment"])
        u.setdefault("video", {})["quality"] = self._val(self.vq_opts, self.video_quality)
        vis = u.setdefault("visuals", {})
        vis["quality"] = self._val(self.iq_opts, self.image_quality)
        rnd = self._val(self.renderer_opts, self.renderer)
        if rnd != "auto" or "renderer" in vis:
            vis["renderer"] = rnd
        if not isinstance(u.get("facility"), dict):          # an inline definition stays as it is
            u["facility"] = self.fac_ids[max(0, self.facility.GetSelection())]
        fx["route"] = self.route_fx.GetValue()
        nk = self._val(self.fx_nest_opts, self.fx_nest)
        fx["nest"] = dict(fx.get("nest") or {}, enabled=nk != "off", **({} if nk == "off" else {"entry": nk}))
        pr = u.setdefault("program", {})
        pr["connector"] = self._val(self.prog_opts, self.prog_conn)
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
        for key, ctl in (("current_limit_a", self.sup_i), ("max_idle_current_a", self.idle_max),
                         ("min_idle_current_a", self.idle_min)):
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
        jg["ignore_models"] = [x.strip() for x in self.jig_ignore_models.GetValue().replace(";", ",").split(",")
                               if x.strip()]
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
        jg["sides"] = self._val(self.jig_side_opts, self.jig_sides)
        jg["paste_nest"] = self._val(self.nest_opts, self.nest)
        jg["hinge"] = self._val(self.hinge_opts, self.hinge)
        jg["latch"] = self._val(self.latch_opts, self.latch)
        if self.badge_sides.GetValue() is False or "badge_sides" in jg:
            jg["badge_sides"] = self.badge_sides.GetValue()
        if self.jig_heights:
            jg["heights"] = dict(self.jig_heights)
        if "advanced" in self.pages:
            self._adv_apply(u)
        return u

    def save(self, notify=False) -> bool:
        self.problems = []
        u = self.collect()
        if self.problems:
            wx.MessageBox("Not saved (%s):\n\n%s" % (self.design.board.name, "\n".join(self.problems)), "PCB TestKit",
                          wx.ICON_WARNING)
            return False
        save_user_config(self.design.config_path, u)
        self.design.reload_config(u)
        self._initial = json.dumps(u, sort_keys=True, default=str)
        if notify:
            wx.MessageBox("Saved to %s" % self.design.config_path, "PCB TestKit")
        return True


def add_pages(book, bs: BoardSettings, under=None, first=None):
    """Build every page of ``bs`` into ``book`` (a wx.Treebook). Without ``under``: as the book's own top-level
    pages. With ``under`` (a page already in the book): as its sub-pages, the Overview built into ``first`` (``under``
    itself, so the board's node shows its Overview)."""
    made = {}
    for key, title, parent, _what in bs.page_list():
        if key == "overview" and first is not None:
            p = first
        else:
            p = page(book)
        bs.build(key, p)
        if key == "overview" and first is not None:
            made[key] = p
            continue
        if parent is None and under is None:
            book.AddPage(p, title)
        else:
            host = made.get(parent) if parent else (under if under is not None else None)
            book.InsertSubPage(book.FindPage(host), p, title)
        made[key] = p
    bs.finished()
    bs.refresh_summary()
    return made
