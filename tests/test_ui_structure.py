"""U2 (1.3.3): the plugin's tree of menus, checked without wx (CI's Pythons have none; tools/ui_smoke.py opens the
windows themselves with KiCad's Python)."""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def module(name):
    with open(os.path.join(ROOT, "plugin", name), encoding="utf-8") as fh:
        return ast.parse(fh.read())


def assigned(tree, name):
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError("%s not found" % name)


def methods(tree, cls):
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            return {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
    raise AssertionError("class %s not found" % cls)


class TestMenus(unittest.TestCase):
    def test_every_page_has_its_builder_and_its_parent_first(self):
        t = module("board_settings.py")
        pages = assigned(t, "PAGES")
        have = methods(t, "BoardSettings")
        seen = set()
        for key, title, parent, what in pages:
            self.assertIn("_p_" + key, have, key)
            self.assertTrue(title and what, key)
            if parent:
                self.assertIn(parent, seen, "%s comes before its parent %s" % (key, parent))
            seen.add(key)
        self.assertEqual(pages[0][0], "overview")
        self.assertEqual(len(seen), len(pages))
        for must in ("environment", "jig", "jig_pair", "placer", "pictures", "printer", "costs"):
            self.assertIn(must, seen)

    def test_every_setting_is_explained_or_deliberately_left_out(self):
        from pcbtestkit import setting_texts as ST
        from pcbtestkit.config import DEFAULTS
        keys = ST.every_key(DEFAULTS)
        self.assertEqual([k for k in keys if not ST.covered(k)], [])         # a new setting needs its words
        self.assertEqual([k for k in ST.TEXTS if k not in keys], [])          # no words for a setting that is gone
        pages = {p[0] for p in assigned(module("board_settings.py"), "PAGES")}
        for k, (page_key, section, name, text) in ST.TEXTS.items():
            self.assertIn(page_key, pages, k)
            self.assertTrue(section and name and text, k)
            self.assertNotIn("_", name, "%s: a name for people, not a key" % k)
            self.assertTrue(text[0].isupper() or text[0] in "0123456789\"" or text.startswith(("auto", "e.g")), k)
        for k, opts in ST.CHOICES.items():
            self.assertIn(k, ST.TEXTS)
            self.assertTrue(all(isinstance(lab, str) and lab for _v, lab in opts), k)
        for k in ("jig.hinge", "visuals.renderer", "fixture.nest.entry"):
            self.assertTrue(any(k == p or k.startswith(p + ".") for p in ST.ON_PAGES), k)
        for gone in ("jig.relief_all_top", "slide.decks", "slide.indexer"):         # settings that do nothing
            self.assertIn(gone, ST.HIDDEN)

    def test_the_catalog_has_every_menu(self):
        with open(os.path.join(ROOT, "plugin", "environment_dialog.py"), encoding="utf-8") as fh:
            src = fh.read()
        for title in ('"Catalog"', '"Boards"', '"Outputs"', '"Long runs"', '"Test environment"', '"Station design"',
                      '"Upgrades"'):
            self.assertIn(title, src)
        self.assertIn("EnvironmentDialog = CatalogDialog", src)
        t = module("environment_dialog.py")
        have = methods(t, "CatalogDialog")
        for m in ("_open_board", "save_boards", "request", "on_run", "power", "problems"):
            self.assertIn(m, have)

    def test_the_one_board_window_uses_the_shared_pages(self):
        with open(os.path.join(ROOT, "plugin", "dialog.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("wx.Treebook", src)
        self.assertIn("add_pages(self.book, self.bs)", src)
        self.assertNotIn("wx.Notebook", src)


if __name__ == "__main__":
    unittest.main()
