# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Cursor, Copilot, Gemini CLI, ...) working with this
repository. People: see [README.md](README.md).

PCB TestKit is a KiCad plugin + CLI + MCP server (Python standard library only) that turns a KiCad board into a
production-test kit: weak-point analysis, fab class checks, test plan, pogo-pin fixture PCB, solder jig,
Raspberry Pi runner, HTML report/guide and a 3D-animated explainer video.

## 1. If you were asked to *use* it on a board

Don't read the source. Run `python3 -m pcbtestkit guide` (about 750 tokens) and follow it, or read
[skills/pcbtestkit/SKILL.md](skills/pcbtestkit/SKILL.md). In short:

```bash
python3 -m pcbtestkit api get_overview --project BOARD --compact          # ~1 KB
python3 -m pcbtestkit api get_open_decisions --project BOARD --compact    # what needs judgement + example_args
python3 -m pcbtestkit api <set_* tool> --project BOARD --args '<json>' --compact
python3 -m pcbtestkit api validate --project BOARD --compact
python3 -m pcbtestkit run BOARD -q --no-visuals                          # seconds
```

Never read generated files whole (`*-spec.json`, `*.html`, `*.kicad_pcb`, `*.stl`, `docs/examples/**`); use
`read_output` with a JSON pointer. Use names exactly as the tools return them.

## 2. If you are changing the code

### Commands

| Task | Command |
|---|---|
| Run all tests (about 12 minutes; CI runs them all) | `python3 -m unittest discover -s tests` |
| The fast set while working (about 1.5 minutes: no environment builds or whole pipelines) | `PCBTESTKIT_FAST=1 python3 -m unittest discover -s tests` |
| One test class | `python3 -m unittest tests.test_toolkit.TestAnimation -v` |
| Regenerate reference docs after changing CLI options, tools or config defaults | `python3 tools/gen_docs.py` (CI runs `--check`) |
| Validate class-system JSON | `python3 -m pcbtestkit classes validate` |
| Build the KiCad Plugin Manager zip | `python3 tools/build_pcm.py` (`--check` validates only) |
| Install into the local KiCad for a live test | `python3 install.py --version 10.0 --no-ipc`, then Tools > External Plugins > Refresh Plugins |
| Regenerate the published examples (slow: about four hours with video) | see CONTRIBUTING.md |

### Repository map

| Path | What |
|---|---|
| `__init__.py`, `plugin/` | KiCad SWIG action plugin (toolbar button + wx dialog). Relative imports only. |
| `ipc_main.py`, `plugin.json` | KiCad 9+/11 IPC-API entry point (not in the PCM zip yet). |
| `pcbtestkit/pcb.py`, `sexpr.py`, `schematic.py` | KiCad file parsers (S-expressions, KiCad 6-10). |
| `pcbtestkit/project.py`, `config.py` | `Design` (board + schematic + `pcbtestkit.json`), defaults. |
| `pcbtestkit/analysis.py`, `classify.py`, `measure.py`, `geometry.py` | Weak-point checks, part/net classification, board measurement streams. |
| `pcbtestkit/classsys/` | Fab class-system engine; one JSON per system in `systems/`. Data, not code. |
| `pcbtestkit/testplan.py`, `fixture.py`, `router.py`, `jig.py`, `kicad_writer.py` | Test plan, fixture PCB writer, its two-layer autorouter, solder-jig mesher, KiCad file writer. |
| `pcbtestkit/parts3d.py`, `jigfit.py`, `heat.py` | Every part's real 3D shape (KiCad's own 3D export, cached; VRML; a box) and exact envelopes the jigs are cut to; the independent fit check of every jig against those shapes; parts that get hot while soldered (room for an insert). |
| `pcbtestkit/facility.py`, `facilities/` | Test facilities (the tester a fixture plugs into: connector, plate, buses, runner driver). Data, not code; see `docs/FACILITIES.md`. Also stations (a shared connector) and `facility_from_pcb`. |
| `pcbtestkit/station.py`, `station_video.py` | Several board types on one station: batch per board type (`station plan/run`), `station.html`, the station video. |
| `pcbtestkit/layered.py`, `interlock.py`, `multimat.py` | Multi-material jigs (E5): the layered heightmap and its mesher, woodpile interlocks with their checks, the part needs as geometry and materials, strategies, 3MF. |
| `pcbtestkit/needs/`, `materials/`, `printers/`, `pricing/`, `interfaces/` | Data with validators and test vectors: part-need rules and tolerances, materials, printer presets by brand with their add-ons, price tables, interface checks (`pcbtestkit data validate`). |
| `pcbtestkit/printer.py`, `plugin/printers_dialog.py` | Printers (1.4.0): every parameter (`PARAMS`), presets and add-ons composed, your printers (`~/.pcbtestkit/printer_catalog.json`), the best of them for a board (`choose`, `for_design`), tools per material; the KiCad *Printers...* window. |
| `pcbtestkit/slides/` | The drop-in placer (E10): which packages slide (data), chutes, tray, gate, checks, the loading map. |
| `pcbtestkit/downgrade.py`, `costs.py`, `registry.py` | Downgrading an environment to a budget (E6), what everything costs, the registry of test environments (E1). |
| `pcbtestkit/beds.py`, `wear.py` | Every printed part packed on printer beds, a 3MF each (A2); rated lives of the pogo pins and jigs the runner counts against (A5). |
| `pcbtestkit/nest.py` | Every board's nest (rails, sprung standoffs) and toggle clamp: geometry, printable heightmaps, 3D models. |
| `pcbtestkit/environment.py`, `station_board.py`, `environment_job.py` | Test environments for 100+ boards: profiling, layouts by worth and cost, the station designer, station KiCad boards (pin-stable upgrades), add / upgrade, the background job. See `docs/ENVIRONMENTS.md`. |
| `pcbtestkit/upgrades.py` | What limits every board on its environment, upgrade options and paths, goals at the lowest cost, the cost model. |
| `pcbtestkit/power.py` | Long runs: keep the computer awake (lid closed too), then sleep / hibernate / shut down; the job's watcher. |
| `pcbtestkit/meshrender.py` | The toolkit's own renderer (R1): a scene board drawn from meshes (KiCad's GLB export, the toolkit's VRML), KiCad's camera reproduced from measurements; the fallback where KiCad does not draw the toolkit's 3D models (`visuals.renderer`). |
| `pcbtestkit/glrender.py`, `glctx.py` | The native GPU renderer (R4): OpenGL 3.3 through ctypes (CGL, EGL, WGL; `glctx.py`), each model uploaded once, KiCad's camera; presets draft to best rasterised (shadow map, ambient occlusion), high and ultra ray traced on the GPU (two-level BVH). Runs in a child process (`Server`, a pool in `visuals.Renderer`); `meshrender.py` draws where there is no GPU (`PCBTESTKIT_NO_GPU=1`). |
| `pcbtestkit/blender.py`, `blender_scene.py`, `rendertime.py` | Blender as a render engine (R2.1): found, one process per run, meshes sent once, KiCad's camera; `blender_scene.py` runs in Blender's own Python (imports nothing of the package). How long renders take on this computer (R3.1). |
| `pcbtestkit/launch.py` | Starting a module of the package in another Python (KiCad's): the background jobs, their watcher, the video's captions. A `-c` bootstrap that puts the package's folder on the path itself. |
| `plugin/board_settings.py`, `plugin/dialog.py`, `plugin/environment_dialog.py` | The KiCad windows: every setting of a board as pages of a tree of menus (`board_settings.py`, shared), the one-board window, the catalog of boards (second action plugin: every board with its own settings, the test environment). `tools/ui_smoke.py` opens and pictures them with KiCad's Python. |
| `pcbtestkit/setting_texts.py` | Every setting's page, section, plain name and explanation, and its choices in words: the windows' *Advanced settings*. A new setting in `config.py` needs a line here (a test checks). |
| `pcbtestkit/settings.py` | Settings for every project (`~/.pcbtestkit/settings.json`, `PCBTESTKIT_HOME`): the remembered test environment, caches. |
| `pcbtestkit/spec.py`, `report.py`, `guide.py`, `visuals.py` | Spec JSON, HTML report, visual guide, KiCad 3D renders. |
| `pcbtestkit/fitdist.py` | Every held part's true 3D distance to the holding jig (V1.2): above and beside it, per vertex; the cut viewer colours the parts with it, `jig-fit.json` has each part's nearest point, the worst-fitting parts get a picture each (`still`). |
| `pcbtestkit/cutview.py` | The guide's cut viewer (V1.6): the board, parts and closed jigs as packed meshes in the page, its script (WebGL view, the section at any line across X, Y or Z, gaps measured). |
| `pcbtestkit/htmlkit.py` | The one design every page shares (guide, report, station page, environment catalog): stylesheet, hero, video blocks, cards, sortable tables, the Content-Security-Policy and its hashed scripts, breadcrumbs (`set_context`). |
| `pcbtestkit/animate.py`, `video.py`, `video_frames.py`, `video_job.py` | 3D-animated explainer (kicad-cli per frame, ray-tracing presets), storyboard, wx captions, the background job with its progress window. |
| `pcbtestkit/placer_video.py` | The drop-in placer's video (`<board>-placer.mp4`): its printed parts as meshes from the plan, cut-aways, shuttle, spring and part motion. |
| `pcbtestkit/datasheets.py` | A datasheet for every output (A9): printed parts, stencils, beds, KiCad projects (fixture and station boards), as pages and JSON in `datasheets/`; `MANIFEST.json`. |
| `pcbtestkit/datasheet_pdf.py`, `pdfdoc.py`, `pdfread.py` | The datasheets as PDF in the user's style (style file, layout, the book); the PDF writer (standard and TrueType fonts, PNG/JPEG, links, bookmarks); one page of another PDF as a letterhead. See `docs/DATASHEETS.md`. |
| `pcbtestkit/phases.py`, `timing.py` | What needs the firmware (test phases, batch programmed at once); production timing per batch size. |
| `pcbtestkit/agent.py` | The tool registry (`@tool`), `Workspace`, guardrails, profiles. 2,000 lines: grep, don't read whole. |
| `pcbtestkit/mcp_server.py`, `cli.py`, `quickref.py` | MCP server, CLI, the agent quick reference. |
| `pcbtestkit/runner/` | Raspberry Pi / MCU test runner copied into every output. |
| `skills/pcbtestkit/` | Agent skill. `references/{cli,tools,config}.md` are generated. |
| `.claude-plugin/` | Claude Code plugin + marketplace manifests (skill + MCP server). |
| `pcm/`, `tools/` | KiCad package metadata + icon; build, docs, icon and owner scripts; `sbom.py` (CycloneDX SBOM) and `release_notes.py` for releases. |
| `SECURITY.md`, `PRIVACY.md`, `THIRD_PARTY_NOTICES.md`, `docs/examples/LICENSES.md` | Disclosure policy and threat model, privacy notice, licences (the examples keep their demo boards' licences). |
| `docs/` | Human docs; `docs/reference/` is generated; `docs/examples/` are generated outputs (`docs/examples/environment/.gitignore` lists the catalog boards kept). |
| `tests/test_toolkit.py`, `examples/make_sample.py` | Tests on a generated sample board with seeded weak points. |
| `examples/make_station.py` | Generates the example test station board (`examples/station/`). |
| `examples/make_collection.py` | Generates a collection of varied boards to try test environments on. |

### Rules

- **Standard library only** in `pcbtestkit/`, `plugin/` and `tools/`. KiCad's bundled Python has no extra packages.
- **Python 3.9 compatible**: the plugin runs inside KiCad's Python 3.9. No `match`, no `X | Y` at runtime, no
  3.10+ stdlib APIs. `from __future__ import annotations` is fine.
- **Relative imports only** inside the plugin: the KiCad Plugin Manager installs it under a package name derived
  from the identifier (`com_github_<owner>_pcbtestkit`).
- **No absolute paths in output files.** Outputs are shared; write file names relative to the project/output folder.
- **Pages go through `htmlkit`.** Escape every text from a board, a schematic or a setting with `htmlkit.esc`; load
  nothing from the network; no inline event handlers or new scripts (the page's Content-Security-Policy allows only
  `htmlkit.TABLE_JS` and the guide's `cutview.CUT_JS`, each by its hash, given to `htmlkit.head(scripts=...)`).
  Bump `htmlkit.PAGE_REV` when a page changes visibly.
- **Workflows**: pin every action to a full commit SHA (with the version in a comment), keep `permissions` minimal
  and `persist-credentials: false` on checkouts.
- **Tools never raise**: `Workspace.call` returns `{"ok": false, "error": {"code", "message", "hint"?}}`. New tools
  use the `@tool` decorator in `agent.py`, validate their arguments, and keep descriptions to one or two sentences
  (every MCP client sends the tool list with each request).
- **Writes go through `Workspace.apply`** (dry_run, confirm, audit log, persistent undo). Never edit
  `pcbtestkit.json` directly from a tool.
- **Docs are generated** where marked: change the code, then run `python3 tools/gen_docs.py`.
- **Class systems are data**: a new fab is a JSON file with test vectors, validated by `classes validate`.
  Engine changes belong in `pcbtestkit/classsys/engine.py` with a test.
- **Another Python runs a module of the package through `launch.module_cmd`**, never `python -m pcbtestkit.x` with
  `PYTHONPATH`: KiCad 10's `python.exe` on Windows does not find the package that way.
- Video/animation code may only import `wx` in `video_frames.py` and in `video_job.py`'s own process (both run as
  separate processes with KiCad's Python; never import wx from the pipeline or the plugin's code paths).

### Definition of done

1. `python3 -m unittest discover -s tests` passes.
2. `python3 tools/gen_docs.py --check` and `python3 tools/build_pcm.py --check` pass.
3. New behaviour has a test; user-visible changes are in `CHANGELOG.md` and the README.
4. No personal data or absolute paths in committed files.

## 3. Token budget (for any agent)

- `python3 -m pcbtestkit tools --brief` (one line per tool) and `tools --name X` (one schema) instead of
  `docs/reference/tools.md` (18 KB) unless you need everything.
- MCP: `--profile core` exposes 16 tools (about 3k tokens of tool definitions) instead of 51 (about 11k).
- Large files to avoid reading whole: `pcbtestkit/agent.py`, `pcbtestkit/analysis.py`, `pcbtestkit/pcb.py`,
  everything under `docs/examples/`, any `.kicad_pcb`, `.stl`, `.mp4`, `.html`.
