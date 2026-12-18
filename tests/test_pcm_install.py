"""The KiCad package as a user gets it: built, installed as KiCad's Plugin and Content Manager installs it, imported
under KiCad's package name and run from there (tools/pcm_install.py; on Windows CI also runs it in KiCad's Python)."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_pcm  # noqa: E402
import pcm_install  # noqa: E402


class TestInstalledPackage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="pcbtk_pcm_")
        cls.zip = build_pcm.build(os.path.join(cls.tmp.name, "dist"))["zip"]
        cls.third = os.path.join(cls.tmp.name, "3rdparty")
        cls.plug = pcm_install.install(cls.zip, cls.third)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_installed_where_kicad_puts_it(self):
        with zipfile.ZipFile(self.zip) as z:
            ident = json.loads(z.read("metadata.json").decode())["identifier"]
            n = sum(1 for i in z.infolist() if i.filename.startswith("plugins/") and not i.is_dir())
        name = ident.replace(".", "_")
        self.assertEqual(self.plug, os.path.join(self.third, "plugins", name))
        third = os.path.join(self.tmp.name, "3rdparty-own")          # the other tests' imports leave __pycache__
        plug = pcm_install.install(self.zip, third)
        self.assertEqual(plug, os.path.join(third, "plugins", name))
        self.assertTrue(os.path.isfile(os.path.join(third, "resources", name, "icon.png")))
        self.assertEqual(sum(len(fs) for _d, _s, fs in os.walk(plug)), n)
        with open(os.path.join(plug, "left-over.py"), "w") as fh:
            fh.write("")
        pcm_install.install(self.zip, third)                    # again, as KiCad's update: the same files
        self.assertEqual(sum(len(fs) for _d, _s, fs in os.walk(plug)), n)

    def test_imported_under_kicads_name_and_runs_from_there(self):
        """Every module of the plugin imports from the installed folder under KiCad's package name (relative imports
        only), and a module started in another Python the way the background jobs start one runs the installed
        copy."""
        name = os.path.basename(self.plug)
        sys.path.insert(0, os.path.dirname(self.plug))
        try:
            import pcbnew                   # KiCad's Python: register() aborts outside a running KiCad
            reg = pcbnew.ActionPlugin.register
            pcbnew.ActionPlugin.register = lambda self_: None
        except ImportError:
            pcbnew = None
        try:
            mod = importlib.import_module(name)
            self.assertEqual(os.path.dirname(os.path.abspath(mod.__file__)), os.path.abspath(self.plug))
            launch = importlib.import_module(name + ".pcbtestkit.launch")
            for sub in ("pipeline", "video_job", "glrender", "visuals", "launch"):
                m = importlib.import_module(name + ".pcbtestkit." + sub)
                self.assertTrue(os.path.abspath(m.__file__).startswith(os.path.abspath(self.plug) + os.sep))
            env = launch.child_env({k: v for k, v in os.environ.items() if k != "PYTHONPATH"})
            out = subprocess.run(launch.module_cmd(sys.executable, "launch", ["--check"]), capture_output=True,
                                 text=True, env=env, cwd=self.tmp.name, timeout=120)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertTrue(out.stdout.startswith("ok PCB TestKit"), out.stdout)
            self.assertIn(os.path.join(self.plug, "pcbtestkit"), out.stdout)
        finally:
            if pcbnew is not None:
                pcbnew.ActionPlugin.register = reg
            sys.path.remove(os.path.dirname(self.plug))
            for k in [k for k in sys.modules if k == name or k.startswith(name + ".")]:
                del sys.modules[k]

    def test_unsafe_names_are_refused(self):
        bad = os.path.join(self.tmp.name, "bad.zip")
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("metadata.json", json.dumps({"identifier": "com.github.x.bad"}))
            z.writestr("plugins/__init__.py", "")
            z.writestr("plugins/../../escape.py", "")
        with self.assertRaises(SystemExit):
            pcm_install.install(bad, os.path.join(self.tmp.name, "3rd-bad"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "escape.py")))


if __name__ == "__main__":
    unittest.main()
