# Roadmap

What is planned, in order. Released versions are in [CHANGELOG.md](CHANGELOG.md).

## 1.3.2 and 1.4.0 (planned)

[docs/roadmap/v1.4.0.md](docs/roadmap/v1.4.0.md): 1.3.2 draws every picture that KiCad does not (the toolkit's own
renderer), makes the hinged jig pair the default and lets the KiCad dialogs scroll; 1.4.0 renders everything from
meshes (with Blender when it is installed), brings a printer catalog (presets by brand and model, your own printers,
the best printer for every jig) and reorganises the KiCad dialogs.

## 1.3.0 (released 2026-12-11)

The full specification, with every feature, setting, check and acceptance test, is
[docs/roadmap/v1.3.0.md](docs/roadmap/v1.3.0.md).

| Id | Epic | In short |
|---|---|---|
| E1 | Best test environment for a new board | every test environment you built is remembered; a new board is matched against all of them and their stations, mainly for the biggest useful batch, and can pick the best one automatically |
| E2 | Jigs of one size that slot together | the placement and holding jigs share one outline and register with a lip and pins, without changing any pocket or clearance |
| E3 | Clay fit visualiser | the gap between each jig and the board shown as squeezed modelling clay, coloured by how snug it is, in the video and as a top view and table in the guide |
| E4 | Hinged jigs with a briefcase latch | the jig pair folds on a hinge and latches, so turning the stack over cannot shift anything; the motions are checked against every part |
| E5 | Multi-material jigs and per-part needs | 16 kinds of part needs (flexible liners for parts that vary in size, heat, cushioning, ESD, retention, ...) with presets and full parameters; suggested automatically, chosen in the KiCad dialog, CLI or MCP; soft material woven into the rigid body; 3MF output; fallbacks for single-material printers |
| E6 | Cost of every build, and downgrades | every jig, fixture, station and catalog states its cost as a range; a catalog that is too expensive can be downgraded to a budget, with every lost board named |
| E7 | Fixture routing: every connection, in less time | a GND plane, rip-up and reroute, station pins assigned by where the probes are, one board of a batch routed and copied; every published fixture complete and DRC-clean |
| E8 | Test environments described by their connections | an interface sheet per environment and station: analog and digital I/O, CAN, Ethernet and every other bus, programmers, then the plate, its locating holes and slots, height budget and supplies |
| E9 | An SMD soldering phase | paste, placement, reflow and inspection as a phase of their own in the guide and video; a phase a board does not need is never mentioned |
| E10 | Drop-in placer ("waterslide") | a printed tray is loaded with every part of a batch; the parts slide down their own chutes into the jig, onto their pads or holes, SMD and through-hole: all at once with one pull, or one at a time with an indexed gate, per batch or per board; parts a slide cannot place reliably are named |

Within E5, hot parts can be marked in the KiCad dialog with a complete set of heat parameters (F5.13), and materials
are bonded by verified woodpile interlocks built into the jig (F5.14). Bugs to fix: renders on Windows (B7), jigs
missing from pictures (B8), and extra room that also makes a pocket deeper (B9).

Additions (calibration coupons, bed packing, engraving, analog multiplexers for big boards, wear counters, an
environment doctor, deterministic renders) and maintenance items are in the same document.

Also built for 1.3.0: **A9, a datasheet for every output** (every printed part, stencil, bed, the fixture and station
boards in depth) with a manifest, and **A10, clearing a jam in the drop-in placer** (lift it off, push the printed
clearing strip up the chute).

## Ideas and requests

Open an issue with the label `enhancement`. Security problems go through [SECURITY.md](SECURITY.md), not issues.
