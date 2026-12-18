"""The Printers window (1.4.0, P7): the printers you have, for every project (``~/.pcbtestkit/printer_catalog.json``).

Your printers are listed on the left; on the right, the one you picked: its brand, model and add-ons (presets), the
materials you have for it, what it prints, and under *Advanced parameters* every parameter that describes it (the
heads in a table). Nothing is saved until Save.
"""
import copy
import json
import os

import wx
import wx.grid

from .board_settings import BoardSettings, narrow, page, rewrap, wraps

OWN = "(your own parameter set, no preset)"
HEAD_COLS = [("count", "Heads"), ("nozzle_mm", "Nozzle (mm)"), ("nozzle", "Nozzle kind"), ("max_nozzle_c", "Max C"),
             ("drive", "Drive"), ("slots", "Filaments"), ("flexible_slots", "Flexible"),
             ("max_flow_mm3_s", "Flow (mm3/s)")]
SKIP = ("id", "name", "brand", "model", "inventory", "heads", "calibration")


def _label(path):
    words = path.replace("[]", "").replace("_", " ").replace(".", ": ")
    for a, b in ((" mm", " (mm)"), (" c", " (C)"), (" mm s2", " (mm/s2)"), (" mm s", " (mm/s)"), (" mm3", " (mm3)"),
                 (" s", " (s)"), (" w", " (W)")):
        if words.endswith(a):
            words = words[:-len(a)] + b
    return words[:1].upper() + words[1:]


def _text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (list, tuple)):
        return ", ".join(_text(x) for x in v)
    if isinstance(v, float):
        return ("%.3f" % v).rstrip("0").rstrip(".")
    if isinstance(v, dict):
        return json.dumps(v)
    return str(v)


def _get(rec, path):
    cur = rec
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


class PrintersDialog(wx.Dialog):
    """Your printers: add from a preset (brand, model, add-ons), change any parameter, import, export, the default."""

    def __init__(self, parent, project_dir=""):
        from ..pcbtestkit import printer as PR
        self.PR = PR
        disp = wx.Display(max(0, wx.Display.GetFromWindow(parent) if parent else 0)).GetClientArea()
        super().__init__(parent, title="Printers", size=wx.Size(min(1060, disp.width - 40), min(760, disp.height - 40)),
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER | wx.MAXIMIZE_BOX)
        self.pdir = project_dir
        self.lib = PR.load(project_dir)[0]
        self.brands = PR.brands(project_dir)
        self.cat = copy.deepcopy(PR.catalog())
        self.cur = -1
        self.problems = []
        self.fields = {}
        root = wx.BoxSizer(wx.VERTICAL)
        intro = wx.StaticText(self, label=(
            "The printers you have, for every project. Each board's jigs are made for the best of them: hot parts get a "
            "heat-resistant zone, flexible liners print in the same job when a printer has a tool for each material. "
            "With none here, the jigs are made for the default setup: %s." % PR.DEFAULT_SETUP["name"]))
        intro.Wrap(min(1000, self.GetSize().width - 40))
        intro.SetForegroundColour(BoardSettings._grey())
        root.Add(intro, 0, wx.ALL, 10)
        mid = wx.BoxSizer(wx.HORIZONTAL)
        # ---------------------------------------------------------------- left: your printers
        left = wx.BoxSizer(wx.VERTICAL)
        t = wx.StaticText(self, label="Your printers")
        t.SetFont(t.GetFont().Bold())
        left.Add(t, 0, wx.BOTTOM, 4)
        self.listbox = wx.ListBox(self, style=wx.LB_SINGLE)
        self.listbox.SetMinSize(wx.Size(230, 220))
        left.Add(self.listbox, 1, wx.EXPAND)
        grid = wx.GridSizer(0, 2, 4, 4)
        self.buttons = {}
        for key, lab, tip in (("add", "Add", "A printer from a preset (the default setup until you pick yours)"),
                              ("copy", "Copy", "Another printer like this one"),
                              ("remove", "Remove", "Take it out of your catalog"),
                              ("default", "Make default", "The printer used when a board does not pick one"),
                              ("import", "Import...", "Printers from a file (a whole parameter set, or exported)"),
                              ("export", "Export...", "Your printers to a file, to share")):
            b = wx.Button(self, label=lab)
            b.SetToolTip(tip)
            b.Bind(wx.EVT_BUTTON, getattr(self, "on_" + key))
            grid.Add(b, 0, wx.EXPAND)
            self.buttons[key] = b
        left.Add(grid, 0, wx.EXPAND | wx.TOP, 6)
        mid.Add(left, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
        # ---------------------------------------------------------------- right: the printer picked
        self.right = page(self)
        mid.Add(self.right, 1, wx.EXPAND | wx.RIGHT, 10)
        root.Add(mid, 1, wx.EXPAND)
        self._build_editor()
        btns = wx.StdDialogButtonSizer()
        ok = wx.Button(self, wx.ID_OK, "Save")
        ok.SetToolTip("Save your printers (every project uses them)")
        btns.AddButton(ok)
        btns.AddButton(wx.Button(self, wx.ID_CANCEL, "Cancel"))
        btns.Realize()
        ok.Bind(wx.EVT_BUTTON, self.on_save)
        root.Add(btns, 0, wx.EXPAND | wx.ALL, 10)
        self.SetSizer(root)
        self.SetMinSize(wx.Size(820, 560))
        self.listbox.Bind(wx.EVT_LISTBOX, self.on_pick)
        self._fill_list()
        self._select(0 if self.cat["printers"] else -1)

    # ------------------------------------------------------------------ the editor on the right
    def _build_editor(self):
        p = self.right
        s = wx.BoxSizer(wx.VERTICAL)
        p.SetSizer(s)
        self.empty = wx.StaticText(p, label="")
        s.Add(self.empty, 0, wx.ALL, 12)
        g = wx.FlexGridSizer(0, 2, 10, 14)
        g.AddGrowableCol(1)
        self.form = g
        s.Add(g, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 12)
        grey = BoardSettings._grey()

        def row(label, ctl, text=""):
            lab = wx.StaticText(p, label=label)
            g.Add(lab, 0, wx.TOP, 4)
            col = wx.BoxSizer(wx.VERTICAL)
            col.Add(narrow(ctl) if isinstance(ctl, wx.Window) else ctl, 0)
            tip = wx.StaticText(p, label=text)
            tip.SetForegroundColour(grey)
            wraps(tip, text, 460)
            col.Add(tip, 0, wx.TOP, 3)
            g.Add(col, 1, wx.EXPAND)
            return tip
        self.name = wx.TextCtrl(p, size=(320, -1))
        row("Name", self.name, "As it is shown everywhere.")
        self.pid = wx.TextCtrl(p, size=(220, -1))
        row("Short id", self.pid, "In pcbtestkit.json and on the command line (letters, digits, dashes).")
        self.brand = wx.Choice(p, choices=list(self.brands) + [OWN])
        row("Brand", self.brand, "Every preset brand; pick yours, then the model.")
        self.model = wx.Choice(p, choices=[])
        row("Model", self.model, "")
        self.addons = wx.CheckListBox(p, size=(320, 120))
        self.addon_ids = []
        self.addon_tip = row("Add-ons", self.addons, "What you added to the printer (a tool changer, a filament "
                                                    "switcher, other nozzles). Some can't go together.")
        self.inventory = wx.TextCtrl(p, size=(320, -1))
        self.inv_tip = row("Materials on hand", self.inventory, "")
        self.summary = wx.StaticText(p, label="")
        s.Add(self.summary, 0, wx.ALL, 12)
        self.problem = wx.StaticText(p, label="")
        self.problem.SetForegroundColour(wx.Colour(200, 40, 40))
        s.Add(self.problem, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        cp = wx.CollapsiblePane(p, label="Advanced parameters", style=wx.CP_DEFAULT_STYLE | wx.CP_NO_TLW_RESIZE)
        self.adv = cp
        s.Add(cp, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        pane = cp.GetPane()
        ps = wx.BoxSizer(wx.VERTICAL)
        pane.SetSizer(ps)
        cp.Bind(wx.EVT_COLLAPSIBLEPANE_CHANGED, lambda e: (p.Layout(), p.FitInside(), rewrap(p, True)))
        BoardSettings._note(pane, ps, "Every parameter of this printer, as the preset and its add-ons give them. A value "
                                      "you change is kept with your printer (the preset stays as it is).", 480)
        ht = wx.StaticText(pane, label="Heads")
        ht.SetFont(ht.GetFont().Bold())
        ps.Add(ht, 0, wx.LEFT | wx.TOP, 12)
        self.heads = wx.grid.Grid(pane)
        self.heads.CreateGrid(1, len(HEAD_COLS))
        for i, (_k, lab) in enumerate(HEAD_COLS):
            self.heads.SetColLabelValue(i, lab)
        self.heads.SetRowLabelSize(40)
        self.heads.SetDefaultColSize(78)
        self.heads.SetColSize(2, 150)
        self.heads.SetMinSize(wx.Size(480, 110))
        ps.Add(self.heads, 0, wx.LEFT | wx.TOP, 12)
        hb = wx.BoxSizer(wx.HORIZONTAL)
        for lab, fn in (("Add a head", self.on_add_head), ("Remove the last", self.on_remove_head)):
            b = wx.Button(pane, label=lab)
            b.Bind(wx.EVT_BUTTON, fn)
            hb.Add(b, 0, wx.RIGHT, 6)
        ps.Add(hb, 0, wx.LEFT | wx.TOP, 12)
        BoardSettings._note(pane, ps, "Nozzle kind: brass, stainless, plated_copper, hardened, ruby, tungsten_carbide "
                                      "(the last three take abrasive filaments), high_flow, high_temp; several with "
                                      "commas. Drive: direct or bowden. Filaments: how many feed that head (an AMS: 4).",
                            480)
        fg = wx.FlexGridSizer(0, 2, 8, 14)
        fg.AddGrowableCol(1)
        for path, typ, unit, extra, what in self.PR.PARAMS:
            if path in SKIP or path.startswith("heads[]"):
                continue
            if typ == "bool":
                ctl = wx.CheckBox(pane, label="")
            elif isinstance(extra, tuple) and extra and isinstance(extra[0], str) and typ == "str":
                ctl = wx.Choice(pane, choices=list(extra))
            else:
                ctl = wx.TextCtrl(pane, size=(200, -1))
            fg.Add(wx.StaticText(pane, label=_label(path)), 0, wx.TOP, 4)
            col = wx.BoxSizer(wx.VERTICAL)
            col.Add(narrow(ctl, 260), 0)
            tip = wx.StaticText(pane, label="")
            tip.SetForegroundColour(grey)
            wraps(tip, what + ((" (%s)" % unit) if unit and unit not in what else ""), 420)
            col.Add(tip, 0, wx.TOP, 2)
            fg.Add(col, 1, wx.EXPAND)
            self.fields[path] = ctl
        ps.Add(fg, 0, wx.EXPAND | wx.ALL, 12)
        self.brand.Bind(wx.EVT_CHOICE, self.on_brand)
        self.model.Bind(wx.EVT_CHOICE, self.on_model)
        self.addons.Bind(wx.EVT_CHECKLISTBOX, self.on_addon)
        self.addons.Bind(wx.EVT_LISTBOX, self.on_addon_pick)
        for ctl in (self.name, self.pid, self.inventory):
            ctl.Bind(wx.EVT_KILL_FOCUS, self.on_edit)

    # ------------------------------------------------------------------ list
    def _fill_list(self):
        self.listbox.Set(["%s%s" % (e.get("name") or e["id"], "  (default)" if e["id"] == self.cat.get("default") else "")
                          for e in self.cat["printers"]])

    def _entry(self):
        return self.cat["printers"][self.cur] if 0 <= self.cur < len(self.cat["printers"]) else None

    def _select(self, i):
        self.cur = i
        if 0 <= i < self.listbox.GetCount():
            self.listbox.SetSelection(i)
        self._load()

    def on_pick(self, _e):
        self._apply()
        self._select(self.listbox.GetSelection())

    def _unique(self, base):
        ids = {e["id"] for e in self.cat["printers"]}
        n, pid = 1, base
        while pid in ids:
            n += 1
            pid = "%s-%d" % (base, n)
        return pid

    def on_add(self, _e):
        self._apply()
        d = self.PR.DEFAULT_SETUP
        self.cat["printers"].append({"id": self._unique("my-printer"), "name": "", "preset": d["preset"],
                                     "addons": list(d["addons"]), "inventory": list(d["inventory"])})
        self._fill_list()
        self._select(len(self.cat["printers"]) - 1)

    def on_copy(self, _e):
        e = self._entry()
        if e is None:
            return
        self._apply()
        c = copy.deepcopy(e)
        c["id"] = self._unique(e["id"])
        c["name"] = (e.get("name") or e["id"]) + " (copy)"
        self.cat["printers"].append(c)
        self._fill_list()
        self._select(len(self.cat["printers"]) - 1)

    def on_remove(self, _e):
        e = self._entry()
        if e is None:
            return
        del self.cat["printers"][self.cur]
        if self.cat.get("default") == e["id"]:
            self.cat["default"] = self.cat["printers"][0]["id"] if self.cat["printers"] else ""
        self._fill_list()
        self._select(min(self.cur, len(self.cat["printers"]) - 1))

    def on_default(self, _e):
        e = self._entry()
        if e is not None:
            self.cat["default"] = e["id"]
            self._fill_list()
            self.listbox.SetSelection(self.cur)

    def on_import(self, _e):
        with wx.FileDialog(self, "Import printers", wildcard="JSON (*.json)|*.json",
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as fd:
            if fd.ShowModal() != wx.ID_OK:
                return
            path = fd.GetPath()
        from ..pcbtestkit import datalib as DL
        recs, _t, err = DL.read_file(path)
        bad, added = [], 0
        for r in recs if not err else []:
            r = DL.public(r)
            if r.get("type") == "addon":
                continue
            r.pop("type", None)
            r["id"] = self._unique(str(r.get("id") or "imported"))
            chk = self.PR.check(r, self.pdir)
            if chk["ok"]:
                self.cat["printers"].append(r)
                added += 1
            else:
                bad.append("%s: %s" % (r.get("id"), "; ".join(chk["errors"][:3])))
        self._fill_list()
        if added:
            self._select(len(self.cat["printers"]) - 1)
        if err or bad or not added:
            wx.MessageBox("%d printer(s) imported.%s" % (added, "\n\n" + "\n".join(([err] if err else []) + bad[:8])
                                                         if err or bad else ""), "Import printers",
                          wx.OK | wx.ICON_INFORMATION, self)

    def on_export(self, _e):
        self._apply()
        if not self.cat["printers"]:
            return
        with wx.FileDialog(self, "Export your printers", defaultFile="printers.json", wildcard="JSON (*.json)|*.json",
                           style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT) as fd:
            if fd.ShowModal() != wx.ID_OK:
                return
            path = fd.GetPath()
        n = self.PR.export_entries(self.cat["printers"], path)
        wx.MessageBox("%d printer(s) written to %s, each with every parameter (Import reads it back)." % (
            n, os.path.basename(path)), "Export printers", wx.OK | wx.ICON_INFORMATION, self)

    # ------------------------------------------------------------------ the entry <-> the controls
    def _load(self):
        e = self._entry()
        show = e is not None
        for w in self.right.GetChildren():
            w.Show(show if w is not self.empty else not show)
        if not show:
            p = self.PR.default_printer(self.pdir)
            wraps(self.empty, "No printers yet. Until you add yours, the jigs are made for the default setup:\n%s\n%s"
                              "\n\nAdd starts from it: then pick your brand, model and add-ons." % (
                                  p["name"], self.PR.describe(p)), 520)
            self._enable(False)
            self.right.Layout()
            self.right.FitInside()
            return
        self._enable(True)
        self.name.ChangeValue(e.get("name") or "")
        self.pid.ChangeValue(e["id"])
        if e.get("preset") and e["preset"] in self.lib:
            b = str(self.lib[e["preset"]].get("brand") or "Other")
            self.brand.SetSelection(list(self.brands).index(b) if b in self.brands else 0)
        else:
            self.brand.SetSelection(self.brand.GetCount() - 1)
        self._fill_models(e.get("preset"))
        self._fill_addons(e.get("preset"), e.get("addons") or [])
        self.inventory.ChangeValue(", ".join(e.get("inventory") or []))
        self._refresh()

    def _enable(self, on):
        for k in ("copy", "remove", "default", "export"):
            self.buttons[k].Enable(on)

    def _fill_models(self, preset):
        b = self.brand.GetStringSelection()
        ids = self.brands.get(b, [])
        self.model_ids = ids
        self.model.Set([str(self.lib[i].get("model") or i) for i in ids])
        self.model.Enable(bool(ids))
        if preset in ids:
            self.model.SetSelection(ids.index(preset))

    def _fill_addons(self, preset, chosen):
        ads = self.PR.addons_for(preset, self.pdir) if preset else []
        self.addon_ids = [a["id"] for a in ads]
        self.addons.Set([a.get("name", a["id"]) for a in ads])
        for i, aid in enumerate(self.addon_ids):
            self.addons.Check(i, aid in chosen)
        self.addons.Enable(bool(ads))

    def _refresh(self):
        """Summary, what it prints, the problems and the advanced fields, from the entry as it is now."""
        e = self._entry()
        if e is None:
            return
        chk = self.PR.check(e, self.pdir)
        prt = chk.get("printer") or {}
        self.summary.SetLabel("")
        wraps(self.summary, "%s\n%s\nPrints: %s." % (prt.get("name", ""), chk.get("summary", ""),
                                                     ", ".join(chk.get("prints") or []) or "nothing"), 520)
        probs = list(chk["errors"]) + list(chk["warnings"])
        wraps(self.problem, "\n".join(probs[:6]), 520)
        self.problem.Show(bool(probs))
        wraps(self.inv_tip, "Material ids, comma separated ('pcbtestkit materials list'). The first rigid one is the "
                            "jig's own material. Can't print: %s." % (", ".join(
                                sorted((chk.get("cannot") or {}))[:10]) or "none"), 460)
        for path, ctl in self.fields.items():
            v = _get(prt, path)
            if isinstance(ctl, wx.CheckBox):
                ctl.SetValue(bool(v))
            elif isinstance(ctl, wx.Choice):
                i = ctl.FindString(str(v or ""))
                ctl.SetSelection(max(0, i))
            else:
                ctl.ChangeValue(_text(v))
        heads = prt.get("heads") or []
        g = self.heads
        if g.GetNumberRows() != len(heads):
            g.DeleteRows(0, g.GetNumberRows())
            g.AppendRows(max(1, len(heads)))
        for r, h in enumerate(heads):
            for c, (k, _lab) in enumerate(HEAD_COLS):
                g.SetCellValue(r, c, _text(h.get(k)))
        self.right.Layout()
        self.right.FitInside()
        rewrap(self.right, True)

    def _apply(self):
        """The controls into the entry: every parameter whose text differs from the printer it describes."""
        e = self._entry()
        if e is None:
            return []
        errs = []
        e["name"] = self.name.GetValue().strip()
        pid = self.pid.GetValue().strip()
        if pid and pid != e["id"]:
            if pid in {x["id"] for x in self.cat["printers"]}:
                errs.append("you have a printer %r already" % pid)
            else:
                if self.cat.get("default") == e["id"]:
                    self.cat["default"] = pid
                e["id"] = pid
        e["inventory"] = [x.strip().lower() for x in self.inventory.GetValue().replace(";", ",").split(",") if x.strip()]
        prt, _err = self.PR.entry_printer(e, self.pdir)
        for path, ctl in self.fields.items():
            if isinstance(ctl, wx.CheckBox):
                txt = "yes" if ctl.GetValue() else "no"
            elif isinstance(ctl, wx.Choice):
                txt = ctl.GetStringSelection()
            else:
                txt = ctl.GetValue().strip()
            if txt == _text(_get(prt, path)):
                continue
            try:
                e2 = self.PR.edit_entry(e, path, txt, self.pdir)
                e.clear()
                e.update(e2)
            except ValueError as x:
                errs.append(str(x))
        heads = prt.get("heads") or []
        g = self.heads
        for r in range(min(g.GetNumberRows(), len(heads))):
            for c, (k, _lab) in enumerate(HEAD_COLS):
                txt = g.GetCellValue(r, c).strip()
                if txt == _text(heads[r].get(k)):
                    continue
                try:
                    e2 = self.PR.edit_entry(e, "heads[%d].%s" % (r, k), txt, self.pdir)
                    e.clear()
                    e.update(e2)
                except ValueError as x:
                    errs.append(str(x))
        self.problems = errs
        self._fill_list()
        self.listbox.SetSelection(self.cur)
        return errs

    def on_edit(self, evt):
        evt.Skip()
        wx.CallAfter(self._after_edit)

    def _after_edit(self):
        errs = self._apply()
        self._refresh()
        if errs:
            wraps(self.problem, "\n".join(errs[:6]), 520)
            self.problem.Show(True)

    def on_brand(self, _e):
        e = self._entry()
        if e is None:
            return
        if self.brand.GetStringSelection() == OWN:
            self._apply()
            prt, _err = self.PR.entry_printer(e, self.pdir)
            keep = {k: v for k, v in prt.items() if k not in self.PR.LEGACY and k not in ("catalog", "preset", "addons")}
            e.clear()
            e.update(keep)
            e.setdefault("source", "my own measurements")
            self._fill_models(None)
            self._fill_addons(None, [])
            self._refresh()
            return
        self._fill_models(None)
        self.model.SetSelection(0)
        self.on_model(None)

    def on_model(self, _e):
        e = self._entry()
        if e is None or not self.model_ids:
            return
        pid = self.model_ids[max(0, self.model.GetSelection())]
        if pid != e.get("preset"):
            for k in [k for k in e if k not in ("id", "name", "inventory")]:
                e.pop(k)
            e["preset"] = pid
            e["addons"] = []
            if not e.get("inventory"):
                e["inventory"] = list(self.lib[pid].get("inventory") or [])
                self.inventory.ChangeValue(", ".join(e["inventory"]))
        self._fill_addons(pid, e["addons"])
        self._refresh()

    def on_addon(self, evt):
        e = self._entry()
        if e is None:
            return
        e["addons"] = [aid for i, aid in enumerate(self.addon_ids) if self.addons.IsChecked(i)]
        self.on_addon_pick(evt)
        self._refresh()

    def on_addon_pick(self, evt):
        i = evt.GetInt() if evt is not None else -1
        if 0 <= i < len(self.addon_ids):
            a = self.lib.get(self.addon_ids[i]) or {}
            wraps(self.addon_tip, a.get("note") or a.get("name") or "", 460)
            self.right.Layout()

    def on_add_head(self, _e):
        e = self._entry()
        if e is None:
            return
        self._apply()
        prt, _err = self.PR.entry_printer(e, self.pdir)
        heads = [dict(h) for h in prt["heads"]] + [dict(prt["heads"][-1], count=1)]
        e2 = self.PR.edit_entry(e, "heads", heads, self.pdir) if not e.get("preset") else e
        if e.get("preset"):
            e.setdefault("set", {})["heads"] = [{k: h[k] for k in (c for c, _l in HEAD_COLS) if k in h} for h in heads]
            if prt["head_change"] == "none":
                e["set"]["head_change"] = "toolchanger"
        else:
            e.clear()
            e.update(e2)
            if e.get("head_change") in (None, "none"):
                e["head_change"] = "toolchanger"
        self._refresh()

    def on_remove_head(self, _e):
        e = self._entry()
        if e is None:
            return
        self._apply()
        prt, _err = self.PR.entry_printer(e, self.pdir)
        if len(prt["heads"]) < 2:
            return
        heads = [{k: h[k] for k in (c for c, _l in HEAD_COLS) if k in h} for h in prt["heads"][:-1]]
        tgt = e.setdefault("set", {}) if e.get("preset") else e
        tgt["heads"] = heads
        if sum(int(h.get("count", 1)) for h in heads) == 1:
            tgt["head_change"] = "none"
        self._refresh()

    # ------------------------------------------------------------------ save
    def problems_of_all(self):
        out = list(self._apply())
        seen = set()
        for e in self.cat["printers"]:
            if e["id"] in seen:
                out.append("two printers have the id %r" % e["id"])
            seen.add(e["id"])
            chk = self.PR.check(e, self.pdir)
            out += ["%s: %s" % (e.get("name") or e["id"], x) for x in chk["errors"]]
        return out

    def on_save(self, _e):
        bad = self.problems_of_all()
        if bad:
            wx.MessageBox("Not saved:\n\n" + "\n".join(bad[:12]), "Printers", wx.OK | wx.ICON_WARNING, self)
            return
        if self.cat["printers"] and self.cat.get("default") not in {e["id"] for e in self.cat["printers"]}:
            self.cat["default"] = self.cat["printers"][0]["id"]
        self.PR.save_catalog(self.cat)
        self.EndModal(wx.ID_OK)
