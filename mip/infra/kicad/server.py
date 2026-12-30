"""Turns a KiCad project into pictures, a 3D model, a parts list and check results, with KiCad's own command line.

POST /convert  (body: a .zip of the project, a .kicad_pcb or a .kicad_sch; header X-File-Name)
  200: a zip with result.json and the files it names
  422: {"message": ...} when the file cannot be shown

Uploaded files are not trusted: this runs in a container of its own, without network access, credentials or other files.
Python standard library only.
"""
import csv
import io
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MAX_UPLOAD = 200 * 1024 * 1024
MAX_UNPACKED = 1024 * 1024 * 1024
MAX_ENTRIES = 5000
MAX_CHECK_ITEMS = 200
MAX_BOM_LINES = 5000
STEP_SECONDS = 180
FRONT = "F.Cu,F.Mask,F.Silkscreen,F.Fab,Edge.Cuts"
BACK = "B.Cu,B.Mask,B.Silkscreen,B.Fab,Edge.Cuts"
one_at_a_time = threading.Lock()
# Projects name the 3D part library after the KiCad version they were made with, back to KISYS3DMOD of KiCad 5.
TESTKIT = "/opt/pcbtestkit"
LIBRARY = "/usr/share/kicad/3dmodels"
ENVIRONMENT = {**os.environ, "KISYS3DMOD": LIBRARY, **{f"KICAD{v}_3DMODEL_DIR": LIBRARY for v in range(6, 11)}}


class Unusable(Exception):
    """The file itself is the problem; the message is shown to the user."""


def unpack(data, name, target):
    if not zipfile.is_zipfile(io.BytesIO(data)):
        suffix = Path(name).suffix.lower()
        if suffix not in (".kicad_pcb", ".kicad_sch"):
            raise Unusable("This is not a KiCad board, a schematic or a zip archive.")
        (target / (re.sub(r"[^A-Za-z0-9_. -]", "_", Path(name).stem)[:100] + suffix)).write_bytes(data)
        return
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_ENTRIES:
                raise Unusable(f"The archive has more than {MAX_ENTRIES} files.")
            for entry in entries:
                parts = Path(entry.filename.replace("\\", "/")).parts
                if entry.is_dir() or not parts:
                    continue
                if os.path.isabs(entry.filename) or ".." in parts or ":" in parts[0]:
                    raise Unusable("The archive has a file outside its own folder.")
                if stat.S_ISLNK(entry.external_attr >> 16):
                    continue
                path = target.joinpath(*parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(entry) as source, open(path, "wb") as out:
                    while chunk := source.read(1 << 20):   # the size in the archive's directory can lie
                        total += len(chunk)
                        if total > MAX_UNPACKED:
                            raise Unusable("The archive is too large when unpacked.")
                        out.write(chunk)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError) as e:
        raise Unusable("The archive is damaged or encrypted, or cannot be unpacked.") from e


def find(root):
    """The project to show: the one nearest to the top of the archive."""
    def nearest(pattern):
        found = [p for p in root.rglob(pattern) if not any(x.endswith("-backups") or x == "__MACOSX" for x in p.relative_to(root).parts)]
        return sorted(found, key=lambda p: (len(p.parts), str(p)))
    projects, boards, sheets = nearest("*.kicad_pro"), nearest("*.kicad_pcb"), nearest("*.kicad_sch")
    if projects:
        project = projects[0]
        board, sheet = project.with_suffix(".kicad_pcb"), project.with_suffix(".kicad_sch")
        board, sheet = board if board.exists() else None, sheet if sheet.exists() else None
        if board or sheet:
            return project.stem, board, sheet, len(projects)
    board = boards[0] if boards else None
    sheet = next((s for s in sheets if board and s.stem == board.stem and s.parent == board.parent), None) or (sheets[0] if sheets and not board else None)
    if not board and not sheet:
        raise Unusable("There is no KiCad board or schematic in this file.")
    return (board or sheet).stem, board, sheet, 1


def kicad(*args, seconds=STEP_SECONDS):
    """Runs kicad-cli; returns whether it worked, and its last words."""
    process = subprocess.Popen(["kicad-cli", *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", start_new_session=True,
                               env={**ENVIRONMENT, "HOME": os.environ["HOME"]})
    try:
        output, _ = process.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return False, "KiCad took too long."
    print(" ".join(map(str, args[:3])), "->", process.returncode, flush=True)
    return process.returncode == 0, output.strip()


def checks(path):
    """A DRC or ERC report as counts and a list of what was found."""
    try:
        report = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    found = [(v, None) for key in ("violations", "unconnected_items", "schematic_parity") for v in report.get(key) or []]
    found += [(v, sheet.get("path")) for sheet in report.get("sheets") or [] for v in sheet.get("violations") or []]
    found = [f for f in found if not f[0].get("excluded")]
    found.sort(key=lambda f: f[0].get("severity") != "error")
    count = lambda severity: sum(v.get("severity") == severity for v, _ in found)
    return {
        "errors": count("error"), "warnings": count("warning"),
        "items": [{"severity": v.get("severity", "warning"), "type": v.get("type", ""), "message": v.get("description", "")[:300],
                   "where": "; ".join(i.get("description", "") for i in v.get("items") or [])[:300] or sheet or ""} for v, sheet in found[:MAX_CHECK_ITEMS]],
    }


def bom(path):
    try:
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))[:MAX_BOM_LINES]
    except (OSError, csv.Error, UnicodeDecodeError):
        return None
    def quantity(text):
        try:
            return int(text)
        except (TypeError, ValueError):
            return 0
    return [{"references": r.get("Refs") or "", "value": r.get("Value") or "", "footprint": (r.get("Footprint") or "").split(":")[-1],
             "quantity": quantity(r.get("Qty")), "notFitted": bool(r.get("DNP"))} for r in rows]


def with_library_models(board):
    """The board, with its .wrl models of KiCad's library replaced by the .step ones: KiCad 10 no longer has the former."""
    def available(match):
        step = re.sub(r"\.wrl$", ".step", match[2], flags=re.I)
        return f"{LIBRARY}/{step}" if (Path(LIBRARY) / step).is_file() and ".." not in step else match[0]

    text = re.sub(r"\$\{(KISYS3DMOD|KICAD\d+_3DMODEL_DIR)\}/([^\"\n]+?\.wrl)", available, board.read_text("utf-8", "replace"), flags=re.I)
    copy = board.with_name("mip-with-models.kicad_pcb")   # beside the original, for models inside the project
    copy.write_text(text, "utf-8")
    return copy


def test_kit(board, work):
    """What PCB TestKit knows about testing this board: where to probe, what to expect there, and the design's weak points."""
    out = work / "kit"
    try:
        # Not in the project's folder: Python would load modules from there.
        done = subprocess.run([sys.executable, "-m", "pcbtestkit", "run", board, "-q", "--no-environment", "--no-kicad", "--no-fixture", "--no-jig", "--no-runner",
                               "--no-visuals", "--no-datasheet-pdf", "--out", out], cwd=TESTKIT, capture_output=True, text=True, errors="replace", timeout=STEP_SECONDS)
        print("pcbtestkit ->", done.returncode, flush=True)
        spec, plan = [json.loads(next(out.glob(f"*-{name}.json")).read_text("utf-8")) for name in ("spec", "testplan")]
        checks = {}
        for step in plan["sequence"]:
            if step["type"] in ("power", "voltage", "gpio", "resistance"):
                for c in step.get("checks") or []:
                    checks.setdefault(c.get("net"), {})["resistance" if step["type"] == "resistance" else "voltage"] = c
        def net(n):
            limits, own = n.get("expected_v") or {}, checks.get(n["name"], {})
            return {"name": n["name"], "kind": n["kind"], "min": limits.get("min"), "max": limits.get("max"), "nominal": limits.get("nominal"), "source": limits.get("source"),
                    "pads": n["pads"][:500], "voltageCheck": own.get("voltage", {}).get("id"), "resistanceCheck": own.get("resistance", {}).get("id"),
                    "minOhm": own.get("resistance", {}).get("min_ohm")}
        def weak(f):
            items = [i for i in f.get("items") or [] if isinstance(i, dict)]
            refs = {i["ref"] for i in items if isinstance(i.get("ref"), str)} | {i["pad"].rsplit(".", 1)[0] for i in items if "." in str(i.get("pad"))}
            return {"id": f["id"], "severity": f["severity"], "category": f["category"], "title": f["title"], "detail": f.get("detail") or "", "recommendation": f.get("recommendation") or "",
                    "refs": sorted(refs)[:100], "nets": sorted({i["net"] for i in items if isinstance(i.get("net"), str)})[:100]}
        return {
            "tool": spec["generator"], "board": plan["board"]["name"], "supply": plan["supply"], "ground": plan["main_ground"], "thickness": spec["board"]["thickness_mm"],
            "points": [{"id": p["id"], "net": p["net"], "role": p["role"], "x": p["x"], "y": p["y"], "side": p["side"], "label": p["label"]} for p in plan["probes"][:MAX_BOM_LINES]],
            "nets": [net(n) for n in spec["electrical"]["nets"][:MAX_BOM_LINES]],
            "parts": [{"ref": c["ref"], "value": c["value"], "side": c["side"]} for c in spec["assembly"]["components"][:MAX_BOM_LINES]],
            "weakPoints": [weak(f) for f in spec["findings"][:MAX_CHECK_ITEMS]],
        }
    except (subprocess.TimeoutExpired, OSError, StopIteration, ValueError, KeyError, TypeError, AttributeError) as e:
        print("pcbtestkit:", repr(e)[:300], flush=True)
        return None


def widen(picture):
    """KiCad cuts the picture at the board's edge, and with it the texts and connectors that stick out."""
    svg = picture.read_text("utf-8", "replace")
    size = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm" viewBox="[^"]*"', svg)
    if size:
        width, height = float(size[1]), float(size[2])
        margin = max(5.0, 0.06 * max(width, height))
        svg = svg.replace(size[0], f'width="{width + 2 * margin:.4f}mm" height="{height + 2 * margin:.4f}mm" '
                                   f'viewBox="{-margin:.4f} {-margin:.4f} {width + 2 * margin:.4f} {height + 2 * margin:.4f}"', 1)
        picture.write_text(svg, "utf-8")


def convert(data, name, work):
    source, out = work / "in", work / "out"
    source.mkdir(), out.mkdir()
    unpack(data, name, source)
    project, board, sheet, projects = find(source)
    result = {"project": project, "sheets": [], "notes": []}
    output = ""
    if projects > 1:
        result["notes"].append(f"The archive holds {projects} projects. This is '{project}'.")

    def step(what, *args, seconds=STEP_SECONDS):
        nonlocal output
        ok, output = kicad(*args, seconds=seconds)
        if not ok:
            # KiCad cannot open files of a newer version than its own, and says so.
            if re.search(r"more recent version|newer version|future", output, re.I):
                raise Unusable("The file was saved by a newer KiCad than this server has.")
            result["notes"].append(f"KiCad could not produce {what}.")
        return ok

    if board:
        for side, layers in (("Front", FRONT), ("Back", BACK)):
            file = f"board-{side.lower()}.svg"
            mirror = ["--mirror"] if side == "Back" else []
            if step(f"the picture of the board's {side.lower()}", "pcb", "export", "svg", "--mode-single", "--page-size-mode", 2, "--exclude-drawing-sheet", *mirror, "-l", layers, "-o", out / file, board):
                widen(out / file)
                result.setdefault("board", []).append({"name": side, "file": file})
        if step("the 3D model", "pcb", "export", "glb", "-f", "--subst-models", "--include-tracks", "--include-pads", "--include-zones", "--include-silkscreen",
                "--include-soldermask", "--no-dnp", "--user-origin", "0x0mm", "-o", out / "board.glb", with_library_models(board), seconds=600):
            result["model"] = "board.glb"
            result["withoutModel"] = re.findall(r"Could not add 3D model for (\S+?)\.?$", output, re.M)[:500]
        if step("the design rule check", "pcb", "drc", "--format", "json", "-o", work / "drc.json", board):
            result["designRules"] = checks(work / "drc.json")
        if not result.get("board"):
            pass   # KiCad cannot read it either
        elif kit := test_kit(board, work):
            (out / "test-kit.json").write_text(json.dumps(kit), "utf-8")
            result["testKit"] = "test-kit.json"
        else:
            result["notes"].append("PCB TestKit could not work out how to test this board.")
    if sheet:
        if step("the schematic", "sch", "export", "svg", "--no-background-color", "-o", work / "sheets", sheet):
            pages = sorted((work / "sheets").glob("*.svg"), key=lambda p: (len(p.stem), p.stem))
            for n, page in enumerate(pages, 1):
                shutil.move(page, out / f"sheet-{n}.svg")
                title = page.stem[len(sheet.stem):].strip("-") if page.stem.startswith(sheet.stem) else page.stem
                result["sheets"].append({"name": title or "Top sheet", "file": f"sheet-{n}.svg"})
        if step("the electrical rule check", "sch", "erc", "--format", "json", "-o", work / "erc.json", sheet):
            result["electricalRules"] = checks(work / "erc.json")
        if step("the parts list", "sch", "export", "bom", "--group-by", "Value,Footprint,${DNP}", "--ref-range-delimiter", "", "-o", work / "bom.csv", sheet):
            result["parts"] = bom(work / "bom.csv")
    if not result["sheets"] and not result.get("board"):
        raise Unusable("KiCad cannot open this file.")
    version = subprocess.run(["kicad-cli", "version"], capture_output=True, text=True, timeout=30).stdout.strip()
    result["tool"] = f"KiCad {version}"
    (out / "result.json").write_text(json.dumps(result), "utf-8")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for file in sorted(out.iterdir()):
            z.write(file, file.name)
    return archive.getvalue()


class Handler(BaseHTTPRequestHandler):
    timeout = 120

    def answer(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer(200 if self.path == "/health" else 404, b"{}")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if self.path != "/convert" or not 0 < length <= MAX_UPLOAD:
            self.close_connection = True
            return self.answer(404 if self.path != "/convert" else 413, b"{}")
        data = self.rfile.read(length)
        started = time.monotonic()
        with one_at_a_time, tempfile.TemporaryDirectory() as work:
            try:
                body, status, kind = convert(data, self.headers.get("X-File-Name") or "", Path(work)), 200, "application/zip"
            except Unusable as e:
                body, status, kind = json.dumps({"message": str(e)}).encode(), 422, "application/json"
            except Exception:   # whatever an untrusted file provokes, the caller gets an answer
                traceback.print_exc()
                body, status, kind = b'{"message": "KiCad could not process this file."}', 422, "application/json"
        print(f"{len(data)} bytes in {time.monotonic() - started:.1f} s: {status}", flush=True)
        self.answer(status, body, kind)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    os.environ["HOME"] = tempfile.mkdtemp()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    ThreadingHTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
