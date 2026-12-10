#!/usr/bin/env python3
"""Build the PCB TestKit skill for the Agensi skill marketplace (agensi.io): a zip to upload and the listing text.

    python3 tools/build_agensi.py            write dist/agensi/ (zip, LISTING.md, screenshots/)
    python3 tools/build_agensi.py --check    build in memory and run the checks only

The package is made from the repository's skill (skills/pcbtestkit), the one source, with what Agensi needs:

- layout: one folder named after the skill with SKILL.md in it (pcbtestkit/SKILL.md, references/, LICENSE,
  requirements.txt), under 50 MB and 1,000 files; text files only;
- Agensi serves skills through its own connector and buyers get no files, so the repository's helper script
  (scripts/ptk.py) is left out and SKILL.md starts by checking that the `pcbtestkit` command is installed (and
  asks the user before installing it);
- its security scan looks for dangerous commands, hidden instructions, secrets and network use: the options that
  shut the computer down after a long run or keep it running with the lid closed (an administrator password on
  macOS) are left out of the skill (they stay in the CLI), HTML comments are removed, and the package is scanned
  for those patterns before it is written.

No network access; standard library only. Agensi's rules change: check the listing against agensi.io before you
upload (dist/agensi/LISTING.md lists the steps).
"""
from __future__ import annotations

import argparse
import io
import os
import re
import shutil
import sys
import zipfile
from typing import Dict, List, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

NAME = "pcbtestkit"
SKILL_SRC = os.path.join(ROOT, "skills", NAME)
OUT = os.path.join(ROOT, "dist", "agensi")
MAX_FILES, MAX_BYTES = 1000, 50 * 1024 * 1024
TEXT_TYPES = (".md", ".txt", "")                  # "" = LICENSE
# the first version whose Python package (pip install) works: 1.2.0's wheel lacked its test facilities
MIN_PIP_VERSION = "1.2.1"

DESCRIPTION = (
    "Turns a KiCad board into a production-test kit: it finds manufacturing weak points, tells you which fab "
    "technology class to order, and generates a test plan, a routed pogo-pin test fixture PCB, 3D-printable solder "
    "jigs and a test runner. Use it for KiCad boards (.kicad_pcb or .kicad_pro) when someone wants a DFM review, a "
    "fab class, a test fixture, solder jigs, batch programming or production timing; it drives the locally installed "
    "PCB TestKit command line with small JSON calls.")

BEFORE_YOU_START = """## Before you start

This skill drives the PCB TestKit command-line tool. It runs on the user's own computer (Python standard library
only), opens no network connections and uploads nothing.

1. Check that it is installed: `pcbtestkit --version` (version {minimum} or later).
2. If the command is missing, ask the user whether to install it; with their agreement run
   `pip install pcbtestkit` (Python 3.9 or later; it needs no other packages). Never install anything without
   asking.
3. Optional: KiCad 8, 9 or 10 (its `kicad-cli` makes the 3D renders and adds KiCad's own DRC/ERC) and ffmpeg (for
   the explainer video). Everything else works without them.

{p_line}
{exit_line}

"""

ABOUT = """
## About

PCB TestKit is open-source software by Bart Ertveldt, released under the MIT license (see LICENSE). Written for
PCB TestKit {version}.
"""

# options that power the computer down or keep it running with the lid closed (administrator password on macOS):
# useful on the command line, but a skill should not offer them, and Agensi's scan looks for exactly these
CLI_FLAGS_LEFT_OUT = ("--when-done", "--grace", "--no-keep-awake", "--lid")
TOOL_ARGS_LEFT_OUT = ("when_done",)

# what Agensi's security scan looks for (its rules are not published; these are the obvious cases)
FAIL_PATTERNS = [
    ("destructive file operation", r"\brm\s+-(rf|fr)\b"),
    ("privilege escalation", r"\bsudo\b|\badministrator password\b"),
    ("remote script piped into a shell", r"\b(curl|wget)\b[^\n|]*\|\s*(ba|z)?sh\b"),
    ("disk-level operation", r"\bmkfs\b|\bdd\s+if="),
    ("power control", r"\bshutdown\b|\bhibernate\b|\bshut (it|the computer) down\b"),
    ("password handling", r"\bpassword\b"),
    ("world-writable files", r"\bchmod\s+(-R\s+)?777\b"),
    ("decoding hidden content", r"\bbase64\s+(-d|--decode)\b"),
    ("hidden HTML comment", r"<!--"),
    ("prompt injection", r"ignore (all |any )?(previous|prior|above) instructions|disregard (the |your )?(system|previous)"),
    ("secret-looking value", r"\b(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|xox[bp]-[A-Za-z0-9-]{10,})"),
]
URL = re.compile(r"https?://[^\s)>`\"']+")


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->\s*", "", text, flags=re.S)


def _version() -> str:
    from pcbtestkit import __version__
    return __version__


def _vtuple(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def min_version(version: str) -> str:
    """The lowest PCB TestKit the skill accepts: this version, but never one whose pip package is broken."""
    return version if _vtuple(version) >= _vtuple(MIN_PIP_VERSION) else MIN_PIP_VERSION


def skill_md(src: str, version: str) -> str:
    """The Agensi SKILL.md, made from the repository's. Raises ValueError when the source no longer has the parts
    this relies on (so the build fails instead of shipping a half-converted skill)."""
    m = re.match(r"---\n(.*?)\n---\n", src, re.S)
    if not m:
        raise ValueError("SKILL.md has no frontmatter")
    old_desc = re.search(r"^description:\s*(.+)$", m.group(1), re.M)
    if not old_desc:
        raise ValueError("SKILL.md frontmatter has no description")
    when = old_desc.group(1).strip()
    front = "---\nname: %s\ndescription: %s\nwhen_to_use: %s\nlicense: MIT\n---\n" % (NAME, DESCRIPTION, when)
    body = src[m.end():]
    run = re.search(r"^## Run it\n(.*?)(?=^## )", body, re.S | re.M)
    if not run:
        raise ValueError("SKILL.md has no '## Run it' section")
    p_line = re.search(r"^`P` below.*$", run.group(1), re.M)
    exit_line = re.search(r"^Exit codes.*$", run.group(1), re.M)
    if not (p_line and exit_line):
        raise ValueError("the '## Run it' section lost its `P` below / Exit codes lines")
    body = body[:run.start()] + BEFORE_YOU_START.format(minimum=min_version(version), p_line=p_line.group(0),
                                                        exit_line=exit_line.group(0)) + body[run.end():]
    # repository documents a buyer does not have: point at the command's own help instead
    subs = [
        (r";\s*see\s*`docs/FACILITIES\.md`", "; `pcbtestkit facilities --help` lists every option"),
        (r"Docs:\s*docs/ENVIRONMENTS\.md\.", "Options: `pcbtestkit environment --help`."),
        (r"\s*Long runs:\s*`--background --when-done sleep\|shutdown \[--lid\]`\.", " Long runs: add `--background`."),
    ]
    for pat, rep in subs:
        body, n = re.subn(pat, rep, body)
        if n == 0:
            raise ValueError("SKILL.md changed: %r not found (update tools/build_agensi.py)" % pat)
    if "ptk.py" in body or "scripts/" in body:
        raise ValueError("SKILL.md still mentions the repository's helper script")
    return _strip_comments(front + body).rstrip() + "\n" + ABOUT.format(version=version)


def scrub_reference(text: str) -> str:
    """A reference page without the power-control options (usage lines and table rows)."""
    text = _strip_comments(text)
    for flag in CLI_FLAGS_LEFT_OUT:
        text = re.sub(r"\s*\[%s(\s+[^\]]*)?\]" % re.escape(flag), "", text)
    keep = []
    for ln in text.splitlines():
        cells = [c.strip() for c in ln.split("|")[1:2]]
        if cells and cells[0] in tuple("`%s`" % f for f in CLI_FLAGS_LEFT_OUT + TOOL_ARGS_LEFT_OUT):
            continue
        keep.append(ln)
    return "\n".join(keep).rstrip() + "\n"


def package_files(version: str) -> Dict[str, bytes]:
    """{path in the zip: content} for the whole package."""
    files: Dict[str, bytes] = {}
    files["%s/SKILL.md" % NAME] = skill_md(_read(os.path.join(SKILL_SRC, "SKILL.md")), version).encode("utf-8")
    ref_dir = os.path.join(SKILL_SRC, "references")
    for fn in sorted(os.listdir(ref_dir)):
        if fn.endswith(".md"):
            files["%s/references/%s" % (NAME, fn)] = scrub_reference(_read(os.path.join(ref_dir, fn))).encode("utf-8")
    files["%s/LICENSE" % NAME] = _read(os.path.join(ROOT, "LICENSE")).encode("utf-8")
    files["%s/requirements.txt" % NAME] = (
        "# The skill drives this command-line tool; install it on the computer that has the KiCad project.\n"
        "pcbtestkit>=%s\n" % min_version(version)).encode("utf-8")
    return files


def check(files: Dict[str, bytes]) -> Tuple[List[str], List[str]]:
    """(problems, notes). Problems stop the build."""
    problems: List[str] = []
    notes: List[str] = []
    if len(files) > MAX_FILES:
        problems.append("%d files (Agensi allows %d)" % (len(files), MAX_FILES))
    size = sum(len(b) for b in files.values())
    if size > MAX_BYTES:
        problems.append("%d bytes (Agensi allows 50 MB)" % size)
    tops = {p.split("/")[0] for p in files}
    if tops != {NAME}:
        problems.append("the zip must hold one folder, %s/; it holds %s" % (NAME, sorted(tops)))
    if "%s/SKILL.md" % NAME not in files:
        problems.append("%s/SKILL.md is missing" % NAME)
    for p in files:
        if os.path.splitext(p)[1].lower() not in TEXT_TYPES:
            problems.append("%s: not a text file type Agensi accepts without review" % p)
    skill = files.get("%s/SKILL.md" % NAME, b"").decode("utf-8")
    fm = re.match(r"---\n(.*?)\n---\n", skill, re.S)
    meta: Dict[str, str] = {}
    if fm:
        for ln in fm.group(1).splitlines():
            if ":" in ln:
                k, v = ln.split(":", 1)
                meta[k.strip()] = v.strip()
    else:
        problems.append("SKILL.md has no frontmatter")
    if not re.fullmatch(r"[a-z0-9-]+", meta.get("name", "")):
        problems.append("name must be lowercase letters, digits and hyphens")
    if meta.get("name") != NAME:
        problems.append("name %r must match the folder %r" % (meta.get("name"), NAME))
    desc = meta.get("description", "")
    sentences = len(re.findall(r"[.!?](\s|$)", desc))
    if not desc or len(desc) > 1024 or sentences > 3:
        problems.append("description must be 1 to 3 sentences and at most 1024 characters (%d characters, %d sentences)"
                        % (len(desc), sentences))
    for link in re.findall(r"\]\(([^)#]+\.md)\)", skill):  # every page SKILL.md points to is in the package
        if not link.startswith("http") and "%s/%s" % (NAME, link) not in files:
            problems.append("SKILL.md links %s, which is not in the package" % link)
    for p, b in sorted(files.items()):
        text = b.decode("utf-8", "replace")
        if p.endswith("/LICENSE"):
            continue                                       # the MIT text says "...", nothing to scan
        for what, pat in FAIL_PATTERNS:
            for m in re.finditer(pat, text, re.I):
                line = text[:m.start()].count("\n") + 1
                problems.append("%s:%d: %s (%r)" % (p, line, what, m.group(0)))
        for u in sorted(set(URL.findall(text))):
            notes.append("%s mentions %s (Agensi's network audit lists every URL)" % (p, u))
    return problems, notes


def zip_bytes(files: Dict[str, bytes]) -> bytes:
    """A reproducible zip: sorted entries, fixed dates, plain permissions."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(files):
            zi = zipfile.ZipInfo(p, date_time=(2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, files[p])
    return buf.getvalue()


SCREENSHOTS = [
    ("1-solder-jig-batch.png", "docs/examples/pic_programmer/visuals/jig2_fit.png",
     "The placement jig: the PCB lies top side up and every hand-soldered part goes straight into its holes"),
    ("2-test-fixture.png", "docs/examples/sample_sensor/visuals/fixture_dut_exploded.png",
     "The generated test fixture: the board above its pogo pins"),
    ("3-routed-fixture-pcb.png", "docs/examples/video/visuals/fixture_iso.png",
     "A routed fixture PCB for a 312 mm card: 32 measurement channels, pogo pins and header"),
    ("4-printed-jigs.png", "docs/examples/pic_programmer/visuals/jig2_print.png",
     "The two 3D-printable solder jigs that close over the board"),
    ("5-overview.png", "docs/media/social-preview.png", "PCB TestKit: from a KiCad board to a production-test kit"),
]

LISTING = """# Agensi listing: PCB TestKit {version}

Paste these into the Agensi submit form. Agensi's terms do not allow links to other sites (including a source
repository) in the listing text, so there are none below. Check the form's own limits when you paste.

## Upload

- **File:** `{zip_name}` (one folder `pcbtestkit/` with `SKILL.md`, {nref} reference pages, `LICENSE`,
  `requirements.txt`; {nbytes} bytes). Built and checked by `python3 tools/build_agensi.py`.
- **Screenshots:** the `screenshots/` folder next to this file (PNG, about 1600 x 1000):
{shots}

## Title

PCB TestKit: KiCad production test kit (DFM, fab class, test fixture, solder jigs)

## Short description

Turns a KiCad board into a production-test kit: DFM weak points, the fab class to order, a routed pogo-pin test
fixture PCB, 3D-printable solder jigs and a test runner.

## Description

PCB TestKit lets your AI agent prepare a KiCad board for production. You make the judgement calls in plain
language (rail voltages, what to test, which weak points to accept); the skill drives the PCB TestKit command line,
which does the geometry and writes the files on your own computer.

What it does:

1. **Finds manufacturing weak points** with their locations: fab limits, acid traps, MLCCs near the board edge,
   tombstoning risks, via-in-pad, decoupling, ESD, test access, BOM gaps.
2. **Tells you which technology class to order** at Eurocircuits, JLCPCB, PCBWay, OSH Park, AISLER, Wurth and others,
   what drives it, and every feature that breaks the class you picked.
3. **Generates a test plan and a pogo-pin test fixture PCB**, routed and DRC-clean, with one site per board of a
   batch and a programming connector per board, plus a Raspberry Pi test runner that tests and programs the batch.
4. **Generates 3D-printable solder jigs**: a placement jig and a holding jig that close over the board, so every
   hand-soldered part stays flush and square.
5. **Estimates production time** per batch size, and writes a visual step-by-step guide and an HTML report.

Requirements: the PCB TestKit command-line tool (`pip install pcbtestkit`, Python 3.9 or later, no other
packages), on the computer that has the KiCad project. Optional: KiCad 8, 9 or 10 for 3D renders and KiCad's own
DRC, ffmpeg for the explainer video. Works with Claude Code, Cursor, Codex and other agents that use SKILL.md
skills.

Privacy: everything runs locally. PCB TestKit opens no network connections and uploads nothing.

PCB TestKit is open-source software (MIT license) by Bart Ertveldt.

## Category and tags

- **Category:** Develop (closest subcategory on the form: Code Quality & Review; there is no electronics category).
- **Tags:** kicad, pcb, dfm, electronics, hardware, test-fixture, pogo-pin, manufacturing, 3d-printing, solder-jig,
  jlcpcb, production-test

## Price

Recommended: **Free** to start.

- The tool itself is free and open source, so buyers will compare a paid skill with that. A free listing needs no
  payout setup, is reviewed fastest and gets by far the most installs (Agensi's own guidance), which brings
  visibility for the project and for paid work around it (fixtures, production test setups).
- If you list it paid: **$15 one-time** (Agensi puts comprehensive skills with references at $12-25; prices under
  $5 can only be paid with credits). Earlier estimate for this niche: roughly $100-1,000 in the first year.
- You keep 70% of the net price (excluding VAT); Agensi is the merchant of record and handles buyers' VAT.

## Before you upload (checklist)

1. **Release {minimum} or later and publish it on PyPI**, so `pip install pcbtestkit` works for buyers. Today
   PCB TestKit is not on PyPI, and do not publish 1.2.0 there: its wheel lacks the test facilities and every
   command fails. Release the next version, upload it with `twine upload` (steps in `docs/PUBLISHING.md`), then run
   `python3 tools/build_agensi.py` again so the zip carries that version. The skill asks for {minimum} or later.
2. **Agensi creator account:** sign up at agensi.io and open the creator dashboard.
3. **Paid listing only:** connect Stripe (Stripe Connect works in the EEA), complete the identity check (KYC) that
   payouts need, and add your VAT/tax ID. Payouts start once at least $3.50 is waiting.
4. **Submit:** upload `{zip_name}`, choose free or a price, pick the category, add the tags, paste the title and
   descriptions above and add the screenshots.
5. **Review:** the automated 8-point security scan runs first (this package passes the obvious checks: no
   scripts, no dangerous commands, no hidden comments, no secrets, no URLs), then an AI and possibly a human review.
6. **Updates:** after a new release, run `python3 tools/build_agensi.py` again and upload the new zip as a new
   version; the current version stays live while it is reviewed.

Check notes from the build: {notes}
"""


def build(write: bool = True) -> Dict[str, object]:
    version = _version()
    files = package_files(version)
    problems, notes = check(files)
    data = zip_bytes(files)
    zip_name = "pcbtestkit-skill-%s.zip" % version
    res: Dict[str, object] = {"version": version, "files": sorted(files), "bytes": len(data), "problems": problems,
                              "notes": notes, "zip": os.path.join(OUT, zip_name)}
    if problems or not write:
        return res
    os.makedirs(os.path.join(OUT, "screenshots"), exist_ok=True)
    for fn in os.listdir(OUT):
        if fn.startswith("pcbtestkit-skill-") and fn.endswith(".zip"):
            os.remove(os.path.join(OUT, fn))                # one package at a time
    with open(res["zip"], "wb") as fh:
        fh.write(data)
    shots = []
    for name, src, caption in SCREENSHOTS:
        sp = os.path.join(ROOT, src)
        if os.path.exists(sp):
            shutil.copyfile(sp, os.path.join(OUT, "screenshots", name))
            shots.append("  - `screenshots/%s`: %s" % (name, caption))
    nref = sum(1 for p in files if "/references/" in p)
    with open(os.path.join(OUT, "LISTING.md"), "w", encoding="utf-8") as fh:
        fh.write(LISTING.format(version=version, minimum=min_version(version), zip_name=zip_name, nref=nref, nbytes=len(data),
                                shots="\n".join(shots) or "  - (none found: regenerate the examples)",
                                notes="; ".join(notes) or "none"))
    res["listing"] = os.path.join(OUT, "LISTING.md")
    res["screenshots"] = len(shots)
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="build in memory and run the checks only")
    a = ap.parse_args()
    try:
        res = build(write=not a.check)
    except ValueError as exc:
        print("cannot build the Agensi package: %s" % exc)
        return 1
    for p in res["problems"]:
        print("problem: %s" % p)
    for n in res["notes"]:
        print("note: %s" % n)
    if res["problems"]:
        return 1
    print("%d files, %d bytes%s" % (len(res["files"]), res["bytes"], "" if a.check else
                                     "\nwrote %s\nwrote %s (%d screenshots)" % (
                                         os.path.relpath(res["zip"], ROOT), os.path.relpath(res["listing"], ROOT),
                                         res["screenshots"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
