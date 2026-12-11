"""Background jobs start PCB TestKit in KiCad's own Python: also when that Python ignores PYTHONPATH (KiCad 10's
python.exe on Windows did: "No module named 'pcbtestkit'" in video-job.log, and the job never started)."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pcbtestkit import launch as L  # noqa: E402


def isolated(cmd):
    """The same command in a Python that ignores PYTHONPATH and the current folder (-I)."""
    return [cmd[0], "-I"] + cmd[1:]


class TestLaunch(unittest.TestCase):
    def setUp(self):
        self.away = tempfile.mkdtemp(prefix="pcbtk_launch_")       # not the folder that holds the package
        self.env = dict(os.environ, PYTHONPATH=L.ROOT)

    def run_(self, cmd):
        return subprocess.run(cmd, capture_output=True, text=True, cwd=self.away, env=self.env, timeout=120)

    def test_the_old_way_fails_where_pythonpath_is_ignored_and_the_new_one_works(self):
        old = self.run_([sys.executable, "-I", "-m", "pcbtestkit.launch", "--check"])
        self.assertNotEqual(old.returncode, 0)
        self.assertIn("No module named 'pcbtestkit'", old.stderr)            # the error from video-job.log
        new = self.run_(isolated(L.module_cmd(sys.executable, "launch", ["--check"])))
        self.assertEqual(new.returncode, 0, new.stderr)
        self.assertTrue(new.stdout.startswith("ok PCB TestKit"), new.stdout)

    def test_arguments_reach_the_module_and_the_package_main_runs(self):
        r = self.run_(isolated(L.module_cmd(sys.executable, "video_job", ["--help"])))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pcbtestkit.video_job", r.stdout)                        # its own argparse usage
        r = self.run_(isolated(L.module_cmd(sys.executable, "", ["--version"])))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("pcbtestkit", r.stdout + r.stderr)
        odd = os.path.join(self.away, "with space and 'quote'")
        r = self.run_(isolated(L.module_cmd(sys.executable, "launch", ["--check", odd])))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_every_launcher_uses_it(self):
        from pcbtestkit import environment_job, power, video_job
        seen = []

        class P:
            pid = 4321

        def fake(cmd, **kw):
            seen.append(cmd)
            return P()
        out = tempfile.mkdtemp(prefix="pcbtk_launch_out_")
        with mock.patch("subprocess.Popen", side_effect=fake):
            video_job.launch(os.path.join(out, "b.kicad_pcb"), out, window=False, python=sys.executable)
            power.launch_watcher(out, 1234, sys.executable)
            environment_job.launch({"out": os.path.join(out, "env"), "action": "build", "power": {"keep_awake": False}},
                                   window=False, python=sys.executable)
        self.assertEqual(len([c for c in seen if "video_job" in c[2]]), 1)
        self.assertEqual(len([c for c in seen if "power" in c[2]]), 1)
        self.assertEqual(len([c for c in seen if "environment_job" in c[2]]), 1)
        for cmd in seen:
            self.assertEqual(cmd[1], "-c", cmd)
            self.assertIn("runpy.run_module('pcbtestkit.", cmd[2])
            self.assertNotIn("-m", cmd[:2])


if __name__ == "__main__":
    unittest.main()
