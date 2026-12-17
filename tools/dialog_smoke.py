#!/usr/bin/env python3
"""Smoke test of the KiCad dialog under KiCad's own Python (3.9 with wxPython): open the main dialog on a generated
sample board, edit the jig tab's heat and room as its buttons do, collect the settings, open it again.

    <KiCad's python> tools/dialog_smoke.py           (tests/test_v13.py runs it when KiCad's Python is found)

The plugin is a package with relative imports, so this copies the repository into a temporary folder as a package
and imports it from there. Prints one JSON line with what it saw; exit 0 when it all worked.
"""
import importlib
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    tmp = tempfile.mkdtemp(prefix="pcbtk-dialog-")
    os.environ.setdefault("PCBTESTKIT_HOME", os.path.join(tmp, "home"))
    try:
        pkg = os.path.join(tmp, "pcbtk_pkg")
        shutil.copytree(ROOT, pkg, ignore=shutil.ignore_patterns(".git", "docs", "build", "dist", ".claude",
                                                                 "__pycache__", "*.pyc"))
        sys.path.insert(0, tmp)
        sys.path.insert(0, os.path.join(pkg, "examples"))
        import make_sample
        proj = os.path.join(tmp, "sample_sensor")
        make_sample.main(proj)
        pcb = os.path.join(proj, "sample_sensor.kicad_pcb")
        import wx
        app = wx.App(False)  # noqa: F841 - wx needs it alive
        try:
            dlg_mod = importlib.import_module("pcbtk_pkg.plugin.dialog")
        except SystemError:                    # the package's own action-plugin registration needs pcbnew
            dlg_mod = sys.modules["pcbtk_pkg.plugin.dialog"]
        N = importlib.import_module("pcbtk_pkg.pcbtestkit.needs")
        dlg = dlg_mod.MainDialog(None, pcb)
        d = getattr(dlg, "bs", dlg)            # 1.4.0: the pages and their controls are the board's settings (U2)
        out = {"hot": [d.jig_list.GetString(i).split()[0] for i in range(d.jig_list.GetCount())
                       if "HOT" in d.jig_list.GetString(i)]}
        d.jig_needs = N.set_heat(d.jig_needs, "J2", N.dialog_heat_value(True, "hot", {}, detected=False))
        d.jig_needs = N.set_heat(d.jig_needs, "U1", N.dialog_heat_value(False, "hot", {}, detected=True))
        d.jig_room["C1"] = {"x_mm": 0.5}
        d.jig_hot_only.SetValue(True)
        d._jig_refill()
        out["hot_only"] = [fp.ref for fp in d.jig_view]
        d.jig_hot_only.SetValue(False)
        d._jig_refill()
        u = d.collect()
        out.update(needs=u["jig"].get("needs"), room=u["jig"].get("room"), problems=d.problems,
                   assembly=u.get("assembly"),
                   environments=d.env_pick.GetCount(), environment=d.environment_setting())
        # E5 F5.10: part needs in the list, accept all, the printer and multi-material jigs
        out["chips"] = [d.jig_list.GetString(i).split()[0] for i in range(d.jig_list.GetCount())
                        if "needs:" in d.jig_list.GetString(i)]
        d.jig_needs, out["accepted"] = N.accept_all(d.design, d.jig_needs, d.jig_hot)
        d.mm_allow.SetValue(True)
        d.slide_on.SetValue(True)
        d.slide_ctl["gate"].SetSelection(d.slide_opts["gate"].index("sequential"))
        if hasattr(d, "pr_ids"):
            d.printer_ch.SetSelection(1 + d.pr_ids.index("generic-idex"))
        else:                                  # 1.4.0: the list holds your printers (P7); one picked by its id
            if "generic-idex" not in [v for v, _l in d.printer_opts]:
                d.printer_opts.append(("generic-idex", "Generic IDEX"))
                d.printer_ch.Append("Generic IDEX")
            d.printer_ch.SetSelection([v for v, _l in d.printer_opts].index("generic-idex"))
        d._on_printer()
        d.clay_color.SetColour(wx.Colour(255, 0, 0))              # 1.3.3: the clay's colour and see-through
        d.clay_see.SetValue(70)
        d.renderer.SetSelection([v for v, _l in d.renderer_opts].index("blender"))   # 1.4.0 R3: Blender
        d._on_engine()
        d.bl_engine.SetSelection([v for v, _l in d.bl_engine_opts].index("cycles"))
        d.bl_samples.SetValue(256)
        out["estimate"] = d.render_estimate.GetLabel()
        out["blender_panel"] = d.blender_panel.IsShown()
        u2 = d.collect()
        out.update(printer=u2.get("printer"), multi_material=u2["jig"].get("multi_material"), slide=u2.get("slide"),
                   c1=(u2["jig"].get("needs") or {}).get("C1"),
                   clay=[u2["video"].get("clay_color"), u2["video"].get("clay_transparency")],
                   render=[u2["visuals"].get("renderer"), (u2["visuals"].get("blender") or {}).get("engine"),
                           (u2["visuals"].get("blender") or {}).get("samples")],
                   default=(importlib.import_module("pcbtk_pkg.pcbtestkit.settings").load().get("render") or {})
                   .get("renderer"))
        dlg.Destroy()
        print(json.dumps(out))
        ok = (out["needs"] == {"J2": {"heat": "hot"}, "U1": {"heat": "off"}} and out["room"] == {"C1": {"x_mm": 0.5}}
              and not out["problems"] and out["hot_only"] == ["J2"] and (out["assembly"] or {}).get("smd") == "auto"
              and "C1" in out["chips"] and out["accepted"] >= 3 and out["printer"] == "generic-idex"
              and (out["multi_material"] or {}).get("allow") is True and "flex" in (out["c1"] or {})
              and (out["slide"] or {}).get("enabled") is True and (out["slide"] or {}).get("gate") == "sequential"
              and out["clay"] == ["#FF0000", 0.7] and out["render"] == ["blender", "cycles", 256]
              and out["default"] == "blender" and out["blender_panel"] and "about" in out["estimate"])
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
