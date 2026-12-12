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
        for must in ("environment", "jig", "jig_pair", "placer", "pictures", "printer", "advanced"):
            self.assertIn(must, seen)

    def test_settings_on_a_page_are_not_offered_twice(self):
        t = module("board_settings.py")
        on_pages = assigned(t, "ON_PAGES")
        for k in ("outputs", "jig.hinge", "visuals.renderer", "environment", "fixture.nest"):
            self.assertIn(k, on_pages)

    def test_the_catalog_has_every_menu(self):
        src = open(os.path.join(ROOT, "plugin", "environment_dialog.py"), encoding="utf-8").read()
        for title in ('"Catalog"', '"Boards"', '"Outputs"', '"Long runs"', '"Test environment"', '"Station design"',
                      '"Upgrades"'):
            self.assertIn(title, src)
        self.assertIn("EnvironmentDialog = CatalogDialog", src)
        t = module("environment_dialog.py")
        have = methods(t, "CatalogDialog")
        for m in ("_open_board", "save_boards", "request", "on_run", "power", "problems"):
            self.assertIn(m, have)

    def test_the_one_board_window_uses_the_shared_pages(self):
        src = open(os.path.join(ROOT, "plugin", "dialog.py"), encoding="utf-8").read()
        self.assertIn("wx.Treebook", src)
        self.assertIn("add_pages(self.book, self.bs)", src)
        self.assertNotIn("wx.Notebook", src)


if __name__ == "__main__":
    unittest.main()
