"""Running a module of this package in another Python: the background jobs (the video, a test environment), their
power watcher and the video's captions start KiCad's bundled Python (or another one) on a module of PCB TestKit.

``python -m pcbtestkit.<module>`` with the package's folder on ``PYTHONPATH`` is not enough: a Python whose module
path is fixed ignores ``PYTHONPATH``, and KiCad 10's ``python.exe`` on Windows did not find the package that way (the
job stopped at once: "No module named 'pcbtestkit'"). :func:`module_cmd` puts the folder on the path itself, in a
one-line bootstrap passed with ``-c``, and runs the module as ``__main__`` with :mod:`runpy`, the same as ``-m``, in
any Python. ``python -m pcbtestkit.launch --check`` (or the bootstrap) prints what it found: the render doctor runs it
with KiCad's Python.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional, Sequence

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(PKG_DIR)              # the folder that holds the package: the plugin's or the repository's
PKG = os.path.basename(PKG_DIR)              # the package's folder name (pcbtestkit)

BOOT = "import sys, runpy; sys.path.insert(0, %r); runpy.run_module(%r, run_name='__main__', alter_sys=True)"


def module_cmd(python: str, module: str = "", args: Sequence[str] = ()) -> List[str]:
    """The command that runs ``pcbtestkit.<module>`` (the package's ``__main__`` without ``module``) with ``args``
    in ``python``, whether or not that Python reads PYTHONPATH."""
    name = PKG + ("." + module if module else "")
    return [python, "-c", BOOT % (ROOT, name)] + [str(a) for a in args]


def child_env(env: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """The environment for that Python: PYTHONPATH names the package's folder too (for what reads it: a job's own
    children, a user's commands)."""
    e = dict(os.environ if env is None else env)
    e["PYTHONPATH"] = ROOT + (os.pathsep + e["PYTHONPATH"] if e.get("PYTHONPATH") else "")
    return e


def check() -> str:
    from . import __version__
    return "PCB TestKit %s from %s, Python %s" % (__version__, PKG_DIR, sys.version.split()[0])


if __name__ == "__main__":
    print("ok " + check() if "--check" in sys.argv[1:] else __doc__)
