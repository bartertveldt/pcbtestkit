# Changelog

All notable changes. Versions follow [Semantic Versioning](https://semver.org).

## 1.4.1 (2026-12-20)

Weaves sized by a finite-element model of their repeating cell, checked to failure against published interlocking tests and built diagonal where that is stronger; a real briefcase draw latch printed in place on the hinged pair.

### Woven interfaces, each the strongest that fits (E5 F5.7)
- **Every printed zone is woven into what it touches, where there is room:** liners as before, and now heat zones,
  ESD and chemical skins, sturdy rings and custom zones too (labels and see-through windows stay plain: a weave
  would show). A zone that must stay whole (a heat zone, an ESD or chemical skin) is woven **one-sided**: only its
  own material reaches out, as beams into the body around it, so no PETG enters a hot part's zone. A heat zone of
  PA-CF, which bonds poorly to PETG and was held only by its shape until now, is now locked in by beams.
- **Each weave is chosen by the mechanics** (`pcbtestkit/interlock_opt.py`): every weave the printer can make (each
  material's beam width from two nozzle widths up, 1 to 4 layers per group, 1 to 3 deep) is scored for the pair
  and the room there is, and the strongest that fits is built. A weave's strength is the weakest of five loads
  (pulled off and pushed along a floor; pulled off, pushed up and pushed along a wall), each the higher of the
  first failure with the bond intact and what the weave carries by its shape once the bond has broken, from each
  material's strength along and across its layers and how well the two bond. Two aims count, as the bond ratings
  are the roughest data: the strength with the bond, and the strength by shape alone; the weave built is never far
  behind the best in either (a weave that comes apart without its bond cannot win), and where every weave that
  fits fails one load, the next weakest decides. The weaker material gets the wider beams.
- **Dovetails across walls between rigid materials:** a beam that crosses a wall can now be narrow where it
  crosses the interface and wider by a shoulder each side beyond it, so it cannot slide back out of its slot once
  the bond breaks. The shoulder is one more axis of the search, scored by the same model (the charts have a taper
  axis), so a wall is dovetailed only where that holds more. Floors keep the woodpile. Dovetails are offered
  only between materials within 8 times of each other's stiffness: a flexible head squeezes through its neck, and
  in published tensile tests dovetails held well below an interlaced lattice (Kuipers et al., "ITIL", Additive
  Manufacturing 50, 2022). So PETG with TPU keeps straight beams. Posts with caps through the floor were tried and
  left out: in shear they held 40 to 70 % less. The guide's weave table gives each wall's shoulder.
- **Rules from published tests, where the model cannot see the effect itself:**
  - Between a stiff and a flexible material, a weave reaching at least 2 mm across goes first whenever one scores
    within 10 % of the best: interleaving PETG and TPU over 2 mm took strain far better than over 1 mm (Frenkel
    et al., Biomimetics 7:170, 2022), and longer transitions moved failure away from the interface (Saldivar et
    al., Nature Communications 14:7919, 2023). The first-failure model scores strength, not toughness.
  - The guide gives each weave against the most any interlock of the two materials can carry, each material's
    share of the section in proportion to the other's strength (ITIL, eq. 1): PETG with TPU 95A 6.7 MPa, of which
    the weaves the model picks reach 74 to 82 % with the bond, as ITIL's best lattices did (about 75 to 82 %).
  - A graded transition (each material's beams narrowing as they reach into the other) was modelled too and left
    out: it lowered the strength with the bond intact in every case, and it does not lower the strain
    concentration in a repeating cell either (a flat joint scores lowest there: what the graded joints in the
    papers gain comes from free edges and large strain, which a repeating cell does not have).
- **Walls hold by their shape at any depth:** the bars along a wall (straight beams) are now laid from the wall
  out, the other material's bar next to each body, as in the interlaced lattice of Kuipers et al. ("ITIL", 2022):
  each material's bar lies behind one of the other's. Before, they fell on a fixed grid, and where the grid put each
  body's own bar next to it that layer was a flat joint: a wall one period deep then came apart once its bond
  broke (its stiffness without the bond was a thousandth of the interlocked one's).
- **Diagonal or straight, as the model scores them** (`interlock.orientation_deg` is now `auto`): diagonal beams
  cross every wall, straight ones cross a wall in every other group and lie along it in the rest; each is scored
  with its own model of a wall (a new cell, `cell_diagonal`, the voxel staircase the printer prints) and the
  stronger is built. A number still pins the orientation.
- **Diagonal weaves are built as designed.** Where the band edge cuts a 45-degree beam, its end narrows to a
  point; the print check used to unravel the beams from there, leaving too little to pass the reach check, so
  a diagonal wall quietly fell back to straight beams. The tips are now trimmed to a printable square end
  first, and diagonal beam widths are checked by nozzle-line squares (at any angle), not along X.
- **Loaded to failure** (`pcbtestkit/interlock_nl.py`; `interlock.verify`): a weave is loaded past its first
  failure, as in a tensile test: the bead or bond face nearest its strength softens in saw-tooth steps (or the bond
  face lets go and only touches), the cell is solved again, and so on until it has come apart (a sequentially
  linear analysis, Rots and Invernizzi 2004). It gives the ultimate strength, what holds by shape alone and the
  work to pull it apart. Checked against ITIL's published cells (PLA with PP, which do not bond): 6.8 and 6.1 MPa
  against their finite-element 6.2 and 5.6 MPa and tensile tests of 6 to 7 MPa. A floor of PA-CF and PETG whose
  bond lets go first at 9.9 MPa carries up to 16.6 MPa. With `verify` on, the three best weaves of each interface
  are loaded to failure and the strongest built, and the guide gives each its first failure, ultimate strength and
  work to failure (results are kept in `~/.pcbtestkit/cache`; a wall takes about a minute, a diagonal one more).
- **The weave builder is 1.4 times as fast,** with the same weaves: a voxel's material is read a column at a time,
  the band is grown run by run, and the thin-beam and loose-piece checks work along whole lines.
- **Every weave is one the selected printer can print:** each material's beams are at least two lines of the nozzle
  of the tool that prints it (a TPU tool with a 0.6 mm nozzle gets 1.25 mm beams beside 1.0 mm PETG beams from a 0.4
  mm tool), nothing a weave leaves in any layer is narrower than one line of its nozzle (a new check: the swaps that
  would leave such a sliver are undone; on the sample jig the weaves had left slivers in about 3,000 grid cells,
  counted layer by layer), and the layer groups are whole layers of the printer's layer height (`accuracy.layer_mm`;
  `interlock.layer_mm` is now `auto`). The guide's table lists the narrowest beam each tool prints there.
- **Big meshes are checked too:** the watertight check numbers the vertices and keeps each edge as one number, so it
  needs about a fifth of the memory and checks meshes up to 2 million triangles (was 600,000; a larger one was
  reported by size only). Weaves make a jig's printed bodies larger (a batch of four sample boards: 885,000
  triangles instead of 261,000), and those are checked again.
- **The room is measured at each interface:** how deep each side reaches behind it, vertically and sideways (where
  the two actually face each other), and how wide it is across; no beam is wider than the interface (a beam
  crossing a narrower strip is too short to hold). An interface too narrow for any beam says so, with its sizes.
- **A finite-element model of the weave** (`pcbtestkit/interlock_fe.py`, standard library only): one repeating cell
  of the woodpile, 8-node box elements with incompatible modes (thin beams bend as beams), mirror planes where the
  load allows them and a whole period with periodic ends for shear (contact that only pushes is not mirrored by a
  shear), a banded direct solver, and frictionless push-only contact where the bond has broken; failure is judged on
  stresses averaged over a bead, so it does not depend on the mesh. It is checked against exact answers (a bar,
  layers in series and side by side, a cantilever within 1 %, contact that pushes but never pulls). Its results
  are design charts for every shape and stiffness ratio (`pcbtestkit/interlock_charts.py`, computed by
  `tools/interlock_charts.py`; `--check` recomputes entries).
- The guide's **Why it holds together** table lists each interface: the two materials and their bond, the weave
  (beam widths, group height, depth, one-sided or not) and what it holds against plain contact. `materials.json`
  carries the same, with the room there was and the rank of the weave built.
- Materials have an `interlayer_ratio` (strength across the layers over the strength along them; typical values
  for every printed material in the library).
- `jig.multi_material.interlock`: `beam_width_mm`, `beam_layers` and `depth_cells` are `auto` (chosen per
  interface); a number pins it. The layer groups line up with the floor between the two materials.
- **Weaves cost nothing to draw:** the pictures and videos of a multi-material jig draw each body's faces on air
  only (`Layered.mesh(..., outer=True)`); where two bodies touch, inside the jig, nothing can be seen, so the
  weaves add no triangles. On the sample jig: 79,000 triangles instead of 407,000, the same surface, the sample's
  run with videos 7 % faster; and the see-through shots no longer show the weaves inside as a white lattice.
  Frames cut open at a print height still draw the bodies closed. The STL and 3MF files keep every body closed,
  as slicers need.
- Fixed: diagonal beams were narrower than one beam width across the beam (by the square root of two).

- **Pictures and videos draw the jigs unwoven.** A weave lies inside the jig, so a picture shows nothing of it; the
  renderers now take the jig as it is before the weaves (the outer faces were already the same). A video frame cut
  at a print height has 30 times fewer faces (the sample's solder jig: 11,846 instead of 371,440) and is built five
  times faster.

These are first-failure estimates from typical material data, made to compare weaves and material pairs; the
interlock pull coupon (`pcbtestkit jig coupons --kinds interlock`) is how a printer calibrates them.

### A briefcase latch printed in place

The hinged pair's briefcase latch is now a real draw latch, like a flight case's, printed in place on the two jigs
(it was a loose lever over a keeper block). The lever and the bail stand on the jig whose wall is taller at the
latch, and the catch is a notch at the other jig's far face. Close the lever and the bail pulls the pair together;
past the dead centre it stays shut.

- The bail is the spring. Its crossbar is a beam between two thin arms, worked out for the rigid material and
  `jig.latch_force_n`. The sample board's PETG latch clamps 15 N, 10 to 20 N within a 0.25 mm print tolerance. Held
  closed, its strain is 1.32 % (1.43 % allowed); passing the dead centre it is 1.90 % (2.02 % allowed).
- The arms bend across the printed layers, so they are held to the material's interlayer share of that limit.
- It takes 2.3 N at the lever's lip to open the latch. PLA, ABS, ASA and PC latches are worked out the same way.
  PA-CF is too weak across its layers for the bail's arms, so a PA-CF pair gets the snap latch and says why.
- The lever's swing is checked against both walls, the knuckle and the catch. Every part is printed the gap apart
  from the others.
- Every face that points down stands on the bed, slopes at 45 degrees or steeper, or is a bridge. The catch's lip
  stands on its jig's bed, so it needs no support.
- Where the walls are too low (the lever needs about 21 mm, the catch 8 mm), the edge is too short or the unfolded
  pair would no longer fit the bed, the pair gets a snap latch with a note saying why.
- As printed, the bail stands about 8 mm above its jig, as it reaches over the other jig when closed: the
  one-piece print is that much taller. The plan says by how much.
- The `latch-lever` STL is gone.

## 1.4.0 (2026-12-18)

Your printers, described by every parameter that matters, with presets by brand and model; the best of them chosen
for each board; multi-material jigs by default. The KiCad windows reorganised into menus and sub-menus, the one-piece
jig pair as a real door hinge, and "PCB TestKit" on the closed pair's sides. Pictures and videos drawn on the
graphics card by PCB TestKit's own renderer, 10 to 40 times faster than KiCad, and how long the renders will take. It
includes every fix of 1.3.3.

### A native GPU renderer, ray traced at the top (R4)
- **PCB TestKit's own renderer now draws on the graphics card:** every picture and video frame is drawn through
  OpenGL (no package, no download: the toolkit talks to the driver itself) from meshes KiCad exports once. Every model
  is uploaded to the GPU once and stays there for the frames that follow, so a frame costs only drawing it. The camera
  is KiCad's, so a picture is framed exactly as KiCad frames it. Against KiCad on an Apple M3 (1280 x 720, the same
  four views of the sample board, a whole picture with the board loaded: the scene read, drawn and written):

  | Quality | PCB TestKit on the GPU | KiCad | Faster |
  |---|---|---|---|
  | draft | 0.013 s | 0.56 s | 43x |
  | standard | 0.020 s | 0.64 s | 32x |
  | best | 0.027 s | 0.79 s | 29x |
  | ray traced | 0.32 s | 3.14 s | 10x |
  | ultra | 1.2 s | - | - |

  The sample board's whole run with its explainer video takes 76 s instead of 12.5 minutes with KiCad drawing.
- **The qualities, each a step up:** draft (KiCad's lights, no shadows, 4x multisampling); standard (adds shadows
  from shadow maps and ambient occlusion); best (adds twice the resolution, 16 samples a pixel); ray traced (every
  pixel sampled 32 times: the key light's shadow, ambient occlusion and a bounce of light between the parts traced
  against the real geometry, sharp reflections on glossy surfaces, through a two-level bounding volume hierarchy
  built once per model); and the new **ultra** (ray traced with 128 samples). KiCad draws ultra as its ray traced.
- **Colours as KiCad's:** KiCad's board colours are sRGB and its STEP models' are linear light; both are worked in
  linear light and tone-mapped over KiCad's own background. The solder mask is a deep green with the copper under it
  just visible, as in KiCad's ray tracer, so the traces show under it as they do in KiCad; the laminate's edge is
  brown; pins and leads are metal, plastics are satin. Ray traced pictures cast the board's shadow on the floor under
  it, as KiCad's ray tracer does.
- **Lit as KiCad lights a board, shadows as deep as KiCad's:** four equal lights 61 degrees high over the board's
  corners, fixed to the board (under it for a view from below), a top light and a light from the camera, as KiCad's
  3D viewer has them. Each corner light casts its own crisp shadow, so every part casts four, in an X, and some of it
  always falls toward the camera, whichever side the part is seen from. Like KiCad, a shadow takes its light's share
  of the colour as it is shown: about 0.15 of the board's for one light, as measured on KiCad's pictures of the same
  board and of a test block (the shadows as long, the board's green the same). White capacitor tops, the parts' own
  colours; plated metal is matte and bright, reflecting a bright studio, while plastics keep their own colour. The
  solder paste is drawn on every pad that has it (light grey, its paste margin as set), as KiCad's 3D view does;
  KiCad's 3D export leaves it out.
- **No grain:** ray traced plated tabs, pins and pads are smooth and light grey, as KiCad draws them (each pixel once
  reflected a few random rays, each the dark board or the bright studio). The soft edges of the shadow-map shadows
  are taken on the surface itself, so a board tilted to a light never shades itself (it darkened the open board in
  the ray traced presets by a sixth).
- **Safe, on Windows, macOS and Linux:** OpenGL is reached through each system's own way (WGL, CGL, EGL); the
  renderer runs in processes of its own (about one per core, so a video's frames are drawn side by side); a driver
  that fails stops only that process and the picture is drawn on the processor instead. A ray traced picture is
  traced in short GPU jobs on a slow GPU, so Windows never resets the driver for taking too long. Without a graphics
  driver (a server, a virtual machine, Remote Desktop, `PCBTESTKIT_NO_GPU=1`) or with only a software OpenGL, the
  processor's renderer draws, as before. Automatic now chooses the GPU renderer where there is one, then KiCad. KiCad
  still draws the side views. What the renderer's processes and the driver say is in
  `~/.pcbtestkit/gpu-renderer.log`.
- **A video's frames share their work:** neighbouring frames are mostly the same, so what one frame shares with the
  frames before is not made again: a scene board's blocks are parsed once, the models are found, exported and read
  once, each model is prepared for the GPU once and shared between the renderer's processes, the clay and the jigs
  being printed are written from what is kept. The titles and captions are drawn by several processes side by side,
  and the pictures are written in a tenth of the time. The sample board's video frames: 77 a second.
- **The KiCad package tested as a Windows user installs it:** on every change, CI builds the package, installs it where
  KiCad's Plugin and Content Manager puts it and runs it with KiCad 10's own Python from there, nothing of the
  source on its path: both toolbar buttons register with their icons, every page of both windows opens, and
  Generate makes the pictures on the GPU (KiCad's Python starting the renderer's processes) and the explainer video
  in its background job. `tools/pcm_install.py` installs a package zip as KiCad does; `tools/ui_smoke.py
  --plugin-dir` tests an installed copy.

### Rendering: meshes exported once, the engine you choose (R2, R3, R3.1)
- **Meshes exported once (R2):** where PCB TestKit's own renderer draws, KiCad exports the board alone once and every
  part's 3D model once, on its own (cached by the file and KiCad's version); every picture and video frame places
  those meshes, so KiCad no longer runs for every frame. A model KiCad cannot export on its own still works: the
  whole scene is exported then, as before. kicad-cli's version is asked once per run.
- **The engine you choose (R3):** *Pictures and video* starts with the render engine: automatic, KiCad or PCB
  TestKit's own. Choosing one checks at once whether this computer has it. The engine you choose is saved as your
  default for every board whose engine is automatic (the station video too). The qualities are named draft,
  standard, best and ray traced.
- **How long it will take (R3.1):** the page shows how long the pictures and the videos you chose will take with the
  engine and qualities chosen. Every run measures this computer's speed per engine and quality and every board's
  number of frames (`~/.pcbtestkit/render_times.json`); until then the estimate is a first guess and says so.

### Cuts through the closed jigs (V1.1)
- **True sections, measured:** the guide's *How snug every part sits* shows up to three cuts through the closed
  holding jig, the parts and the board, true to scale: through the part with the least room, then across the most
  parts. Under every cut, each part's smallest gap in it: above the part, and beside it on the left and the right at
  any height (to the pocket wall, from the part's true outline, not the grid's). The numbers are in `jig-fit.json`
  (`snug.sections`).

### Cut it yourself: the jigs in 3D in the guide (V1.6)
- **A cut viewer in the guide:** under *How snug every part sits*, the board, its parts and both jigs, closed as they
  are when you solder, from the same meshes as the STLs. Turn them in 3D (drag, wheel to zoom), choose the cut
  across X, Y or Z with a slider or a number (x and y as in KiCad's PCB editor, heights from the board face the parts
  sit on), look from the other side, cut the 3D view open or see the jigs through. Beside it the section at that
  line, true to scale: the jigs hatched, the board, the parts named, and in magenta where a part and a jig overlap.
  Click a part for its gaps to the holding jig in that cut, above it and on its left and right, drawn as dimensions;
  Shift-drag measures anything. It opens through the part with the least room.
- **Works offline, in the page:** the meshes are in the guide itself (`outputs.cut_view`, on by default; it makes
  the guide about 0.75 MB larger for a small board, more with more hand-soldered parts) and in
  `<board>-cut-view.json`. Its script is allowed by its hash, like the table
  script; without WebGL the section still works.
- **The fit-check STLs now have the smooth walls:** `jig-fit-check/` holds the jigs as they are printed (`jig.smooth`),
  not on the 0.25 mm grid.

### Every part coloured by its true 3D distance to the jig (V1.2)
- **Above and beside it:** every hand-soldered part's surface is measured against the holding jig in 3D, at every
  point (its faces split to 1 mm where they are near the jig): the exact distance to the jig's columns, upwards and
  sideways, so a part that comes close to its pocket wall on one side, at any height, shows there. The clay could
  only show the gap above.
- **In the cut viewer:** the parts are coloured in the fit bands (dark blue snug .. red very loose), magenta where
  a part reaches into the jig, grey stripes for room left on purpose (a heat insert, room you asked for); the
  leads under the board stay plain. Clicking a part also says where it comes nearest the jig anywhere on it, and
  the nearest beside it.
- **In the guide's table and `jig-fit.json`:** a column *Beside it, 3D*, the nearest the jig comes to the part
  where it is a wall, not the ceiling it rests on; every part's nearest point (`distance`, as x and y in the PCB
  editor and the height above the board).
- **The parts that fit worst, as pictures:** under the guide's table, up to five parts in 3D, each coloured on its
  own surface, the pocket see-through over it: into the jig first, then tight, loose (the loosest first) and snug
  (the least room beside it first). `<board>-fit-3d-<ref>.png`; room left on purpose is not a misfit.
- **A cut fixed (V1.1):** where a pocket's ceiling was level with a part's top, the cuts took its edge for a wall
  and showed too little room beside flat-topped parts (stand-in boxes, mostly).

### The fit judged against your printer (V1.4)
- **Side play against the printer that prints the jig:** how much room a part has beside it in its pocket is now
  judged against that printer's accuracy for walls in the jig's material: tight (a wall that lands that far in stops
  the part going in: "may bind on this printer"), snug, close, loose. The accuracy is the printer's own
  (`accuracy.xy_mm`, `accuracy.z_mm`, `accuracy.layer_mm`, new printer parameters) or worked out from its motion
  system and nozzle; the material's shrink comes from the material (`shrink_pct`) or its family.
- **The chance to bind and to rattle:** every part gets both, from 200 prints with the printer's errors (seeded: the
  same numbers every run), in the guide's table and in `jig-fit.json`. The gap above the parts keeps the 1.3 bands:
  the holding jig is meant to rest on them. `jig.fit_bands` "fixed" judges as in 1.3.

### Printers (P1-P7)
- **A printer described by its parameters (P1):** the build volume; the heads (how many, nozzle size and kind:
  brass, stainless, hardened, ruby, tungsten carbide, high-flow, high-temperature; how hot; direct or bowden; how many
  filaments feed each head and how many of those take TPU; the flow) and how they take turns (one head, a tool
  changer, IDEX, nozzles side by side, a filament switcher); bed, chamber, enclosure; speeds and accelerations; purge
  and wipe; supports; calibration; costs; the materials you have. `pcbtestkit printers params` lists every parameter
  with its unit, range and what it does. The 1.3 profiles and their flat settings (`tools`, `hardened`, ...) still
  read.
- **Presets by brand and model, with add-ons (P2):** Prusa, Bambu Lab, Creality, Elegoo, Anycubic, QIDI, Voron,
  Sovol, Snapmaker, Raise3D, UltiMaker, BCN3D, FlashForge and generic printers (57 records), from the makers'
  published specifications. Add-ons fit some models only and some can't go together: the CORE One+ takes INDX with 4
  or 8 tools, hardened INDX nozzles, the MMU3, the 400 C HT hotend (not with INDX); an X1 Carbon an AMS; an H2D an
  AMS 2 Pro. `pcbtestkit printers presets [brand]`, `printers show --preset ... --addons ...`.
- **Your printers (P3),** saved once for every project (`~/.pcbtestkit/printer_catalog.json`): `pcbtestkit printers
  add --preset bambu-x1c --addons bambu-ams --id lab-x1c --param chamber.max_c=45`, `printers catalog`, `remove`,
  `default`, `import FILE` and `export FILE` (every parameter, to share). A preset-based printer keeps only what you
  changed, so a preset fixed later reaches it. Calibration from the coupons (`printers calibrate`) is kept with your
  printer.
- **The best printer for each board (P4):** `printer` defaults to `auto`: each of your printers is rated on what the
  board's jigs ask (the hinged pair on the bed in one piece, a heat-resistant zone around every hot part, flexible
  liners in the same job, ESD-safe zones) and the one that does the most is used, the simplest of equals. The guide
  has a *Printer* section, the jig's JSON a `printer` entry with which printer, which tool prints which material and
  why; `pcbtestkit printers choose BOARD`.
- **Multi-material jigs by default (P5):** `jig.multi_material.allow` is on, and the default setup (until you add
  your printers) is a **Prusa CORE One+ with INDX (4 tools) and hardened nozzles** with PETG, PA-CF, TPU 95A,
  ESD-safe PETG and PC: hot parts get a PA-CF zone woven into the jig, flexible liners print in the same job. Prusa's
  400 C HT hotend does not fit with INDX, so the default reaches 300 C. A printer with one material gets the 1.3
  behaviour (inserts, separate liners).
- **The hinged pair stays one print with several materials:** `<board>-jig-hinged.3mf` has a body per material
  (`<board>-jig-hinged-<material>.stl` each), the heat zone moved and folded with its jig.
- **Printers through MCP (P6):** `list_printers` (brands, models, add-ons, the default setup), `get_printer_parameters`
  (every parameter of a preset), `check_printer`, `add_printer` (dry run first), `remove_printer`, `choose_printer`;
  `set_printer` takes `auto` and `addons`. An agent asks which printer you have, looks it up and fills in the rest.
- **The Printers window (P7):** *Printer > Printers...* in KiCad: your printers on the left (Add, Copy, Remove, Make
  default, Import..., Export...); on the right the one picked: brand and model, its add-ons (a clash is shown), the
  materials on hand, what it can print and, under *Advanced parameters*, every parameter with the heads in a table.
  The board's *Printer* page picks auto or one of your printers and says what it does for this board and why.

### Smooth jig surfaces (S1)
- **Walls that run at an angle or round follow smooth lines** instead of the 0.25 mm grid's steps: pockets for round
  and turned parts, the outline, vents. The grid's corners on a staircase move sideways (at most 0.11 mm) onto the line
  through its outer corners; the mesh keeps its faces, so it stays watertight and about the same size (the sample's
  holding jig: 89,714 triangles against 89,834). Long straight walls stay straight.
- **The fit check keeps its guarantees:** a corner only moves into the jig's material, never into a pocket, so a part
  that clears the grid clears the smooth jig; every pocket's own cells, the posts, the stops, the registration and the
  engraving keep their exact shape; and the check is run again on the lowest surface the smoothing can leave, so every
  hand-soldered part still touches its pocket (`fit.smooth` in the jig's JSON). Multi-material bodies, the hinged pair,
  batch jigs and the video's meshes use the same smooth walls. `jig.smooth: false` gives the grid's steps back.

### The KiCad windows: menus and sub-menus for every setting (U2)
- **One board:** a tree of menus on the left, the page on the right, each page with what it is for: Overview (the
  output folder, what is made, one line per area with every choice and *Change...* to go there), Board checks >
  Weak points, Test plan > Power and rails, Programming, Stacked boards, Fixture, **Test environment** (its own menu
  now), Solder jigs > Jig pair and hinge, Materials and heat, Drop-in placer, Assembly (SMD), Printer, Pictures and
  video (the renderer: KiCad or PCB TestKit's own, newly in the window), Datasheets, **Costs and timing** (new), AI
  assistant. The window opens large (and no larger than the screen) and every page scrolls.
- **Simple first, the rest under *Advanced settings*:** every page shows the few choices most people make, each with
  a line saying what it does; a choice says what the option picked does (*Probe from: both* - "two fixture plates
  with the board between them ..."). Everything else of that area is folded away under the page's own *Advanced
  settings*, in sections (*Pass and fail*, *Where the pins touch*, *Hinge*, *Latch*, *Pockets*, ...).
- **Every setting explained:** the 198 settings that used to be a list of raw names (`jig.hinge_knuckle_gap_mm`,
  `testplan.min_probe_spacing_mm`, ...) each have a plain name, the right control (a list of choices in words, a tick
  box, a number), what it does, its default and, for numbers, the range it accepts; a number out of range is not saved
  and the window says which. Only values you change are written. The few internal and unused settings are left out of
  the window (`pcbtestkit/setting_texts.py`; a test fails when a new setting has no explanation).
- **The catalog of boards** (was *Many boards...* / *test environment for many boards*): the same tree. Catalog >
  Boards: every board is a node of its own with every setting of the one-board window (opened when you first go to
  it, saved in that board's `pcbtestkit.json` only when you changed something), Outputs, Long runs; Test environment >
  Station design, Upgrades.
- **Fits a small screen:** no page needs sideways scrolling in a window on a 1024 x 768 screen, folded or open: the
  explanations wrap to the window's width (again when it is resized or a section opens), wide choices and paths are
  capped, the rail and stacked-board tables and the part list scroll inside themselves, rows of buttons wrap.
- Both windows build a board's pages from one module (`plugin/board_settings.py`), so they cannot drift apart.
- Fixed: the fixture's *Nest and clamp* choice was saved from the solder jig's *Paste-print nest* control (the two
  shared a name), so it never took effect.
- Tested: `tools/ui_smoke.py` opens both windows with KiCad's own Python, shows and pictures every page, presses
  Generate and checks what is saved (the same as before for an untouched board, nothing written for a board left as it
  was) and that every page fits the window's width. CI runs it with KiCad 10 on Windows (a 1024 x 768 screen) and
  keeps the pictures; a structure test runs everywhere.

### A door hinge, printed in one piece
- **Snug knuckles on one printed pin**: every knuckle is the same round barrel on one axis, the placement jig's
  knuckles carry the pin (printed with them, one solid), the hinge leaf's knuckles turn on it with 0.3 mm all round and
  0.3 mm between the knuckles (`jig.hinge_gap_mm`, 0.3; `jig.hinge_printed_pin_mm`, 4). No slot in the knuckles any
  more, so they no longer stand tall.
- **A slide instead of a slot**: the leaf joins the holding jig through a dovetail tongue in the groove of a rail block,
  closed at both ends, printed standing (no overhang). The holding jig still comes straight down over tall parts and
  the placement jig still lifts straight off the soldered leads after the flip (`jig.hinge_max_slot_mm`, 16), but the
  hinge itself has no play, cannot come apart, and nothing of it is taller than the holding jig: the sample's one-piece
  print is 25.4 mm high (1.3.2: 34.9 mm), its holding jig's own height.
- **Nothing fuses on the bed**: where hinge parts that move against each other stand side by side on the bed, their
  first 0.6 mm stand 0.7 mm apart, so the squashed first layer (elephant's foot) cannot join them. Holes are drawn round
  their circles, so 0.3 mm is the least clearance anywhere.
- Tests turn every knuckle, the leaf and the slide through the whole fold against the other jig, run the slide over its
  travel, check that it stops at both ends and cannot pull out sideways, and that the first layers stay apart.
- **The door hinge in the video**: the leaf with its tongue is a piece of its own and the rail blocks ride on the
  holding jig. While the holding jig folds over, the leaf turns with it round the pin and the jig slides along it; after
  the flip the leaf lifts with the pin in its rail and stays upright while the placement jig swings away (before, the
  video showed the placement jig's knuckles only).

### PCB TestKit on the closed pair
- "PCB TestKit" along every free side of the hinged pair where the two jigs meet, split between them: the top half of
  the letters on the holding jig, the bottom half on the placement jig, so it reads whole when the pair is closed
  (`jig.badge_sides`). Up to 5 mm letters, 0.3 mm proud, added after the jigs are made (they never change a jig); never
  on the hinge side; "PCB" and "TestKit" either side of a latch or a finger notch where the whole name does not fit.
- The raised badge of 1.3.2 is gone. The board's label on top (name, revision, role) is off by default
  (`jig.engrave_label`), the pin-1 and polarity marks by the pockets stay, and every engraving is 0.3 mm deep
  (`jig.engrave_mm`). Small "PCB TestKit" lettering all over the bottom can be switched on (`jig.badge`).
- Labels and lettering use one vector font instead of the 5 x 7 pixel font.

### Fixed
- **No green plate under the turning jigs.** In the video's "Turn the stack over" a thin green bench plate, meant to
  stay hidden under the jig on it, showed once the stack was lifted to turn over (with either renderer). That shot
  now has no plate.

## 1.3.3 (2026-12-17)

Fixes to the explainer video: the hinged jigs no longer pass through each other, the parts sit where they belong
in every picture, the paste print is shown the way it is done and the fit is shown with clay again.

### The hinged jigs in the video
- **The jigs went through each other.** After the stack was turned over, the placement jig swung *down*, through the
  holding jig, instead of up and away from it. While the holding jig folded over, it turned about a point above the
  hinge pin, which the pin and the slot cannot do, and went up to 4 mm into the placement jig near the end. It now
  turns about the pin, slides out along its slot while it stands up and comes straight down the slot over the parts;
  after the flip the placement jig lifts up its slot and swings up and away. A test follows both jigs through every
  step of both motions and checks that neither goes into the other.
- The fold check that decides how long the slot is used the same wrong motion; it now checks the real one.

### Parts in their places
- **Parts were missing or in the wrong place** in the pictures the built-in renderer draws (the pictures KiCad does
  not draw, for example on a locked or sleeping computer): only the parts of the first few footprints appeared, and
  the parts in the jigs were left out. The renderer read KiCad's 3D export without its placements (nested
  `Transform`s) and without the models it uses again by name (`DEF`/`USE`); it now follows KiCad's whole scene.

### The paste print
- The `paste` shot shows the print as it is done: a steel stencil in its frame, with an opening over every pad, comes
  down on the bare board; the squeegee lowers and pushes a rolling bead of paste across it; every opening it passes
  fills; the squeegee lifts, the stencil comes off and a brick of paste stays on every pad, seen close up.

### How snug every part sits: see-through clay
- The clay shots show **see-through clay** instead of the thin fit foil. Clay (`video.clay_mm`, 2 mm) is laid over
  the board and its parts in the placement jig; the see-through holding jig comes down and squeezes it. Wherever the
  jig reaches the clay, it is pressed down to the room left above the part and takes that room's colour (dark blue
  snug, orange to red loose; colour-blind safe), strong over a part and fainter over the bare board. Then both jigs
  go out of view and the formed clay stays on the board, the parts seen through it; it is cut open to show its
  section (thin over a part that sits snug, thick over one that is loose), closes again, the board and its parts
  drop away and the camera turns to look down on the clay alone: an overview of the whole fit. In the second shot
  the board squeezes clay on the placement jig, lifts away, and the camera looks down on that clay too.
- **The clay's colour is yours to choose:** `video.clay_color` (`#RRGGBB`, a soft lilac by default) is the clay's own
  colour where no jig has pressed it, and `video.clay_transparency` (0 solid to 0.9 nearly clear, 0.45 by default)
  how see-through it is; the pressed clay follows it. Both are in the KiCad dialog next to the video quality (a colour
  picker and a slider).
- The clay shots are in every video (`video.clay`: `on` by default; `auto` shows them only when a part sits loose or
  touches its jig, `off` leaves them out). `video.foil_mm` is gone.

### Public documents
- The plans for coming versions are no longer published with the code.

## 1.3.2 (2026-12-12)

The fixes from using 1.3.1 on Windows, and the jigs as one hinged piece.

### Pictures that never go missing (R1)
- **PCB TestKit's own renderer** (`pcbtestkit/meshrender.py`, standard library only): a scene drawn from its meshes
  without KiCad's 3D viewer. KiCad still exports the board and its parts once (`kicad-cli pcb export glb`, which needs
  no display), the toolkit's own meshes (jigs, placers, nests) are read from their own files, and KiCad's camera is
  reproduced from measurements (top and bottom views, the tilt and turn, zoom, pan, pivot, perspective), so a picture
  is framed the same whichever renderer draws it: every marker of the calibration scenes lands within about a pixel
  of KiCad's. A 1600 x 1000 picture of a jig on its board takes 1 to 4 s, 1.3 to 1.8 times as long as KiCad (it is
  there so no picture goes missing).
- **Where KiCad does not draw the toolkit's 3D models** (a computer that is locked, asleep or closed, a folder KiCad
  cannot open), the jig, placer and step pictures were left out ("jig still not visible ... the picture is left
  out"), and the placer video showed no slides. A run now checks first whether KiCad draws them on this computer (a
  small test render) and every picture that should show a jig or a placer; the ones KiCad did not draw are drawn by
  the built-in renderer, the video frames too. `visuals.renderer`: `auto` (the default), `kicad`, `builtin`
  (`run --renderer`); `visuals/render.log` says which renderer drew which picture and what the check found.
- **The jig with its parts** (`jig_exploded`: the PCB above the jig, `jig_assembled`: seated) was drawn only for a
  board with a drop-in placer since 1.3.0 (its scene sat in the placers' loop): every other board's guide had no
  such pictures, and a board with two placers drew them twice. Every board gets them again, once.

### The hinged pair by default, printed in one piece (H1)
- The placement and holding jig are **one folding piece by default**: fold the holding jig over, latch (a snap under
  60 mm, else a briefcase latch), turn the stack over, unlatch and swing the placement jig open. When the two jigs
  cannot be one matched pair the jig notes say why they stay two pieces; `jig.hinge: none` gives the two separate
  jigs of 1.3.1. A **Jig pair** and a **Latch** choice in the KiCad dialog's Solder jig tab, `run --hinge`, `--latch`.
- **One print, a hinge that cannot come apart** (`jig.hinge: print_in_place`, the default): both jigs and the hinge
  are one STL, `<board>-jig-hinged.stl`, printed lying unfolded. The knuckles come off the printer already
  interlocked around a 5 mm pin printed with the placement jig's knuckles (`jig.hinge_printed_pin_mm`), with
  `jig.hinge_gap_mm` (0.4 mm) around it and between the knuckles: no pin to fit, nothing to lose. The printer beds,
  the datasheets and the guide use the one piece; the two jigs' own STLs stay for the pictures and the fit check.
  When the unfolded pair does not fit the printer bed (`batch.bed_mm`) on any edge, or the jig is printed in several
  materials, the jigs are printed apart on a pin (`jig.hinge: pin`) and the notes say why.
- **Knuckles that hold**: every knuckle is a round barrel with a 45-degree underside and a hole with a 45-degree
  roof (no supports), joined to its own jig by a web that reaches 1 mm into it. Before, the knuckles stood 0.35 mm
  off the jig's face and would have printed loose. The axis lies far enough out that no knuckle reaches the other jig
  while the pair folds (a test turns every knuckle through the whole fold).
- **Long leads no longer mean hooks**: when the soldered leads stand into the placement jig after the flip, the
  hinge gets a closed slot as long as they need (up to `jig.hinge_max_slot_mm`, 12 mm, and what the stack holds), so
  the placement jig lifts straight off them and the pair still cannot come apart. `lift_off` (open hooks the jigs
  could slide off, and whose mesh was not closed) is gone and means a slotted hinge.

### The PCB TestKit badge on the jigs
- "PCB TestKit" in raised letters inside a rounded frame on the outer walls of the holding and placement jigs
  (`jig.badge`, on by default): the largest letters that fit each wall, on one line or two, 0.6 mm proud (without
  the frame on a wall too low or short for it), never on the hinge side or over a latch. The engraved label on top
  (board, revision, role) stays. (Replaced in 1.4.0.)

### The KiCad dialogs scroll (U1)
- Every tab of the board dialog, and the dialog for many boards, scrolls when its settings are taller (or wider)
  than the window, so every setting can be reached on a small screen.

### Tested on Windows (W1)
- The CI's Windows job (KiCad 10) is now a gate, not a hint: it makes the sample with its placers and both videos,
  checks that every jig and placer picture shows its jig, and runs it again with KiCad made to leave the toolkit's
  meshes out, so the built-in renderer has to draw every one of them and the placer video. The Windows and Linux test
  jobs no longer pass when a test fails.

## 1.3.1 (2026-12-11)

### Fixed
- **Background jobs start on Windows with KiCad 10.** The video job and the test-environment job (and their power
  watcher, and the video's captions) started KiCad's own Python with `-m pcbtestkit...` and the plugin folder on
  `PYTHONPATH`; KiCad 10's `python.exe` on Windows did not find the package that way, so the job stopped at once
  (`video-job.log`: "No module named 'pcbtestkit'"). They now start it with a one-line bootstrap that puts the
  plugin folder on Python's path itself (`pcbtestkit/launch.py`), which works whether or not a Python reads
  `PYTHONPATH`. `pcbtestkit doctor renders` checks exactly this with KiCad's Python ("KiCad's Python runs PCB TestKit
  (background jobs)"), and a test reproduces the error in a Python that ignores `PYTHONPATH`.

## 1.3.0 (2026-12-11)

It includes the 1.2.1 fixes below (1.2.1 was never released on its own).

**Highlights**
- **The best test environment for a new board** (E1): every environment you built is remembered; a new board is
  matched against all of them, mainly for the biggest useful batch, and can pick one automatically.
- **Jigs that fit better and stay put**: one outline for the placement and holding jig that slot together (E2), a
  hinged pair with a briefcase latch (E4), hot parts with every heat parameter (F5.13), and **multi-material jigs**
  with 16 kinds of part needs and verified woodpile interlocks (E5, F5.14), with a 3MF and fallbacks for any printer.
- **See how snug every part sits** (E3): a see-through fit foil in the video that takes each part's fit colour, and
  the same numbers in the guide, the report and the JSON.
- **What it costs, and downgrading to a budget** (E6): every jig, fixture, station and catalog priced as a range.
- **Fixture routing** (E7): a GND plane, rip-up and reroute, pins assigned by position, one board routed and copied.
- **Test environments described by their connections** (E8): I/O, CAN, Ethernet and every other bus, plates, holes.
- **An SMD phase** (E9): paste, place, reflow and inspection, with a **printed paste stencil** from KiCad's paste layer.
- **The drop-in placer** (E10): a batch tray with one pull, a **magazine placer with a push button** (one press per
  board), chosen per pass (SMD and/or THT), a printed clearing strip for a stuck part, and a **video of how it works**
  rendered from its own printed parts.
- **A datasheet for every output** (A9): every printed part, stencil, bed and KiCad board, the fixture in depth, and a
  manifest of every file; **as PDF in your own style** (your page, fonts, colours, logo, letterhead, header and
  footer) and all of them in one book with a cover and linked contents. Also: printer calibration coupons, every printed part packed on printer beds, engraving,
  analog multiplexers for big boards, wear counters, an environment doctor, deterministic renders.

### Hot parts and room per direction (F5.13, B9)
- **Extra room no longer makes a pocket deeper (B9).** `jig.room` as a number is now horizontal room all round; the
  pocket stays as deep as before, so the part still sits flush. An object sets each direction:
  `{"x_mm": 0.4, "y_mm": 0, "z_mm": 0.5}` or `{"xy_mm": 0.4, "z_mm": 0.5}`, with x and y in the part's own frame (they
  turn with the footprint). **This changes the jig of a project that set `jig.room` to a number**, only by making the
  pocket hold its part flush again; `{"xy_mm": n, "z_mm": n}` gives the 1.2.0 shape back. CLI:
  `--jig-room J1=1.5,U3=xy0.4+z0.5`; the KiCad dialog's "More room..." has X, Y and vertical fields.
- **Mark hot parts anywhere (F5.13).** HOT is the `heat` part need, set in the KiCad dialog ("Hot part...": a tick box,
  warm / hot / very hot, and an Advanced editor with every heat parameter, defaults shown greyed; "Show the hot parts
  only"), the CLI (`pcbtestkit jig needs BOARD --set J1 heat=hot`, `--hot J1,J2`, `--not-hot J3`, also on `run`) and
  MCP (`set_jig_needs`). All three write the same `jig.needs` entry. Parts the toolkit finds hot are applied as before
  and shown as "HOT (auto)"; unticking one stores `heat: off` and removes its room.
- **Every heat parameter**: temperature, process and solder, time, room per direction, how the jig touches the part
  (`full`, `ribs`, `points`, `none`) and the air gap elsewhere, a keep-out around the hot pins, method (`material`,
  `insert`, `gap`, `sink`) and material, insert type, thickness and retention, wall thickness, strength, vents, the
  cool-down and the expected life. The method is worked out from the printer and the materials on hand: a jig printed
  in a material hot enough (or a heat zone in one, when multi-material jigs are allowed) gets ribs and an air gap;
  otherwise the pocket gets room for an insert as in 1.2.0. A very hot part on a PLA-only printer gets a warning and
  the insert.
- The guide and the report get a **card per hot part** (why it is hot, the settings, the material or insert, the
  cool-down) and a table of every part need: used, suggested or switched off, with the reason.
- `jig.hot_parts` and `jig.heat_insert_mm` keep working: they are the heat need's 1.2.0 form.

### Part needs, materials and printers (E5)
- **Part needs** (`pcbtestkit/needs/`): sixteen needs a part can ask of the jig (`flex`, `heat`, `sturdy`, `esd`,
  `cushion`, `retain`, `support_leads`, `keepout`, `polarity_key`, `standoff`, `see_through`, `label`, `insert`,
  `chemical`, `vent`, `custom`), each with presets and every parameter, written in `jig.needs` by reference, value or
  footprint name with wildcards. The toolkit **suggests** them from rules that are data (`needs/rules.json`, with test
  vectors) and a package tolerance table (`needs/tolerances.json`); `jig.needs_auto: suggest` (default) shows them in
  the report, the guide, `get_open_decisions` and `pcbtestkit jig needs` without changing any jig until accepted.
  `get_schema('jig_needs')` returns every need, preset and parameter.
- **Materials** (`pcbtestkit/materials/*.json`): 28 materials (PLA to PEI, ESD-safe grades, TPU 95A to TPE 70A, PEBA,
  cast silicone and sheets) with their heat, stiffness, density, price and bonding. **Printer profiles**
  (`pcbtestkit/printers/*.json`): generic single, enclosed, IDEX, tool changer and MMU, with what is on hand. Both are
  data with validators and test vectors (`pcbtestkit materials|printers validate`, `pcbtestkit data validate`; CI runs
  it). Values are rough typical datasheet values and say so.
- New MCP tools `get_jig_needs`, `set_jig_needs`, `list_materials`, `set_printer`; new CLI `jig needs`, `materials`,
  `printers`, `data validate`, `run --printer`.

### Multi-material jigs: the part needs become geometry (E5)
- **Every need is built into the holding jig** once accepted: a **flexible liner** (`flex`) whose inner surface
  presses the part by `squeeze_mm` (0.15, or the printer's calibrated value) and whose thickness takes up the
  package's tolerance, on the floor and walls (`coverage`), for all or part of the pocket (`zones`), with rigid ribs
  for `firm`; a **cushion**; a **heat-resistant zone** around a hot part; an **ESD-safe** or chemical-resistant skin
  (with an optional ground stud); a **sturdy** ring; a **label** of the reference, filled in a contrasting material; a
  **see-through** window (clear material or an opening); a **keep-out** relief; a **standoff** that sets the part's
  height; a **bought insert** pocket (magnets and weights from below, nuts and pins from above); **vents**; a
  **polarity** notch beside pin 1 (and whether the pocket itself only fits one way); **retain** by friction; **lead
  combs** in the placement jig (`support_leads`); a **custom** zone in a material of your own.
- **The layered heightmap** (`pcbtestkit/layered.py`): every cell is a stack of intervals, one watertight body per
  material that touches the others exactly. With no need accepted the jigs are byte-for-byte those of 1.2.0.
- **Interlocks built in and verified** (`pcbtestkit/interlock.py`, F5.7, F5.14): where two materials meet, woodpile
  beams of one pass over and under beams of the other (the slicers' interlocking structure, with their parameter
  names, in `jig.multi_material.interlock`). Every build checks that the bodies keep their volume, never overlap,
  each reach across the interface, stay in one piece and have no beam thinner than one beam width; a failed interface
  is retried turned and wider, and otherwise keeps the plain contact plus **mushroom anchors** through the floor. The
  rules of F5.7 (the rigid body in one piece, liners anchored, features at least two nozzle widths, no soft overhang,
  nothing that softens near a hot part, little soft material in the frame) are checked before anything is written; a
  jig that fails one is written in one material, with the reason.
- **Strategies for every printer** (`jig.multi_material.strategy`, only with `jig.multi_material.allow`):
  `multi_tool` (one print: a **3MF** with every body in place, its material and tool in its name), `inserts` (the
  liners printed apart and pressed in), `cast` (a printed **casting core** per liner; pour silicone), `cut` (**1:1
  SVG templates** for sheet pads), `single` (one material: the pocket gets room for the largest part instead of a
  liner, and the guide lists what is lost). `auto` takes the best the printer and the materials on hand allow. Until
  allowed, the better strategy is only suggested. Conflicts are resolved and said: a hot part's liner is a heat-rated
  flexible material or cast silicone; more materials than tools drop the lowest-precedence zones.
- Outputs: `<board>-jig.stl` is the rigid body, `<board>-jig-<material>.stl` each other body, `<board>-jig.3mf`,
  `<board>-jig-core-<ref>.stl`, `<board>-jig-cut-<ref>.svg` and `<board>-jig-materials.json` (bodies, grams, cost,
  print hints, interlocks, purge for single-nozzle changers, the steps); the SCAD gets a module per material. The
  guide and the report get a **Materials** section (the bodies, the steps, "Why it holds together"), the pictures and
  the video show every body in its material's colour, and the fit check judges the pocket as the liner compresses.
- **KiCad dialog** (F5.10): every part's needs in the list (`flex? cushion+ esd-`: suggested, used, off), "Part
  needs..." (each need: as suggested, use or off, a preset, Advanced for every parameter), "Accept all suggestions",
  a "Suggested needs only" filter, and a "Materials and part needs" box: the printer, the materials on hand, whether
  jigs may combine materials and how. MCP `set_printer` takes the strategy.
- `pcbtestkit jig coupons` makes the interlock pull coupon (three bars of 0.8 / 1.2 / 1.6 mm beams).
- A new sample variant (`make_sample.py --variant needs`: a micro-USB with through-hole shield lugs and a glass diode
  next to the TO-220 and the electrolytics) gets exactly the suggestions of F5.5.

### How snug every part sits (A7, E3 pages)
- The fit check measures the **gap between every held part and its pocket** (the gap field: the holding jig's pocket
  over each part's top, the placement jig under the board), per part in bands (`jig.snug_bands_mm`, default 0.2 / 0.5
  / 1.0 mm): smallest and largest gap, the share of its face in each band, its side play and a verdict (snug, loose:
  consider a flexible liner, intentional room). Room you asked for, heat inserts, lead wells and reliefs are
  *intentional room*, shown hatched and never judged.
- New `<board>-jig-fit.json` (the numbers per jig and part, for agents and CI) and top views
  `<board>-jig-fit-<side>.png` / `-placement.png` in a colour-blind safe palette. The guide gets "How snug every part
  sits": the top views with a legend and a sortable table.
- A part the check finds loose all round is suggested a flexible liner (part needs).
- **The clay in the video** (`video.clay`: `auto`, on when a part sits loose or touches its jig; `on`; `off`): a
  blanket of modelling clay (`video.clay_mm`, 2 mm) settles over the parts, the holding jig comes down and squeezes
  it (the squeezed volume flows to where there is room and curls out at the frame), lifts, and the imprint stays on
  the parts in the gap colours; a second shot squeezes clay between the placement jig and the board. Every frame is
  an ordinary KiCad scene with one VRML shape per colour band. With `off` (and on boards that need no clay) the
  video is as before.

### The best test environment for a new board (E1, A6)
- **Every test environment you build is remembered** (`environments` in settings.json): builds and `add` register
  their result (`--no-register` opts out), `pcbtestkit environment register DIR [--name]`, `list`, `use` (also makes it
  the default), `forget DIR|NAME`, `discover DIR...` (lists what it finds; `--apply` registers them, never silently),
  `inventory DIR --set swd=4 isp=2 P75=400`. 1.2.0's single remembered environment becomes the default entry. A folder
  that is gone stays listed as missing until forgotten; an edited station board is noticed.
- **A board is matched against every environment and station**: a fast estimate from each station's interfaces
  (inputs, supplies, buses, its batch limit, the plate, programmers on hand), then the exact check with the real
  fixture layout for the best few (`--exact N`). Objectives: `batch` (default), `throughput`, `cost`, `coverage`,
  `reuse`. `pcbtestkit match BOARD [--objective] [--json]`, MCP `match_test_environments`.
- The KiCad dialog's environment box lists every registered environment with what it connects, a "Best match" entry
  (chosen at every run) and "Rank for this board" ("Lab A / station-1: 8 per load (supplies)").
  `tools/dialog_smoke.py` opens the dialog under KiCad's own Python and a slow test runs it.
- `environment.path: "auto"` (or `"auto:throughput"`, ...; `set_test_environment` takes it too) picks the best match
  at every run; the spec records the choice and every candidate, and a changed choice is reported. The guide and the
  report get "Where to test it": the environment and station, the batch and what limits it, the other candidates and
  why each lost.
- **Environment doctor (A6)**: `pcbtestkit environment doctor` checks every registered environment (folder present,
  station boards edited since the build, inventory, fixture plates whose holes no longer match their station) and
  changes nothing.

### Test environments described by their connections (E8)
- **An interface sheet per environment and station**: what you can connect first (analog inputs, digital I/O,
  supplies, CAN, Ethernet, USB, UART, RS-485, I2C, SPI, LIN and other buses, programmers per protocol), each with its
  count, what the board types on it use, what is free, and whether it goes through the fixture or a cable; then the
  connector pinouts, a dimensioned top view of the plate with its locating pins (one round, one slot along the line
  between them), fixings and connectors, the keying, and a matrix of board types by the interfaces they use.
- `environment-interfaces.html` is written with every environment build; `pcbtestkit environment describe DIR
  [--station] [--json] [--shareable]`; MCP `describe_test_environment` (compact rows). Environments and facilities
  without a description get one **derived** from their station boards (pin names, outline, holes), marked derived;
  their fixtures build exactly as before.
- A fixture plate is checked against its station's locating pins and fixings; a hole that is off is named with how
  far (`environment doctor`).

### Engraving and calibration coupons (A3, A1)
- **Every jig is engraved** (`jig.engrave`, on; `engrave_mm` 0.4 mm deep): the board's name, revision and the jig's
  role (`H` holding, `P` placement, `N` paste nest; `-B` for the bottom set) on flat frame outside the board, the
  slot number beside every board of a batch jig, and a pin-1 or polarity mark (`+` by a capacitor's pin 1, `K` by a
  diode's, a dot by an IC's or connector's) on the support plane beside its pocket. A 5 x 7 font that reads from
  above; never cut into a pocket, stop, lip or pin.
- **Calibration coupons**: `pcbtestkit jig coupons [--printer ID] [--out DIR] [--kinds]` writes sliding-fit pins and
  sockets, hinge knuckles, liner squeeze coupons (a rigid frame, flexible liners and a dummy part), snap beams and a
  Shore sampler (interlock and slide coupons come with E5 and E10), each with its values engraved, and
  `coupons.json` saying what to try and record. `pcbtestkit printers calibrate ID --set mate_clearance_mm=0.2 ...`
  stores the results in the printer's profile; they replace the defaults for every project printed on it unless
  the project sets the value itself.
- The station page gets "What the station connects to": its interface sheet (E8 F8.4).

### A hinged jig pair with a briefcase latch (E4)
- **The matched pair folds on a hinge** (`jig.hinge`: `pin`, `slotted`, `lift_off`, `print_in_place`, `living`;
  default `none`, which leaves every jig as it was). The knuckles alternate between the jigs along the edge with the
  fewest tall parts (`jig.hinge_edge`), with a hole for a 3 mm steel pin (`hinge_pin_mm`); the axis lies where both
  jigs lie flat on the bench when unfolded, exactly as they are printed. Knuckles and latch blocks are closed meshes
  written into each jig's STL (a heightmap cannot hold a horizontal hole).
- **Motion checks**: the holding jig is turned about the axis in 2-degree steps and checked against every part's real
  shape and the PCB. When a plain hinge would sweep a part, the toolkit finds the shortest slot that clears (the
  holding jig comes straight down the last millimetres) or another edge, and says why. The swing of the placement jig
  after the flip is checked against the leads that point up: leads longer than a slot takes give an open-hook
  `lift_off` hinge (or trim them: `jig.lead_trim_mm`).
- **Latches** on the opposite edge (`jig.latch`: `briefcase`, a printed over-centre lever `<board>-jig-latch-lever.stl`;
  `snap`, a cantilever sized for `latch_force_n` from the material's stiffness; `magnet` pockets; thumb `screw`
  holes; two of them on an edge longer than `latch_every_mm`). `print_in_place` is refused with the reason when the
  unfolded pair does not fit the bed, `living` when no flexible material may be printed with the jig.
- The guide's steps become print the pair, place the PCB, fit the parts, **fold**, **latch**, turn over, **unlatch and
  swing** (or lift off its hooks), solder; the video gets `fold`, `latch` and `swing` shots instead of cover and
  unload; the timing counts the fold, the latch and the swing.

### Fixture routing: every connection, in less time (E7)
- **Rip-up and reroute**: when a pass leaves connections unrouted, the nets that run across their way are ripped up,
  the unrouted net is routed first and the others after it; the change is kept when fewer connections are left.
  Every round makes vias dearer, so fewer of them are used. Deterministic (fixed order and counts, no time limit).
- **A GND plane** (`fixture.planes`, default `{"GND": "auto"}`): when tracks alone leave connections unrouted, GND
  becomes a copper plane on the emptier layer; the router works out which pads the plane joins (a flood fill of
  its free cells) and routes only between its islands. `"on"` or a layer name always makes a plane, `{}` never. The
  pipeline fills the plane with kicad-cli (`pcb drc --refill-zones --save-board`, KiCad 9+); otherwise press B in
  KiCad. A board that tracks alone route completely is unchanged, so 1.2.0's fixtures stay as they were.
- **Board 1 of a batch routed, the others copied** where a net lies on its own board and the copy keeps every
  clearance (exact check); only the rest is routed.
- **Station connector pins by position** (`fixture.pin_assignment`, default `position`): within each board's block
  of a station's analog inputs, the channels take the pins in the order of their probes along the connector, so the
  tracks do not cross; the test plan, the runner's channel map and the probes CSV follow. `fixed` keeps 1.2.0's
  numbering.
- **Power tracks as wide as their current needs** (IPC-2221, outer layer, 1 oz, 10 C rise), at least
  `power_track_mm`. **The routing is reused** while the board, its nets and the rules are unchanged.
- **Effort** (`fixture.router.effort`: `fast`, `balanced`, `thorough`; CLI `--router-effort`; MCP
  `set_fixture_options` `router_effort`, `gnd_plane`, `pin_assignment`, `copy_sites`); test environments now use
  `balanced` (1.2.0's hand-tuned `router` block still works).
- **Statistics** in `<board>-fixture.json`, the report and the guide: connections, length, the longest net, vias,
  rip-up rounds, copied nets, the plane's layer, islands and coverage, and for every connection left unrouted what
  blocks it and the cheapest fixes (a GND plane, the plane on the other layer, one board fewer, a bigger plate,
  effort thorough). On the published environment's 8-board sensor_20 station fixture the router now makes every
  connection in about 10 s (1.2.0: one left unrouted, 22 s, 75 vias instead of 61).

### An SMD phase, and only the phases a board needs (E9)
- **The assembly is planned in phases** (`pcbtestkit/assembly.py`): an SMD phase per side whose SMD parts are soldered
  in house, a hand phase per side with hand-soldered parts, in build order. Every page, video shot, timing row and
  cost line follows the plan, and **nothing mentions a phase the board does not have**: no SMD parts, no paste,
  stencil or reflow; no hand-soldered parts, no jigs (none are made: a board with SMD parts only gets its paste-print
  nest and nothing else). Tests check the words in four variants.
- **The SMD phase** in the guide: the paste (stencil thickness from the finest pitch and the smallest chips, the
  alloy, printed with a stencil frame or the paste-print nest), the placement (by hand in groups of the same value,
  smallest and lowest first, with a placement map per group; or by machine from KiCad's position file, written next
  to the guide), the reflow (oven, hot plate, hot air or vapour phase, with a profile from the paste whose peak never
  exceeds the most heat-sensitive part's limit; on the second side, the first side's parts that would fall off upside
  down and need glue) and the inspection and cleaning (fine-pitch bridges, small chips, thermal pads, polarity, the
  flux).
- **Video**: a paste shot (the stencil comes down, the squeegee sweeps, a deposit on every pad) and a reflow shot (the
  parts settle, the joints turn bright) around the placement, only when the SMD parts are soldered in house.
- **Timing and costs** include the SMD phase (paste, placement, reflow cycle, inspection; a stencil per side).
- Settings: `assembly.smd` (`auto`, `fab`: one line saying the fab assembles them, `none`), `assembly.placement`
  (`hand`, `machine`), `assembly.reflow` (`process`, `paste`, `stencil_mm`, `peak_c`, `flux`). The KiCad dialog's jig
  tab gets an Assembly box; CLI `run --smd`, `--placement`; MCP `set_assembly_options`.

### Renders that can be trusted (B7, B8)
- **Render doctor**: `pcbtestkit doctor renders [--out DIR] [--keep]` finds kicad-cli and its version, KiCad's
  settings folder and the 3D library path variables, renders a one-part board with a library model and a scene with a
  small jig mesh (each checked to show its model), runs ffmpeg and KiCad's Python for the captions, and writes
  `render-doctor.json` with every command, exit code and the last lines of its output. The Windows CI job (KiCad
  installed) runs it and keeps the report.
- **`visuals/render.log` is always written**, and a run says "N picture(s) failed or were left out: see
  visuals/render.log" (also in the KiCad dialog) instead of leaving pictures out silently.
- **A jig never disappears from a picture unnoticed**: every picture that should show a jig is checked for the jig's
  colour (a standard-library PNG reader); a picture without it is rendered again with a fresh 3D model cache, and when
  the jig is still missing the picture is left out and the log says so. All 101 jig pictures of the published examples
  pass the check.
- Fixes for the suspects: scene models are named by a hash of their content (a cache can never serve an older mesh
  of the same name); very large meshes are split into several shapes; every closed shape's faces are turned outward
  after any transform, mirrored ones included; every KiCad version's 3D library variable (`KICAD6_3DMODEL_DIR` ..
  `KICAD11_3DMODEL_DIR`) points at the library this computer has, so a board that says `${KICAD8_3DMODEL_DIR}` still
  finds its models under KiCad 10; the private settings folder has a short name (Windows paths stay under 260
  characters); scene files are replaced atomically, retrying while Windows still holds the old one.

### Jigs of one size that slot together (E2)
- **The placement and holding jigs share one outline** and slot into each other (`jig.pair: matched`, the new default):
  the holding jig's lip slides over the placement jig's frame like a lid on a box (with a lead-in chamfer), and two
  tapered pins on the placement jig find their sockets in the holding jig, one round and one a slot along the
  diagonal so the pair never binds. The stack closes in one position only and the placement jig lifts straight off.
- **No loss of function**: every pocket floor is exactly as deep as before, cell for cell (the common outline keeps
  the holding jig's own grid); stops, posts, wells and finger notches stay. The stack check covers the lip and pins.
- The extra frame is a shell with ribs where it is wide (`jig.frame_style`), so material and print time grow little;
  the cost of the jigs (E6) counts it. When the pins do not fit beside the board, the frame grows at the corners; when
  no diagonal is clear of parts, the lip registers alone.
- **This changes the jigs of every project** (a larger, matched outline). `jig.pair: separate` gives 1.2.0's sizes,
  and the pair falls back to separate by itself when it would put fewer boards on the printer bed. Settings:
  `jig.registration` (`lip+pins`, `lip`, `pins`), `mate_clearance_mm`, `lip_height_mm`, `lip_chamfer_mm`,
  `pin_diameter_mm`, `pin_taper_deg`, `min_frame_mm`, `frame_style`, `paste_nest_matched`.

### What it costs (E6 F6.1, F6.2)
- **Every board states what its kit costs**, as a range (low, typical, high): the printed jigs, paste nests, nests,
  press plates and clamp adapters (grams and print time from their volume and the material), the fixture board (from
  a fab price curve: setup plus area), pogo pins and receptacles, wiring, the nest's screws, springs and toggle clamp,
  heat inserts, and what the tester needs when the board has its own (ADC boards, the runner computer, a supply,
  programmers); with `costs.labour` also fixture assembly and post-processing. A board on a test environment shows
  only what is new for it.
- **Per tested board**: the one-off cost over `production.volume` boards plus assembly and test time at the operator
  rate and consumables (shown at 100 boards until the volume is set).
- Prices are data (`pcbtestkit/pricing/*.json`: two generic fab price curves, bought parts and rates, with
  validators and test vectors) and rough; your own go in `costs` in pcbtestkit.json or settings.json (a number or
  `[low, typical, high]`). Nothing is fetched from the network.
- New `<board>-costs.json` and `<board>-costs.csv` (the purchase list); a "What it costs" section in the guide and the
  report. `pcbtestkit costs BOARD|ENVIRONMENT [--volume N]` and the MCP tool `get_costs` work out a board's kit
  without writing anything, or a whole test environment (stations, programmers, fixtures and every board's jigs).

### Drop-in placer: load a whole batch, release every part at once (E10)
- `slide.enabled` (or `run --slide`, the KiCad dialog's "Drop-in placer" box, MCP `set_slide_options`) makes a
  printed placer for every pass with parts that can slide: a **slide block** that sits on the paste-print nest (or
  a base adapter made for the first SMD side) or on the placement jig, with a chute per part that ends in a
  settling funnel just above the paste; a **tray** with a slot per part per board (the part's outline plus 0.6 mm,
  its reference engraved beside it); and a **gate** in rails between them. Chutes drop straight down where the slot
  fits above its part, else along a ray from a scaled-up tray (`slide.layout`).
- **Gates:** `pull` (one pull releases every part of every board), `lever`, `sequential` (each detent releases the
  next part of every board, low and small parts first, close neighbours apart; the loading map numbers every slot)
  and `none`; `slide.tray: per_board` releases one board at a time. Detent positions are searched so that at every
  step exactly that step's slots open and no hole ever opens another slot.
- **Which parts slide is data** (`pcbtestkit/slides/packages.json`, with test vectors; `pcbtestkit data validate`):
  chips 0805 and up (0603 with `slide.allow_small`), SOD/SOT/DPAK, SOIC and SSOP at 0.65 mm pitch or more, SMD cans,
  radial, axial and DIP/header/TO-220 through-hole parts; QFN/DFN/BGA, 0402 and smaller, heavy or tall parts are
  placed by hand, each with its reason.
- **Checks** before anything is written: chutes keep a wall to each other, every slide at least its minimum angle,
  every exit centred on its spot with the predicted offset within the part's allowance (a quarter of the pad, the
  pitch or the hole), the underside 0.3 mm above the paste and clear of every other part, the gate's steps, and the
  bed. A slot never takes a part bigger than its own, and a part whose outline is not symmetric (a SOT-223) does
  not go in turned round; a smaller part does go into a bigger slot, so the loading map colours every value.
  Chutes that would meet are not stacked on a second deck yet: those parts are placed by hand, with the reason.
- **Guide:** "Load and drop" per pass, with the loading map (an SVG top view), the steps, the lead forming for
  through-hole parts, the parts left for the hand and the time a batch saves. A render of the slide block, a "drop"
  shot in the video (the loaded tray, then every part falling onto its pads, step by step for a sequential gate),
  the placer's prints in the costs and its time in the production timing. Outputs:
  `<board>-placer-<smd|tht>-<side>-slides.stl`, `-tray.stl`, `-gate.stl`, `-map.svg` (and `-base.stl` where one is
  made). `pcbtestkit jig coupons` gains a slide-and-funnel coupon (45 to 65 degrees). Off by default: nothing
  changes until you switch it on; the open decisions suggest it for a batch of 4 or more with 10 or more parts that
  slide.

### Magazines, one press per board, and a printed paste stencil (E10, the fifth request)
- **Magazine placer** (`slide.tray: "magazine"`, `run --slide magazine`): every part position of the board has a
  magazine holding a stack of that part, one for every board of the batch. One press of a spring-returned button
  (`slide.actuator: "button"`, or a plain `slider`) moves a shuttle under all magazines at once: each shuttle pocket
  carries the bottom part of its stack over that part's chute, and the whole board's set slides into place together; letting go brings the next part of every
  stack down. The placer sits on one board at a time on two pins with shoulders in its mounting holes: press once,
  move to the next board. Magazines are the part's outline plus less than half its thickness (a part cannot turn
  over), with a flared mouth and a slit to see and push out what is left; the magazine plate lifts off to unload.
  Every part rides on a rail until its chute, rails and magazines never meet (they fan out where a board is dense),
  and the shuttle stops at both ends of its travel. Outputs: `-slides.stl`, `-shuttle.stl`, `-magazines.stl`.
- **Pockets that cannot jam** (the coin-dispenser rule): a pocket is a whole number of layers shallower than its part
  (`slide.layer_mm`, 0.1 mm by default), so the part above the bottom one rests on the shuttle, never in the pocket,
  and only the bottom part is pushed; the magazine plate's underside has a shallow relief along every pocket's path
  so the bottom part (sticking out a little) passes under the tube's exit wall while that wall holds the next part
  back. The one-at-a-time check asks for at least 60 % of the part in its pocket and an exit gap of at most 60 % of
  its height; a part too thin for the layer height is placed by hand with the reason.
- **SMD together, then THT together:** in magazine mode the SMD pass gets the magazines; through-hole parts stand on
  their leads and do not stack, so the THT pass gets a slot per part per board, released one board at a time, and
  every THT part that can slide still does.
- **Printed paste stencil** (`assembly.printed_stencil`, `run --stencil`, the dialog's Assembly box, MCP
  `set_assembly_options`): from the board's own paste layer (F.Paste / B.Paste, with the pad's, footprint's or
  board's paste margin and ratio as KiCad applies them), 0.2 mm thick with a stiff frame, an opening per pad on every
  board of the batch, and two holes that drop over two pins on the paste-print nest; every SMD side soldered in house
  then gets a nest. The drop-in placers pocket over the same pins, so the stencil, the paste and the parts line up.
  The paste layer also goes out as `<board>-paste-<side>.gbr` (KiCad's own, to order a steel stencil, better below
  0.65 mm pitch) and a 1:1 SVG. The board parser now reads the paste margins.

### Same bytes on every run
- The 3MF files (printer beds, multi-material jigs) carry a fixed time stamp inside, so a run gives the same bytes
  every time (and `MANIFEST.json`, which lists their hashes, too).

### The fit is shown by a see-through foil (E3)
- The clay shots now show a **fit foil** instead of a 2 mm clay blanket: a thin (`video.foil_mm`, 0.3 mm), clear,
  see-through sheet laid over the parts (and under the board in the placement jig). Like a pressure-indicating film
  it takes each part's fit colour when the jig presses it (dark blue snug, orange to red loose; colour-blind safe),
  and stays on the parts after the jig lifts away, the parts still seen through it. `video.clay_mm` is gone.
- The holding jig is **see-through** (a neutral grey, so the foil's colours are not mistaken for the jig's orange)
  in the `clay_hold` shot: the foil can be watched while it is pressed. At the end the jig lifts right out of view
  and the camera stays on the board.
- The foil is drawn as merged sheets (no wall between every 0.25 mm cell showing through it).
- Fixed: the `standard` and `best` ray-tracing presets turned refractions off, so KiCad drew every see-through
  material (the press plate under test, the clay shots' jig) solid. Refractions are on (one sample); they cost time
  only where something is see-through.

### Choose the placers, paste included; clear a jam; a datasheet for every output (the eleventh request, A9, A10)
- **Which placers** (`slide.kinds`: `both`, `smd` or `tht`; `run --slide-kinds`, the KiCad dialog's placer box, MCP
  `set_slide_options`): a drop-in placer for the SMD parts (on their paste), the through-hole parts (in their holes)
  or both. **The paste stencil comes with the SMD placer**: `assembly.printed_stencil` is now `"auto"` by default
  (made with an SMD placer, as before without one; `true` / `false` as before; `run --stencil [on|off|auto]`, a
  three-state box in the dialog), and the placer video starts with the paste: the boards in their nest, the printed
  stencil dropping over the nest's pins, a card pulling the paste across, paste on every pad.
- **Clearing a jam** (A10): lift the placer straight off the board (it comes off as one: the magazines, shuttle or
  gate and tray stay in it, nothing spills), push the printed **clearing strip** (`<board>-placer-<kind>-<side>-rod.stl`,
  0.8 mm thick, printed flat, with a paddle) up the chute from the funnel's exit (straight up, or bending up an angled
  slide) and the part drops out into your hand. Every chute is checked to be reachable (`checks.clean_out`: a bend
  the strip follows, at most 50 degrees), the strip is sized through the narrowest funnel exit, packed on a bed and
  costed; nothing is cut into the block for it (a hole beside a chute is a place a part could catch). The guide's
  placer section has an "If a part gets stuck" card, chute by chute (and for a magazine placer what to do when a part
  is caught at the shuttle); the placer video shows a part stuck half-way, the placer lifted, the strip pushing it out.
- **A datasheet for every output** (A9): `datasheets/` holds a page and the same content as JSON for every product
  of a run: every printed part (what it is and where it is used, size, volume, mass, material, print settings,
  supports, fits and tolerances, the checks it passed, pockets, rated life, cost, its files and picture), every
  stencil (thickness, openings, the paste layer it came from), every printer bed (its parts, grams, hours) and the
  **fixture board** in depth: outline, thickness, stack-up, copper layers and weight, the fab class it needs and the
  12 fab systems that do or do not make it (with why not), copper and drill statistics, the drill table, every
  mounting and locating hole, the fixture's sites, every pogo pin with its net, target, tip, channel and expected
  voltage, the connector pinout, the measurement channels and dividers, supplies, nest and clamp parts, the bill of
  materials, ordering (the kicad-cli commands, a rough board price) and assembly. Station boards of an environment
  build get theirs next to them (what the station offers and the socket's pinout, read from the board). An index
  page, links from the guide (every file to its datasheet), the report and `MANIFEST.json` (every file of the folder
  with its kind, size, SHA-256 and datasheet); MCP `get_datasheet` lists them or returns one (with a JSON pointer).
  `outputs.datasheets` (default on). The numbers come from the files themselves and the run's results; no absolute
  path or time stamp is written.

### PDF datasheets in your own style (A9, the twelfth request)
- **Every datasheet as a PDF** (`datasheets/<file>.pdf`) and **all of them in one book**
  (`datasheets/<board>-datasheets.pdf`: a cover with the board's picture, contents with links to every datasheet, a
  bookmark per datasheet; every datasheet's sections are bookmarks in its own PDF). Long tables carry on over pages
  with their heading row, numbers are right-aligned, the text can be searched and copied. Written by PCB TestKit's
  own PDF writer (standard library only, no new dependency); the same bytes on every run.
- **Your own styling layout**: a style file (JSON) sets the page (A4, Letter, A3, A5, Legal, Tabloid or any size,
  portrait or landscape, margins), the fonts (Helvetica, Times, Courier, or **your own TrueType fonts**, embedded with
  only the characters used; a font whose licence forbids embedding is refused), font sizes and line spacing, every
  colour, **your logo** (PNG with transparency, or JPEG) and company name, the **header and footer** (left, centre
  and right texts with `{company}`, `{board}`, `{revision}`, `{title}`, `{kind}`, `{file}`, `{generator}`,
  `{version}`, `{page}`, `{pages}`), **your letterhead under every page** (a page of your own PDF, a different one
  for follow-on pages, or an image), a see-through watermark (DRAFT, CONFIDENTIAL), the title block (rule, band or
  plain), headings (bar, rule, band, plain), tables (stripes, lines, key column), the picture, which sections are
  shown, in what order and which start a new page, a closing notice, and the book's cover and contents. Anything left
  out keeps its default; whatever is wrong in a style is reported and its default used (a style never stops a run).
- **Where a style comes from**: `datasheets.style` in pcbtestkit.json, `datasheet-style.json` next to the board, the
  style remembered for every project, or the default. `python3 -m pcbtestkit datasheet-style init` writes a starter
  file with every key and what it does, `check` checks one, `render <output folder>` makes the PDFs again in a
  second (to try a style without running the board), `use` remembers one for every project; `run --datasheet-style
  FILE`, `--no-datasheet-pdf`; the KiCad dialog's Outputs tab has the style picker; MCP `set_datasheet_options`
  (51 tools). Station boards of an environment build use the style in or above their folder.

### The placer video: how the mechanism works (E10, the seventh request)
- **`<board>-placer.mp4`**, made with the explainer video (`outputs.placer_video: "auto"`) or on its own
  (`run --placer-video`): the drop-in placer rendered by KiCad from the same plan its STLs are written from, so it
  shows exactly what is printed. For the magazine placer: the bare board, then the slide block, shuttle and magazine
  plate going together on it and the camera moving in while every magazine is loaded; a **cut-away** through one
  magazine and its chute (press: the bottom part rides in its pocket and falls down its chute onto its pads), a
  cut-away through the **spring** channel (the shuttle's tongue squeezing the spring, then pushing the shuttle
  back), the refill (the next part drops into the empty pocket); the whole placer pressed (a red arrow on the
  button) and lifted off with every part on its pads; then the next board of the batch. For a tray placer (a THT
  pass): the nest with its boards, block, gate and tray going on and the slots loaded, a cut-away of a part falling
  through the opened gate and down its chute, every part released (an arrow pulling the gate, step by step with a
  sequential or per-board gate). Cut faces are drawn lighter, so chutes, pockets and the spring channel show as
  openings. Rendered in flat light (`video.placer_quality: "basic"`: shadows of the plate and tubes would fall across
  the cut faces and hide the chutes). Captions per scene; frames are kept and reused while the
  board, the placers and the video settings are unchanged; without ffmpeg or wxPython the frames and a recipe are
  kept as for the explainer. The guide's placer section plays it.
- The explainer's "Load and drop" scene now shows the placer itself (pressed or pulled, then lifted off) instead of
  parts falling on their own.
- Renders can set kicad-cli's `--pivot` (the point the camera looks at): its `--pan` is in units of the board's size
  and does not move a close-up.
- Fixed: a video made again after its animation frames were rendered again (same file names, new pictures) reused
  the caption frames drawn on the old pictures; caption frames older than their pictures are now drawn again.

### Every printed part on as few beds as possible (A2)
- Every run packs every printed part (the jigs of every pass with multi-material bodies kept together, paste-print
  nests, the fixture's nests, press plates and clamp adapters one per site, liners printed apart, casting cores, the
  hinge's lever and pin, the drop-in placers) on the printer's bed, grouped by material, largest first and turned a
  quarter where that fits better. Each bed is a 3MF (`<board>-bed-<n>.3mf`, the parts placed by transforms, their
  materials named) with its grams and print time; `<board>-beds.json` lists them and the guide gets a **Printing**
  section. A part bigger than the bed gets a bed of its own and says so. `outputs.beds`, `outputs.bed_3mf`.

### Renders reused when nothing changed (A8)
- A picture is rendered again only when its scene changed: every render is keyed by the board file, every 3D model
  it names (scene meshes by content, library models by path, size and date), its arguments, the preset and
  kicad-cli's version (`visuals/.render-hashes.json`). PNG time and text chunks are stripped, so a picture of the
  same scene is the same bytes. Regenerating the examples rewrites only what really changed. A picture that missed
  its jig (B8) is always rendered again.

### Multiplexers for big boards (A4)
- `testplan.mux` (`{"enabled": true, "ratio": 16}` or 8): analog multiplexer boards (CD74HC4067 16:1, CD4051 8:1)
  between the fixture's header and the ADC scan many nets per input, one after another, so a big board on a tester
  with few inputs gets far more coverage. The test plan maps every channel to its board, address and ADC input
  (`plan["mux"]`), the runner sets the address on its select GPIOs (20, 21, 26, 27 by default: clear of the batch
  power switches) and waits `settle_ms` before it reads, the timing adds the scan time, the costs the boards, and
  the guide has the wiring table. Off by default; with a station connector (which carries only its own inputs) it
  says so instead.

### Wear counters (A5)
- The test plan carries the rated life of the fixture's pogo pins (by family; `testplan.pogo_life_cycles`) and of the
  jigs (by material, lower next to a hot part; `jig.life_cycles`) with what replacing them costs. The runner counts
  every tested board per fixture site and for the jigs (`results/.wear.json`, simulated runs do not count), warns at
  90 % with the price, and `pcbtest_runner.py wear [--reset fixture|jig|all]` shows and resets the counters.

### Routability in the environment designer (F7.6)
- A station's batch for a board is also bounded by the room to route its fixture: every probe's track runs to the
  socket band, and two layers at a quarter utilisation take only so many. It binds for boards with many probes,
  shows as "room to route the fixture's tracks" in the constraints, and keeps the designer from promising batches
  whose fixtures cannot be routed. (Every unrouted connection already names what blocks it and the cheapest fix.)

### Maintenance (B3, B5, B6)
- **Branches (B3):** `docs/PUBLISHING.md` says how a release reaches `main`: merged first, tagged there.
- **Example size and time (B5, B6):** `tools/regen_examples.py` keeps a board whose files and the toolkit did not
  change (`.regen-stamp`), makes the others two at a time (`--jobs`, `--force`), keeps every picture whose scene did
  not change (A8) and writes the examples without the bed 3MFs (`run --no-bed-files`). CONTRIBUTING.md has the
  numbers and what to do if the examples grow anyway.

### Downgrading to a budget (E6 F6.3)
- `pcbtestkit environment downgrade DIR` lists every change that saves money (fewer analog inputs, supplies or bus
  instances, a smaller plate, a station removed with its boards moved where they fit, a lower `max_batch`, a capped
  batch, a board left out), each with its saving and what you lose in plain words, ranked by saving minus lost
  worth. Goals: `--budget N` (the most worth within it, greedy plus a local search), `--keep all` (the cheapest
  environment that still takes every board), `--keep A,B` and `--drop-unprofitable`. A plan lists its steps (cost,
  boards kept, worth), the boards left out with what to do instead, and every fixture that must be made again.
- `--apply` builds the downgraded environment into a new folder (`<name>-rev<N>`) and registers it; the old one is
  untouched. New spec key `batch_caps`. MCP `plan_environment_upgrade` and `upgrade_environment` take
  `direction: "down"`; the KiCad dialog for many boards has "Fit to budget".
- The catalog page gets **What it costs**: the whole catalog with the environment, a cost per board on every card
  and in the ranking (sortable), and a static chart of cost against boards that fit for the layouts and the
  downgrade steps, with a table of the same numbers.

### Maintenance (B1, B2)
- The test suite takes about 12 minutes, not 30 s as documented. `PCBTESTKIT_FAST=1` leaves out the 17 slow tests
  (about 1.5 minutes for the rest); CI still runs everything.
- The release job tests on Python 3.13, a version CI tests on every push (1.1.1 and 1.1.2 failed on 3.12 only).

### Fixes
- **The Python package now ships its test facilities.** The 1.2.0 wheel and source package (`pip install`) left out
  `pcbtestkit/facilities/` (the default Raspberry Pi tester and the example bench tester), so every `api` call and
  `run` failed with `KeyError: 'raspberry-pi'`. The KiCad plugin and the repository were not affected. A test now
  checks that the package data in `pyproject.toml` covers every data file in the package.

### Agent skill marketplaces
- `tools/build_agensi.py` builds the skill for the Agensi marketplace (agensi.io) from `skills/pcbtestkit`:
  `dist/agensi/pcbtestkit-skill-<version>.zip` (one `pcbtestkit/` folder with `SKILL.md`, the reference pages,
  `LICENSE` and `requirements.txt`), `dist/agensi/LISTING.md` with the listing text, price advice and the upload
  checklist, and five screenshots from the published examples. Agensi serves skills through its own connector, so
  the package has no scripts: `SKILL.md` starts by checking that the `pcbtestkit` command is installed and asks the
  user before installing it. The options that power the computer down after a long run or keep it running with the
  lid closed are left out of the skill (they stay in the CLI). Before writing, the build checks Agensi's limits, the
  frontmatter, file types, links and the patterns its security scan looks for; `--check` only checks.

## 1.2.0 (2026-11-27)

1.2.0 is the first published release since 1.1.0. Tags v1.1.1 and v1.1.2 exist, but their release builds failed, so
neither was ever published. Their changes, listed below under 1.1.2 and 1.1.1, are all part of 1.2.0.

### A new design for every page
- One design for every page PCB TestKit writes. The board's **production guide** and **report**, the **station page**
  and the **test environment page** now share one stylesheet: a header with the verdict, key numbers and buttons, a
  row of section links that stays at the top (no side menus), cards, tables you can sort, light and dark themes
  that follow the system, a print layout, keyboard focus outlines, a skip link, and layouts that work on a phone at
  the workstation (`pcbtestkit/htmlkit.py`).
- **Every video is on its page.** The guide plays the board's explainer, with a still of the board before it
  starts. The station page plays the station video and every board type's explainer. The test environment page
  plays the environment video and every station's video, and each board card can play that board's explainer.
- **What you get depends on the run:**
  - one board: the guide (the place to start), which links its report;
  - a station: the station page has a card per board type (its render, boards per fixture, what it uses of the
    station and what limits it, links to its guide, report, fixture and runner) and a sortable table;
  - a catalog (`environment build`): `index.html` is the whole catalog, with a card for every board. Each card has
    its render or its outline to scale, batch size, station, rank, a short explanation (size, layers, parts and
    hand-soldered parts, probes and coverage, channels, supply, buses, programming, what limits its batch) and
    links to its guide, report, fixture, runner and station. A search box and a filter find a board among
    hundreds. The boards that don't fit get their own cards with the reason; the layouts, limits, upgrades and
    the full ranking (sortable, filterable) follow.
- **Breadcrumbs.** A board's guide and report on a station link back to the station page, and on a test environment
  also to its catalog, with a line saying which station tests the board and how many boards fit per fixture.
- Board profiles now include the title, part count and hand-soldered part count, for the catalog's explanations
  (cached profiles are made again once).
- Pages are made again when their design changes (`htmlkit.PAGE_REV` is part of a station board's up-to-date
  check).
- **The published catalog example** (`docs/examples/environment`) is a whole catalog run of 128 boards: the overview
  video, both stations with their videos and every board's profile, card and ranking, plus five complete boards,
  each with its explainer video. `docs/examples/environment/.gitignore` lists the boards kept, and
  `tools/regen_examples.py` copies, films and links only those, so the repository stays small. A test checks that
  the example pages link only to files that are there and that no example file holds a local path.

### Security and privacy
- [SECURITY.md](SECURITY.md) is now a complete vulnerability disclosure policy:
  - private reporting through GitHub, with response and fix targets;
  - coordinated disclosure (90 days), CVEs through GitHub advisories, credit for reporters;
  - a safe harbour for good-faith research;
  - the scope and threat model, and how PCB TestKit protects you;
  - how releases are built and how to verify them;
  - how the project relates to the EU Cyber Resilience Act and ISO/IEC 29147/30111.
- New [PRIVACY.md](PRIVACY.md): what is stored where, no network and no telemetry, AI assistants, GitHub, and the
  GDPR.
- New [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [docs/examples/LICENSES.md](docs/examples/LICENSES.md).
  The example outputs made from KiCad's demo boards now credit their authors and keep the boards' licences
  (GPL-3.0-or-later, Apache-2.0, CERN-OHL-P/S, CC BY-SA, CC BY-NC-SA).
- Every generated page carries a strict **Content-Security-Policy**:
  - nothing from the network, no frames, no forms, no plugins;
  - one script (sorting and filtering tables), allowed by its SHA-256 hash;
  - `no-referrer` for links.
  Every text from a board is escaped, and a test feeds HTML and script through board, station and net names and
  the title block into all four kinds of page.
- KiCad's dialog and the IPC entry point open pages with proper `file://` URLs. The old URLs broke on Windows drive
  letters and on folders with spaces.

### Releases you can verify
- Every release has `SHA256SUMS`, a CycloneDX 1.6 SBOM (`pcbtestkit-<version>.cdx.json`, made by
  `tools/sbom.py`) and signed SLSA build provenance for every file (GitHub artifact attestations):
  `gh attestation verify <file> --repo bartertveldt/pcbtestkit`.
- The KiCad package zip is reproducible: the same source gives the same zip, byte for byte (`SOURCE_DATE_EPOCH`).
- The release notes come from this changelog (`tools/release_notes.py`), with install and verification steps.
- Workflows:
  - every action is pinned to a full commit SHA, and Dependabot keeps them current;
  - tokens are read-only by default, and only the release job may write;
  - checkouts keep no credentials, and the `build` tool is pinned;
  - CodeQL scans the Python code and the workflows on every push and pull request, and once a week.
- A pull request template, and a "Report a security vulnerability" link in the new-issue chooser.

### KiCad dialogs
- When a run finishes: *Open the guide* (the place to start), *Open the folder* or *Close*.
- The dialogs fit smaller laptop screens, and *Save settings* and *Generate* have tooltips.

## 1.1.2 (tagged 2026-11-27, not published: part of 1.2.0)

### Test environments: 100+ boards, one to three testers
- `pcbtestkit environment plan | build | init`: give it every KiCad project you make (folders are searched, or
  `.kicad_pro`/`.kicad_pcb` files, or `@list.txt`). It profiles every board in parallel (cached), designs the test
  station that most of them fit, and further stations (up to `max_stations`, 3) for the boards the earlier ones
  cannot take, and checks every board on its station with a real fixture layout. A greedy designer spends each
  station's socket pins (one or two 2 x 40 sockets) on analog inputs, switched supplies and bus instances where they
  let the most boards fit and the batches grow, within the spec's `limits`; a board goes to the first station that
  takes it (`rebalance: true` also moves boards to a later station for a batch 1.5 times as big).
- `build --out DIR` makes each station's KiCad board (`pcbtestkit/station_board.py`: plate, holes, sockets with every
  signal named by net, its electronics as parts) and reads it back as the facility, every board type's outputs on its
  station (several at a time; boards whose outputs are up to date are skipped), each station's page and swap video,
  and `index.html`, `requirements.md` (exactly what each station needs: inputs and range, supplies with voltages and
  current, buses with the boards that use them, programmers per interface, plate, sockets), `ranking.csv`,
  `boards.csv`, `environment.json`, `environment-spec.json`. Boards that do not fit are listed with the reason
  (supply voltage, probed from both sides, no reachable test point, too many channels, a bus not allowed, too big).
- Your own environment: the spec (`environment init`), stations edited in KiCad and kept with `--environment`, or
  stations of your own with `--station`; priorities per board (`--priorities file.csv`).
- KiCad: *Tools > External Plugins > PCB TestKit - test environment for many boards* (and *Many boards...* in the
  dialog): pick a folder or projects, optionally an existing environment or station board, the output folder and the
  settings; it plans or builds in a background job with a progress window (`pcbtestkit/environment_job.py`).
- New boards for an existing environment: `pcbtestkit environment use DIR` remembers it (`~/.pcbtestkit/settings.json`,
  `PCBTESTKIT_HOME`), or `run --environment DIR [--station S] [--batch N|auto]` per run; the KiCad dialog's *Test &
  fixture* tab has a *Test environment* box with *Remember for every future build*. The board's fixture, jigs and
  runner are made for the station that takes most of them, with as many boards as it allows (inputs, supplies, buses,
  plate, checked with a real layout) or a set batch; nothing is written into `pcbtestkit.json` but the choice.
- `examples/make_collection.py` generates a collection of varied boards (sensor nodes, CAN nodes, RS-485 I/O, USB
  dongles, gateways, power boards, large controllers, AVR boards, and a few that cannot fit by design).

### Growing and upgrading an environment
- **Layouts by worth and cost.** With every station new, the designer compares one main station (general) with
  stations made for groups of boards (`specialized-N`, k-means on what the boards need; `split-<bus>`, e.g. a CAN
  station and an Ethernet station) and keeps the one worth the most for what it costs: the boards that fit (spec
  `costs.value_per_board`, more for bigger batches) minus stations, programmers and fixtures (spec `costs`: rough
  EUR prices, set your own). `--layout` / spec `layout` takes another; `coverage_first` never trades boards that fit
  for cost. *Layouts compared* on `index.html`, `layouts` in `environment.json`.
- **Constraints per board** (`constraints.md`/`.csv`/`.json`, `environment constraints DIR [--board B]`): what each
  resource of its station allows, which bind, what one more board per fixture needs and costs; for a board that
  fits none, what it lacks on every station and the cheapest change (or why none helps).
- **Upgrade options** (`upgrades.md`/`.json`, `environment options DIR`): single changes ranked by net worth (id
  U1...) and three paths (best value, most boards, biggest batches). `environment upgrade DIR --option U1 | --path
  value [--steps N] | --add "station-1:can+1,ain+8;supply_v=48" | --fit a,b --batch c=6 --budget 1500` shows what it
  gains and costs; `--apply` makes it: the station's board gets a new revision that keeps every pin, socket position
  and mounting hole (the plate grows around them), so every fixture made for it still plugs in, and boards whose
  batch stays keep their fixture (`pcbtestkit/upgrades.py`, `station_board.upgrade_sockets`).
- **Adding boards** (`environment add DIR BOARDS...`): the stations stay, the boards there are reused (their checks
  are cached too), a further station only for new boards none takes; every station video is kept as clips
  (`station_video_parts/`) and the new board types are rendered and joined after the ones it showed.
  `sources.json` (relative paths) records where each board came from.
- **AI assistants:** MCP/API tools `get_environment`, `plan_environment_upgrade` (goals solved at the lowest cost),
  `upgrade_environment`, `add_boards_to_environment` (background jobs, `confirm` needed) and `get_environment_job`
  (40 tools in all).
- A station board's second socket with only a bus or two on it is read (an upgraded station's new socket).

### Solder jigs that fit exactly
- **Cut to the parts' real 3D shapes.** The jigs come from KiCad's own 3D export of the board (`kicad-cli pcb export
  glb`, KiCad 8+, cached; `pcbtestkit/parts3d.py`): every model, STEP or VRML, with its offset and rotation, as
  KiCad's 3D viewer and STL export draw it. Boards made with an older KiCad find their models too (old library
  variables and `.wrl` names resolve to the installed STEP models). Without kicad-cli: the VRML model, else a box.
- **Every hand-soldered part touches its pocket the moment the board lands.** A hold pocket's floor is the part's own
  top surface (`jig.hold_depth_offset_mm` is now 0, was +0.1 mm), shaped to it (`jig.pocket_floor: "flat"` for one
  depth per part), grown sideways by `jig.hold_clearance_mm` (now 0.15 mm, guaranteed: every cell is cut wherever its
  square comes that close). Before, pockets were boxes from the courtyard or fab outline and the model's points: on
  the 128-board catalog all 432 hand-soldered parts sat 0.1 to 0.6 mm loose.
- **Nothing touches on the way in.** The placement jig is cut away wherever a lead, a bottom-side part or a connector
  reaching past the board's edge would meet it (`jig.overhang_clearance_mm`, `jig.bottom_part_clearance_mm`), and its
  stops keep away from them; the holding jig's rim is cut over overhanging parts; the bare board clears the rim, stops
  and posts by their clearances (whole cells, not cell centres); a post stops short of a part under its mounting
  hole; on thin boards the rim ends above the board's underside. Before: 224 parts reached into a placement jig, 66
  into a holding jig, and on 37 boards the bare board touched a jig.
- **Held on all four sides.** Every hand-soldered part can slide at least `jig.hold_clearance_mm` and less than that
  plus one grid cell (`jig.resolution_mm`) in +x, -x, +y and -y before it meets a wall, or the part beside it where
  the two are too close for a wall between them (`held_by_parts`); the check measures it (`side_play`) and fails a
  part that nothing holds. Clearance pockets near a hand-soldered part never take its floor or walls.
- **Checked on every export** (`pcbtestkit/jigfit.py`, written apart from the builder): each part's triangles against
  each jig's surface, exactly; the result is `fit` in `*-jig.json`, a note in the guide, and which parts only had an
  estimated shape. The whole 128-board catalog passes (every jig set, both sides, paste nests).
- **`jig-fit-check/`**: the board with its parts and every jig in its working position, in KiCad's 3D coordinates
  (open them together, or with KiCad's own STL export). The OpenSCAD file now has exactly the STL's shape.
- **Room for heat-resistant inserts.** Hand-soldered parts that get hot all over while soldered (a heavy ground pin,
  joined solidly to a copper zone or big, on a metal body: shielded connectors, coaxial and barrel jacks, TO-220 tabs,
  crystal cans) are detected (`pcbtestkit/heat.py`) and their holding-jig pockets get `jig.heat_insert_mm` (1.0 mm) of
  room all round for an insert (silicone, PTFE, FR-4); the guide has the step and the reasons, the fit check allows
  for the insert. `jig.hot_parts` ("auto", "none", a list), `--jig-heat-insert`, an open decision for AI assistants.
- **Room of your own** per part: `jig.room` (`{"J1": 1.5, "C*": 0.5}`), `--jig-room`, *Extra room...* in the
  KiCad dialog.
- **Leave parts out of the jigs** (no pocket, no 3D model, no stand-in): `jig.ignore` (references, values or
  footprint names, wildcards), `jig.ignore_models` (3D model files, e.g. an enclosure), `--jig-ignore` /
  `--jig-ignore-models`, *Leave out of the jigs* in the KiCad dialog, `set_jig_options` for AI assistants.
  Footprints without pads are never in the jigs.
- A D-sub footprint named "..._MountingHolesOffset..." is no longer taken for a mounting hole.

### Long runs: background, lid closed, then sleep or shut down
- `environment plan/build --when-done sleep|hibernate|shutdown [--grace 120]`, `--lid`, `--no-keep-awake`,
  `environment stay-on DIR` (`pcbtestkit/power.py`). A run keeps the computer awake (by default), also with the lid
  closed (`--lid`: on macOS with one administrator password prompt, set back when the run ends or the battery is under
  10 %; on Windows the lid action, set back afterwards), and once it has finished or failed (not when cancelled) puts
  the computer to sleep, hibernates or shuts it down after a warning that *Stay on* (progress window),
  Ctrl+C or `stay-on` can stop. A background job's power is handled by a watcher process, so a crash counts as a
  failure. The KiCad dialog has a *Long runs* box and remembers its choice.

### 3D images and rendering
- The guide's 3D images default to the *best* preset (shadows, anti-aliasing) instead of KiCad's *high*: hardly a
  visible difference and 6x faster (15 images: 17 s instead of 102 s). `run --image-quality`, `visuals.quality`, the
  dialog's *3D images* choice and the environment spec/dialog set it; the images render several at a time.
- `environment plan/build --background` runs as a background job; environment builds share the cores between the
  boards worked on at once; a station video's frames are deleted once its MP4 is made.

### Stations
- A board's bus counts against a station only when every line of it has a probe (an unprobed USB no longer takes a
  station's USB port). On a station fixture each board's dividers are packed under it (no header or terminal space),
  which leaves more of the plate for more boards and routes better.
- A station may have two interface sockets; its pins are assigned as one pool. Station boards are read with every
  socket that carries station nets, Ethernet nets (`ETH<k>_TX_P` ...) included; only mounting holes count as holes.
- `station run` takes a ready plan, works on several boards at a time, keeps boards whose outputs are up to date and
  can show only the first N board types in its video; the station page shows every socket's pin map.
- The fixture router takes search settings from `fixture.router` (`weight`, `max_passes`, `last_resort_expansions`):
  a 4-board station fixture routes in about 40 s instead of minutes with the environment's settings.
- Fixtures with nests put the sites 3 mm apart (`fixture.nest.site_gap_mm`): the nests keep their own clearance.

### Fixes
- A nest post's solder mask opening is on the top only: tracks that pass under its screw head on the bottom stay
  covered (KiCad's DRC reported them as solder mask bridges). A test runs KiCad's DRC on a nest fixture.
- The fixture's title moves along the edge when a nest post is where it would go (no silkscreen clipped by mask).
- A programming connector that is an edge-mount part (pads on both copper layers, like an edge DB9) gets a pin header
  with its pinout on the fixture instead of a copy with every pad on one layer (which shorted them).

## 1.1.1 (tagged 2026-11-26, not published: part of 1.2.0)

### Test stations: several board types on one tester
- A station is a test facility whose interface connector is *shared*: every board of a batch gets the next block of
  analog inputs, its own switched supply (`VOUT<k>`) and its own instance of every bus (`CAN2_H`, `UART2_TX`,
  `I2C3_SDA`, `RS485_2_A`). Mark a connector `"shared": true` in `facility.json`; the pin grammar takes bus instances.
- Describe the station by its own KiCad board: `pcbtestkit facilities from-pcb station.kicad_pcb` reads the interface
  connector (found by its net names: `GND`, `AIN<n>`, `VOUT<n>`, `CAN<n>_H`, ...), its grid, rotation and position,
  the plate (the board outline) and its mounting holes, and writes the facility. Every fixture made for it has the
  same outline, holes and the mating connector at the same place, so swapping board types is swapping fixtures.
- `pcbtestkit station plan STATION PROJECT...` works out, per board type, how many boards one fixture takes: what
  the station's inputs, supplies, buses and plate allow (and which of them limits it), the plate checked with a real
  fixture layout (another column count or nest orientation when that fits more). `station run` makes every board
  type's outputs (guide, fixture, jigs, runner, optionally its video) plus `station.html` (capacity, pin map per
  board type, how to swap fixtures) and a station video: every fixture slides onto the station in turn, its boards
  drop in. `--batch BOARD=N` sets a batch; the exit code is 1 when a board type does not fit.
- `examples/make_station.py` generates an example station (260 x 190 mm, a 2 x 40 socket with 32 analog inputs,
  4 supplies, 2 CAN, 2 UART, 4 I2C, 8 DIO). The runner hands each board's own supply output and bus instance to the
  facility driver (`select_site(site, inputs)`, the example driver switches `VOUT<k>` and tests bus `{inst}`).
- Board renders can use the stackup colours (`kicad_writer.stackup`, `--use-board-stackup-colors`).

### Board nests and clamps: load, clamp and test every board on its own
- Every board on the fixture gets a printed nest and a clamp (`fixture.nest`, on by default for single-sided
  fixtures with a rectangular outline). The nest floats on four sprung M3 standoffs: two rails guide the board's
  edges, an end stop locates it and the rails run on past its front edge with a flared mouth. Ledges under the
  board's edges carry it above the pogo tips while it slides in, so the tips never scrape the pads; ledges and walls
  leave room wherever a part or a through-hole lead slides through, and the gap above the tips grows to clear them.
  Boards whose underside would sweep over a pin get the drop-in style (four chamfered walls) instead.
- A vertical toggle clamp (a bought part, e.g. GH-101-A) on a printed adapter behind each nest carries a printed
  press plate: push fingers press on bare spots of the board's other side next to the probes and clear its tallest
  part. Closing the clamp pushes board and nest down by the nest's travel; the pins are compressed by their working
  stroke. The adapter's cross slots take clamp base patterns within 4 mm of `clamp_holes_mm`; only the adapter is
  reprinted for another clamp.
- New outputs: `<board>-fixture-nest.stl`, `-fixture-press-plate.stl`, `-fixture-clamp-adapter.stl` with previews
  (one of each per board), heights and parts list in the fixture JSON and the guide (a new section with the assembly
  steps). The fixture board gets the standoff and clamp holes per board (copper keep-outs, so tracks stay clear)
  and the nest, standoffs and clamp as 3D models; the guide's renders show a board in its nest and clamped, and the
  explainer video slides it in, closes the clamp and tests it under a see-through press plate.
- Fixture sites get the room their nests need on every side; when the boards do not fit a facility's fixed plate,
  the nests are turned (the boards slide in from the side). `fixture.nest.entry` front | back | left | right,
  `style` auto | slide | drop, `clamp` toggle | none; agents: `set_fixture_options` (`nest_*`).
- The rails replace the guide pins: fixtures with nests have no GUIDE holes.

### Batches: one connector, programmed at the same time, tested meanwhile
- A batch fixture has one connector instead of a header, power terminal and programming connector per board: a
  2 x N header in a band across the middle of the fixture carries every board's supply (its own pin, for its own
  power switch), channels and programming lines, with GND first and every ten pins. The boards sit on both sides
  of it with their dividers on the corner facing it, so the traces from every board run about as far (and route
  faster). The pin map is in the guide and the fixture JSON (`central_header`); the runner's channel map and the
  probes CSV point at its pins. `fixture.batch_connector: "per_site"` keeps the old layout.
- The test plan works out what needs the firmware: the programmed MCU is the IC on the programming header's nets;
  checks on its pins (directly or through a series resistor) and on rails whose regulator or load switch it enables
  need the firmware, everything else does not (`firmware` in the test plan; force a check with `needs_firmware`).
  The sequence is in phases: unpowered, power, program, during_program, after_program, end.
- The runner tests a batch in those phases: every board checked unpowered and powered up, then all boards
  programmed at the same time (`program.command` once per board) while the checks that need no firmware are
  measured board by board, then the checks that need the firmware. A board whose programming fails skips them.
  `--sequential` keeps the old one-board-after-the-other flow. Result files record how long each step took.
- Production timing (`timing` in the test plan, a section in the guide): how long a batch takes to assemble with
  the jigs, program and test, as a timeline per board, and the time per board for every batch size with the size
  past which a bigger batch saves little. Durations in the new `timing` config section (`program.estimate_s` too).

### Explainer video: in the background, ray-traced, the test made visible
- From the KiCad dialog the video renders in a background job after the other outputs: one process, no window per
  frame, one small progress window (frames done, speed, time left, Cancel) and KiCad stays usable.
  `run --video --background` does the same; status in `visuals/video-job.json`. A cancelled or interrupted run
  goes on from its kept frames instead of starting again.
- Ray-tracing presets (`video.quality`, `run --video-quality`, the dialog): basic, standard (new default: shadows and ambient
  occlusion), best (adds anti-aliasing), high. They run kicad-cli with a private settings folder, so your KiCad
  settings are untouched. As many frames render at once as the computer has cores (measured: start-up and scene
  loading are about 0.5 s of every kicad-cli call, and KiCad renders one frame per call).
- New shot "Test the batch": the boards on the fixture while the runner tests them, the copper of what is being
  measured lighting up (by phase colour, board by board, every board's programming nets while they are
  programmed), beside the runner's output scrolling in step.
- Batches in the jig shots: every board the jigs hold rides in the stack, is soldered and lifted out.

### CI
- New jobs render the sample board's 3D views, animation and MP4 with a real KiCad on Windows (KiCad and ffmpeg from
  Chocolatey) and on Linux (KiCad's own image), also through the background job, and keep the video as an artifact.
  CI now also runs for `feature/**` branches and by hand.
- Fixed (found by testing on Linux in KiCad's own image): the ray-tracing presets crashed on a machine without
  kicad-cli; the captions failed on a machine without a display (now drawn under `xvfb-run` when it is installed,
  with a hint when it is not); ffmpeg 7 refused the cross-fades ("inputs needs to be a constant frame rate") because
  the frame rate was set before the timestamps were reset.
- Batch programming made robust (a review of the runner): programmer output goes to a file instead of a pipe (a
  chatty programmer no longer stalls), programmers still running after an error or Ctrl-C are killed, a command
  without `{site}` for several boards (one probe or mux) programs them one after the other, a programmer that
  cannot start skips that board's firmware checks, and a hung one is killed with its last output kept.

### Technology classes: four more fabs
- `seeed-fusion-2026` (Seeed Fusion, track/space per copper weight), `nextpcb-2026` (NextPCB), `allpcb-2026` (ALLPCB,
  with the 8:1 aspect-ratio option) and `multicb-2026` (Multi-CB, free standard and special production for 35 µm
  copper), each with its source, the date it was checked and test vectors. 12 class systems are built in now.

### Examples
- `docs/examples/tiny_tapeout`: KiCad's Tiny Tapeout demo board as the showcase: a batch of four on one fixture and
  in the jigs, programmed over SWD at the same time while the rails are checked, production timing, and the video
  with every step. `tools/regen_examples.py` builds it from a copy of the demo with the settings in `SHOWCASE`.

### Test facilities: your own tester
- A test facility describes the tester a fixture plugs into, as data (`facility.json`, plus a runner driver if you
  want one), so not every fixture has to be made for a Raspberry Pi: analog inputs and their range, switched
  supplies, buses, and optionally a fixed plate size, fixed mounting holes and fixed interface connector(s) with a
  pin map, the same on every fixture. Pick one with `"facility"` in `pcbtestkit.json`, `run --facility`, the dialog
  (*Test facility*) or the `set_facility` tool (`get_schema('facilities')` lists them). Facilities live in
  `~/.pcbtestkit/facilities`, `PCBTESTKIT_FACILITIES`, `<project>/facilities` or `facility_dirs`.
- The test plan uses no more channels than the facility has and sizes the dividers for its input range. The board's
  CAN, USB, Ethernet, UART, I2C and RS-485 nets are found by name (or `testplan.bus_nets`). A bus the facility takes
  through the fixture gets pogo pins wired to its connector pins; a bus by cable gets an operator prompt; each one
  becomes a test step (`SB1`, ...).
- The fixture gets the facility's connector at its fixed position instead of the generated header (and no power
  terminal when the facility supplies the board), on the facility's plate with its holes; batches get one connector
  per board. When the boards do not fit the plate, the warning names a `batch.cols` that fits.
- The runner hands measuring, power switching and the bus checks to the facility's driver (copied into `runner/` as
  `facility_driver.py`) with the facility's `hardware.json`; the guide shows the facility's pin map.
- `pcbtestkit facilities list | show | validate | template`. Built in: `raspberry-pi` (the default, unchanged) and
  `bench-tester-example`, a worked example with a 2 x 20 IDC connector, CAN/UART/I2C through the fixture,
  USB/Ethernet by cable and a driver that speaks SCPI over TCP. Format and driver interface: `docs/FACILITIES.md`.

### Explainer video
- Boards with hand-soldered parts on both sides show both jig sets: after the top side's sequence (print, fit, close
  the holding jig, turn over, lift off, solder) the same sequence runs for the bottom side's jig set, with the PCB
  bottom side up and captions that name the side. The top side's shots leave out the parts fitted later. Single-sided
  boards get the same video as before.
- When the MP4 cannot be made, `visuals/scenes/video/BUILD-VIDEO.md` and `video-recipe.json` say what is there and
  give the exact commands (every path relative to that folder), so the video can be finished from the kept frames by
  hand or by an AI assistant; `python -m pcbtestkit.video <folder>` does it in one go, and `--no-captions` needs only
  ffmpeg. A missing ffmpeg or wxPython no longer stops the frames being rendered, so only the last step is left.
- Windows: project folders with backslashes in their path no longer break the 3D models in the animation scenes
  (KiCad read `\b`, `\n` in them as escapes); no console window flashes up for each kicad-cli, ffmpeg or Python call;
  the concat lists are UTF-8 and ffmpeg runs in the frames folder with relative paths (folder names with non-ASCII
  characters, short command lines); tool output is decoded as UTF-8; ffmpeg is also found in the winget, Chocolatey
  and Scoop folders and `C:\ffmpeg`; the runner demo uses KiCad's Python instead of `python3` (the Microsoft Store
  placeholder).
- When the video cannot be made after its frames are rendered, the frames are no longer deleted, and the reason is
  shown: in the dialog's final message, the guide, the report and `<board>-video-error.txt` (the whole error output).
  Before, the reason only reached the command line, and the frames disappeared.
- Kept frames are reused: generating again with the same board, fixture, jigs, settings and version skips the 3D
  animation (and the captions when the storyboard is unchanged) and only makes the MP4 again.
- The MP4 step asks ffmpeg what it has: when libx264 is missing it uses another H.264 encoder (OpenH264,
  VideoToolbox, Media Foundation, VA-API) or MPEG-4, and an ffmpeg without the xfade filter joins the clips with
  plain cuts instead of failing.

## 1.1.0 (2026-11-25)

### Batches
- `batch.count` boards are handled together (dialog: *Boards per batch*; CLI: `run --batch N`; tool:
  `set_batch_and_programming`). The fixture gets one site per board (S1..SN, columns automatic or `batch.cols`),
  each with its own pogo pins, header, power terminal and programming connector.
- The placement jig, holding jig and paste-print nest hold the whole batch side by side; the two stacking jigs share
  one board pitch, so they still close over every board (checked). When a jig for the whole batch does not fit the
  printer bed (`batch.bed_mm`), each jig holds fewer boards and the guide says how many sets to print. The SCAD
  repeats the single-board jig.
- The runner tests the boards of a batch one after the other: serial number, ADC inputs and power switch per site
  (`hardware.json` gets one power entry per site), a verdict per board and the site in the results; `--site N`
  tests one board. `fixture.panel` still works for a single-board batch.

### Programming on the fixture
- Programming / debug headers are found by what their pins carry (SWD, JTAG, AVR ISP, UPDI, PDI, PIC ICSP, UART
  bootloader with BOOT/EN) or by their name (SWD, JTAG, ISP, ICSP, PROG, DEBUG, Tag-Connect), or set in
  `program.headers`. Interfaces that merely look similar (SPI with a reset line, a UART on a larger connector) are not
  taken for one unless their name says so.
- Every pin of a programming header is probed: on the header's own pads, with finer P50 pins where the pads are
  closer than the fixture's pogo spacing (1.27 mm Tag-Connect / Cortex headers); a pin whose net is already probed is
  wired to that probe.
- Each fixture site gets a programming connector (`PRG1`, ...) wired to those probes: by default a copy of the
  board's own header footprint (its cable fits, a Tag-Connect cable included), or a standard pinout (`swd10`,
  `jtag20`, `avr_isp6`, `pic_icsp6`) or a labelled 1 x N header (`pins`).
- Test step `SP` programs each board: the runner runs `program.command` per board (`{site}`, `{serial}`; needs
  `--allow-commands`) or asks the operator to program it. The guide shows each connector's pinout.

### Routed fixture boards
- The fixture board comes out routed: a built-in two-layer router (standard library only, the same tracks on every
  run) with 45-degree tracks, vias, wider GND/VIN tracks and KiCad's default rules. Every track and via is checked
  with exact geometry before it is written; a connection it cannot make is listed in the warnings, the report and
  the guide and stays as ratsnest. KiCad 10's DRC finds no violations or unconnected items on the sample,
  pic_programmer and video fixtures, panels and two-plate fixtures.
- Divider pairs now sit above their own header pin (staggered over a few rows) with the probe on top and GND at the
  bottom, so channel nets run straight down to the header.
- Options `fixture.route`, `track_mm`, `power_track_mm`, `clearance_mm`, `via_mm`, `via_drill_mm` (dialog: *Route the
  fixture board*; CLI: `run --no-route`; tool: `set_fixture_options`). Routing stats are in `<board>-fixture.json`.

### Stacked boards
- Boards stacked on the board under test (daughter board, shield, display on headers or board-to-board
  connectors) are declared in `stack`, the new *Stacked boards* dialog tab or the `set_stacked_boards` tool:
  parts, outline, height, fitted during the test or after it. Missing outline/height are estimated and flagged.
- Fitted during the test: no probes under it, a window in the fixture plate when it is taller than the probe
  clearance, a visual check that it is seated, and `TEST-STACK-ACCESS` for nets it hides. Fitted after the test:
  the board is tested bare and the guide says when to fit it.
- Pin sockets, board-to-board/mezzanine connectors and board footprints (Arduino shield, Raspberry Pi HAT, ...)
  are offered as candidates in the open decisions and the dialog.

### Probing both sides
- `testplan.probe_side: "both"`: a two-plate (clamshell) fixture; each net is probed on the side with the best
  target, each plate is its own `.kicad_pcb` with its own header and probes CSV, channel numbers are shared.
  `auto` suggests it when rails can only be reached from the other side.

### Solder jigs for both sides
- Assembly passes: SMD side 1, SMD side 2, then one hand-solder pass per side. Hand-soldered parts on the bottom
  get their own placement and holding jig (`-jig-bottom*.stl`), made from the board turned over; a later pass has
  pockets for every part already fitted and reliefs for the soldered leads of the earlier one.
- Paste-print nest for the second SMD side (`-paste-nest-<side>.stl`): pockets for the first side's parts and a
  frame flush with the board for the stencil.
- New jig options `sides`, `smt_first`, `paste_nest`, `lead_relief_mm`, `nest_border_mm`; the dialog's jig tab
  lists parts on both sides. Bottom-side 3D model bodies are now mirrored like KiCad does.

### Guide renders
- The two-jig workflow in the guide has a KiCad render under each step: both jigs printed, the PCB top side up in
  the placement jig with the parts above their holes, the holding jig coming down, the stack turned over with the
  placement jig lifted off, and soldering from above. They come from the same scenes as the explainer video. The
  single-jig pictures (parts in pockets, PCB lowered onto them) are only shown for `jig.workflow: "single"`.
- "Board above the fixture" is rendered from a lower camera with the board higher up, so the pogo pins show under
  their test points instead of hiding behind the board.
- Jig render meshes have every wall facing outwards: a jig shown turned over (holding jig on top, the stack after
  turning, the placement jig lifted off) no longer renders with black walls, in the guide and in the video.

## 1.0.0 (2026-11-24)

First public release.

### KiCad plugin
- Toolbar action with a settings dialog: outputs and technology class, test & fixture, rails, solder jig, weak
  points, and an optional AI assistant tab. Every decision can be made in the dialog without AI: fixture mode,
  rail voltages and tolerances, rails to test, supply and idle-current limits, part heights, accepted weak points.
- Installs through KiCad's Plugin and Content Manager (*Install from File...* with the release zip) or `install.py`.
- KiCad 9+/11 IPC-API entry point (`plugin.json`, `ipc_main.py`) for manual installs.

### Analysis and outputs
- Weak-point analysis: fab limits, acid traps, MLCCs near edges, tombstoning, via-in-pad, thermal relief, heat
  near electrolytics, SMD-only connectors, derating, decoupling, ESD, floating inputs, BOM gaps, testability;
  KiCad DRC/ERC merged in when `kicad-cli` is available.
- Technology-class framework with 8 built-in systems: Eurocircuits 2024, JLCPCB, PCBWay standard, OSH Park,
  AISLER (all six stack-ups), Würth BASIC, IPC-2221 voltage spacing, IPC-6012 annular ring. New fabs are JSON
  files with test vectors, validated by `pcbtestkit classes validate`. When a board fits no class, the report
  names the nearest one and what blocks it, including order options such as "4 layers only with ENIG".
- Good-unit spec JSON, test plan, pogo-pin fixture PCB (single or panel, rect or outline), Raspberry Pi / MCU
  test runner, HTML report, visual guide with KiCad 3D renders.
- Fixture modes: generate the fixture board, design your own from a probe-point CSV (`fixture.mode: "own"`), or
  no fixture with a manual test (`"none"`).
- Deterministic outputs: the same board and settings give byte-identical jig STLs and fixture boards on every run
  (no random UUIDs); `SOURCE_DATE_EPOCH` also pins the generation time in the spec and report.
- Two-jig soldering workflow (default): a placement jig holds the PCB top side up (lead wells, locating stops,
  bottom-part pockets) while the parts are fitted; the holding jig (STL + OpenSCAD) closes over them with rim
  notches at the stops; the stack is turned over and soldered. Every export checks that the two jigs never
  touch. `jig.workflow: "single"` keeps the one-jig method.
- Explainer video with real 3D animation rendered frame by frame by KiCad: parts placed, both jigs printed,
  parts fitted in the placement jig, holding jig closed, stack turned over, placement jig lifted off, leads
  soldered with an iron, pogo pins fitted, board pressed onto the fixture.

### AI and automation
- 31 validated tools (agent API) with dry runs, confirmations, an audit log and persistent undo.
- CLI: `pcbtestkit api <tool>`, `tools --brief/--name`, `guide` (agent quick reference), `classes`, `mcp`.
- MCP server: tool profiles (`full`, `core`, `readonly`), annotations, resources, resource templates,
  prompts with arguments, argument completion.
- Agent skill (`skills/pcbtestkit`), `AGENTS.md`, `llms.txt`, Claude Code plugin + marketplace manifests.
- Reference docs generated from the code (`tools/gen_docs.py`).
