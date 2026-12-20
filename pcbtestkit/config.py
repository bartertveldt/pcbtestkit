"""Defaults, fabrication/pogo profiles and the per-project config file.

All decisions that need engineering judgement (rail voltages, tolerances,
which nets to test, which parts are hand-soldered, ...) live in one JSON file
next to the project: ``pcbtestkit.json``. People edit it by hand, the KiCad
dialog writes it, and AI models change it through the validated operations in
:mod:`pcbtestkit.agent`. Every output is regenerated deterministically from
board + schematic + this file.
"""
from __future__ import annotations

import copy
import json
import os
from typing import Any, Dict

CONFIG_NAME = "pcbtestkit.json"
SCHEMA_VERSION = 1

FAB_PROFILES: Dict[str, Dict[str, float]] = {
    # Values are absolute minimums of the fab process; "near limit" is flagged at warn_factor x limit.
    "standard": {"min_track": 0.127, "min_clearance": 0.127, "min_drill": 0.3, "min_via_annular": 0.1,
                 "min_tht_annular": 0.15, "min_edge_clearance": 0.3, "min_hole_to_hole": 0.25,
                 "max_aspect_ratio": 8.0, "warn_factor": 1.25},
    "advanced": {"min_track": 0.09, "min_clearance": 0.09, "min_drill": 0.2, "min_via_annular": 0.075,
                 "min_tht_annular": 0.125, "min_edge_clearance": 0.25, "min_hole_to_hole": 0.2,
                 "max_aspect_ratio": 10.0, "warn_factor": 1.2},
    "conservative": {"min_track": 0.2, "min_clearance": 0.2, "min_drill": 0.35, "min_via_annular": 0.15,
                     "min_tht_annular": 0.25, "min_edge_clearance": 0.5, "min_hole_to_hole": 0.4,
                     "max_aspect_ratio": 6.0, "warn_factor": 1.3},
}

# Pogo pin families. pitch = minimum centre distance; drills per mounting style.
POGO_PROFILES: Dict[str, Dict[str, float]] = {
    "P50": {"pitch": 1.27, "drill_direct": 0.75, "drill_receptacle": 0.9, "min_target": 0.6, "pad_extra": 0.4},
    "P75": {"pitch": 1.91, "drill_direct": 1.1, "drill_receptacle": 1.4, "min_target": 0.9, "pad_extra": 0.5},
    "P100": {"pitch": 2.54, "drill_direct": 1.45, "drill_receptacle": 1.7, "min_target": 1.0, "pad_extra": 0.6},
}

DEFAULTS: Dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "fab_profile": "standard",
    "fab_overrides": {},
    # Technology class to order. system = class system id (pcbtestkit classes list), class = e.g. "6C" for
    # Eurocircuits or "standard" for a fab tier. When set, its limits replace the fab profile's.
    # checks = extra class checks, e.g. ["ipc-2221-voltage:B2", "ipc-6012-ring:3"].
    # context = values the board cannot tell (finish, mask_color, edge_process, system parameters).
    "tech": {"system": None, "class": None, "layers": None, "base_copper_um": None, "context": {}, "checks": [],
             "systems_dirs": [], "systems": {}, "table": None, "tables": {}},
    "analysis": {
        "edge_mlcc_mm": 3.0,
        "edge_component_mm": 0.5,
        "decoupling_max_mm": 5.0,
        "heat_distance_mm": 10.0,
        "tall_component_mm": 15.0,
        "power_min_track_mm": 0.3,
        "temperature_rise_c": 10.0,
        "cap_derating": {"ceramic": 0.5, "electrolytic": 0.8, "tantalum": 0.5, "other": 0.8},
        "resistor_derating": 0.5,
        "mounting_hole_flex_mm": 3.0,
        "large_board_mm2": 2500.0,
        "acid_trap_deg": 80.0,
        "run_kicad_drc": True,
        "run_kicad_erc": True,
        "ignore_checks": [],
        "ignore_refs": [],
        "waivers": [],
        "max_items_per_finding": 25,
    },
    # Per-net decisions. Example: {"+3V3": {"nominal": 3.3, "tolerance_pct": 5}, "VBAT": {"min": 3.0, "max": 4.25}}
    "nets": {},
    "supply": {"net": None, "voltage": None, "current_limit_a": 0.5, "max_idle_current_a": None,
               "min_idle_current_a": None},
    # Boards stacked on this one (daughter board, shield, display on headers or board-to-board connectors).
    # One entry each: {"name": "display", "refs": ["J6"], "side": "top", "outline": [x0, y0, x1, y1] (board mm),
    # "height_mm": 14, "fitted_at_test": true}. Fitted: no probes under it, the fixture gets a window for it.
    # Not fitted: the board is tested before the stack goes on. Missing outline/height are estimated.
    "stack": [],
    "testplan": {
        "probe_side": "auto",       # auto | bottom | top | both (two fixture plates, probes from both sides)
        "pogo": "P75",
        "pogo_mount": "receptacle",
        "pogo_drill_mm": None,      # override the profile drill (check your pogo/receptacle datasheet)
        "signals": "auto",          # none | auto | all
        "include_nets": [],
        "exclude_nets": [],
        "max_channels": 32,
        # A4: analog multiplexer boards on the fixture (8:1 or 16:1) scan many nets per ADC input; off by default
        "mux": {"enabled": False, "ratio": 16, "settle_ms": 2.0, "select_gpio": [20, 21, 26, 27]},
        "edge_keepout_mm": 1.5,
        "min_target_mm": None,
        "allow_vias": False,
        "allow_component_pads": True,
        "gnd_points": 2,
        "supply_points": 2,
        "default_tolerance_pct": 5.0,
        "signal_tolerance_v": 0.15,
        "adc_max_v": 3.3,
        "max_signal_voltage": None,
        "probe_clearance_mm": 6.0,
        "stack_clearance_mm": 1.0,  # probes stay this far outside a fitted stacked board's outline
        "short_test_min_ohm": 100.0,
        "settle_ms": 500,
        "fine_pitch_exclude_mm": 0.8,
        "custom_steps": [],
        "manual_checks": [],
        "bus_nets": {},             # board nets per bus when their names are not recognised, e.g.
                                    # {"can": {"CAN_H": "/CANH", "CAN_L": "/CANL"}} (see the facility's buses)
    },
    # The tester the fixture plugs into (pcbtestkit facilities list): raspberry-pi (built-in: generated header,
    # ADC, GPIO power) or a facility file of your own with its fixed plate, connector and pin map, buses and
    # runner driver. An inline definition (an object) works too. Facilities are looked up in ~/.pcbtestkit/
    # facilities (or PCBTESTKIT_FACILITIES), <project>/facilities and facility_dirs.
    "facility": "raspberry-pi",
    "facility_dirs": [],
    "fixture": {
        "mode": "generate",         # generate (pogo-pin fixture board) | own (you design it: probe-point CSV) | none
        "outline": "rect",          # rect | outline
        "margin_mm": 8.0,
        "panel": {"cols": 1, "rows": 1, "spacing_mm": 10.0},
        "mounting_holes": True,
        "mounting_hole_d_mm": 3.2,
        "dividers": True,
        "divider_r_bottom_rail": 10000.0,
        "divider_r_bottom_signal": 100000.0,
        "draw_dut_components": True,
        "cut_tall_components": True,
        "batch_connector": "central",  # batch: one connector in the middle for every board (even trace lengths) |
                                    # per_site (a header, power terminal and programming connector per board)
        "route": True,              # route the fixture board with the built-in router (two layers)
        "track_mm": 0.25,           # signal tracks
        "power_track_mm": 0.5,      # GND and VIN tracks (narrower where that does not fit)
        "clearance_mm": 0.2,
        "via_mm": 0.6,
        "via_drill_mm": 0.3,
        # E7: a copper plane for a net: "auto" (only when tracks alone leave connections unrouted), "on", "F.Cu",
        # "B.Cu"; {} = tracks only, as in 1.2.0
        "planes": {"GND": "auto"},
        "router": {"effort": "balanced"},   # fast | balanced | thorough (plus search settings of your own)
        "pin_assignment": "position",       # station connector pins by where the probes are | fixed (1.2.0: by number)
        "copy_sites": True,                 # a batch: route board 1, copy it to the others where it keeps clearance
        # Every board gets a nest and a clamp: it slides in on two rails to an end stop, carried above the pogo tips
        # by a nest floating on four sprung M3 standoffs; a toggle clamp behind it presses it down onto the pins.
        "nest": {
            "enabled": True,
            "entry": "front",           # where the boards slide in from: front (+y) | back | left | right
            "style": "auto",            # auto (slide where the board's underside allows, else drop in) | slide | drop
            "clamp": "toggle",          # toggle (vertical toggle clamp on a printed adapter + press plate) | none
            "clamp_holes_mm": [20.0, 16.0],  # the clamp base's hole pattern; the adapter's slots take +-4 mm
            "clearance_mm": 0.25,       # board edge to rail
            "rail_mm": 4.0,             # rail width
            "ledge_mm": 2.0,            # how far the ledges reach under the board's edges
            "rail_above_mm": 1.5,       # rails stand this far above the board's top face
            "lead_in_mm": 10.0,         # rails run on past the board's front edge: lay it there, slide it to the stop
            "tip_gap_mm": 1.0,          # the board slides in this far above the pogo tips (more for its underside parts)
            "spring_free_mm": 10.0,     # compression spring under each standoff boss: 8 mm outside, 0.5 mm wire
            "spring_solid_mm": 3.5,
            "finger_mm": 4.0,           # press plate push fingers
            "site_gap_mm": 3.0,         # gap between two boards' nests and clamps on a batch fixture
        },
    },
    # The test environment this board is made for (a folder an environment build made, or a station board):
    # path "" = the one remembered for every build (pcbtestkit environment use), "none" = none for this board.
    # station "auto" = the station that takes the most boards of this type; batch "auto" = as many as it allows.
    "environment": {"path": "", "station": "auto", "batch": "auto"},
    # the assembly phases (E9): smd auto (soldered in house) | fab (the fab assembles them) | none; placement hand |
    # machine (KiCad's position file); reflow process auto (hot plate for one SMD side, oven for two) | oven |
    # hot_plate | hot_air | vapour_phase; paste sac305 | sn63pb37 | snbi; stencil_mm auto | mm; peak_c auto | C
    # the drop-in placer (E10): a printed tray, gate and chutes that place a whole batch's parts at once; off by
    # default. gate pull | lever | sequential | none; tray batch | per_board | magazine (one stack per part position,
    # one press per board: actuator button (spring return) | slider); kinds both | smd | tht (which passes get a
    # placer: the SMD parts on their paste, the through-hole parts in their holes); layout auto | vertical | radial;
    # layer_mm the
    # layer height the magazine placer is printed with (its pockets are whole layers shallower than the part)
    "slide": {"enabled": False, "parts": "auto", "exclude": [], "layout": "auto", "decks": "auto", "gate": "pull",
              "tray": "batch", "indexer": "slider", "order": "auto", "tray_scale": "auto", "min_angle_deg": "auto",
              "load_clearance_mm": 0.6, "exit_clearance_mm": "auto", "settle_mm": "auto", "landing_gap_mm": 0.3,
              "max_height_mm": 120.0, "allow_small": False, "max_mass_g": 10.0, "print_tolerance_mm": 0.05,
              "actuator": "button", "layer_mm": 0.1, "kinds": "both"},
    # printed_stencil: a printed paste stencil from the board's paste layer, on pins on the paste-print nest (and the
    # paste layer as Gerber and SVG to order a steel one): true | false | auto (with an SMD drop-in placer);
    # stencil_print_mm its thickness, stencil_shrink_mm per side
    "assembly": {"smd": "auto", "placement": "hand", "printed_stencil": "auto", "stencil_print_mm": 0.2,
                 "stencil_shrink_mm": 0.02,
                 "reflow": {"process": "auto", "paste": "sac305", "stencil_mm": "auto", "peak_c": "auto",
                            "flux": "no_clean"}},
    "printer": "auto",              # "auto": the best of your printers (pcbtestkit printers catalog) for the board; an id;
                                    # or {"id": ..., "addons": [...], "inventory": [...]} (pcbtestkit printers presets)
    # what it costs: your own prices on top of pcbtestkit/pricing (every price a number or [low, typical, high])
    "costs": {"currency": "", "fab_table": "pool", "labour": False, "items": {}, "rates": {}},
    "production": {"volume": 0, "years": 1},   # boards to test (0 = not set: per-board cost shown at 100)
    "batch": {
        "count": 1,                 # boards per batch: one fixture site per board, jigs that hold them all
        "cols": 0,                  # 0 = automatic (as square as possible); rows follow from count
        "spacing_mm": 10.0,         # gap between the fixture sites (the jigs place the boards as close as they fit)
        "bed_mm": [220.0, 220.0],   # 3D-printer bed: a jig set that does not fit holds fewer boards (print more sets)
    },
    "program": {
        "headers": "auto",          # programming/debug headers the fixture serves: auto | [refs] | [] (none)
        "connector": "same",        # fixture connector per board: same (copy of the board's header: its cable fits) |
                                    # swd10 | jtag20 | avr_isp6 | pic_icsp6 | pins (1 x N, 2.54 mm, labelled)
        "command": [],              # runner: flash each board with this program, e.g. ["openocd", "-f", "board.cfg",
                                    # "-c", "program fw.elf verify reset exit"]; {site} {serial} are filled in
        "timeout_s": 180,
        "estimate_s": 30,           # how long programming one board takes (production timing; boards run at once)
    },
    # Production timing (the guide's timeline and time per board by batch size): your own durations, in seconds
    "timing": {
        "board_handling_s": 8.0,    # put a board on the fixture, press down, take it off
        "serial_entry_s": 3.0,      # scan or type its serial number
        "visual_s": 15.0,           # the visual check
        "short_check_s": 0.5,       # per rail, unpowered
        "read_s": 0.05,             # one voltage reading
        "bus_s": 3.0,               # one bus check
        "place_part_s": 6.0,        # fit one hand-soldered part in the placement jig
        "solder_joint_s": 2.5,      # solder and clip one lead
        "jig_cycle_s": 45.0,        # load the PCBs, close the holding jig, turn over, lift off, unload (per jig load)
        "fold_s": 3.0,              # hinged pair (E4): fold the holding jig over (instead of putting it on)
        "latch_s": 4.0,             # close and later open the latch
        "swing_s": 3.0,             # unlatch and swing the placement jig open (instead of lifting it off)
    },
    "jig": {
        "parts": "auto",            # auto | [refs]
        "exclude": [],              # not held by the jig (they still get a clearance pocket)
        # left out of the jigs completely (no pocket, no 3D model, no stand-in box): references, values or footprint
        # names, wildcards allowed (e.g. "ENC1", "*Enclosure*"); and 3D model files to leave out (e.g. "*case*.step")
        "ignore": [],
        "ignore_models": [],
        "relief_all_top": True,
        "resolution_mm": 0.25,
        # pockets follow every part's real 3D shape (KiCad's 3D export); "flat": one depth per part, its highest point
        "pocket_floor": "shaped",
        "hold_clearance_mm": 0.15,  # at least this all round (a cell's edge, so up to one resolution step more)
        "relief_clearance_mm": 0.8,
        "relief_extra_depth_mm": 1.0,
        "hold_depth_offset_mm": 0.0,  # 0: every part touches its pocket floor the moment the PCB lands
        # room in the holding jig for a heat-resistant insert (silicone, PTFE, FR-4) under and around parts that get
        # hot all over while soldered (heavy ground pins on a metal body: pcbtestkit/heat.py); 0 = none
        "heat_insert_mm": 1.0,
        "hot_parts": "auto",        # auto | none | [refs or wildcards]
        # extra room of your own: {"J1": 1.5} (mm, horizontal all round) or {"U3": {"x_mm": .4, "y_mm": 0, "z_mm": .5}}
        # (x, y in the part's own frame; z makes the pocket deeper); 0 = none
        "room": {},
        # part needs (flex, heat, cushion, esd, ...): {"J1": {"flex": "medium", "heat": "hot"}}; pcbtestkit jig needs
        "needs": {},
        "needs_auto": "suggest",    # suggest (shown, unused until accepted) | apply | off
        "needs_esd": "off",         # auto: suggest ESD-safe contact for static-sensitive parts
        # how snug every part sits is judged against: printer (the printer that prints the jig, its accuracy and the
        # material's shrink: tight / snug / close / loose, with each part's chance to bind and to rattle) | fixed
        # (snug_bands_mm, default [0.2, 0.5, 1.0])
        "fit_bands": "printer",
        "materials": {},            # {"rigid": "petg", "flexible": "tpu-95a", "heat": "pa-cf", "esd": "esd-petg"}
        # several materials in one jig (E5): allow, then strategy auto | multi_tool | inserts | cast | cut | single;
        # interlock: where printed materials meet and there is room they are woven together, each interface with the
        # weave that holds best for the pair and the room (beam_width_mm, beam_layers, depth_cells: auto = chosen per
        # interface, a number pins it; layer_mm, boundary_avoidance_cells, orientation_deg: auto = diagonal or
        # straight as the model scores them, min_reach_ratio; verify: also load each weave to failure, minutes a wall)
        "multi_material": {"allow": True, "strategy": "auto", "interlock": {}, "max_soft_fraction": 0.15,
                           "min_anchor_ratio": 0.3},
        "floor_mm": 2.0,
        "rim_mm": 3.0,
        "rim_height_mm": 1.2,
        "edge_clearance_mm": 0.3,
        "posts": True,
        "post_clearance_mm": 0.2,
        "finger_notches": True,
        "heights": {},
        # two-jig workflow (default): a placement jig holds the PCB top side up while the parts are fitted,
        # the holding jig closes over them, the stack is turned over and the placement jig lifted off
        "workflow": "two_jig",          # two_jig | single (parts into the holding jig, PCB lowered onto them)
        "placement_clearance_mm": 10.0,  # room under the PCB for the leads (trim them to fit)
        "placement_border_mm": 6.0,
        # the matched pair (E2): both jigs one outline, slotting together; separate = 1.2.0's sizes
        "pair": "matched",               # matched | separate (matched falls back when the bed holds fewer boards)
        "registration": "lip+pins",      # lip+pins | lip | pins
        "mate_clearance_mm": 0.25,       # every sliding fit of the pair (calibrate with jig coupons)
        "lip_height_mm": "auto",         # how far the lip slides over the placement jig's frame (auto 2 mm)
        "lip_width_mm": 2.0,
        "lip_chamfer_mm": 0.8,           # lead-in on the lip's inside
        "pin_diameter_mm": 4.0,
        "pin_height_mm": 3.0,
        "pin_taper_deg": 5.0,
        "pin_slot_mm": 1.5,              # the second socket is a slot along the diagonal, so the pair never binds
        "min_frame_mm": 4.0,             # extra frame narrower than this is solid; wider is a shell with ribs
        "frame_style": "ribbed",         # ribbed | solid
        "paste_nest_matched": False,     # the paste-print nest gets the pair's outline too
        "engrave": True,                 # A3: pin-1 / polarity marks by the pockets (and the label, when on)
        "engrave_label": False,          # the board's name, revision and role (and batch slots) on top; off since 1.3.3
        "engrave_mm": 0.3,               # how deep the engraving is cut
        "badge_sides": True,             # 1.3.3: "PCB TestKit" along the closed pair's sides, split between the jigs
        "badge": False,                  # 1.3.3: small "PCB TestKit" lettering all over each jig's bottom face
        "badge_mm": 0.3,                 # how deep that lettering is cut into the bottom
        "smooth": True,                  # 1.4.0 (S1): walls at an angle or round follow smooth lines, not the grid's steps
        # the hinged pair (E4): print_in_place | pin | slotted | living (multi-material) | none; lift_off = slotted
        "hinge": "print_in_place",       # one piece printed unfolded: a snug door hinge on a slide; none = two separate jigs
        "hinge_edge": "auto",            # auto | north | south | east | west
        "hinge_clearance_mm": 0.35,      # between knuckles, and around a steel pin
        "hinge_gap_mm": 0.3,             # one piece: around the printed pin, between the knuckles, in the slide
        "hinge_printed_pin_mm": 4.0,     # one piece: the pin printed with the placement jig's knuckles
        "hinge_max_slot_mm": 16.0,       # the longest slide / slot (fold, leads after the flip); it is always closed
        "hinge_pin_mm": 3.0,             # two pieces: a 3 mm steel rod (or a piece of 1.75 mm filament: set 1.75)
        "latch": "auto",                 # auto (snap under 60 mm, else briefcase) | briefcase | snap | magnet | screw | none
                                         # briefcase: a draw latch printed in place (lever and bail on the taller jig,
                                         # its catch at the other's far face); where it does not fit, a snap latch
        "latch_every_mm": 120.0,         # two latches on a longer edge
        "latch_force_n": 15.0,           # what each latch clamps the folded pair with (briefcase, snap)
        "magnet": "6x3",                 # disc magnets: diameter x height (mm)
        "lead_trim_mm": "auto",          # how far leads stand out when the placement jig swings away (auto: its room)
        "lead_well_margin_mm": 1.0,
        "stop_length_mm": 8.0,
        "stop_width_mm": 2.5,
        "stop_clearance_mm": 0.15,
        "bottom_part_clearance_mm": 0.8,
        "overhang_clearance_mm": 0.5,    # placement jig: room around leads and parts that hang below the board's face
        # boards with parts on both sides: one jig set per hand-soldered side, in this order
        "sides": "auto",                 # auto (top then bottom, where there are hand-soldered parts) | ["bottom", "top"] | ...
        "smt_first": "auto",             # SMD side reflowed first: auto (the side with fewer parts) | top | bottom
        "paste_nest": "auto",            # paste-print nest: auto (second SMD side) | both | none
        "lead_relief_mm": 2.5,           # reliefs for the soldered leads of the other side's parts
        "nest_border_mm": 15.0,          # flat frame around the board in the paste-print nest (stencil support)
    },
    "video": {
        "animate": True,            # real 3D motion shots rendered with kicad-cli; false = quick stills-only video
        "clay": "on",               # E3 clay shots: on | auto (only when a part sits loose or touches) | off
        "clay_mm": 2.0,             # how thick the see-through clay is laid on before the jig squeezes it
        "clay_color": "#B8B3DB",    # the clay's own colour (#RRGGBB) where no jig has pressed it: a soft lilac
        "clay_transparency": 0.45,  # how see-through the clay is: 0 solid .. 0.9 nearly clear (pressed clay a bit less)
        "fps": 24,
        "width": 1280,
        "height": 720,
        "workers": 0,               # frames rendered at the same time; 0 = one per CPU core (max 12)
        "quality": "standard",      # ray tracing of the motion shots: basic (flat, fastest) | standard (shadows and
                                    # ambient occlusion) | best (+ anti-aliasing, textures; 2x slower) | high (KiCad's
                                    # own: soft shadows, reflections; about 6x slower than standard)
        "placer_quality": "basic",  # the placer video's: flat light, no shadows (they fall across the cut-aways and
                                    # hide the chutes); any of the above
    },
    "outputs": {"spec": True, "testplan": True, "fixture": True, "jig": True, "report": True, "runner": True,
                "costs": True,
                "beds": True, "bed_3mf": True,   # every printed part packed on printer beds (A2): beds.json, a 3MF each
                "guide": True, "visuals": True, "video": False, "keep_scenes": False,
                # the drop-in placer's own video (<board>-placer.mp4): auto = with the explainer video; true / false
                "placer_video": "auto",
                # a datasheet for every output (datasheets/: every printed part, stencil, bed and KiCad project, as a
                # page and as JSON) and MANIFEST.json (every file with its size, SHA-256 and datasheet)
                "datasheets": True,
                "jig_fit_check": True,      # jig-fit-check/: the jigs in place on the board, in KiCad's 3D coordinates
                # the guide's cut viewer (<board>-cut-view.json, in the guide): the board, its parts and the jigs to
                # turn and cut along X, Y or Z, the parts coloured by their gap (about 0.75 MB more guide for a small board)
                "cut_view": True},
    # the datasheets as PDF (datasheets/<file>.pdf, and all of them in one book <board>-datasheets.pdf), in a style
    # you give: page, fonts (.ttf), colours, logo, letterhead (your PDF), header and footer, sections
    # (python3 -m pcbtestkit datasheet-style init writes a starter style with every key)
    "datasheets": {"pdf": True,
                   # your style file (JSON), relative to the project; "" = datasheet-style.json next to the board,
                   # else the style remembered for every project (datasheet-style use), else the default
                   "style": ""},
    # the guide's 3D stills: basic | standard (shadows) | best (+ anti-aliasing: the default) | high (KiCad's own soft
    # shadows and reflections: hardly different, about 6x slower than best)
    "visuals": {"quality": "best", "width": 1600, "height": 1000,
                # who draws the pictures and video frames: auto (the engine you saved as your default, else PCB
                # TestKit's own renderer on the graphics card, else KiCad), kicad, builtin (PCB TestKit's own: the
                # graphics card, else the processor; no KiCad 3D viewer)
                "renderer": "auto",
                "workers": 0},              # stills rendered at the same time; 0 = one per CPU core (max 12)
}


def deep_merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("nets", "heights", "tables", "systems") and not k.startswith("_"):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def config_path_for(project_dir: str) -> str:
    return os.path.join(project_dir, CONFIG_NAME)


def load_user_config(path: str) -> Dict[str, Any]:
    if not path or not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError("%s must contain a JSON object" % path)
    return data


def effective_config(user: Dict[str, Any]) -> Dict[str, Any]:
    cfg = deep_merge(DEFAULTS, user or {})
    prof = FAB_PROFILES.get(cfg.get("fab_profile", "standard"), FAB_PROFILES["standard"])
    fab = dict(prof)
    # A technology class (tech.class) is applied by project.Design, which knows the board (layer count,
    # copper, finish) that conditional class rules depend on.
    fab["source"] = "fab profile %s" % cfg.get("fab_profile", "standard")
    fab.update(cfg.get("fab_overrides") or {})
    cfg["fab"] = fab
    pogo = POGO_PROFILES.get(cfg["testplan"].get("pogo", "P75"), POGO_PROFILES["P75"])
    cfg["pogo"] = dict(pogo)
    return cfg


def save_user_config(path: str, user: Dict[str, Any]) -> None:
    data = dict(user)
    data["schema_version"] = SCHEMA_VERSION
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=False)
        fh.write("\n")
    os.replace(tmp, path)


def pogo_geometry(cfg: Dict[str, Any]):
    """(drill, pad diameter, minimum centre spacing) for the configured pogo family and mounting.

    The spacing honours both the family pitch and the fixture PCB: pads need >= 0.5 mm copper gap.
    """
    tp, pg = cfg["testplan"], cfg["pogo"]
    mount = tp.get("pogo_mount", "receptacle")
    drill = float(tp.get("pogo_drill_mm") or pg["drill_receptacle" if mount == "receptacle" else "drill_direct"])
    pad = round(drill + float(pg["pad_extra"]), 3)
    return drill, pad, round(max(float(pg["pitch"]), pad + 0.5), 3)


def pogo_for_pitch(cfg: Dict[str, Any], pitch: float) -> Dict[str, Any]:
    """The coarsest pogo family that probes pads ``pitch`` apart (programming headers are often 1.27 mm). The
    finest falls back to direct-mount P50 pins with a slim pad ring: no track fits between those pads, but every
    pin of a two-row header can still be routed away from the outside."""
    mount = cfg["testplan"].get("pogo_mount", "receptacle")
    for fam in ("P100", "P75", "P50"):
        pg = POGO_PROFILES[fam]
        drill = float(pg["drill_receptacle" if mount == "receptacle" else "drill_direct"])
        pad = round(drill + float(pg["pad_extra"]), 3)
        spacing = round(max(float(pg["pitch"]), pad + 0.5), 3)
        if spacing <= pitch + 1e-6:
            return {"family": fam, "mount": mount, "drill_mm": drill, "pad_mm": pad, "min_spacing_mm": spacing,
                    "min_target_mm": float(pg["min_target"])}
    pg = POGO_PROFILES["P50"]
    drill = float(pg["drill_direct"])
    pad = round(drill + 0.2, 3)
    return {"family": "P50", "mount": "direct", "drill_mm": drill, "pad_mm": pad,
            "min_spacing_mm": round(max(float(pg["pitch"]), pad + 0.25), 3), "min_target_mm": float(pg["min_target"])}
