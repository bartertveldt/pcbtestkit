# PCB TestKit

**From a KiCad board to a production-test kit in one click: weak-point analysis, the fab class to order, a test
plan, a pogo-pin test fixture PCB, a 3D-printed solder jig, a Raspberry Pi test runner and an animated explainer
video. Built so AI assistants can drive it cheaply.**

[![CI](https://github.com/bartertveldt/pcbtestkit/actions/workflows/ci.yml/badge.svg)](https://github.com/bartertveldt/pcbtestkit/actions/workflows/ci.yml)
[![CodeQL](https://github.com/bartertveldt/pcbtestkit/actions/workflows/codeql.yml/badge.svg)](https://github.com/bartertveldt/pcbtestkit/actions/workflows/codeql.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![KiCad 8-10](https://img.shields.io/badge/KiCad-8%20%7C%209%20%7C%2010-314cb0)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776ab)
![No dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![MCP server](https://img.shields.io/badge/MCP-server-black)

![The hinged jig pair: the holding jig folds over the parts on its hinge, the stack is turned over, the placement jig swings up and away and every lead is soldered](docs/media/demo.gif)

*From the explainer video of the bundled sample board: the generated jig pair, printed as one hinged piece. The
holding jig folds over the parts on its hinge pin and comes straight down its slot, the stack is turned over, the
placement jig swings up and away and every lead is soldered from above. The whole video:
[sample_sensor-explainer.mp4](docs/examples/sample_sensor/sample_sensor-explainer.mp4).*

| How snug every part sits | The paste print |
|---|---|
| ![See-through clay over the parts is squeezed by the see-through holding jig and takes the colour of the room left; the jigs go and the clay is cut open](docs/media/clay.gif) | ![A steel stencil on the bare board, the squeegee pushes a bead of paste across it, the openings fill and the stencil lifts off](docs/media/paste.gif) |
| See-through clay over the parts, squeezed by the holding jig: thin and dark blue where a part sits snug, thicker and orange to red where it is loose. Then the jigs go and the clay is cut open. | The stencil comes down on the bare board, the squeegee pushes a bead of paste across it, every opening fills and a brick of paste stays on every pad. |

---

## Contents

- [What you get](#what-you-get)
- [Install](#install)
- [Quick start](#quick-start)
- [Using it in KiCad](#using-it-in-kicad)
- [Command line](#command-line)
- [Technology classes: which fab and class to order](#technology-classes-which-fab-and-class-to-order)
- [The test fixture](#the-test-fixture)
- [The solder jigs](#the-solder-jigs)
- [The test runner (Raspberry Pi / MCU)](#the-test-runner-raspberry-pi--mcu)
- [Your own tester: test facilities](#your-own-tester-test-facilities)
- [Test environments: 100+ boards, one to three testers](#test-environments-100-boards-one-to-three-testers)
- [Visual guide and explainer video](#visual-guide-and-explainer-video)
- [AI assistants and automation](#ai-assistants-and-automation)
- [Configuration](#configuration-pcbtestkitjson)
- [Examples](#examples)
- [Validation](#validation)
- [Limitations](#limitations)
- [Security and privacy](#security-and-privacy)
- [Development](#development)
- [License](#license)

---

## What you get

| Output | What it is |
|---|---|
| **Weak-point analysis** | Production and life-cycle risks with locations: fab limits, acid traps, MLCCs near board edges, tombstoning, via-in-pad, THT pads on solid planes, electrolytics next to heat sources, SMD-only connectors, capacitor/resistor derating, decoupling, ESD, floating inputs, thermal pads, BOM gaps, schematic/board sync, testability. KiCad's own DRC/ERC are merged in when `kicad-cli` is available. |
| **Technology class** | Which class each fab's system needs (Eurocircuits `6C`, JLCPCB `standard`, OSH Park `4-layer`, ...), what drives it, whether the board fits at all, and every feature that breaks the class you order, with coordinates. |
| **`<board>-spec.json`** | A "good unit" specification: geometry, fab limits and measured stats, BOM with placement, connectivity, expected rail voltages, acceptance criteria, findings, decision log. |
| **`<board>-testplan.json`** | The test scheme: probe points, measurement channels, voltage dividers, header pinout and an ordered sequence (visual → short check → power-up/current → rails → signals → custom steps → power-off). |
| **`<board>-fixture.kicad_pcb`** | A bed-of-nails fixture PCB: pogo pins at the probe points, a header for the Pi/MCU, dividers, a power terminal, guide-pin holes from the board's mounting holes, cut-outs for tall parts and stacked boards, routed on two layers by the built-in router. One site per board for a batch, all on one connector in the middle; two plates (`-fixture-top` / `-fixture-bottom`) when probing both sides. |
| **`<board>-jig-placement.stl`, `<board>-jig.stl` / `.scad`** | Two 3D-printable solder jigs that work as a pair: fit the hand-soldered parts with the PCB top side up in the placement jig, close the holding jig over them, turn the stack over, lift off the placement jig and solder. Every part stays flush and square. Parts on both sides: a jig set per side (`-jig-bottom*.stl`) and a paste-print nest for the second SMD side. For a batch every jig holds several boards (as many as fit your printer bed). |
| **`runner/`** | A Raspberry Pi / microcontroller test runner that executes the plan board by board through a batch, programs each board through the fixture, with MicroPython firmware for RP2040/ESP32 front-ends. Testing with your own tester instead? Describe it as a [test facility](docs/FACILITIES.md): its fixed connector, plate, buses (CAN, USB, Ethernet, ...) and runner driver. |
| **`<board>-guide.html`** | Start here: a step-by-step visual guide with 3D renders and the explainer video. It covers what to fix, how to build the fixture, how to test and how to use the jigs. |
| **`<board>-report.html`** | Everything above on one page, with a board map. |
| **`<board>-explainer.mp4`** | Optional video with real 3D animation: the paste print, assembly, the hinged jigs folding and swinging, the clay that shows how snug every part sits, soldering, the fixture and the test. |
| **`datasheets/`, `MANIFEST.json`** | A datasheet for every output: every printed part (size, mass, material, print settings, fits, checks, life, cost), stencil and printer bed, and the fixture board in depth (stack-up, fab class and which fabs make it, drills, holes, every pogo pin, the connector pinout, channels, bill of materials, ordering, assembly). As pages, JSON and **PDF in your own style** (page, fonts, colours, logo, letterhead, header and footer; see [docs/DATASHEETS.md](docs/DATASHEETS.md)), and all of them in one PDF book; the manifest lists every file with its size and SHA-256. |
| **`station.html`, `index.html`** | For a test station: every board type on it, with its videos. For a whole catalog: every board with its batch size, station and a short explanation, linked to its guide. See [The pages](#the-pages-one-board-a-station-a-catalog). |
| **AI interface** | 51 validated tools via CLI, MCP server and Python, an agent skill, `AGENTS.md` and `llms.txt`, designed for low token use. |

Everything runs locally. The core uses only the Python standard library and reads KiCad 6-10 files directly, so
it also works on the command line, in CI and on the Pi. No AI service or account is needed for any of it: every
decision (rail limits, which rails to test, part heights, accepted weak points, fixture or no fixture) can be made in
the KiCad dialog, and every file, including the jig STLs and the fixture board, is generated by the plugin itself,
identically on every run. An AI assistant is an optional extra that can make those judgement calls for you.

| Test fixture with the board above the pogo pins | Solder jig with the parts in place, PCB coming down |
|---|---|
| ![Fixture with the board above the pogo pins](docs/media/fixture-exploded.png) | ![Solder jig with parts, PCB coming down](docs/media/jig-exploded.png) |

---

## Install

### Requirements

| Need | For |
|---|---|
| KiCad 8, 9 or 10 | The plugin (toolbar button and dialog). KiCad 9+ for the 3D renders and the video. |
| Python 3.9+ | The CLI and MCP server outside KiCad (KiCad's own Python is used inside KiCad). No packages. |
| ffmpeg | Only for the explainer video. |

### Option 1: KiCad Plugin and Content Manager (recommended)

1. Download `pcbtestkit-<version>-kicad-pcm.zip` from the [latest release](https://github.com/bartertveldt/pcbtestkit/releases/latest).
2. In KiCad: **Plugin and Content Manager → Install from File...** and choose the zip.
3. In the PCB Editor: **Tools → External Plugins → Refresh Plugins** (or restart KiCad). The **PCB TestKit** button appears on the toolbar.

Once the package is in KiCad's official repository, it appears in the Plugin and Content Manager's list directly.

### Option 2: from a clone

```bash
git clone https://github.com/bartertveldt/pcbtestkit && cd pcbtestkit
python3 install.py                 # copies the plugin into every KiCad version folder it finds
python3 install.py --version 10.0  # one version only;  --uninstall removes it
```

`install.py` also installs the KiCad 9+/11 IPC-API variant (`plugin.json` + `ipc_main.py`), which keeps working
on KiCad 11 where the SWIG API is gone. Use `--no-ipc` on KiCad 9/10 if you only want the dialog version.

### Option 3: command line and MCP server only

```bash
pip install .            # in a clone (or pipx install .); gives the commands pcbtestkit and pcbtestkit-mcp
# or without installing anything:
python3 -m pcbtestkit --help      # from the repository folder
```

---

## Quick start

**In KiCad:** open the board, click **PCB TestKit**, press **Generate**. The summary and the HTML report open;
all files are in `<project>/production_test/`.

**On the command line:**

```bash
pcbtestkit analyze my_board.kicad_pcb            # weak points only (add --strict to fail CI on critical ones)
pcbtestkit classes check my_board.kicad_pcb      # which fab class systems the board fits
pcbtestkit run my_board.kicad_pcb                # everything, to <project>/production_test
pcbtestkit run my_board.kicad_pcb --video        # plus the 3D-animated explainer (several minutes)
```

**With an AI assistant:** give it this repository's skill or `AGENTS.md` (shell agents), or connect the MCP
server (chat apps). See [AI assistants and automation](#ai-assistants-and-automation).

---

## Using it in KiCad

1. Save the board, then click the toolbar button. The window has a tree of menus on the left; every page says what it is for and shows the few choices most people make, each with a line on what it does. Everything else is folded away under the page's **Advanced settings**, in sections, every setting with a plain name, what it does and its default.
2. **Overview:** the output folder, what is made (guide, report, spec, test scheme, fixture board, jigs, runner, 3D pictures, the video), and one line per area with every choice you made, each with *Change...* to go there.
3. **Board checks:** fab profile, class system and class to order (it shows the class the board needs), extra checks such as IPC, KiCad's DRC/ERC. **Weak points:** check the board, then fix the problems in KiCad or accept them, with a reason.
4. **Test plan:** probe side, signal nets, ADC channels and range. **Power and rails:** the supply, current limits and the expected voltage of every rail (suggestions from the regulator part numbers). **Programming:** the connector per board and the command. **Stacked boards:** boards that sit on this one.
5. **Fixture:** generate a pogo-pin fixture board / design your own from a probe-point list / no fixture; pogo family and mounting, outline, routing, the nest and clamp, the test facility, boards per batch.
6. **Test environment:** stations made earlier for many boards that this board's fixture plugs into (best match, a folder, a station board), and the way to the catalog of boards.
7. **Solder jigs:** tick the parts you hand-solder, set a part's height, room, heat or needs. **Jig pair and hinge**, **Materials and heat**, **Drop-in placer** under it.
8. **Printer:** the printer this board's jigs are made for (auto: the best of your printers) and why; **Printers...** opens your printers, for every project: add yours from presets by brand, model and add-ons (an INDX tool changer, an AMS, a hotend), change any parameter, import and export. **Assembly (SMD)**, **Pictures and video** (the render engine: KiCad or PCB TestKit's own, saved as your default; the quality of pictures and video; how long the renders will take on this computer), **Datasheets** (PDF in your style), **Costs and timing** (how many you make, the currency, prices and times), **AI assistant** (optional).
9. **Generate.** *Catalog of boards...* opens the window for many boards.

Settings are stored in `pcbtestkit.json` next to the project. Commit it with the design.

---

## Command line

```bash
pcbtestkit run P [--out DIR] [--outline rect|outline] [--jig-parts J1,J2] [--no-visuals] [--video]
pcbtestkit run P --batch 4 --program-connector swd10    # 4 boards per fixture and jig set, ARM 10-pin SWD per board
pcbtestkit run P --class-system jlcpcb-2026 --tech-class standard --check-class ipc-2221-voltage:B2
pcbtestkit analyze P [--strict]                  # CI gate: exit 1 on critical findings
pcbtestkit init P                                # write a pcbtestkit.json template
pcbtestkit classes list | show <id> | check P [--system S --target C] | validate [file] | template | catalog
pcbtestkit facilities list | show <id> | validate [file] | template --out DIR    # your own tester
pcbtestkit run P --facility bench-tester-example                                  # fixture for that tester
pcbtestkit api <tool> --project P --args '<json>' --compact    # any agent tool, one JSON answer
pcbtestkit tools --brief | --name <tool> | --format mcp|anthropic|openai
pcbtestkit guide                                 # the agent quick reference
pcbtestkit mcp --project P [--profile core]      # MCP server
```

`P` is a `.kicad_pcb`, `.kicad_pro` or project folder. Exit codes: 0 ok, 1 findings/violations/tool error,
2 usage error. Every option: [docs/reference/cli.md](docs/reference/cli.md).

---

## Technology classes: which fab and class to order

Every fab describes "what we can build" differently, and the standards differently again. PCB TestKit checks all
of them with one engine; each **class system** is a small JSON file of data.

| System | Classes | Typical use |
|---|---|---|
| `eurocircuits-2024` (default) | pattern 3-9 × drill A-E, e.g. `6C` | EU pooling services |
| `jlcpcb-2026` | `standard`, `small-via` | JLCPCB (limits depend on layers, copper weight, finish) |
| `pcbway-standard-2026` | `standard`, `extra-charge-holes` | PCBWay standard PCB |
| `oshpark-2026` | `2-layer`, `2-layer-2oz-0.8mm`, `4-layer`, `6-layer` | OSH Park |
| `aisler-2025` | `2L-35um-HASL`, `2L-35um-ENIG`, `2L-70um-HASL`, `2L-70um-ENIG`, `4L-35um-ENIG`, `6L-35um-ENIG` | AISLER (all six stack-ups) |
| `wurth-basic-2022` | `standard`, `advanced` | Würth Elektronik BASIC rules |
| `seeed-fusion-2026` | `1oz`, `2oz`, `3oz` | Seeed Fusion standard FR4 (track/space per copper weight) |
| `nextpcb-2026` | `1oz`, `2oz` | NextPCB standard PCB (0.15 mm drill up to 1.2 mm thick) |
| `allpcb-2026` | `standard`, `aspect-8` | ALLPCB (aspect ratio 6:1, or 8:1 with an extra day) |
| `multicb-2026` | `standard`, `special` | Multi-CB (EU), 35 µm copper: free standard and special production |
| `ipc-2221-voltage` | `B2`, `B3`, `B4`, `A5` | Conductor spacing per voltage (set net voltages) |
| `ipc-6012-ring` | `1`, `2`, `3` | IPC-6012 annular ring and plating |

The board is measured once: every track; every different-net copper gap (exact pad shapes, per layer); every
ring, hole and hole-to-hole gap; hole to copper on every layer including plane clearances; copper and zone fills
to the board edge; mask webs, silkscreen, SMD pads; vias in pads, microvias and castellations; the smallest gap
per net pair, searched further for high-voltage nets. Each system then reports the class the board needs and what
drives it, whether it fits at all, violations of the class you order with locations, process limits, and order
notes for what a design can't show (e.g. IPC-6012 class 3 plating).

```bash
pcbtestkit classes check my_board.kicad_pcb
pcbtestkit classes check my_board.kicad_pcb --system jlcpcb-2026 --target standard   # exit 1 on violations (CI)
```

Set the class you order in the dialog, with `--class-system/--tech-class/--check-class`, in `pcbtestkit.json`
(`"tech": {"system": "jlcpcb-2026", "class": "standard", "context": {"finish": "ENIG"}}`) or through the AI tools.
The ordered class also sets the limits of the generic manufacturing checks.

**Adding a fab or standard takes no code:** `pcbtestkit classes template`, type the numbers as the source writes
them (`"4mil"`, `"100um"`), add test vectors, `pcbtestkit classes validate`, and drop the file in
`~/.pcbtestkit/classsystems/` or `<project>/classsystems/`. [docs/CLASS_SYSTEMS.md](docs/CLASS_SYSTEMS.md) covers
the framework and the source and check date of every built-in number.

---

## The test fixture

`fixture.mode` (the **Test fixture** choice in the dialog) picks one of three:

| Mode | You get |
|---|---|
| `generate` (default) | the pogo-pin fixture board described below |
| `own` | `<board>-probe-points.csv`: every probe point with KiCad coordinates, net, role, probe side, suggested tip, test channel and expected voltage, so you can design the fixture yourself; the runner bundle is still written |
| `none` | no fixture and no runner: the guide lists the test points and limits for a manual test with a bench supply and a multimeter |

For `generate`:

- Open `<board>-fixture.kicad_pcb` in KiCad: pogo pins, header, dividers and holes are placed and **routed** by the built-in
  router (two layers, 0.25 mm signal and 0.5 mm GND/VIN tracks, KiCad's default clearances, vias where needed). Each
  divider pair sits above its own header pin. Run DRC and order it. A connection the router cannot make is listed in
  the warnings and stays as ratsnest for you to route; `--no-route` (or `"route": false`) leaves the whole board unrouted.
  Track and via sizes: `fixture.track_mm`, `power_track_mm`, `clearance_mm`, `via_mm`, `via_drill_mm`.
- **Probe side.** `auto` plans both sides and picks the better one (rails reached first, dedicated test pads preferred, component solder joints avoided). `bottom`: the board lies on the fixture as is. `top`: mirrored for a board placed face down. `both`: two fixture plates with the board between them (a clamshell); each net is probed on whichever side has the best target, each plate gets its own header, and channel numbers are shared. A plate that would carry no probe is not made. When `auto` leaves rails that only the other side reaches, the report and the open decisions suggest `both`.
- **Pogo drills** are typical values for receptacle-mounted pins (P50 0.9 mm, P75 1.4 mm, P100 1.7 mm) or direct-solder pins; check your pin's datasheet and set `testplan.pogo_drill_mm` if needed. Probe spacing is the larger of the family pitch and pad diameter + 0.5 mm. Tips: `crown` for THT leads, `spear` for flat pads.
- **Nest and clamp per board** (default): see below. With `fixture.nest.enabled: false`, **guide pins** go through
  the board's mounting holes instead (a warning if there are fewer than two).
- **Dividers** are inserted where a channel's maximum exceeds 90 % of the ADC range; the runner multiplies readings by the exact ratio.
- `*-fixture-probes.csv` lists every pogo position (handy for drilling a plain plate instead).

### Board nest and clamp

Every board on the fixture gets its own printed **nest** and **toggle clamp**, so in production each board is slid
in, clamped, tested and taken off on its own, also in a batch:

- **The nest** floats on four sprung M3 standoffs. Two rails guide the board's edges, an end stop locates it, and
  the rails run on past its front edge with a flared mouth: lay the board there and slide it back to the stop.
  Ledges under its edges carry it *above* the pogo tips while it slides, so the tips never scrape the pads; the
  middle is open for the pins and the parts on the probed side. Ledges and walls leave room wherever a part or a
  through-hole lead slides through, and the gap above the tips grows to clear them. A board whose underside would
  sweep over a pin gets the drop-in style (four chamfered walls) instead.
- **The clamp** is a vertical toggle clamp (bought, e.g. a GH-101-A) on a printed adapter behind the nest, with a
  printed press plate on its spindle: push fingers press on bare spots of the board's other side next to the
  probes. Closing it pushes board and nest down by the nest's travel and the pins by their working stroke. The
  adapter's cross slots take clamp base patterns within 4 mm of `fixture.nest.clamp_holes_mm`; for another clamp
  you reprint only the adapter.
- **Outputs:** `<board>-fixture-nest.stl`, `-fixture-press-plate.stl`, `-fixture-clamp-adapter.stl` and previews
  (print one of each per board), the standoff and clamp holes on the fixture board, the nest and clamp as 3D models
  in it, and the heights, parts list and assembly steps in the guide.
- **Options** (`fixture.nest`): `entry` front | back | left | right (where the boards slide in from), `style` auto |
  slide | drop, `clamp` toggle | none, `lead_in_mm`, `tip_gap_mm`, the springs. Agents: `set_fixture_options`
  (`nest_*`). On a facility's fixed plate the nests are turned to the side when that is what fits.

### Batches

`batch.count` (dialog: **Boards per batch**, CLI `--batch N`, tool `set_batch_and_programming`) sets how many
boards are handled together:

- **Fixture:** one site per board (`S1` .. `SN`, row by row from the top left), each with its own pogo pins, and
  **one connector** in a band across the middle of the fixture that carries every board's supply (`S1 VIN`, ...),
  channels and programming lines; GND is shared. The boards sit on both sides of it with their dividers on the
  corner facing it, so every board's traces run about as far. `fixture.batch_connector: "per_site"` gives each
  board its own header, power terminal and programming connector instead. Columns are chosen automatically (as
  square as possible) or set with `batch.cols`; `batch.spacing_mm` is the gap between sites.
- **Jigs:** the placement jig, holding jig and paste-print nest each hold the batch side by side, as close as the
  jigs allow; the placement and holding jigs share one board pitch so they still close over every board. When a jig
  for the whole batch does not fit the printer bed (your printer's, see [Printers](#printers); `batch.bed_mm` sets
  another), each jig holds fewer boards and the guide says how many sets to print.
- **Runner:** every board is checked unpowered and powered up, then **all boards are programmed at the same time**
  while the checks that need no firmware are measured, then the checks that need the firmware run; each board has its
  own serial number, ADC inputs and power switch (`hardware.json` gets one power entry per site) and a verdict
  (`--site 2` retests one board, `--sequential` tests one after the other).
- **What needs the firmware** is worked out from the design: the programmed MCU is the IC on the programming
  header's nets; checks on its pins (directly or through a series resistor) and on rails whose regulator it enables
  wait for the firmware. A check can force it with `needs_firmware`.
- **Production timing:** the guide shows how long a batch takes to assemble with the jigs, program and test, as a
  timeline per board, and the time per board for every batch size, with the size past which a bigger batch saves
  little. Set your own durations in `timing` (pcbtestkit.json); the runner records the real ones.

The older `fixture.panel` (cols x rows) still works when `batch.count` is 1.

### Programming on the fixture

PCB TestKit finds the board's programming / debug headers by what their pins carry (SWDIO/SWCLK, TMS/TCK/TDI/TDO,
MOSI/MISO/SCK + RESET, UPDI, PGD/PGC + MCLR, TXD/RXD + BOOT/EN) or by their name (SWD, JTAG, ISP, ICSP, PROG,
DEBUG, Tag-Connect), or takes the refs in `program.headers`. Then:

- **Every pin is probed.** A pin whose net is already probed is wired to that probe; the others get pogo pins on the
  header's own pads. Pads closer than the fixture's pogo spacing (1.27 mm Tag-Connect and Cortex headers) get finer
  P50 pins.
- **Each board's site gets a programming connector** (`PRG1`, `PRG2`, ...) wired to those probes. `program.connector`:
  `same` (default) is a copy of the board's own header footprint, so the cable that programs the board today plugs
  into the fixture (a Tag-Connect cable presses onto the copied pads); or a standard pinout: `swd10` (ARM Cortex
  10-pin, 1.27 mm), `jtag20`, `avr_isp6`, `pic_icsp6`, or `pins` (1 x N, 2.54 mm, labelled, for jumper wires).
  Any programmer for that connector works: J-Link, ST-Link, CMSIS-DAP / Pico probe, PICkit, USBasp, a USB-serial
  adapter, ...
- **The test sequence programs each board** (step `SP`, after the rail checks): with `program.command` the runner
  runs it per board (`{site}` and `{serial}` are filled in; needs `--allow-commands`), e.g.
  `["openocd", "-f", "interface/cmsis-dap.cfg", "-f", "target/stm32g0x.cfg", "-c", "program fw.elf verify reset exit"]`;
  without it the operator programs the board and confirms.

The guide shows the connector's pinout (connector pin, signal, board pin) for each header.

### Stacked boards

A daughter board, shield or display on headers or board-to-board connectors covers part of the board, and a
pogo plate cannot press through it. Declare it in the dialog's **Stacked boards** tab or in `stack`:

```json
"stack": [{"name": "display", "refs": ["J6"], "side": "top", "outline": [126.5, 100, 148, 121.5],
           "height_mm": 14, "fitted_at_test": true}]
```

- `outline` is its shadow on this board in KiCad coordinates (mm), `height_mm` the top of the stack above this
  board. Without them the outline and height of the parts in `refs` are used and flagged as estimates (right for a
  board drawn as one footprint, too small for a board on connectors).
- **Fitted during the test** (default): no probe is placed under it (plus `testplan.stack_clearance_mm`), the
  fixture plate gets a window for it when it is taller than the probe clearance, and visual inspection checks it
  is seated. Nets that could only be reached under it are listed (`TEST-STACK-ACCESS`) with three ways out:
  probe both sides, test before stacking, or add test pads outside its outline.
- **Fitted after the test** (`"fitted_at_test": false`): the board is tested bare; the guide ends the test with
  "fit the stacked board after a PASS".
- Candidates are detected from the footprints (pin sockets, board-to-board/mezzanine connectors, Arduino shield,
  Raspberry Pi HAT and similar board footprints) and offered as an open decision; nothing is assumed.

## The solder jigs

Getting every lead of a part into its hole while the part hangs upside down in a jig is nearly impossible, so
PCB TestKit makes **two jigs that work as a pair**:

1. **Placement jig** (`<board>-jig-placement.stl`): the PCB lies in it **top side up**, on a flat bed with a well
   under every through-hole, so you fit the parts the normal way and the leads have room below the board. Short
   stops around the edge locate the board; holes take the holding jig's posts; pockets clear bottom-side parts,
   leads, and connectors that reach past the board's edge.
2. Fit the hand-soldered parts.
3. **Holding jig** (`<board>-jig.stl`): put it on top, pockets down. Each part sits in a pocket cut to its own 3D
   shape, the posts go through the mounting holes, and its rim is notched where the placement jig's stops are, so
   the two close over the PCB without touching.
4. Turn the stack over and lift off the placement jig: every lead points up and every part is held flush.
5. Solder from above, clip the leads, lift the board out with the finger notches.

**One hinged piece by default.** The two jigs are joined on a door hinge along one edge and printed as one part,
`<board>-jig-hinged.stl`, lying unfolded: the knuckles come off the printer already on the pin printed with them,
0.3 mm apart, so the hinge works at once and cannot come apart. The holding jig hangs on the hinge leaf by a closed
dovetail slide, so it can come straight down over tall parts. Fold the holding jig over, close the latch, turn the
stack over, unlatch and swing the placement jig open (where the soldered leads stand into it, it lifts straight up the
slide first). With a heat-resistant zone or a liner in another material, the pair is still one print on a printer
with a tool for every material (`<board>-jig-hinged.3mf`, a body per material). When the unfolded pair does not fit
your printer bed, or its materials are printed apart, the jigs are printed apart and joined by a pin;
`jig.hinge: none` gives two separate jigs. Closed, the pair reads "PCB TestKit" along its sides, split between the
two jigs (`jig.badge_sides`).

**A briefcase latch, printed in place.** On the edge across from the hinge, a draw latch like a flight case's: a
lever on the jig whose wall is taller there, a bail hanging on it, and a notch at the other jig's far face. Hook the
bail's crossbar in the notch and press the lever flat: it goes over centre and pulls the pair together with
`jig.latch_force_n` (15 N), and stays shut until you pull its lip. The crossbar is the spring; its span and section
are worked out for your rigid material, so the clamp holds 15 N within the print tolerance (10 to 20 N) and the
plastic stays inside its strain limit, held closed and passing the dead centre. Everything prints in place without
supports: the lever on its lip, the bail on its feet, the pins as bridges through their 45-degree-roofed holes, the
catch's lip standing on the jig's bed. Where the walls are too low for it (the lever needs about 21 mm, the catch
8 mm) or the edge too short, the pair gets a snap latch and the report says why.

**An exact fit.** The jigs are cut to every part's real 3D shape, as KiCad's own 3D export draws it (`kicad-cli`,
KiCad 8 or later; STEP and VRML models alike, with each model's offset and rotation). A hold pocket's floor is its
part's own top surface, grown sideways by `jig.hold_clearance_mm` (0.15 mm), so **every hand-soldered part touches
its pocket at the moment the board's face lands on the support**, within the 0.01 mm height step, and before that
nothing touches anything: no part, lead or overhanging connector reaches into either jig, the bare board clears the
stops, rim and posts, and the two jigs clear each other. Sideways every part is held on all four sides: it can slide
at least the clearance and less than the clearance plus one cell of the jig's grid (`jig.resolution_mm`, 0.25 mm:
0.15 to 0.4 mm of play; 0.1 mm makes it 0.15 to 0.25 mm, with larger files). Where two parts stand closer together
than a jig wall needs, each holds the other on that side (the check names them). Every export checks all of this against
the 3D shapes with its own exact method, including how far each part slides each way (`fit` in `*-jig.json`, and
the guide), and says which parts it could only estimate (no 3D model: a box from the courtyard and height). `jig-fit-check/` has the board and each jig in its working position, in
KiCad's 3D coordinates, to open together in any STL viewer. The guide's **cut viewer** shows the same meshes:
turn the closed jigs in 3D, cut them across X, Y or Z anywhere, and click a part in the section for its gaps above
it and on either side (`outputs.cut_view`). Every hand-soldered part is coloured there by its true 3D distance to the
holding jig, beside it as well as above it.

Details:

- Print both STLs as they are (watertight, no supports). The holding jig also comes as `.scad` for OpenSCAD (the
  same shape, one labelled group of cuts per pocket).
- The STLs are made by the plugin's own mesher from the board and the parts' 3D shapes: no AI, no network, and the
  same file on every run for the same board and settings.
- Leads must fit in the wells: trim them to the length printed in the guide (10 mm by default) or raise `jig.placement_clearance_mm`.
- Leave parts out of the jigs completely (no pocket, no 3D model, no stand-in box), e.g. an enclosure drawn in the
  KiCad files: `"jig": {"ignore": ["ENC1", "*Enclosure*"]}` (references, values or footprint names, wildcards),
  `"ignore_models": ["*case*.step"]` for 3D model files, `--jig-ignore` / `--jig-ignore-models` on the command line,
  or "Leave out of the jigs" in the KiCad dialog. Footprints without pads are never in the jigs.
- **Hot parts.** A printed jig softens at 60 to 80 °C. Parts that get hot all over while they are soldered (a heavy
  ground pin, joined solidly to a plane or big, on a metal body: shielded connectors, coaxial and barrel jacks,
  TO-220 tabs, crystal cans) are found on their own (`pcbtestkit/heat.py`); their pockets in the holding jig get
  `jig.heat_insert_mm` (1.0 mm) of room all round for a heat-resistant insert (silicone sheet, PTFE, FR-4), and the
  guide says which parts and why. With the insert in place the part still touches as the board lands (the check
  allows for it). `jig.hot_parts`: `"auto"`, `"none"` or your own list.
- **Room of your own** for any part (a sleeve, tape, a finish after soldering): `"jig": {"room": {"J1": 1.5, "C*":
  0.5}}` (mm all round), `--jig-room J1=1.5`, or *Extra room...* in the KiCad dialog.
- `jig.heights` sets a part's height where its model is generic: its shape is stretched to it.
  `jig.pocket_floor: "flat"` makes every pocket one depth (its part's highest point) instead of its shape.
- Prefer the old single-jig method (parts dropped into the holding jig, PCB lowered onto them)? Set `"jig": {"workflow": "single"}`.

**Smooth walls.** Pockets for round and turned parts and a curved outline follow smooth lines rather than the
0.25 mm grid's steps (`jig.smooth`, on by default): the corners only move into the jig's material, so every part still
fits and touches its pocket exactly as the fit check says.

### Part needs and multi-material jigs

Some parts ask more of a jig than a rigid pocket: an electrolytic whose diameter varies between makers, a connector
whose shield lugs stick out, a glass diode, a part that gets hot. The toolkit **suggests a need** for each (a flexible
liner, a cushion, a heat zone, an ESD-safe skin, a keep-out, a polarity notch and more: sixteen in all, from rules
that are data) and shows the suggestions in the report, the guide and the KiCad dialog; nothing changes until you
accept one (`pcbtestkit jig needs BOARD --accept-all`, "Accept all suggestions" in the dialog, or `set_jig_needs`).

Accepted needs are built into the jig. Hot parts are found and get their heat need on their own. **Multi-material
jigs are the default** (`jig.multi_material.allow`, from 1.4.0): on a printer with a tool for each material (the
default setup has four), a hot part's pocket is a heat-resistant zone (PA-CF under a soldering iron's heat) and a
liner is a flexible body inside the pocket, pressing the part by 0.15 mm, and you get a **3MF** with every body in
place. Wherever two printed materials meet and there is room, they are **woven** into each other with woodpile beams
that every build verifies: liners, heat zones, ESD skins and the rest. Between two rigid materials the beams across a
wall can be dovetailed, wider beyond the interface than where they cross it, so they hold by their shape even
pulled straight apart; a flexible material gets straight beams and a transition at least 2 mm long, as published
tests advise. The bars along a wall are laid in the interlaced lattice's interlocked order, so a wall holds by its
shape however it falls on the grid, and each interface gets diagonal or straight beams, whichever the model scores
higher. On request (`interlock.verify`) each weave is loaded to failure, which matches published tensile tests
within about 10 %. Each
weave (how wide each material's beams are, how many layers make a group, how deep it reaches, how far its dovetails
flare) is chosen for the room measured at that interface from
design charts of a finite-element model of the weave, with the two materials' strengths and how well they bond:
strong with the bond, and still holding by its shape if the bond is weaker than rated. A zone that must stay
whole, like a heat zone, reaches out into the body and is never entered. The weaves add nothing to draw: pictures
and videos show only the faces on air. A one-tool printer gets the liners as separate prints, cast silicone with a
printed core, or sheet pads cut from 1:1 templates; with one material the pocket simply fits the largest part.
The guide's **Materials** section lists the bodies, grams, the print steps and why it holds together.

### Printers

The jigs, nests and placers are made for a printer, and a printer is described by its **parameters**, enough for
virtually any FDM printer: the build volume; the heads (how many, nozzle size and kind: brass, hardened, high-flow,
high-temperature; how hot; direct drive or bowden; how many filaments feed each one and whether they take TPU) and
how they take turns (one head, a tool changer such as INDX, IDEX, nozzles side by side); the bed, the chamber and the
enclosure; speeds; purge and wipe; supports; calibration; costs; and the materials you have for it.
`pcbtestkit printers params` lists them all.

- **Presets by brand and model** (Prusa, Bambu Lab, Creality, Elegoo, Anycubic, QIDI, Voron, Sovol, Snapmaker,
  Raise3D, UltiMaker, BCN3D, FlashForge and generic ones), each with the **add-ons** that fit it: the CORE One+ takes
  INDX with 4 or 8 tools, hardened INDX nozzles, the HT hotend or the MMU3; an X1 Carbon an AMS. Add-ons that can't
  go together are refused (INDX and the 400 C HT hotend). Values come from the makers' published specifications:
  check them against your printer.
- **Your printers**, saved once for every project (`~/.pcbtestkit/printer_catalog.json`): in KiCad *Printer >
  Printers...*, on the command line (`pcbtestkit printers add --preset bambu-x1c --addons bambu-ams --id lab-x1c`),
  imported from a file or written by an AI agent (the MCP tools `list_printers`, `get_printer_parameters`,
  `check_printer`, `add_printer`: the agent asks which printer you have, looks it up and fills in the rest).
  `pcbtestkit printers export FILE` writes them with every parameter, to share.
- **The best printer for each board** (`printer: "auto"`, the default): the toolkit rates each of your printers on
  the board's needs (does the hinged pair fit the bed in one piece, can it weave a heat-resistant zone around the hot
  parts, print flexible liners in the same job, ESD-safe zones) and picks the one that does the most, the simplest
  of equals. The guide, the jig's JSON and `pcbtestkit printers choose BOARD` say which printer, which tool prints
  which material, and why.
- **The default setup**, until you add yours: a **Prusa CORE One+ with the INDX tool changer (4 tools) and hardened
  nozzles**, with PETG, PA-CF, TPU 95A, ESD-safe PETG and PC on hand. It prints multi-material jigs without costly
  machines: PA-CF zones for hot parts, TPU liners, all in one job. Prusa's 400 C HT hotend does not fit with INDX, so
  the default reaches 300 C (PEI is out; PC, PA12 and PA-CF are in).

### Drop-in placer

For a batch, placing parts one by one is the slow step. With `slide.enabled` (`run --slide`) the toolkit prints a
**drop-in placer** for every pass: a tray with a shaped slot per part per board, a gate, and a block with a chute
per part that ends in a funnel just above its pads. Load every slot, pull the gate, and every part slides onto its
pads (or with its leads in their holes) on every board at once; with `slide.gate: "sequential"` one part of every
board per detent. Parts a slide cannot place reliably (QFN, 0402, tall or heavy parts) are listed with the reason.
The guide's "Load and drop" section has the loading map and the steps.

With `slide.tray: "magazine"` every part position gets a magazine holding a stack of that part, one per board of the
batch: put the placer on a board (two pins in its mounting holes), press the button once and the whole board's set
slides into place; move to the next board and press again. `slide.kinds` chooses the placers: `smd`, `tht` or
`both` (the default); the printed paste stencil comes with the SMD one. If a part sticks, lift the placer off the board
and push the printed clearing strip up the chute from below: the part drops out (the guide has the steps, chute by
chute). Each pocket is a little shallower than its part, so the
part above it waits on the shuttle and nothing can wedge. `run --placer-video` (or any run with `--video`) renders
`<board>-placer.mp4`: cut-aways of the placer's own printed parts showing the shuttle, the spring, the chutes and the
parts landing. With `assembly.printed_stencil` (`run --stencil`) the
toolkit also prints the paste stencil from the board's paste layer, on the same pins of the paste-print nest as the
placer, and writes the paste layer as Gerber to order a steel one.

### Parts on both sides

The board is built in passes, and each pass that needs one gets its own jig:

| Pass | What | Jig |
|---|---|---|
| 1 | Reflow the SMD side with fewer parts (`jig.smt_first`) | none |
| 2 | Reflow the other SMD side | `<board>-paste-nest-<side>.stl`: a nest that carries the first side's parts in pockets, with a frame flush with the board so the stencil lies flat (`jig.paste_nest`) |
| 3 | Hand-solder the top-side parts | `<board>-jig-placement.stl` + `<board>-jig.stl` |
| 4 | Hand-solder the bottom-side parts | `<board>-jig-bottom-placement.stl` + `<board>-jig-bottom.stl` |

- The bottom-side jigs are made from the board turned over, so they are the right way round (not mirrored). The
  placement jig of a later pass has pockets for every part already on the board; its holding jig has shallow
  reliefs for the soldered, clipped leads of the earlier pass (`jig.lead_relief_mm`).
- Order and sides: `jig.sides` (`auto` = top then bottom, or e.g. `["bottom", "top"]`; leaving a side out leaves
  its parts without a jig). Passes, parts and files are in `*-jig.json` (`passes`, `extra`) and in the guide.

## The test runner (Raspberry Pi / MCU)

Copy `production_test/runner/` to the Pi:

```bash
pip install smbus2                                   # ADS1115 / INA219 (spidev for MCP3008, pyserial for an MCU)
python3 pcbtest_runner.py check-hw                   # read every channel once
python3 pcbtest_runner.py learn --units 3            # golden units -> testplan.learned.json
python3 pcbtest_runner.py test --plan testplan.learned.json --loop
python3 pcbtest_runner.py test --simulate            # dry run without hardware
```

Describe the wiring in `hardware.json` (ADS1115, MCP3008 or an RP2040/ESP32 over serial; GPIO relay power;
INA219 current; optional short check; one power switch per site for a batch). For a batch the runner tests
the boards one after the other and records each board's site with its result. Power is always switched off at the
end, over-current at power-up aborts, and shell `command` steps and the programming command only run with
`--allow-commands`. Details: [pcbtestkit/runner/README.md](pcbtestkit/runner/README.md).

---

## Your own tester: test facilities

Not everyone tests with a Raspberry Pi. A **test facility** describes the tester the fixture plugs into, once, as a
JSON file (plus a Python driver if the runner should drive it), and every fixture PCB TestKit makes then plugs straight in:

- **Fixed connector, plate and holes:** the fixture gets your tester's interface connector at its fixed place, with
  your pin map (analog inputs, supply, CAN, USB, Ethernet, UART, I2C, RS-485), on a plate of your size with your
  mounting holes, so every fixture fits the same tester.
- **Channels and range:** the test plan uses no more channels than the tester has and sizes the dividers for its
  input range.
- **Buses:** the board's bus nets are found by name. A bus wired through the fixture gets pogo pins onto the
  connector, a bus by cable gets an operator prompt, and each one becomes a test step.
- **Runner driver:** the runner hands measuring, power switching and the bus checks to your `driver.py` (the example
  speaks SCPI over TCP), with your `hardware.json`.
- **Batches:** one connector per board of a batch.

```bash
pcbtestkit facilities template --out ~/.pcbtestkit/facilities/my-tester    # facility.json + driver.py to edit
pcbtestkit facilities validate ~/.pcbtestkit/facilities/my-tester/facility.json
pcbtestkit run my_board.kicad_pcb --facility my-tester
```

Pick it in the dialog (*Test facility*), in `pcbtestkit.json` (`"facility": "my-tester"`) or with the `set_facility`
tool. The default `raspberry-pi` facility changes nothing. The built-in `bench-tester-example` is a complete worked
example (160 x 120 mm plate, 2 x 20 IDC connector, 16 inputs, CAN/UART/I2C through the fixture, USB/Ethernet by cable).
Everything about the format: [docs/FACILITIES.md](docs/FACILITIES.md).

### Test station: several board types on one tester

In production one tester often serves several products. Describe the **station** once, by its own KiCad board, and
every board type gets a fixture that fits it: the same outline, the same mounting holes and the mating connector
in the same place, so changing products is swapping one fixture for another.

- The station's interface connector is **shared**: board *k* of a batch gets the next block of analog inputs, its
  own switched supply `VOUT<k>` and its own bus instance (`CAN2_H`, `UART2_TX`, `I2C3_SDA`, ...).
- `station plan` works out, per board type, how many boards one fixture takes (inputs, supplies, buses, the plate
  with every board's nest and clamp) and what limits it, so each batch uses as much of the connector as it can.
- `station run` makes every board type's outputs plus `station.html` (capacity, each board type's pin map, how to
  swap fixtures) and, with `--video`, a video of every fixture sliding onto the station with its boards.

```bash
python3 examples/make_station.py                                  # an example station (2 x 40 socket, 32 inputs)
pcbtestkit facilities from-pcb examples/station/test_station.kicad_pcb --out my-station.json
pcbtestkit station plan examples/station/test_station.kicad_pcb boardA/ boardB/ boardC/
pcbtestkit station run  examples/station/test_station.kicad_pcb boardA/ boardB/ --batch boardA=3 --out station_out --video
```

The connector is found by its net names (`GND`, `AIN<n>`, `VOUT<n>`, `DIO<n>`, `CAN<n>_H/L`, `UART<n>_TX/RX`,
`I2C<n>_SDA/SCL`, `RS485_<n>_A/B`); `--connector J1` picks it when the board has several.


## Test environments: 100+ boards, one to three testers

A line that makes many different boards wants as few testers as possible. `pcbtestkit environment` takes every KiCad
project you make, works out what each board needs from a tester (measurement channels, a switched supply and its
voltage, CAN, UART, I2C, RS-485, USB, Ethernet through the fixture, the programming interface, the room its fixture
site takes) and designs the test station, or two or three, that as many of them as possible fit, with the batch of
each board type as large as the station allows. Then it makes everything:

- **Each station's own KiCad board**: the plate every fixture copies, its mounting holes, its interface socket(s)
  with every analog input, supply, bus instance and GND named by net, and its electronics as parts.
- **Every board type's outputs on its station**: fixture (with a nest and clamp per board of the batch), guide,
  report, jigs, runner; optionally its explainer video.
- **A page and a video per station**: which board uses which pins, how to swap fixtures, and every fixture sliding
  onto the station with its boards.
- **`index.html` and `requirements.md`**: exactly what each station must offer (inputs and range, supplies with their
  voltages and current, each bus with the boards that use it, programmers per interface, plate, sockets), a ranking
  of the boards (priority, batch, what limits it) and every board that does not fit with the reason.

```bash
pcbtestkit environment plan  ~/kicad-projects                          # minutes: stations, which board where
pcbtestkit environment build ~/kicad-projects --out ~/test-environment # everything (add --video all for every explainer)
pcbtestkit environment init --out env-spec.json                        # the settings: plate, sockets, limits, priorities
pcbtestkit environment build ~/kicad-projects --out ~/test-environment --video all \
    --background --lid --when-done shutdown                            # overnight: lid closed, then shut down
pcbtestkit environment add ~/test-environment ~/kicad-projects/new-board   # new boards: the stations stay
pcbtestkit environment upgrade ~/test-environment --fit hv_driver --budget 1500   # what it gains and costs; --apply
```

Stations are laid out by worth and cost: one main station, or stations each made for a group of boards (a
CAN station and an Ethernet station when that pays), from rough prices you can set (`costs`). Every build documents
what limits each board (`constraints.md`) and ranks the upgrades with what they gain and cost (`upgrades.md`);
`environment upgrade` makes one so that every fixture you have still plugs in, and an AI assistant can do the same
through the MCP tools (`get_environment`, `plan_environment_upgrade`, `upgrade_environment`).

Your own environment: edit the spec (what your station may have), edit a generated station board in KiCad and build
again with `--environment <out>` (its stations are kept, new ones are only designed for what they cannot take), or
give a station of your own with `--station`. **New boards for the environment you have:** `pcbtestkit environment use
<out>` remembers it, and from then on every `pcbtestkit run` (and the KiCad dialog) makes the board's fixture and
jigs for the station that takes most of them, with the largest batch it allows safely (or a batch you set), so
nothing new is ordered for the tester. In KiCad: *Tools > External Plugins > PCB TestKit - catalog of boards* (or
*Catalog of boards...* in the PCB TestKit window) does all of it without the command line, in the background: every
board in its tree with every setting of its own (as in the one-board window), the test environment in a menu of its
own. How it decides, every setting and the reasons a board does not fit: [docs/ENVIRONMENTS.md](docs/ENVIRONMENTS.md).
`examples/make_collection.py` generates a collection of 100+ varied boards to try it on.

---

## Visual guide and explainer video

### The pages: one board, a station, a catalog

Every run writes pages you can open in any browser, offline, on a computer or a phone at the workstation. All pages
share one design: a header with the verdict and the key numbers, a row of links to the sections, cards and tables
you can sort and filter. They follow your system's light or dark theme and print cleanly. What you get depends on the
run:

| Run | Page | What is on it |
|---|---|---|
| One board (`run`, the KiCad dialog) | `<board>-guide.html` | Start here. The explainer video, renders of the board, what to fix before ordering, how to build the fixture, run a test and hand-solder with the jigs. It links `<board>-report.html`: every finding, the board map, the test scheme, the fixture and the jigs. |
| A station (`station run`) | `station.html` | The station video and render, what the station offers, a card per board type (render, boards per fixture, what it uses, what limits it, its guide, report, fixture and runner), every board type's explainer, the pin maps and how to swap fixtures. |
| A catalog (`environment build`) | `index.html` | The environment video, every station with its video and exactly what it needs, then **the whole catalog**: a card per board with its render (or its outline to scale), batch size, station, rank and a short explanation, and links to its guide, report, fixture, runner and explainer. Search and filter find a board among hundreds. Then the boards that don't fit and why, the layouts compared, what limits the boards, the upgrade options and the full ranking. |

A board's guide and report link back to their station page and catalog, so you can move between the levels.

The pages load nothing from the internet. Each one carries a strict Content-Security-Policy, and every name that comes
from a board is escaped (see [Security and privacy](#security-and-privacy)).

`<board>-guide.html` is a page for whoever builds and runs the tester, with photoreal KiCad renders of the board,
the fixture and pins, the board lowering onto them, the printed jig and the parts in their pockets.

`--video` (or the dialog checkbox) adds an MP4 whose motion shots are real 3D animation, rendered frame by frame
by PCB TestKit's own renderer on the graphics card (see *The renderer* below) or by KiCad's own renderer
(`visuals.renderer`). Only the shots a board needs are made:

| Shot | What moves |
|---|---|
| Intro | The camera circles the finished board |
| Print the paste | A steel stencil with an opening over every pad comes down on the bare board; the squeegee lowers and pushes a rolling bead of paste across it, every opening it passes fills; the stencil comes off and a brick of paste stays on every pad |
| Load and drop | The drop-in placer on the board: one press and the parts slide onto their pads |
| Assemble the board | The parts the jig does not hold drop onto their pads |
| Reflow | The parts settle as the paste melts and the joints turn bright |
| Print the two jigs | The jig pair grows layer by layer under moving print heads, printed unfolded as one hinged piece |
| Fit the parts in the placement jig | The PCB drops in top side up; the hand-soldered parts drop into their holes |
| How the board lies in the placement jig | See-through clay on the jig; the board comes down and squeezes it, lifts away, the jig goes out of view and the clay shows where the board rests and how much room is left under it |
| Fold the holding jig over | It turns about the hinge pin, slides out along its slot while it stands up and comes straight down the slot over the parts (without a hinge: it comes down from above) |
| Latch it | A close look at the latch that holds the pair shut |
| How snug every part sits | See-through clay over the parts; the see-through holding jig comes down and squeezes it, the clay taking the colour of the room left (dark blue snug, orange to red loose); both jigs go out of view and the clay is cut open to show its section |
| Turn the stack over | The whole stack lifts, turns over and lands on the holding jig |
| Unlatch and swing the placement jig away | It lifts up its slot, clear of the leads, and swings up and away on its hinge; every lead now points up |
| Solder from above | A soldering iron works along the leads and solder joints appear (sped up after the first ones) |
| Lift out the finished board | The board rises and turns over; the camera follows it |
| Build the fixture | The pogo pins drop into the fixture PCB |
| Test a board | The board (every board of a batch) slides over the fixture and presses onto the pins |
| Test the batch | The runner's batch flow: the copper of what is measured lights up on each board in turn, every board's programming nets while they are programmed, next to the runner's output |

Each frame is an ordinary `.kicad_pcb` scene where only 3D-model offsets and rotations change; the parts in the
jig use the board's own 3D models turned over with the PCB, so they line up with their holes exactly. A batch shows
every board the jigs hold. Renders use a private KiCad model cache and settings folder, so your KiCad settings and
cache stay as they are.

**The clay.** The two clay shots show how snug every part sits: see-through clay squeezed between the parts and
the holding jig (and between the board and the placement jig), coloured by the room left, then seen on its own from
above. `video.clay`: `on` (default), `auto` (only when a part sits loose or touches its jig) or `off`;
`video.clay_color` and `video.clay_transparency` set the clay's own colour and how see-through it is (also in the
KiCad dialog); `video.clay_mm` how thick it is laid on.

**The renderer.** PCB TestKit draws the pictures and the video on the graphics card itself (OpenGL through the
driver, nothing to install). KiCad exports the board and every 3D model once; each model goes to the GPU once and
stays there, so a video frame costs only drawing it, in KiCad's own camera and colours. `video.quality` and
`visuals.quality` pick how much: `basic` (key, fill and sky light), `standard` (default for the video: soft
shadows and ambient occlusion), `best` (default for pictures: smoother edges and shadows), `high` (ray traced on the
GPU: soft shadows, light bouncing between the parts, reflections on metal) and `ultra` (ray traced with four times
the samples). On an Apple M3 a 1280 x 720 picture takes 0.020 s at standard and 0.32 s ray traced, against 0.64 s and
3.1 s with KiCad drawing (CHANGELOG has the whole table). Where there is no graphics driver (a server, a virtual
machine) the processor draws instead;
`visuals.renderer` `kicad` makes KiCad draw (kicad-cli, about 0.5 s of every frame spent starting and loading the
scene, so as many frames at once as the computer has cores). `--video-fps 15` cuts the frames, `--video-stills` makes
a stills-only video in under a minute. Settings: the `video` section of `pcbtestkit.json`. `pcbtestkit doctor
renders` checks the GPU renderer too; what its driver says is in `~/.pcbtestkit/gpu-renderer.log`.

**In the background.** From the KiCad dialog the video renders in a background job after the other outputs: one
process (no window per frame), one small progress window with frames done, speed, time left and Cancel, and KiCad
stays usable. `pcbtestkit run P --video --background` does the same from the command line; the status is in
`visuals/video-job.json`. A cancelled or interrupted run goes on from the frames it kept.

Boards with hand-soldered parts on both sides get the jig shots twice: first the top side's jig set, then the
bottom side's, with the board turned over and captions that name the side.

If the MP4 cannot be made (ffmpeg missing or missing an encoder, for example), the frames are kept in
`visuals/scenes/` and the reason is shown in the dialog, the guide, the report and `<board>-video-error.txt`.
Generate again with the same settings and the frames are reused, so only the MP4 is made again. Or finish it without
PCB TestKit's dialog: `visuals/scenes/video/BUILD-VIDEO.md` (and `video-recipe.json`) list what is there and the exact
commands, every path relative to that folder, so you or an AI assistant can make the MP4 from the frames, and
`python -m pcbtestkit.video visuals/scenes/video` does it in one go (`--no-captions` needs only ffmpeg). ffmpeg
without libx264 falls back to another H.264 encoder or MPEG-4, and one without the xfade filter to plain cuts. On
Windows ffmpeg is also found in the usual install folders (winget, Chocolatey, Scoop, `C:\ffmpeg`), no console
window opens for each frame, and project folders with spaces or non-ASCII characters work.

---

## AI assistants and automation

PCB TestKit separates **decisions** from **generation**. Your model decides what needs judgement (rail
voltages and tolerances from the datasheets, supply and current limits, which nets matter, functional test steps,
part heights, which weak points to accept); PCB TestKit does everything deterministic. Decisions are small,
validated writes stored with a rationale in `pcbtestkit.json`; the model never edits the spec, the plan or KiCad
files, so it can't corrupt them.

### Pick the cheapest connection

| You use | Connect with | Standing token cost |
|---|---|---|
| **Claude Code** | The plugin: `/plugin marketplace add bartertveldt/pcbtestkit` then `/plugin install pcbtestkit@pcbtestkit` (skill + MCP `core`) | Skill description only, until used |
| **Any coding agent with a shell** (Codex, Cursor, Gemini CLI, Copilot, Aider, ...) | [`AGENTS.md`](AGENTS.md) in the repo, or tell it to run `pcbtestkit guide` | None until used (~750 tokens for the guide) |
| **Chat apps / MCP clients** (Claude Desktop, VS Code, Cursor, Windsurf, ...) | `pcbtestkit mcp --project P --profile core` ([docs/MCP.md](docs/MCP.md)) | ~3k tokens of tool definitions (`full`: ~6k) |
| **Your own agent** (any function-calling model) | `pcbtestkit tools --format openai\|anthropic\|mcp` + `pcbtestkit.agent.dispatch` | What you choose to send |

The skill ([skills/pcbtestkit/SKILL.md](skills/pcbtestkit/SKILL.md)) maps each kind of request to the shortest
command sequence; its reference pages load only when needed. `llms.txt` indexes the docs for LLM tools.

### Agent skill marketplaces

`python3 tools/build_agensi.py` builds the skill for the [Agensi](https://www.agensi.io) marketplace:
`dist/agensi/pcbtestkit-skill-<version>.zip`, `dist/agensi/LISTING.md` (title, descriptions, category, tags, price
advice and the upload checklist) and `dist/agensi/screenshots/`. Agensi serves skills through its own connector,
so the package carries no scripts: the skill checks that the `pcbtestkit` command is installed (`pip install
pcbtestkit`, so the package must be on PyPI first) and asks the user before installing it. Options that power the
computer down or keep it running with the lid closed are left out of the skill, and the build checks the package
against Agensi's limits and the patterns its security scan looks for (`--check` only checks).

### The workflow the tools steer a model through

1. `get_overview`: about 200 tokens covering board, rails, supply, readiness, coverage and open decisions.
2. `get_open_decisions`: only what needs judgement, highest priority first, each with evidence, a suggestion and ready-to-send `example_args` (e.g. "rail driven by U2 (AMS1117-3.3)" suggests 3.3 V).
3. Resolve them with `set_net_specs` (batched), `set_supply`, `set_test_options`, `set_jig_options`, `set_fixture_options`, `set_analysis_options`, `waive_finding`, `add_test_step`, `add_manual_check`.
4. `validate`: errors to fix, warnings that are advisory.
5. `generate_outputs` (or `pcbtestkit run`): file paths and a summary, never file dumps.

```bash
pcbtestkit api get_overview --project my_board.kicad_pro --compact
pcbtestkit api set_net_specs --project my_board.kicad_pro --compact \
  --args '{"updates":[{"net":"+3V3","nominal_v":3.3,"tolerance_pct":5}],"rationale":"AMS1117-3.3 datasheet"}'
```

### Guardrails that limit mistakes and token use

- **No invented names:** unknown nets and refs fail with `did_you_mean`; `SDA` resolves to `/SDA` when unique.
- **Plausibility checks:** limits are range-checked; conflicts (a 3V3 rail set to 5 V, supplies above 60 V, a `command` test step) return `CONFIRM_REQUIRED` first.
- **Effects on every write**, e.g. `{"coverage_pct": [50, 58]}`, so the model sees what its decision did without re-reading the plan.
- **`dry_run`, `undo_last` (20 steps, kept across calls) and an audit log** (who decided what and why; written to the spec as `decision_log`).
- **Compact I/O:** row arrays with `columns`, filters, `limit`/`offset`, JSON-pointer reads of large files.
- **MCP profiles and annotations:** `core`/`readonly` profiles, read-only/destructive/idempotent hints, resources, prompts with arguments, completion.

Full tool list with arguments: [docs/reference/tools.md](docs/reference/tools.md). MCP details and client
setup: [docs/MCP.md](docs/MCP.md). A reference agent loop for the Claude API: `examples/agent_claude.py`.

---

## Configuration (`pcbtestkit.json`)

Lives next to the project and holds only what differs from the defaults. The dialog, the CLI options and the AI
tools all edit it. The most used keys:

```json
{
  "fab_profile": "standard",
  "tech": {"system": "jlcpcb-2026", "class": "standard", "checks": ["ipc-2221-voltage:B2"], "context": {"finish": "ENIG"}},
  "supply": {"net": "VIN_12V", "voltage": 12, "current_limit_a": 0.3, "max_idle_current_a": 0.08},
  "nets": {"+3V3": {"nominal": 3.3, "tolerance_pct": 3}, "/SDA": {"min": 2.9, "max": 3.5}, "VBUS": {"test": false}},
  "testplan": {"probe_side": "auto", "pogo": "P75", "signals": "auto", "max_channels": 32, "adc_max_v": 3.3},
  "fixture": {"outline": "rect", "route": true},
  "batch": {"count": 4, "bed_mm": [250, 210]},
  "program": {"connector": "same", "command": ["openocd", "-f", "board.cfg", "-c", "program fw.elf verify reset exit"]},
  "stack": [{"name": "display", "refs": ["J6"], "outline": [126.5, 100, 148, 121.5], "height_mm": 14}],
  "jig": {"parts": ["J1", "J2", "C1"], "heights": {"U1": 19.5}, "sides": "auto"},
  "analysis": {"waivers": [{"id": "ASM-FIDUCIALS", "reason": "fiducials on panel rails"}]},
  "video": {"animate": true, "fps": 24}
}
```

Every key with its default: [docs/reference/config.md](docs/reference/config.md).

---

## Examples

[docs/examples/](docs/examples/README.md) has complete outputs (spec, plan, fixture, jigs, report, guide, video).
They cover four boards: the bundled sample sensor (seeded weak points), and KiCad's demos *pic_programmer* (55
hand-soldered parts), *tiny_tapeout* (a batch of four programmed at once) and *video* (a 312 mm, 4-layer PCI card).
They also include a test station for four board types, and a test environment for a catalog of 128 boards.

## Validation

Checked against KiCad 10.0.8 and the 19 demo projects that ship with it (19,069 pads, 2024-2026 file formats):

- **Parser:** every pad position and net matches KiCad's own `pcbnew` engine, including rotated and bottom-side parts; track and via counts match.
- **Fixture boards:** generated and routed in rectangular, panel (2×2, 3×1), outline and two-plate modes and run through KiCad 10.0.8's DRC: no violations and no unconnected items, including pic_programmer (51 connections) and the 312 mm video card (134 connections). The tests check every routed board again for connectivity and clearance.
- **Plugin:** tested live in KiCad 10's PCB Editor (toolbar, dialog tabs, *Generate*, DRC/ERC merge). The Plugin Manager package was checked against KiCad's schema rules and loaded under its install name in KiCad's Python.
- **Jigs:** every demo board produces a watertight mesh; heights come from the KiCad 3D library (VRML and STEP).
- **Class systems:** all 8 built-in systems pass the validator and their test vectors; spot checks of flagged items found real issues (fills running into the routed edge, copper touching NPTH holes, 0.12 mm silkscreen against JLCPCB's 0.15 mm).
- **Speed:** a full export takes 0.2-13 s per board (largest demo: 1,508 parts); measuring for the class systems 0.1-7 s; routing the fixture board 0.2 s (sample) to 4 s (pic_programmer) and 15 s (video).

## Limitations

- Connectivity comes from the board; the schematic adds fields, ratings, power nets and DNP flags.
- The analysis is heuristic: it points at risks and does not replace DRC/ERC (merged in when `kicad-cli` is found).
- The fixture router is a two-layer grid router: it keeps KiCad's default rules but does not optimise for signal
  integrity, and on a very crowded fixture it may leave a connection for you to route (listed in the warnings). Via
  probing is off by default (vias are usually tented).
- Class systems check what the design shows; plating, impedance and material appear as order notes. IPC data come from secondary sources (the standards are paywalled); check them against your copy before using them for approvals. Gaps within 0.5 µm of a limit count as meeting it.
- Voltage spacing uses the net voltages you set and straight-line clearance, not creepage along the surface.
- Programming through pogo pins works at the speeds production programmers use, but long leads and pogo contact
  resistance can limit SWD/JTAG clock rates; lower the programmer's clock if verification fails. A programming header
  that is fitted on the probed side covers its own pads: leave it unfitted in production or probe from the other side.
- A stacked board is modelled as a box (its outline and height); the fixture plate is flat, so test points on top of
  a stacked board are not probed (test that board with its own fixture).
- The video takes minutes where the GPU renderer cannot run and KiCad draws every frame. The GPU renderer is tested
  on macOS (Apple silicon); on Windows and Linux it falls back to the processor if the driver does not give it
  OpenGL 3.3. Windows is supported but has had less testing than macOS and Linux.

---

## Security and privacy

- **Private by design.** PCB TestKit runs on your computer: no accounts, no telemetry, no network connections. The
  generated pages load nothing from the internet, and the files you share contain no local paths or user names.
  [PRIVACY.md](PRIVACY.md) lists what is stored where, and what changes when you connect an AI assistant.
- **Reporting a vulnerability.** Report it privately through
  [GitHub's private reporting](https://github.com/bartertveldt/pcbtestkit/security/advisories/new), not in an issue.
  [SECURITY.md](SECURITY.md) covers response times, coordinated disclosure, the safe harbour, the scope, and how the
  project relates to the EU Cyber Resilience Act.
- **Verifiable releases.** Every release has `SHA256SUMS`, a CycloneDX SBOM and signed build provenance:
  `gh attestation verify pcbtestkit-<version>-kicad-pcm.zip --repo bartertveldt/pcbtestkit`. The KiCad package is
  reproducible, byte for byte.
- **Licences.** [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) covers the software.
  [docs/examples/LICENSES.md](docs/examples/LICENSES.md) covers the example outputs made from KiCad's demo boards,
  which keep their authors' licences.

---

## Development

```bash
python3 -m unittest discover -s tests     # about 12 minutes, no dependencies
PCBTESTKIT_FAST=1 python3 -m unittest discover -s tests   # the fast set, about 1.5 minutes
python3 tools/gen_docs.py                 # regenerate docs/reference + skill references after CLI/tool/config changes
python3 tools/build_pcm.py                # KiCad Plugin Manager zip in dist/
python3 install.py --version 10.0         # try it in your KiCad
```

Read [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md) (repository map and rules). Releases and the
KiCad / Claude Code marketplaces: [docs/PUBLISHING.md](docs/PUBLISHING.md). Changes: [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE) © 2026 Bart Ertveldt.

Most example outputs in `docs/examples/` were made from demo projects that ship with KiCad. They keep the licence of
the board they were made from and credit its authors: see [docs/examples/LICENSES.md](docs/examples/LICENSES.md).
The board designs themselves are not in this repository.
