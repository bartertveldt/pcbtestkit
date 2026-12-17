"""Every setting of one board (its pcbtestkit.json) as the pages of a tree of menus (U2, 1.3.3).

The one-board window (``dialog.MainDialog``) and every board in the catalog window (``environment_dialog``) show the
same pages, built here. Every page shows the few choices most people change, each with what it does (a choice says
what the option picked does); everything else of that area is under the page's own "Advanced settings", folded away,
by section, each with a readable name, the right control, what it does and its default (pcbtestkit/setting_texts.py).
``collect`` turns the pages back into pcbtestkit.json; ``save`` writes it.
"""
from __future__ import annotations

import json
import os
import shlex
import sys
import textwrap

import wx
import wx.grid

from ..pcbtestkit import classify as C
from ..pcbtestkit import setting_texts as ST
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
    ("fixture", "Fixture", None, "The pogo-pin fixture: what kind, how many boards at once, the tester it plugs into."),
    ("environment", "Test environment", None, "Stations made for many boards that this board's fixture plugs into."),
    ("jig", "Solder jigs", None, "The parts soldered by hand, held by the jigs."),
    ("jig_pair", "Jig pair and hinge", "jig", "How the two jigs fold together and close."),
    ("jig_mat", "Materials and heat", "jig", "Parts that get hot, several materials in one jig, models left out."),
    ("placer", "Drop-in placer", "jig", "Load a tray, pull a gate, the parts slide onto the board."),
    ("assembly", "Assembly (SMD)", None, "Who solders the SMD parts, how they are placed and reflowed."),
    ("printer", "Printer", None, "The 3D printer the jigs, nests and placers are made for."),
    ("pictures", "Pictures and video", None, "How well the 3D pictures and the explainer video are drawn."),
    ("datasheets", "Datasheets", None, "A datasheet for every output, as pages and as PDF in your style."),
    ("costs", "Costs and timing", None, "What the kit costs and how long production takes, for the guide's estimates."),
    ("ai", "AI assistant", None, "Optional: let your own AI model make the judgement calls."),
    ("more", "Other settings", None, "Settings no page above has (new ones, before they get a place)."),
]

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


_UNITS = (("_mm2", " (mm2)"), ("_mm", " (mm)"), ("_deg", " (degrees)"), ("_pct", " (%)"), ("_ms", " (ms)"),
          ("_s", " (s)"), ("_c", " (C)"), ("_n", " (N)"), ("_v", " (V)"), ("_a", " (A)"), ("_ohm", " (ohm)"))


def human(key: str, prefix: str = "") -> str:
    """"jig.hold_clearance_mm" -> "Hold clearance (mm)"; nested keys keep their group: "Mux: settle (ms)"."""
    rest = key[len(prefix):].lstrip(".") if prefix and key.startswith(prefix) else key.split(".", 1)[-1]
    parts = [p_ for p_ in rest.split(".") if p_]
    if not parts:
        parts = [key]
    last = parts[-1]
    unit = ""
    for suf, u in _UNITS:
        if last.endswith(suf) and len(last) > len(suf):
            last, unit = last[:-len(suf)], u
            break
    words = [w.replace("_", " ") for w in parts[:-1]] + [last.replace("_", " ")]
    text = ": ".join(words) + unit
    return text[:1].upper() + text[1:]


WIDE = 340        # the widest a control may be: every page fits a window on a 1024 x 768 screen without scrolling sideways


def page(book):
    """A page that scrolls when its settings are taller than the window; its texts wrap to the window's width."""
    p = wx.ScrolledWindow(book, style=wx.VSCROLL | wx.HSCROLL)
    p.SetScrollRate(12, 12)

    def later(e):
        e.Skip()
        wx.CallAfter(rewrap, p)
    p.Bind(wx.EVT_SIZE, later)
    p.Bind(wx.EVT_SHOW, later)                     # a page resized while hidden in the book wraps when it is shown
    return p


_WRAPPED: dict = {}         # a page's id -> the texts that wrap to its width (wxPython hands back fresh wrappers for
                            # windows inside a folded section, so the page keeps the very objects that were marked)


def _page_of(win):
    while win is not None and not isinstance(win, wx.ScrolledWindow):
        win = win.GetParent()
    return win


def wrap_to(st, text, width):
    """``text`` on ``st`` in lines no wider than ``width``: wx's own wrap, and where it leaves the text wider than that
    (as the Printers window's material note was on Windows), lines broken at the text's mean character width."""
    st.SetLabel(text)
    st.Wrap(width)
    try:
        st.InvalidateBestSize()
        if st.GetBestSize().width <= width + 8:
            return
        sample = "abcdefghijklmnopqrstuvwxyz ABCDEFGHIJ 0123456789"
        per = max(1.0, st.GetTextExtent(sample).width / float(len(sample)))
        n = max(16, int(width / per) - 2)
        st.SetLabel("\n".join(textwrap.fill(par, n) if par else "" for par in text.split("\n")))
    except RuntimeError:                                   # the window is gone
        pass


def wraps(st, text=None, width=520):
    """Mark a text to wrap to its page's width (the page wraps it again when resized or a section unfolds)."""
    st._pcbtk_text = st.GetLabel() if text is None else text
    wrap_to(st, st._pcbtk_text, getattr(st, "_pcbtk_wrapped", width))
    pg = _page_of(st.GetParent())
    if pg is not None:
        texts = _WRAPPED.setdefault(pg.GetId(), [])
        if not any(t is st for t in texts):
            texts.append(st)
    return st


def narrow(ctl, width=WIDE):
    """A control no wider than ``width``: a long choice, path or list still fits the page."""
    best = ctl.GetBestSize()
    if best.width > width:
        ctl.SetMinSize(wx.Size(width, best.height))
    return ctl


def rewrap(p, force=False):
    """Every marked text of page ``p`` wrapped to what is left of the page's width where it starts."""
    try:
        cw = p.GetClientSize().width
    except RuntimeError:                                   # the window is gone
        return
    if cw < 100 or not p.IsShownOnScreen() or (not force and getattr(p, "_pcbtk_w", 0) == cw):
        return
    p._pcbtk_w = cw
    p.Layout()
    left = p.GetScreenPosition().x - p.CalcUnscrolledPosition(wx.Point(0, 0)).x
    texts = _WRAPPED[p.GetId()] = [t for t in _WRAPPED.get(p.GetId(), []) if t]      # a closed window's are gone
    for st in texts:
        if not st.IsShownOnScreen():
            continue
        w = max(200, min(720, cw - (st.GetScreenPosition().x - left) - 20))
        if getattr(st, "_pcbtk_wrapped", None) != w:
            st._pcbtk_wrapped = w
            wrap_to(st, st._pcbtk_text, w)
    p.Layout()
    p.FitInside()


class BoardSettings:
    """One board's settings, built into pages. ``context``: "board" (the one-board window: output folder and test
    environment pages) or "catalog" (a board of the catalog window: the catalog has the output folder and the test
    environment for all its boards)."""

    def __init__(self, win, board_path: str, context: str = "board"):
        from ..pcbtestkit.config import DEFAULTS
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
        self.raw_cur, self.raw_dflt = _flat(self.cfg), _flat(DEFAULTS)
        self.raw_ctl: dict = {}                         # key -> (control, kind)
        # settings no page has: from the defaults and the user's own file (not values worked out from them)
        self.more_keys = sorted(k for k in set(_flat(self.user)) | set(self.raw_dflt)
                                if not ST.covered(k) and not k.startswith("_"))

    # ------------------------------------------------------------------ the pages
    def page_list(self):
        return [p for p in PAGES if not (self.context == "catalog" and p[0] == "environment") and
                not (p[0] == "more" and not self.more_keys)]

    def build(self, key, p):
        """Build one page into ``p`` (a page from :func:`page`)."""
        title = next(t for k, t, _p, _d in PAGES if k == key)
        what = next(d for k, _t, _p, d in PAGES if k == key)
        s = wx.BoxSizer(wx.VERTICAL)
        head = wx.StaticText(p, label=title)
        head.SetFont(head.GetFont().Bold().Scaled(1.25))
        s.Add(head, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        s.Add(wraps(wx.StaticText(p, label=what)), 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.pages[key] = p
        getattr(self, "_p_" + key)(p, s)
        p.SetSizer(s)
        p.FitInside()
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

    # ------------------------------------------------------------------ building blocks
    @staticmethod
    def _grey():
        """The explanations' colour: between the text and the background (readable, light or dark)."""
        fg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOWTEXT)
        bg = wx.SystemSettings.GetColour(wx.SYS_COLOUR_WINDOW)
        mix = lambda a, b: int(round(0.6 * a + 0.4 * b))
        return wx.Colour(mix(fg.Red(), bg.Red()), mix(fg.Green(), bg.Green()), mix(fg.Blue(), bg.Blue()))

    @staticmethod
    def _relayout(win):
        while win is not None and not isinstance(win, wx.ScrolledWindow):
            win = win.GetParent()
        if win is not None:
            win.Layout()
            win.FitInside()

    def _form(self, parent, sizer):
        """A two-column form (names left, controls with what they do right), added to ``sizer``."""
        g = wx.FlexGridSizer(0, 2, 12, 16)
        g.AddGrowableCol(1)
        sizer.Add(g, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        return g

    def _field(self, parent, g, label, ctl, text="", helps=None, opts=None):
        """One setting: its name, its control and, under it, what it does. ``helps``: {value: text} for a choice, the
        text of the option picked (``opts``: the choice's (value, label) list)."""
        lab = wx.StaticText(parent, label=label)
        lab.Wrap(210)
        g.Add(lab, 0, wx.TOP, 4)
        col = wx.BoxSizer(wx.VERTICAL)
        if isinstance(ctl, wx.Window):
            narrow(ctl)
        col.Add(ctl, 0)
        tip = wx.StaticText(parent, label="")
        tip.SetForegroundColour(self._grey())
        col.Add(tip, 0, wx.TOP, 3)
        g.Add(col, 1, wx.EXPAND)

        def update(_e=None):
            t = text
            if helps and opts is not None:
                v = opts[max(0, ctl.GetSelection())][0]
                h = helps.get(v if isinstance(v, str) else json.dumps(v), "")
                t = (h + ("  " + text if text else "")) if h else text
            wraps(tip, t)
            tip.Show(bool(t))
            self._relayout(parent)
            if _e is not None:
                _e.Skip()
        update()
        if helps:
            ctl.Bind(wx.EVT_CHOICE, update)
        return ctl

    @staticmethod
    def _align_forms(*forms):
        """Forms one under the other with one label column (their controls in line), however long their names are.
        Call once their fields are added."""
        labels = [it.GetWindow() for g in forms for i, it in enumerate(g.GetChildren())
                  if i % 2 == 0 and it.GetWindow() is not None]
        if labels:
            w = max(lb.GetBestSize().width for lb in labels)
            for lb in labels:
                lb.SetMinSize(wx.Size(w, -1))

    def _advanced(self, p, s, label="Advanced settings"):
        """A folded section at the bottom of a page; returns its panel and sizer (create its controls on the panel)."""
        cp = wx.CollapsiblePane(p, label=label, style=wx.CP_DEFAULT_STYLE | wx.CP_NO_TLW_RESIZE)
        s.Add(cp, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        pane = cp.GetPane()
        ps = wx.BoxSizer(wx.VERTICAL)
        pane.SetSizer(ps)
        cp.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED, lambda e: (self._relayout(p), rewrap(p, True)))

        def on_size(e):                                    # opened or closed in code too: wrap its texts again
            e.Skip()
            if getattr(cp, "_pcbtk_open", None) != cp.IsExpanded():
                cp._pcbtk_open = cp.IsExpanded()
                wx.CallAfter(rewrap, p, True)
        cp.Bind(wx.EVT_SIZE, on_size)
        return pane, ps

    @staticmethod
    def _section(parent, sizer, title):
        t = wx.StaticText(parent, label=title)
        t.SetFont(t.GetFont().Bold())
        sizer.Add(t, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        line = wx.StaticLine(parent)
        sizer.Add(line, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP | wx.BOTTOM, 6)

    @staticmethod
    def _note(p, sizer, text, width=520):
        t = wraps(wx.StaticText(p, label=text), width=width)
        t.SetForegroundColour(BoardSettings._grey())
        sizer.Add(t, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        return t

    @staticmethod
    def _rows(p, sizer, rows, grow=False):
        """Plain label / control rows (the catalog window's pages)."""
        g = wx.FlexGridSizer(0, 2, 8, 12)
        if grow:
            g.AddGrowableCol(1)
        for lab, ctl in rows:
            if isinstance(ctl, wx.Window) and not isinstance(ctl, (wx.CheckBox, wx.RadioButton)):
                narrow(ctl)
            g.Add(wx.StaticText(p, label=lab), 0, wx.ALIGN_CENTER_VERTICAL)
            g.Add(ctl, 1 if grow else 0, wx.EXPAND if grow else 0)
        sizer.Add(g, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        return g

    @staticmethod
    def _choice(p, opts, cur, default=0):
        c = wx.Choice(p, choices=[lab for _v, lab in opts])
        vals = [v for v, _l in opts]
        c.SetSelection(vals.index(cur) if cur in vals else default)
        return c

    @staticmethod
    def _val(opts, ctl):
        return opts[max(0, ctl.GetSelection())][0]

    # ------------------------------------------------------------------ the settings without a control of their own
    @staticmethod
    def _show(v) -> str:
        if v is None:
            return ""
        if isinstance(v, bool):
            return "on" if v else "off"
        if isinstance(v, float):
            return "%g" % v
        return v if isinstance(v, str) else json.dumps(v)

    def _raw_settings(self, parent, sizer, page_key, keys=None):
        """Every setting of ``page_key`` in setting_texts (or ``keys``), by section: its name, the right control,
        what it does and its default."""
        if keys is None:
            keys = [k for k, t in ST.TEXTS.items() if t[0] == page_key]
        sections: dict = {}
        for k in keys:
            sec = ST.TEXTS[k][1] if k in ST.TEXTS else "Settings"
            sections.setdefault(sec, []).append(k)
        for sec, ks in sections.items():
            self._section(parent, sizer, sec)
            g = self._form(parent, sizer)
            for k in ks:
                name, text = (ST.TEXTS[k][2], ST.TEXTS[k][3]) if k in ST.TEXTS else (human(k), "")
                ctl, kind = self._raw_ctl(parent, k)
                self.raw_ctl[k] = (ctl, kind)
                d = self.raw_dflt.get(k)
                dtxt = ("Default: %s." % self._raw_default_text(k, d)) if k in self.raw_dflt else ""
                rng = self._range(k)
                if rng and kind == "num":
                    dtxt += " From %s to %s." % (self._num(rng[0]), self._num(rng[1]))
                self._field(parent, g, name, ctl, (text + "  " + dtxt).strip())

    @staticmethod
    def _num(v) -> str:
        """10,000,000 rather than 1e+07."""
        return "{:,}".format(int(v)) if float(v).is_integer() and abs(v) < 1e15 else "%g" % v

    def _raw_default_text(self, k, d):
        if k in ST.CHOICES:
            for v, lab in ST.CHOICES[k]:
                if v == d or str(v) == str(d):
                    return lab
        if d is None or d == "":
            return "empty (automatic)"
        return self._show(d)

    @staticmethod
    def _range(k):
        try:
            from ..pcbtestkit.agent import _RANGES, NEST_RANGES
        except Exception:  # noqa: BLE001
            return None
        last = k.split(".")[-1]
        return (NEST_RANGES.get(last) if ".nest." in k else None) or _RANGES.get(last)

    def _raw_ctl(self, parent, k):
        cur = self.raw_cur.get(k, self.raw_dflt.get(k))
        d = self.raw_dflt.get(k, cur)
        if k in ST.CHOICES:
            opts = ST.CHOICES[k]
            c = wx.Choice(parent, choices=[lab for _v, lab in opts])
            idx = next((i for i, (v, _l) in enumerate(opts) if v == cur or str(v) == str(cur)), 0)
            c.SetSelection(idx)
            return c, "choice"
        if isinstance(d, bool):
            cb = wx.CheckBox(parent, label="")
            cb.SetValue(bool(cur))
            return cb, "bool"
        if isinstance(d, (int, float)):
            t = wx.TextCtrl(parent, value=self._show(cur), size=(100, -1))
            return t, "num"
        if isinstance(d, (list, dict)):
            t = wx.TextCtrl(parent, value=json.dumps(cur), size=(WIDE, -1))
            return t, "json"
        t = wx.TextCtrl(parent, value=self._show(cur), size=(180, -1))     # text, "auto" or a number, or empty
        if d is None or d == "auto":
            t.SetHint("empty: automatic" if d is None else "auto")
        return t, "text"

    def _raw_read(self, k, ctl, kind):
        """The control's value, or raises ValueError with what is wrong."""
        if kind == "choice":
            return ST.CHOICES[k][max(0, ctl.GetSelection())][0]
        if kind == "bool":
            return ctl.GetValue()
        txt = ctl.GetValue().strip()
        if kind == "num":
            d = self.raw_dflt.get(k)
            try:
                v = int(txt) if isinstance(d, int) and not isinstance(d, bool) and "." not in txt else float(txt.replace(",", "."))
            except ValueError:
                raise ValueError("%r is not a number" % txt)
            rng = self._range(k)
            if rng and not rng[0] <= v <= rng[1]:
                raise ValueError("%s is not between %s and %s" % (self._num(v), self._num(rng[0]), self._num(rng[1])))
            return v
        if kind == "json":
            if not txt:
                return [] if isinstance(self.raw_dflt.get(k), list) else {}
            try:
                return json.loads(txt)
            except ValueError:
                if isinstance(self.raw_dflt.get(k), list):          # "J1, J2" for a list of references
                    return [x.strip() for x in txt.replace(";", ",").split(",") if x.strip()]
                raise ValueError("not valid JSON")
        if not txt:                                          # empty: the default (None, "", "auto", a word)
            return self.raw_dflt.get(k)
        try:
            return int(txt) if txt.lstrip("-").isdigit() else float(txt.replace(",", "."))
        except ValueError:
            return txt

    def _raw_apply(self, u: dict) -> None:
        """Every changed setting without a control of its own into the user's settings."""
        for k, (ctl, kind) in sorted(self.raw_ctl.items()):
            try:
                v = self._raw_read(k, ctl, kind)
            except ValueError as e:
                self.problems.append("%s: %s" % (ST.TEXTS[k][2] if k in ST.TEXTS else k, e))
                continue
            cur = self.raw_cur.get(k, self.raw_dflt.get(k))
            if json.dumps(v, sort_keys=True, default=str) == json.dumps(cur, sort_keys=True, default=str):
                continue
            parts = k.split(".")
            d = u
            for part in parts[:-1]:
                if not isinstance(d.get(part), dict):
                    d[part] = {}
                d = d[part]
            d[parts[-1]] = v

    # ------------------------------------------------------------------ Overview
    def _p_overview(self, p, s):
        cfg = self.cfg
        b = self.design.board
        bb = b.outline_bbox()
        self._note(p, s, "%s: %.1f x %.1f mm, %d copper layers, %d parts. PCB TestKit reads the saved board file: "
                         "save it in KiCad first." % (b.name, bb.w, bb.h, len(b.copper_layers),
                                                      len(self.design.components())))
        g = self._form(p, s)
        if self.context == "board":
            self.out_dir = wx.DirPickerCtrl(p, path=os.path.join(self.design.project_dir, "production_test"))
            self.out_dir.SetMinSize(wx.Size(WIDE, -1))
            self._field(p, g, "Output folder", self.out_dir, "Everything is written here; open the guide first.")
        self.outs = {}
        main = wx.BoxSizer(wx.VERTICAL)
        for k, lab in (("guide", "The production guide: how to build the fixture, test and solder (start here)"),
                       ("fixture", "The pogo-pin fixture board (KiCad project)"),
                       ("jig", "The solder jigs (3D printable)"),
                       ("visuals", "3D pictures in the guide (about a minute)"),
                       ("video", "An explainer video (renders in the background, minutes; needs ffmpeg)")):
            cb = wx.CheckBox(p, label=lab)
            cb.SetValue(bool(cfg["outputs"].get(k, True)))
            main.Add(cb, 0, wx.BOTTOM, 4)
            self.outs[k] = cb
        self._field(p, g, "What is made", main)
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
        pane, ps = self._advanced(p, s, "More outputs")
        g3 = self._form(pane, ps)
        for k, lab, text in (("report", "Findings report", "Every finding, the board map, the test scheme, the fixture "
                                                           "and the jigs (the guide links it)."),
                             ("spec", "Specification", "What a good unit is, as JSON (for your own tools)."),
                             ("testplan", "Test scheme", "Every measurement with its limits, as JSON."),
                             ("runner", "Test runner", "The Raspberry Pi / microcontroller program that runs the test.")):
            cb = wx.CheckBox(pane, label="")
            cb.SetValue(bool(cfg["outputs"].get(k, True)))
            self.outs[k] = cb
            self._field(pane, g3, lab, cb, text)
        self._raw_settings(pane, ps, "overview")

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
            return "class %s; %s" % ("not set (the fab profile's limits)" if not tc or tc.startswith("(") else tc,
                                     self.tech_info.GetLabel() or "")
        if key == "test":
            return "pins from the %s side; %s; supply %s%s" % (
                sel(self.probe_side).split(" ")[0], sel(self.signals).split(":")[0],
                self.sup_net.GetStringSelection() or "not set",
                (" at %s V" % self.sup_v.GetValue()) if self.sup_v.GetValue() else "")
        if key == "fixture":
            n = self.batch_n.GetValue()
            return "%s; %d board%s at once; plugs into %s" % (
                sel(self.fix_mode), n, "" if n == 1 else "s", sel(self.facility))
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
            return "%s; latch: %s" % (sel(self.hinge), sel(self.latch))
        if key == "placer":
            return ("on: %s" % sel(self.slide_ctl["kinds"])) if self.slide_on.GetValue() else "off"
        if key == "assembly":
            return "SMD parts %s" % sel(self.asm_ctl["smd"])
        if key == "printer":
            return "%s" % sel(self.printer_ch)
        if key == "pictures":
            return "pictures: %s; video: %s%s" % (
                sel(self.image_quality).split(" (")[0], sel(self.video_quality).split(" (")[0],
                "" if self.outs["video"].GetValue() else " (not made)")
        if key == "datasheets":
            return ("as pages and PDF%s" % ((" in " + os.path.basename(self.ds_style.GetPath())) if self.ds_style.GetPath()
                                            else "") if self.ds_pdf.GetValue() else "as pages only")
        return ""

    # ------------------------------------------------------------------ Board checks
    def _p_checks(self, p, s):
        cfg = self.cfg
        from ..pcbtestkit.classsys import system_id_from_config
        systems = self.design.class_systems()
        self.order_systems = [sid for sid, sy in sorted(systems.items()) if sy.kind != "standard"]
        self.std_systems = [sid for sid, sy in sorted(systems.items()) if sy.kind == "standard"]
        g = self._form(p, s)
        self.csys = wx.Choice(p, choices=["%s - %s" % (sid, systems[sid].name) for sid in self.order_systems])
        cur_sys = system_id_from_config(cfg)
        if cur_sys in self.order_systems:
            self.csys.SetSelection(self.order_systems.index(cur_sys))
        self._field(p, g, "Your fab", self.csys, "The fab or class table whose classes you order in.")
        self.tech = wx.Choice(p, choices=[])
        self.tech_info = wx.StaticText(p, label="")       # filled by _fill_classes, shown under the class
        col = wx.BoxSizer(wx.VERTICAL)
        col.Add(self.tech, 0)
        self.tech_info.SetForegroundColour(self._grey())
        col.Add(self.tech_info, 0, wx.TOP, 3)
        g.Add(wx.StaticText(p, label="Class to order"), 0, wx.TOP, 4)
        g.Add(col, 1, wx.EXPAND)
        self.csys.Bind(wx.EVT_CHOICE, lambda e: self._fill_classes(None))
        self._fill_classes((cfg.get("tech") or {}).get("class"))
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        self.fab = wx.Choice(pane, choices=sorted(FAB_PROFILES))
        self.fab.SetStringSelection(cfg.get("fab_profile", "standard"))
        self._field(pane, g2, "Fab profile", self.fab,
                    "Simpler limits (track, gap, drill) used when no class is set above.")
        cur_checks = [str(c).split(":")[0] if isinstance(c, str) else c.get("system")
                      for c in (cfg.get("tech") or {}).get("checks") or []]
        self.std_checks = wx.CheckListBox(pane, choices=["%s (%s)" % (systems[sid].name,
                                                                      systems[sid].format_class(systems[sid].defaults() or {}))
                                                         for sid in self.std_systems], size=(WIDE, 110))
        for i, sid in enumerate(self.std_systems):
            self.std_checks.Check(i, sid in cur_checks)
        self._field(pane, g2, "Also check against", self.std_checks,
                    "Standards the board is checked against as well (IPC voltage spacing, annular rings, ...).")
        self.kicad_checks = wx.CheckBox(pane, label="")
        self.kicad_checks.SetValue(bool(cfg["analysis"].get("run_kicad_drc", True)))
        self._field(pane, g2, "KiCad's own DRC and ERC", self.kicad_checks,
                    "Runs kicad-cli's design and electrical rule checks and merges them into the report.")
        self._raw_settings(pane, ps, "checks")

    def _fill_classes(self, current):
        """Classes of the selected system + what this board needs in it."""
        sid = self.order_systems[self.csys.GetSelection()] if self.csys.GetSelection() >= 0 else None
        if not sid:
            return
        sy = self.design.class_systems()[sid]
        classes = ["(not set - use the fab profile)"] + sy.all_classes(400)
        self.tech.SetItems(classes)
        try:
            cur = sy.format_class(sy.parse_class(current)) if current else None
        except ValueError:
            cur = None
        self.tech.SetStringSelection(cur if cur in classes else classes[0])
        try:
            req = self.design.evaluate_class(sid, None)["required"]
            if req.get("class"):
                txt = "This board needs at least %s%s%s." % (
                    req["class"], (" (" + ", ".join(req["services"][:3]) + ")") if req.get("services") else "",
                    "" if req["fits"] else ", but it breaks process limits: see the report")
            else:
                txt = "This board is finer than %s supports." % sy.short
        except Exception as e:  # noqa: BLE001 - keep the dialog usable
            txt = "Cannot evaluate: %s" % e
        wraps(self.tech_info, txt)
        self._relayout(self.tech_info)

    def _p_weak(self, p, s):
        self._note(p, s, "Critical and major weak points. Fix them in KiCad, or tick the ones you accept for this "
                         "product: they stay in the report, marked as accepted.")
        self.weak_rows = None
        self.weak_list = wx.CheckListBox(p, choices=[], size=(-1, 260))
        self.weak_list.SetMinSize(wx.Size(300, 260))
        s.Add(self.weak_list, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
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
        pane, ps = self._advanced(p, s)
        self._raw_settings(pane, ps, "weak")

    # ------------------------------------------------------------------ Test plan
    def _p_test(self, p, s):
        tp = self.cfg["testplan"]
        g = self._form(p, s)
        side_opts = self.side_opts = [("auto", "auto"), ("bottom", "bottom"), ("top", "top"), ("both", "both")]
        self.probe_side = self._choice(p, side_opts, tp["probe_side"])
        self._field(p, g, "Probe from", self.probe_side, helps={
            "auto": "The side where most test points can be reached.",
            "bottom": "Pins come up from below (the usual fixture).",
            "top": "Pins come down from above, e.g. when the bottom is full of parts.",
            "both": "Two fixture plates with the board between them, e.g. when a stacked board covers one side."},
            opts=side_opts)
        sig_opts = self.sig_opts = [("none", "rails only"), ("auto", "rails and safe signals"),
                                    ("all", "every reachable net")]
        self.signals = self._choice(p, sig_opts, tp.get("signals", "auto"))
        self._field(p, g, "What is measured", self.signals, helps={
            "none": "Only the power rails and ground.",
            "auto": "The rails, plus the signals a tester can check safely (logic levels, I2C, UART, ...).",
            "all": "Every net with a reachable test point."}, opts=sig_opts)
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        self.max_ch = wx.SpinCtrl(pane, min=1, max=512, initial=int(tp["max_channels"]))
        self._field(pane, g2, "ADC channels", self.max_ch,
                    "How many analog inputs the tester has; more nets than this need multiplexers (below).")
        self.adc = wx.TextCtrl(pane, value=str(tp["adc_max_v"]), size=(100, -1))
        self._field(pane, g2, "ADC input range (V)", self.adc,
                    "The highest voltage an ADC input measures; higher rails go through a divider on the fixture.")
        self._raw_settings(pane, ps, "test")

    def _p_power(self, p, s):
        sup = self.design.supply()
        g = self._form(p, s)
        self.sup_net = wx.Choice(p, choices=[""] + self.design.nets_of_kind("power"))
        self.sup_net.SetStringSelection(sup.get("net") or "")
        self._field(p, g, "Supply net", self.sup_net, "The net the tester powers the board through.")
        self.sup_v = wx.TextCtrl(p, value="" if sup.get("voltage") is None else str(sup.get("voltage")), size=(100, -1))
        self._field(p, g, "Supply voltage (V)", self.sup_v, "What the tester puts on that net.")
        self._section(p, s, "Rails")
        self._note(p, s, "Expected voltage of every power rail. Edit nominal + tolerance, or min/max for a range (e.g. "
                         "a battery); untick Test to leave a rail out. Only rows you change are saved, the others keep "
                         "following the net names.")
        from ..pcbtestkit.manual import rail_rows
        self.rail_before = rail_rows(self.design)
        gr = self.rail_grid = wx.grid.Grid(p)
        gr.CreateGrid(len(self.rail_before), len(self.RAIL_COLS))
        gr.HideRowLabels()
        for c, (_, lab_, w) in enumerate(self.RAIL_COLS):
            gr.SetColLabelValue(c, lab_)
            gr.SetColSize(c, w)
        fmt2 = lambda v: "" if v is None else ("%g" % v)
        for r, row in enumerate(self.rail_before):
            gr.SetCellEditor(r, 0, wx.grid.GridCellBoolEditor())
            gr.SetCellRenderer(r, 0, wx.grid.GridCellBoolRenderer())
            gr.SetCellValue(r, 0, "1" if row["test"] else "")
            gr.SetCellValue(r, 1, row["net"])
            gr.SetReadOnly(r, 1)
            for c, k in ((2, "nominal_v"), (3, "tolerance_pct"), (4, "min_v"), (5, "max_v")):
                gr.SetCellValue(r, c, fmt2(row[k]))
            src = row["source"] or ""
            if row["hint"]:
                src = "unknown - suggestion %g V (%s)" % (row["hint"]["v"], row["hint"]["why"])
            gr.SetCellValue(r, 6, src)
            gr.SetReadOnly(r, 6)
        gr.SetMinSize(wx.Size(360, gr.GetBestSize().height + 20))   # its columns scroll inside a narrow window
        s.Add(gr, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        b = wx.Button(p, label="Fill in the suggestions for unknown rails")

        def fill(_e):
            for r, row in enumerate(self.rail_before):
                if row["hint"] and not gr.GetCellValue(r, 2).strip():
                    gr.SetCellValue(r, 2, "%g" % row["hint"]["v"])
        b.Bind(wx.EVT_BUTTON, fill)
        s.Add(b, 0, wx.ALL, 12)
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        sc = self.cfg.get("supply") or {}
        fmt = lambda v: "" if v is None else str(v)
        self.sup_i = wx.TextCtrl(pane, value=fmt(sc.get("current_limit_a")), size=(100, -1))
        self._field(pane, g2, "Current limit (A)", self.sup_i,
                    "The tester's supply stops at this current (protects a board with a short).")
        self.idle_max = wx.TextCtrl(pane, value=fmt(sc.get("max_idle_current_a")), size=(100, -1))
        self._field(pane, g2, "Highest idle current (A)", self.idle_max,
                    "A board drawing more than this after power-on fails. Empty: not checked.")
        self.idle_min = wx.TextCtrl(pane, value=fmt(sc.get("min_idle_current_a")), size=(100, -1))
        self._field(pane, g2, "Lowest idle current (A)", self.idle_min,
                    "A board drawing less than this fails (something is not powered). Empty: not checked.")

    RAIL_COLS = [("test", "Test", 44), ("net", "Rail", 130), ("nominal_v", "Nominal V", 80),
                 ("tolerance_pct", "Tol. %", 60), ("min_v", "Min V", 70), ("max_v", "Max V", 70), ("source", "From", 250)]

    def _p_program(self, p, s):
        pc = self.cfg.get("program") or {}
        try:
            from ..pcbtestkit.program import detect
            found = detect(self.design)
        except Exception:  # detection must never stop the dialog
            found = []
        self.prog_found = ", ".join("%s (%s)" % (h["ref"], h["protocol"]) for h in found) or "none found"
        g = self._form(p, s)
        self.prog_opts = [("same", "a copy of the board's header"), ("swd10", "ARM Cortex 10-pin SWD, 1.27 mm"),
                          ("jtag20", "ARM 20-pin JTAG, 2.54 mm"), ("avr_isp6", "AVR ISP 6-pin"),
                          ("pic_icsp6", "PIC ICSP 6-pin (PICkit)"), ("pins", "a 1 x N pin header, labelled")]
        self.prog_conn = self._choice(p, self.prog_opts, pc.get("connector", "same"))
        self._field(p, g, "Programming connector", self.prog_conn,
                    "Each board on the fixture gets this connector, wired to pogo pins on the board's programming "
                    "header, so a programmer that fits it programs the board on the fixture. Headers found on this "
                    "board: %s." % self.prog_found, helps={"same": "The same connector as on the board: its cable fits."},
                    opts=self.prog_opts)
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        self.prog_cmd = wx.TextCtrl(pane, value=" ".join(shlex.quote(a) for a in pc.get("command") or []), size=(WIDE, -1))
        self.prog_cmd.SetHint("e.g. openocd -f board.cfg -c \"program fw.elf verify reset exit\"")
        self._field(pane, g2, "Programming command", self.prog_cmd,
                    "Run by the test runner for each board ({site} and {serial} are filled in). Empty: no programming "
                    "in the test.")
        self._raw_settings(pane, ps, "program")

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
        s.Add(g, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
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
        g.SetMinSize(wx.Size(360, g.GetBestSize().height + 20))       # its columns scroll inside a narrow window
        self._relayout(g)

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
        g = self._form(p, s)
        self.fix_modes = [("generate", "a pogo-pin fixture board"), ("own", "my own fixture"), ("none", "no fixture")]
        self.fix_mode = self._choice(p, self.fix_modes, fx.get("mode", "generate"))
        self._field(p, g, "Fixture", self.fix_mode, helps={
            "generate": "PCB TestKit makes a KiCad board with a pogo pin under every test point: order it like any "
                        "PCB.",
            "own": "You get the list of probe points (CSV) to design your own fixture.",
            "none": "No fixture: the guide lists the points and limits to test by hand with a multimeter."},
            opts=self.fix_modes)
        bc, panel = cfg.get("batch") or {}, fx.get("panel") or {}
        n0 = int(bc.get("count") or 1)
        if n0 <= 1:                                   # older projects: fixture.panel cols x rows
            n0 = int(panel.get("cols", 1)) * int(panel.get("rows", 1))
        self.batch_n = wx.SpinCtrl(p, min=1, max=48, initial=n0)
        self._field(p, g, "Boards at once", self.batch_n,
                    "How many boards the fixture tests together and the jigs hold (a batch).")
        try:
            from ..pcbtestkit.facility import load_facilities
            facs = load_facilities(cfg, self.design.project_dir)[0]
        except Exception:  # a broken facility file must never stop the dialog
            facs = {}
        cur = cfg.get("facility") if isinstance(cfg.get("facility"), str) else "raspberry-pi"
        self.fac_ids = sorted(facs) or ["raspberry-pi"]
        if cur not in self.fac_ids:
            self.fac_ids.append(cur)
        fac_opts = [(k, (facs[k].get("name") or k) if k in facs else k) for k in self.fac_ids]
        self.facility = self._choice(p, fac_opts, cur)
        self._field(p, g, "Tester", self.facility,
                    "Add your own tester with 'pcbtestkit facilities template' in ~/.pcbtestkit/facilities.",
                    helps={k: str((facs.get(k) or {}).get("description") or "") for k in self.fac_ids}, opts=fac_opts)
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        self.pogo = wx.Choice(pane, choices=sorted(POGO_PROFILES))
        self.pogo.SetStringSelection(tp["pogo"])
        self._field(pane, g2, "Pogo pin family", self.pogo,
                    "P75 is the usual 2.54 mm-pitch pin; P50 for closer test points, P100 for big pads and heavy "
                    "current.")
        self.mount = wx.Choice(pane, choices=["receptacle", "direct"])
        self.mount.SetStringSelection(tp.get("pogo_mount", "receptacle"))
        self._field(pane, g2, "Pins mounted", self.mount,
                    "receptacle: pins plug into sockets (easy to replace); direct: pins soldered into the board.")
        self.outline = wx.Choice(pane, choices=["rect", "outline"])
        self.outline.SetStringSelection(fx.get("outline", "rect"))
        self._field(pane, g2, "Fixture board shape", self.outline,
                    "rect: a rectangle around the board; outline: following the board's own outline.")
        self.route_fx = wx.CheckBox(pane, label="")
        self.route_fx.SetValue(bool(fx.get("route", True)))
        self._field(pane, g2, "Route the fixture board", self.route_fx,
                    "Tracks and vias by the built-in router (two layers, KiCad's default rules); off: you route it.")
        nc = fx.get("nest") or {}
        self.fx_nest_opts = [("front", "slides in from the front"), ("back", "slides in from the back"),
                             ("left", "slides in from the left"), ("right", "slides in from the right"),
                             ("off", "none (guide pins)")]
        cur_n = "off" if not nc.get("enabled", True) else str(nc.get("entry", "front"))
        self.fx_nest = self._choice(pane, self.fx_nest_opts, cur_n)
        self._field(pane, g2, "Nest and clamp per board", self.fx_nest,
                    "A printed nest the board slides into above the pins, and a toggle clamp that presses it down.")
        self.batch_cols = wx.SpinCtrl(pane, min=0, max=12, initial=int(bc.get("cols") or 0))
        self._field(pane, g2, "Batch columns", self.batch_cols, "0: as square as possible.")
        self._raw_settings(pane, ps, "fixture")

    # ------------------------------------------------------------------ Test environment
    def _p_environment(self, p, s):
        """An existing test environment (made by a catalog build, maybe long ago) to make this board's fixture and
        jigs for: its station, a fixed batch or as many boards as the station allows, remembered if wanted."""
        from ..pcbtestkit import settings
        ec = dict(self.user.get("environment") or {})
        rem = settings.remembered_environment()
        g = self._form(p, s)
        self.env_reg = []
        try:
            from ..pcbtestkit import registry as RG
            self.env_reg = [e for e in RG.load() if os.path.exists(e["path"])]
        except Exception:  # noqa: BLE001 - the page still works without the registry
            self.env_reg = []
        self.env_off = wx.CheckBox(p, label="")
        self.env_off.SetValue(str(ec.get("path") or "").lower() == "none")
        self._field(p, g, "No test environment", self.env_off,
                    "This board gets a fixture of its own (Fixture page), not one for a shared station.")
        self.env_pick = wx.Choice(p, choices=["Best match (chosen at every run)"] + [self._env_label(e) for e in self.env_reg])
        self.env_pick.SetSelection(0 if str(ec.get("path") or "").lower().startswith("auto") else wx.NOT_FOUND)
        b_rank = wx.Button(p, label="Rank for this board")
        b_rank.SetToolTip("Match this board against every registered environment and station (a few seconds)")
        narrow(self.env_pick)
        rr = wx.BoxSizer(wx.VERTICAL)
        rr.Add(self.env_pick, 0, wx.BOTTOM, 4)
        rr.Add(b_rank, 0)
        self._field(p, g, "Environment", rr, "One of the environments built here before (the registry).")
        self.env_path = wx.TextCtrl(p, value="" if str(ec.get("path") or "").lower() == "none" else str(ec.get("path") or ""),
                                    size=(WIDE, -1))
        self.env_path.SetHint("empty: the remembered environment" if rem else "a folder made by a catalog build")
        b_dir = wx.Button(p, label="Folder...")
        b_st = wx.Button(p, label="Station board...")
        r1 = wx.BoxSizer(wx.VERTICAL)
        r1b = wx.BoxSizer(wx.HORIZONTAL)
        r1b.Add(b_dir, 0, wx.RIGHT, 6)
        r1b.Add(b_st, 0)
        r1.Add(self.env_path, 0, wx.BOTTOM, 4)
        r1.Add(r1b, 0)
        self._field(p, g, "Or this one", r1, "A folder an earlier build made, or a station board of your own.")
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
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        self.env_station = wx.ComboBox(pane, value=str(ec.get("station") or "auto"), choices=["auto"], size=(220, -1))
        self._field(pane, g2, "Station", self.env_station, "auto: the station that takes the most boards of this type.")
        self.env_auto = wx.CheckBox(pane, label="")
        self.env_auto.SetValue(str(ec.get("batch", "auto")).lower() == "auto")
        self._field(pane, g2, "As many boards as the station allows", self.env_auto,
                    "Off: the fixture's own number of boards at once.")
        self.env_remember = wx.CheckBox(pane, label="")
        self._field(pane, g2, "Remember for every build", self.env_remember,
                    "Every project you build from now on (all of them) makes its fixture for this environment.")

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
        self._note(p, s, "Tick the parts you solder by hand. Each one gets a pocket shaped like the part, so it is held "
                         "flush and square while you turn the board over; every other part gets a pocket it never "
                         "touches. Select a part to change its height, room, heat or needs.")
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
        self.jig_list.SetMinSize(wx.Size(300, 300))              # long lines scroll inside the list
        self.jig_list.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        for i, fp in enumerate(self.jig_view):
            self.jig_list.Check(i, self.jig_checked[fp.ref])
        s.Add(self.jig_list, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        row1 = wx.WrapSizer(wx.HORIZONTAL)
        b1, b2 = wx.Button(p, label="Select all THT"), wx.Button(p, label="Clear")
        b1.Bind(wx.EVT_BUTTON, lambda e: [self.jig_list.Check(i, fp.is_tht) for i, fp in enumerate(self.jig_view)])
        b2.Bind(wx.EVT_BUTTON, lambda e: [self.jig_list.Check(i, False) for i in range(len(self.jig_view))])
        for b in (b1, b2):
            row1.Add(b, 0, wx.RIGHT | wx.BOTTOM, 6)
        self.jig_hot_only = wx.CheckBox(p, label="Show the hot parts only")
        self.jig_hot_only.Bind(wx.EVT_CHECKBOX, lambda e: self._jig_refill())
        self.jig_sug_only = wx.CheckBox(p, label="Suggested needs only")
        self.jig_sug_only.Bind(wx.EVT_CHECKBOX, lambda e: self._jig_refill())
        row1.Add(self.jig_hot_only, 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 18)
        row1.Add(self.jig_sug_only, 0, wx.LEFT | wx.ALIGN_CENTER_VERTICAL, 12)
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
        row2 = wx.BoxSizer(wx.VERTICAL)                     # two rows of three: fits a narrow window everywhere
        row2.Add(wx.StaticText(p, label="Selected part:"), 0, wx.BOTTOM, 4)
        for three in (acts[:3], acts[3:]):
            r = wx.BoxSizer(wx.HORIZONTAL)
            for lab, tip, fn in three:
                b = wx.Button(p, label=lab)
                b.SetToolTip(tip)
                b.Bind(wx.EVT_BUTTON, fn)
                r.Add(b, 0, wx.RIGHT | wx.BOTTOM, 6)
            row2.Add(r, 0)
        s.Add(row1, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 12)
        s.Add(row2, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP | wx.BOTTOM, 12)
        self._note(p, s, "LEFT OUT: ignored by the jigs. HOT (auto): found by the toolkit (untick it with Hot part). "
                         "needs ...?: a suggestion, used once you accept it.")
        pane, ps = self._advanced(p, s)
        self._raw_settings(pane, ps, "jig")

    def _p_jig_pair(self, p, s):
        jc = self.cfg["jig"]
        g = self._form(p, s)
        self.hinge_opts = [("print_in_place", "one piece with a hinge (default)"), ("pin", "two pieces on a pin"),
                           ("slotted", "two pieces on a pin, slotted"), ("living", "a flexible hinge (multi-material)"),
                           ("none", "two separate jigs")]
        cur_h = str(jc.get("hinge", "print_in_place"))
        self.hinge = self._choice(p, self.hinge_opts, "slotted" if cur_h == "lift_off" else cur_h)
        self._field(p, g, "The two jigs", self.hinge, helps={
            "print_in_place": "Both jigs and a door hinge print together, unfolded: the hinge comes off the printer "
                              "working and cannot come apart. Fold the holding jig over, latch, turn the stack over, "
                              "unlatch, swing the placement jig open.",
            "pin": "Two prints joined by a steel pin (or a piece of filament) through their knuckles.",
            "slotted": "As two pieces on a pin, with a slot: the holding jig comes straight down at the end.",
            "living": "A flexible hinge printed in a second material (needs a multi-material printer).",
            "none": "Two loose jigs: put the holding jig on by hand."}, opts=self.hinge_opts)
        self.latch_opts = [("auto", "automatic"), ("briefcase", "briefcase latch"), ("snap", "snap hook"),
                           ("magnet", "magnets"), ("screw", "thumb screw"), ("none", "none")]
        self.latch = self._choice(p, self.latch_opts, str(jc.get("latch", "auto")))
        self._field(p, g, "Latch", self.latch, helps={
            "auto": "A snap hook on small jigs (under 60 mm), a briefcase latch on bigger ones.",
            "briefcase": "A printed lever that goes over centre: firm, opens with one finger.",
            "snap": "A flexing hook that clicks shut.",
            "magnet": "Disc magnets glued into pockets (6 x 3 mm by default).",
            "screw": "A thumb screw through both jigs.",
            "none": "Hold the stack shut by hand."}, opts=self.latch_opts)
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        self.jig_side_opts = [("auto", "automatic"), (["top"], "top side only"), (["bottom"], "bottom side only"),
                              (["top", "bottom"], "top, then bottom"), (["bottom", "top"], "bottom, then top")]
        self.jig_sides = self._choice(pane, self.jig_side_opts, jc.get("sides", "auto"))
        self._field(pane, g2, "Sides soldered by hand", self.jig_sides,
                    "Boards with hand-soldered parts on both sides get a jig set per side, in this order. Automatic: "
                    "top then bottom, where there are such parts.")
        self.nest_opts = [("auto", "automatic"), ("both", "both SMD sides"), ("none", "none")]
        self.nest = self._choice(pane, self.nest_opts, jc.get("paste_nest", "auto"))
        self._field(pane, g2, "Paste-print nest", self.nest,
                    "A printed nest that holds the board flat while you print solder paste. Automatic: for the second "
                    "SMD side (the first side's parts are already on).")
        self.badge_sides = wx.CheckBox(pane, label="")
        self.badge_sides.SetValue(bool(jc.get("badge_sides", True)))
        self._field(pane, g2, "PCB TestKit along the sides", self.badge_sides,
                    "Split between the two jigs: it reads whole when the pair is closed.")
        self._raw_settings(pane, ps, "jig_pair")

    def _p_jig_mat(self, p, s):
        jc = self.cfg["jig"]
        g = self._form(p, s)
        self.jig_heat = wx.TextCtrl(p, value="%g" % float(jc.get("heat_insert_mm", 1.0)), size=(100, -1))
        self._field(p, g, "Room for a heat insert (mm)", self.jig_heat,
                    "A printed jig softens at 60 to 80 C. Parts that get hot all over while soldered (marked HOT in the "
                    "part list) get this much room for a heat-resistant insert (silicone, PTFE, FR-4). 0: none.")
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        mmc = jc.get("multi_material") or {}
        self.mm_allow = wx.CheckBox(pane, label="")
        self.mm_allow.SetValue(bool(mmc.get("allow")))
        self._field(pane, g2, "Several materials in one jig", self.mm_allow,
                    "Heat-resistant material under hot parts, flexible liners where parts vary (needs a printer that "
                    "prints several materials, or inserts).")
        mm_opts = [("auto", "automatic"), ("multi_tool", "printed together (multi-material printer)"),
                   ("inserts", "printed apart, inserted"), ("cast", "cast in a printed mould"),
                   ("cut", "cut from sheet"), ("single", "one material only")]
        self.mm_strats = [k for k, _l in mm_opts]
        self.mm_strat = self._choice(pane, mm_opts, str(mmc.get("strategy", "auto")))
        self._field(pane, g2, "How they are made", self.mm_strat,
                    "Automatic: printed together where the printer can, else inserts.")
        self.jig_ignore_models = wx.TextCtrl(pane, value=", ".join(str(x) for x in (jc.get("ignore_models") or [])),
                                             size=(WIDE, -1))
        self.jig_ignore_models.SetHint("e.g. *enclosure*, case.step")
        self._field(pane, g2, "3D models to leave out", self.jig_ignore_models,
                    "Model files the jigs ignore (an enclosure drawn in the project, a cable).")
        self._raw_settings(pane, ps, "jig_mat")

    def _p_placer(self, p, s):
        sl = dict(self.cfg.get("slide") or {})
        g = self._form(p, s)
        self.slide_on = wx.CheckBox(p, label="")
        self.slide_on.SetValue(bool(sl.get("enabled")))
        self._field(p, g, "Make a drop-in placer", self.slide_on,
                    "A printed tray with chutes: load the parts, pull a gate, and they slide onto the board at once.")
        self.slide_opts = {"kinds": ["both", "smd", "tht"], "gate": ["pull", "lever", "sequential", "none"],
                           "tray": ["batch", "per_board", "magazine"], "layout": ["auto", "vertical", "radial"]}
        words = {"kinds": {"both": "SMD and through-hole parts", "smd": "SMD parts only (with the paste stencil)",
                           "tht": "through-hole parts only"},
                 "gate": {"pull": "pull a gate", "lever": "a lever", "sequential": "one part at a time",
                          "none": "no gate"},
                 "tray": {"batch": "one tray for the whole batch", "per_board": "a tray per board",
                          "magazine": "a magazine: one stack per part, a press per board"},
                 "layout": {"auto": "automatic", "vertical": "straight down", "radial": "from the sides"}}
        kinds = [(o, words["kinds"][o]) for o in self.slide_opts["kinds"]]
        self.slide_ctl = {"kinds": self._choice(p, kinds, str(sl.get("kinds", "both")))}
        self._field(p, g, "For", self.slide_ctl["kinds"], "Which parts the placer places.")
        b = wx.Button(p, label="Which parts slide...")
        b.Bind(wx.EVT_BUTTON, self.on_slide_parts)
        s.Add(b, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        for key, name, text in (("gate", "Release", "How the parts are let go."),
                                ("tray", "Tray", "Where the parts wait."),
                                ("layout", "Chutes", "Automatic: whatever fits best above the board.")):
            opts = [(o, words[key][o]) for o in self.slide_opts[key]]
            c = self._choice(pane, opts, str(sl.get(key, opts[0][0])))
            self.slide_ctl[key] = c
            self._field(pane, g2, name, c, text)
        self._raw_settings(pane, ps, "placer")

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
            "placement": [("hand", "by hand"), ("machine", "by a pick-and-place machine")],
            "process": [("auto", "automatic"), ("hot_plate", "hot plate"), ("oven", "reflow oven"),
                        ("hot_air", "hot air"), ("vapour_phase", "vapour phase")],
            "paste": [("sac305", "SAC305 (lead-free)"), ("sn63pb37", "Sn63Pb37 (leaded)"),
                      ("snbi", "SnBi (low temperature)")]}
        cur = {"smd": ac.get("smd", "auto"), "placement": ac.get("placement", "hand"),
               "process": rf.get("process", "auto"), "paste": rf.get("paste", "sac305")}
        g = self._form(p, s)
        self.asm_ctl = {}
        self.asm_ctl["smd"] = self._choice(p, self.asm_opts["smd"], cur["smd"])
        self._field(p, g, "SMD parts", self.asm_ctl["smd"], helps={
            "auto": "You place and reflow them; the guide shows how (stencil, paste, reflow).",
            "fab": "The fab assembles them; you only hand-solder the rest.",
            "none": "Not fitted (or not your concern here)."}, opts=self.asm_opts["smd"])
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        for key, name, text in (("placement", "Placed", "By a machine: KiCad's position file is used."),
                                ("process", "Reflow", "Automatic: a hot plate for one SMD side, an oven for two."),
                                ("paste", "Solder paste", "Sets the reflow temperatures in the guide.")):
            self.asm_ctl[key] = self._choice(pane, self.asm_opts[key], cur[key])
            self._field(pane, g2, name, self.asm_ctl[key], text)
        self.asm_stencil = wx.CheckBox(pane, label="", style=wx.CHK_3STATE | wx.CHK_ALLOW_3RD_STATE_FOR_USER)
        ps_ = ac.get("printed_stencil", "auto")
        self.asm_stencil.Set3StateValue(wx.CHK_UNDETERMINED if isinstance(ps_, str) and ps_.lower() == "auto" else
                                        (wx.CHK_CHECKED if ps_ is True or str(ps_).lower() == "true" else
                                         wx.CHK_UNCHECKED))
        self._field(pane, g2, "Printed paste stencil", self.asm_stencil,
                    "A stencil printed from the board's paste layer (half-ticked: only with an SMD drop-in placer). "
                    "The paste layer is also written as Gerber and SVG to order a steel one.")
        self._raw_settings(pane, ps, "assembly")

    def _p_printer(self, p, s):
        """1.4.0 (P7): which of your printers this board's jigs are made for; Printers... opens your catalog."""
        cfg = self.cfg
        self.printer_page = p
        g = self._form(p, s)
        self.printer_ch = wx.Choice(p, choices=[])
        self._printer_options()
        self._field(p, g, "Printer", self.printer_ch,
                    "The jigs, nests and placers are made for it: its bed, how many materials it prints in one job, "
                    "its nozzles' heat. Auto picks the one of your printers that meets most of this board's needs.")
        row = wx.BoxSizer(wx.HORIZONTAL)
        btn = wx.Button(p, label="Printers...")
        btn.SetToolTip("Your printers, for every project: add yours from presets (brand, model, add-ons), change any "
                       "parameter, import, export")
        btn.Bind(wx.EVT_BUTTON, self.on_printers)
        row.Add(btn, 0, wx.RIGHT, 10)
        g.Add(wx.StaticText(p, label="Your printers"), 0, wx.TOP, 4)
        col = wx.BoxSizer(wx.VERTICAL)
        col.Add(row, 0)
        tip = wraps(wx.StaticText(p, label="Saved once for every project (in your settings folder, not the board's)."))
        tip.SetForegroundColour(self._grey())
        col.Add(tip, 0, wx.TOP, 3)
        g.Add(col, 1, wx.EXPAND)
        self.printer_why = wx.StaticText(p, label="")
        s.Add(self.printer_why, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        want = cfg.get("printer")
        inv = list((want or {}).get("inventory") or []) if isinstance(want, dict) else []
        self.inventory = wx.TextCtrl(pane, value=", ".join(inv), size=(320, -1))
        self._field(pane, g2, "Materials on hand for this board", self.inventory,
                    "Empty: the printer's own list (Printers...). Material ids, comma separated ('pcbtestkit materials "
                    "list'); used with a printer picked for this board, not with auto.")
        self.printer_ch.Bind(wx.EVT_CHOICE, self._on_printer)
        self._raw_settings(pane, ps, "printer")
        wx.CallAfter(self._printer_why)

    def _printer_options(self):
        from ..pcbtestkit import printer as PR
        pdir = getattr(self.design, "project_dir", "") or ""
        want = self.cfg.get("printer")
        cur = want if isinstance(want, str) else str((want or {}).get("id") or "")
        cur = cur or "auto"
        yours = PR.your_printers(pdir)
        opts = [("auto", "Auto: the best of your printers" if len(yours) > 1 else
                 ("Auto: your printer (%s)" % next(iter(yours.values()))["name"] if yours else
                  "Auto: the default setup (%s)" % PR.DEFAULT_SETUP["name"]))]
        opts += [(pid, p_["name"]) for pid, p_ in yours.items()]
        if cur not in [o[0] for o in opts]:
            found = PR._lookup(cur, pdir)
            opts.append((cur, "%s (set for this board)" % (found or {}).get("name", cur)))
        self.printer_opts = opts
        keep = self._val(opts, self.printer_ch) if self.printer_ch.GetCount() else cur
        self.printer_ch.Set([lab for _v, lab in opts])
        vals = [v for v, _l in opts]
        self.printer_ch.SetSelection(vals.index(keep) if keep in vals else 0)

    def _printer_why(self):
        """What the printer picked does for this board (the reasons of P4)."""
        from ..pcbtestkit import printer as PR
        try:
            r = PR.explain(self.design, self._val(self.printer_opts, self.printer_ch))
            lines = ["Made for: %s (%s)" % (r["printer"].get("name"), r["how"]), "    " + PR.describe(r["printer"])]
            lines += ["  - " + w for w in r["why"]] + ["  - not possible: " + w for w in r["lacks"]]
            if r.get("tools"):
                lines.append("  - tools: " + ", ".join("%s %s" % (t, m) for m, t in sorted(r["tools"].items(),
                                                                                         key=lambda kv: kv[1])))
            text = "\n".join(lines)
        except Exception as e:  # noqa: BLE001 - the explanation never stops the window
            text = "The printer's fit for this board could not be worked out: %s" % e
        try:
            wraps(self.printer_why, text)
            self._relayout(self.printer_page)
        except RuntimeError:                               # the window is gone
            pass

    def on_printers(self, _evt=None):
        from .printers_dialog import PrintersDialog
        dlg = PrintersDialog(self.win, getattr(self.design, "project_dir", "") or "")
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self._printer_options()
                self._printer_why()
        finally:
            dlg.Destroy()

    def _on_printer(self, _evt=None):
        """A printer chosen: what it does for this board."""
        self._printer_why()
        if _evt is not None:
            _evt.Skip()


    # ------------------------------------------------------------------ Pictures and video, datasheets, costs
    def _p_pictures(self, p, s):
        cfg = self.cfg
        vc = cfg.get("visuals") or {}
        g = g_engine = self._form(p, s)
        # R3 (1.4.0): the render engine first; what is shown below it changes with the engine
        try:
            from ..pcbtestkit import settings as SET
            home = SET.load()
        except Exception:  # noqa: BLE001
            home = {}
        saved = home.get("render") if isinstance(home.get("render"), dict) else {}
        names = {"kicad": "KiCad", "builtin": "PCB TestKit's own", "blender": "Blender"}
        self.renderer_opts = [("auto", "automatic"), ("kicad", "KiCad"), ("builtin", "PCB TestKit's own"),
                              ("blender", "Blender")]
        self.renderer = self._choice(p, self.renderer_opts, str(vc.get("renderer") or "auto"))
        self.renderer_was = self._val(self.renderer_opts, self.renderer)
        self._field(p, g, "Render engine", self.renderer, helps={
            "auto": ("Your default: %s." % names.get(str(saved.get("renderer")), "?")) if saved.get("renderer") else
                    "PCB TestKit's own renderer on the graphics card where there is one (the fastest), else KiCad.",
            "kicad": "KiCad's own ray tracer: built into KiCad, nothing to install.",
            "builtin": "PCB TestKit's own: on the graphics card, shadows to ray traced, many times faster than "
                       "KiCad; on the processor (flat light) where there is no graphics driver.",
            "blender": "Blender (free): Eevee for draft to best, Cycles for ray traced. One Blender draws a whole "
                       "video."}, opts=self.renderer_opts)
        st = wx.BoxSizer(wx.VERTICAL)
        self.engine_status = wx.StaticText(p, label="")
        st.Add(self.engine_status, 0)
        self.blender_link = None
        try:
            import wx.adv as wxadv
            from ..pcbtestkit.blender import DOWNLOAD_URL
            self.blender_link = wxadv.HyperlinkCtrl(p, label="Download Blender (free, blender.org)", url=DOWNLOAD_URL)
            st.Add(self.blender_link, 0, wx.TOP, 4)
        except Exception:  # noqa: BLE001 - no link: the status text names the address
            pass
        self.blender_pick = wx.FilePickerCtrl(p, path=str(home.get("blender_path") or ""), message="The Blender program",
                                              style=wx.FLP_OPEN | wx.FLP_USE_TEXTCTRL)
        self.blender_pick.SetMinSize(wx.Size(WIDE, -1))
        st.Add(self.blender_pick, 0, wx.TOP, 4)
        self.engine_default = wx.CheckBox(p, label="Use this engine for every board (your default)")
        self.engine_default.SetValue(True)
        st.Add(self.engine_default, 0, wx.TOP, 6)
        self._field(p, g, "", st)
        # Blender's own settings, shown when Blender draws
        self.blender_panel = wx.Panel(p)
        bs = wx.BoxSizer(wx.VERTICAL)
        self.blender_panel.SetSizer(bs)
        gb = self._form(self.blender_panel, bs)
        bc = dict(vc.get("blender") or {})
        for k, v in (saved.get("blender") or {}).items():
            bc.setdefault(k, v)
        self.bl_engine_opts = [("auto", "as the quality says"), ("eevee", "Eevee (fast, GPU)"),
                               ("cycles", "Cycles (ray traced)")]
        self.bl_engine = self._choice(self.blender_panel, self.bl_engine_opts, str(bc.get("engine") or "auto"))
        self._field(self.blender_panel, gb, "Blender engine", self.bl_engine, helps={
            "auto": "Eevee for draft, standard and best; Cycles for ray traced.",
            "eevee": "Real-time quality on the graphics card: seconds per frame.",
            "cycles": "Path traced: true shadows, reflections and see-through parts; slower, best with a GPU."},
            opts=self.bl_engine_opts)
        self.bl_samples = wx.SpinCtrl(self.blender_panel, min=0, max=4096, initial=int(bc.get("samples") or 0))
        self._field(self.blender_panel, gb, "Samples", self.bl_samples,
                    "0: the quality's (8 to 64 for Eevee, 128 for Cycles). More: smoother, slower.")
        self.bl_denoise = wx.CheckBox(self.blender_panel, label="")
        self.bl_denoise.SetValue(bool(bc.get("denoise", True)))
        self._field(self.blender_panel, gb, "Denoise", self.bl_denoise, "Cycles: clean pictures from fewer samples.")
        self.bl_device_opts = [("auto", "the GPU if there is one"), ("gpu", "GPU"), ("cpu", "CPU")]
        self.bl_device = self._choice(self.blender_panel, self.bl_device_opts, str(bc.get("device") or "auto"))
        self._field(self.blender_panel, gb, "Device", self.bl_device, "Where Cycles renders.")
        s.Add(self.blender_panel, 0, wx.EXPAND)
        g = self._form(p, s)
        self.iq_opts = [("basic", "draft"), ("standard", "standard"), ("best", "best"), ("high", "ray traced"),
                        ("ultra", "ray traced, ultra")]
        self.image_quality = self._choice(p, self.iq_opts, str(vc.get("quality") or "best"), 2)
        self._field(p, g, "3D pictures", self.image_quality, helps={
            "basic": "Flat light: fastest, fine for a first look.",
            "standard": "Shadows.",
            "best": "Shadows and smooth edges: seconds on the graphics card, about a minute with KiCad.",
            "high": "Ray traced: soft shadows, light between the parts and reflections (KiCad: about 6x slower).",
            "ultra": "Ray traced with four times the samples: the cleanest (KiCad draws it as ray traced)."},
            opts=self.iq_opts)
        self.vq_opts = [("basic", "draft"), ("standard", "standard"), ("best", "best"), ("high", "ray traced"),
                        ("ultra", "ray traced, ultra")]
        self.video_quality = self._choice(p, self.vq_opts, str((cfg.get("video") or {}).get("quality") or "standard"), 1)
        self._field(p, g, "Explainer video", self.video_quality, helps={
            "basic": "Flat light: the fastest video.",
            "standard": "Shadows: minutes, in the background.",
            "best": "Smooth edges as well: about 2x slower.",
            "high": "Ray traced: on the graphics card about a second a frame; KiCad's about 6x slower.",
            "ultra": "Ray traced with four times the samples."}, opts=self.vq_opts)
        # R3.1: how long it will take, measured on this computer
        self.render_estimate = wx.StaticText(p, label="")
        self.render_estimate.SetForegroundColour(self._grey())
        self._field(p, g, "Time on this computer", self.render_estimate)
        for ctl in (self.renderer, self.image_quality, self.video_quality, self.bl_engine):
            ctl.Bind(wx.EVT_CHOICE, self._on_engine)
        self.blender_pick.Bind(wx.EVT_FILEPICKER_CHANGED, self._on_engine)
        self.bl_samples.Bind(wx.EVT_SPINCTRL, self._on_engine)
        self._on_engine()
        # the see-through clay of the fit shots: its colour and how clear it is (1.3.3)
        vcfg = cfg.get("video") or {}
        try:
            from ..pcbtestkit.animate import _rgb01
            r_, g_, b_ = _rgb01(vcfg.get("clay_color"), (0.72, 0.7, 0.86))
        except Exception:  # noqa: BLE001
            r_, g_, b_ = 0.72, 0.7, 0.86
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.clay_color = wx.ColourPickerCtrl(p, colour=wx.Colour(int(round(r_ * 255)), int(round(g_ * 255)),
                                                                  int(round(b_ * 255))))
        row.Add(self.clay_color, 0, wx.ALIGN_CENTER_VERTICAL)
        row.Add(wx.StaticText(p, label="  see-through:"), 0, wx.ALIGN_CENTER_VERTICAL)
        try:
            see = int(round(100 * float(vcfg.get("clay_transparency", 0.45))))
        except (TypeError, ValueError):
            see = 45
        self.clay_see = wx.Slider(p, value=max(0, min(90, see)), minValue=0, maxValue=90, size=(140, -1))
        row.Add(self.clay_see, 0, wx.ALIGN_CENTER_VERTICAL)
        self._field(p, g, "Clay in the video", row,
                    "The see-through clay that shows how snug every part sits: its own colour where no jig presses it "
                    "(pressed clay takes the colour of the room left), and how clear it is (left solid, right clear).")
        self._align_forms(g_engine, gb, g)
        pane, ps = self._advanced(p, s)
        self._raw_settings(pane, ps, "pictures")

    def engine_now(self) -> str:
        """The engine that will draw, as the page is set: automatic is KiCad where it is installed (R3)."""
        rnd = self._val(self.renderer_opts, self.renderer)
        if rnd == "auto":
            saved = {}
            try:
                from ..pcbtestkit import settings as SET
                saved = SET.load().get("render") or {}
            except Exception:  # noqa: BLE001
                pass
            rnd = str(saved.get("renderer") or "auto")
        if rnd in ("auto", "builtin"):
            from ..pcbtestkit import glrender as GR
            if GR.available():
                return "gpu"
        if rnd == "auto":
            from ..pcbtestkit.visuals import find_kicad_cli
            return "kicad" if find_kicad_cli() else "builtin"
        if rnd == "blender":
            from ..pcbtestkit.blender import find_blender
            return "blender" if self._blender_exe() or find_blender() else "builtin"
        return rnd

    def _blender_exe(self):
        path = self.blender_pick.GetPath() if hasattr(self, "blender_pick") else ""
        return path if path and os.path.isfile(path) else None

    def _on_engine(self, e=None):
        """Show what the chosen engine needs: whether this computer has it (and where to get it), its own settings,
        and how long the chosen pictures and videos will take (R3, R3.1)."""
        if e is not None:
            e.Skip()
        rnd = self._val(self.renderer_opts, self.renderer)
        blender = rnd == "blender"
        text, missing = "", False
        if blender:
            from ..pcbtestkit.blender import DOWNLOAD_URL, find_blender
            exe = self._blender_exe() or find_blender()
            if exe:
                text = "Blender found: %s" % exe
            else:
                missing = True
                text = ("Blender is not installed here: until it is, PCB TestKit's own renderer draws. Install it "
                        "from %s (free), then choose its program below if it is not found." % DOWNLOAD_URL)
        elif rnd in ("kicad", "auto"):
            from ..pcbtestkit.visuals import find_kicad_cli
            cli = find_kicad_cli()
            text = ("KiCad found: %s" % cli) if cli else "KiCad (kicad-cli) was not found here: PCB TestKit's own " \
                                                         "renderer draws."
        wraps(self.engine_status, text)
        self.engine_status.Show(bool(text))
        if self.blender_link is not None:
            self.blender_link.Show(missing)
        self.blender_pick.Show(blender)
        self.blender_panel.Show(blender)
        try:
            self.render_estimate.SetLabel(self.estimate_text())
        except Exception as exc:  # noqa: BLE001 - only an estimate
            self.render_estimate.SetLabel("(no estimate: %s)" % exc)
        wraps(self.render_estimate)
        self._relayout(self.renderer.GetParent())

    def estimate_text(self) -> str:
        """R3.1: the pictures and videos this board makes, at the qualities and sizes chosen, with the engine chosen."""
        from ..pcbtestkit import rendertime as RT
        cfg, eng = self.cfg, self.engine_now()
        vc, vd, out = cfg.get("visuals") or {}, cfg.get("video") or {}, cfg.get("outputs") or {}
        scenes = {"stills": {"quality": self._val(self.iq_opts, self.image_quality),
                             "w": int(vc.get("width") or 1600), "h": int(vc.get("height") or 1000)}}
        vsize = {"w": int(vd.get("width") or 1280), "h": int(vd.get("height") or 720), "fps": float(vd.get("fps") or 24)}
        if out.get("video"):
            scenes["explainer"] = dict(vsize, quality=self._val(self.vq_opts, self.video_quality))
            if out.get("placer_video", "auto") in ("auto", True) and (cfg.get("slide") or {}).get("enabled"):
                scenes["placer"] = dict(vsize, quality=str(vd.get("placer_quality") or "basic"))
        est = RT.estimate(eng, scenes, getattr(self, "board_path", None))
        names = {"stills": "pictures", "explainer": "explainer video", "placer": "placer video"}
        parts = ["%s %s" % (names[k], RT.words(v["seconds"])) for k, v in est["scenes"].items()]
        engine = {"kicad": "KiCad", "builtin": "PCB TestKit's own renderer", "blender": "Blender",
                  "gpu": "PCB TestKit's own renderer on the graphics card"}.get(eng, eng)
        t = "%s with %s." % (", ".join(parts).capitalize(), engine)
        if not out.get("video"):
            t += " The video is off (Outputs)."
        if not est["measured"]:
            t += " A first guess: measured here after the first run."
        return t

    def _p_datasheets(self, p, s):
        dcfg = self.cfg.get("datasheets") or {}
        g = self._form(p, s)
        self.ds_pdf = wx.CheckBox(p, label="")
        self.ds_pdf.SetValue(bool(dcfg.get("pdf", True)))
        self._field(p, g, "As PDF too", self.ds_pdf, "Every datasheet as a PDF, and all of them in one book.")
        pane, ps = self._advanced(p, s)
        g2 = self._form(pane, ps)
        sp = str(dcfg.get("style") or "")
        self.ds_style = wx.FilePickerCtrl(pane, path=sp if not sp or os.path.isabs(sp) else
                                          os.path.join(self.design.project_dir, sp),
                                          message="Datasheet style (JSON)", wildcard="Datasheet style (*.json)|*.json")
        self.ds_style.SetMinSize(wx.Size(WIDE, -1))
        self._field(pane, g2, "Your style", self.ds_style,
                    "A JSON file with the page, fonts, colours, logo, letterhead, header and footer ('python3 -m "
                    "pcbtestkit datasheet-style init' writes a starter). Empty: datasheet-style.json next to the "
                    "board, else the default look.")

    def _p_costs(self, p, s):
        basic = [k for k in ("production.volume", "production.years", "costs.currency") if k in ST.TEXTS]
        self._raw_settings(p, s, "costs", basic)
        pane, ps = self._advanced(p, s)
        self._raw_settings(pane, ps, "costs", [k for k, t in ST.TEXTS.items() if t[0] == "costs" and k not in basic])

    def _p_more(self, p, s):
        self._note(p, s, "These settings have no page yet; docs/reference/config.md lists every setting.")
        self._raw_settings(p, s, "more", self.more_keys)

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
        t.SetMinSize(wx.Size(300, 220))
        t.SetFont(wx.Font(9, wx.FONTFAMILY_TELETYPE, wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
        s.Add(t, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        row = wx.WrapSizer(wx.HORIZONTAL)
        for lab, txt in (("Copy Claude Code command", self.mcp_cmd), ("Copy MCP JSON config", self.mcp_json),
                         ("Copy agent command", self.agent_cmd)):
            b = wx.Button(p, label=lab)
            b.Bind(wx.EVT_BUTTON, lambda e, x=txt: self._copy(x))
            row.Add(b, 0, wx.RIGHT, 6)
        dec = wx.Button(p, label="Show open decisions")
        dec.Bind(wx.EVT_BUTTON, self.on_decisions)
        row.Add(dec, 0)
        s.Add(row, 0, wx.EXPAND | wx.ALL, 12)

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
        tp.update({"probe_side": self._val(self.side_opts, self.probe_side), "pogo": self.pogo.GetStringSelection(),
                   "pogo_mount": self.mount.GetStringSelection(), "signals": self._val(self.sig_opts, self.signals),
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
        cc = self.clay_color.GetColour()
        u["video"]["clay_color"] = "#%02X%02X%02X" % (cc.Red(), cc.Green(), cc.Blue())
        u["video"]["clay_transparency"] = round(self.clay_see.GetValue() / 100.0, 2)
        vis = u.setdefault("visuals", {})
        vis["quality"] = self._val(self.iq_opts, self.image_quality)
        rnd = self._val(self.renderer_opts, self.renderer)
        if rnd != "auto" or "renderer" in vis:
            vis["renderer"] = rnd
        bl = {"engine": self._val(self.bl_engine_opts, self.bl_engine), "samples": int(self.bl_samples.GetValue()),
              "denoise": bool(self.bl_denoise.GetValue()), "device": self._val(self.bl_device_opts, self.bl_device)}
        if rnd == "blender" or "blender" in vis:
            vis["blender"] = bl
        try:                                                 # R3: the engine is remembered for every board
            from ..pcbtestkit import settings as SET
            from ..pcbtestkit.visuals import remember_render_choice
            # an engine picked (automatic when it was picked here: no default any more)
            if self.engine_default.GetValue() and (rnd != "auto" or self.renderer_was != "auto"):
                remember_render_choice(rnd, bl if rnd == "blender" else {})
            exe = self._blender_exe()
            d = SET.load()
            if exe and d.get("blender_path") != exe:
                d["blender_path"] = exe
                SET.save(d)
        except (OSError, ValueError):
            pass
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
        # E5 / 1.4.0: the printer (auto: the best of your printers), materials on hand for this board, multi-material
        pid = self._val(self.printer_opts, self.printer_ch)
        inv = [x.strip().lower() for x in self.inventory.GetValue().replace(";", ",").split(",") if x.strip()]
        old = u.get("printer")
        if pid == "auto":
            if old not in (None, "", "auto"):
                u["printer"] = "auto"
        else:
            keep = dict(old) if isinstance(old, dict) and str(old.get("id")) == pid else {}
            keep.pop("inventory", None)
            keep["id"] = pid
            if inv:
                keep["inventory"] = inv
            u["printer"] = keep if set(keep) != {"id"} else pid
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
        self._raw_apply(u)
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
