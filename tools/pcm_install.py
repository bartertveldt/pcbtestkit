#!/usr/bin/env python3
"""Install a KiCad package zip the way KiCad's Plugin and Content Manager does, to test the package a user gets.

    python tools/pcm_install.py dist/pcbtestkit-<v>-kicad-pcm.zip [--kicad 10.0] [--third-party DIR]

KiCad extracts the zip's plugins/ to <3rdparty>/plugins/<identifier with . -> _>/ and its resources/ to
<3rdparty>/resources/<identifier with . -> _>/, then imports the plugin's folder as a package of that name. <3rdparty>
is KiCad's KICAD<major>_3RD_PARTY: Documents/KiCad/<ver>/3rdparty on Windows and macOS, ~/.local/share/kicad/<ver>/3rdparty
on Linux. An earlier install of the package is removed first, as KiCad's update does. Prints the plugin's folder.
Standard library only.
"""
import argparse
import json
import os
import shutil
import sys
import zipfile


def third_party(ver: str) -> str:
    home = os.path.expanduser("~")
    if sys.platform.startswith("linux"):
        return os.path.join(home, ".local", "share", "kicad", ver, "3rdparty")
    return os.path.join(home, "Documents", "KiCad", ver, "3rdparty")


def install(zpath: str, root: str) -> str:
    with zipfile.ZipFile(zpath) as z:
        meta = json.loads(z.read("metadata.json").decode("utf-8"))
        name = meta["identifier"].replace(".", "_")
        dirs = {"plugins/": os.path.join(root, "plugins", name), "resources/": os.path.join(root, "resources", name)}
        for d in dirs.values():
            shutil.rmtree(d, ignore_errors=True)
        for info in z.infolist():
            top = next((p for p in dirs if info.filename.startswith(p)), None)
            rel = info.filename[len(top):] if top else ""
            if not rel or info.is_dir():
                continue
            parts = rel.split("/")
            if rel.startswith("/") or ".." in parts or ":" in rel or "\\" in rel:
                raise SystemExit("unsafe name in the zip: %r" % info.filename)
            dst = os.path.join(dirs[top], *parts)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with z.open(info) as src, open(dst, "wb") as out:
                shutil.copyfileobj(src, out)
    if not os.path.isfile(os.path.join(dirs["plugins/"], "__init__.py")):
        raise SystemExit("the package has no plugins/__init__.py")
    return dirs["plugins/"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("zip")
    ap.add_argument("--kicad", default="10.0", help="KiCad's version folder (default 10.0)")
    ap.add_argument("--third-party", default="", help="KiCad's 3rdparty folder (default: KiCad's own for --kicad)")
    a = ap.parse_args(argv)
    print(install(a.zip, a.third_party or third_party(a.kicad)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
